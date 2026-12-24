# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The Impulse pytest plugin (entry point ``pytest11``: ``impulse = impulse_evals.pytest_plugin``).

pytest loads it in every session where impulse-evals is installed, so importing this module loads
only the standard library and pytest: Impulse itself (and LiteLLM) is imported when a test first
uses the ``impulse`` fixture or a collected scenario runs. Without the ``impulse`` fixture and
without ``--impulse-scenarios`` / ``impulse_scenarios``, it changes nothing in a session. Disable it
with ``-p no:impulse``.

The ``impulse`` fixture::

    def test_refund_flow(impulse):
        impulse.check("evals/config.yaml", scenario="refund_flow")   # fails like impulse run would

- ``impulse.run(config=None, scenario=None) -> RunResult``: ``impulse_evals.testing.impulse_check``
  (writes ``./.impulse/runs/<run_id>/``); never gates.
- ``impulse.check(config=None, scenario=None, fail_on=None) -> RunResult``: runs, then gates like
  ``impulse run --fail-on``: a judged problem at or above the level raises ``AssertionError`` naming
  the rule and the turn; a scenario with no verdict (scenario error, provider outage, unusable judge
  output) raises ``ImpulseInconclusive`` (not an ``AssertionError``: it is not a judged failure, but
  the test must not pass either), or skips the test with ``impulse_inconclusive = skip``.
- ``impulse.assert_passed(run, fail_on=None)``: the same gate for a run you already have;
  ``impulse.assert_no_critical(run)``: ``impulse_evals.testing.assert_no_critical``.
- ``config`` defaults to ``--impulse-config`` (relative to the current directory) or the ini option
  ``impulse_config`` (relative to the rootdir); ``fail_on`` to ``--impulse-fail-on`` / the ini
  option ``impulse_fail_on`` / ``high``.

Scenarios as pytest items (opt-in): ``pytest --impulse-scenarios evals/config.yaml`` (repeatable;
or the ini option ``impulse_scenarios``) collects one test item per scenario of that config. The
config runs once, on the first item, and each item reports its own scenario's outcome. The run ID of
every run is added to the test's ``user_properties`` (``impulse_run_id``), so pytest's own
``--junitxml`` shows it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Optional

import pytest

__all__ = ["ImpulseFixture", "ImpulseInconclusive", "ImpulseScenarioFailure"]

LEVELS = ("critical", "high", "any")
INCONCLUSIVE_MODES = ("error", "skip")
DEFAULT_FAIL_ON = "high"
_CACHE = pytest.StashKey[dict]()   # config path -> its RunResult (or the error it raised)


class ImpulseInconclusive(Exception):
    """A scenario got no verdict (scenario error, provider outage, unusable judge output): the test
    neither passes nor counts as a judged failure."""


class ImpulseScenarioFailure(AssertionError):
    """A scenario failed at the ``--fail-on`` level (raised by collected scenario items)."""


# ------------------------------------------------------------------------------------------------
# Options
# ------------------------------------------------------------------------------------------------


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("impulse", "Impulse Evals (voice and chat agent tests)")
    group.addoption("--impulse-config", default=None, metavar="PATH",
                    help="Default config.yaml for the impulse fixture.")
    group.addoption("--impulse-fail-on", default=None, choices=LEVELS,
                    help="Gate level for impulse.check and collected scenarios (default: high).")
    group.addoption("--impulse-scenarios", action="append", default=[], metavar="PATH",
                    help="Collect the scenarios of this config.yaml as test items (repeatable).")
    parser.addini("impulse_config", "Default config.yaml for the impulse fixture (relative to the rootdir).",
                  default="")
    parser.addini("impulse_fail_on", "Gate level: critical, high, or any (default: high).", default="")
    parser.addini("impulse_scenarios", "config.yaml files whose scenarios are collected as test items.",
                  type="linelist", default=[])
    parser.addini("impulse_inconclusive", "A scenario with no verdict: error (default) or skip.", default="")


def _fail_on(config: pytest.Config) -> str:
    value = config.getoption("--impulse-fail-on") or str(config.getini("impulse_fail_on") or "").strip()
    value = value or DEFAULT_FAIL_ON
    if value not in LEVELS:
        raise pytest.UsageError(f"impulse_fail_on must be critical, high, or any, not {value!r}")
    return value


def _inconclusive_mode(config: pytest.Config) -> str:
    value = str(config.getini("impulse_inconclusive") or "").strip() or "error"
    if value not in INCONCLUSIVE_MODES:
        raise pytest.UsageError(f"impulse_inconclusive must be error or skip, not {value!r}")
    return value


def _default_config(config: pytest.Config) -> Optional[Path]:
    option = config.getoption("--impulse-config")
    if option:
        return Path(option)
    ini = str(config.getini("impulse_config") or "").strip()
    return Path(config.rootpath, ini) if ini else None


def _scenario_paths(config: pytest.Config) -> list[Path]:
    paths = [Path(value).resolve() for value in config.getoption("--impulse-scenarios") or []]
    paths += [Path(config.rootpath, value).resolve() for value in config.getini("impulse_scenarios") or []]
    return list(dict.fromkeys(paths))


def pytest_configure(config: pytest.Config) -> None:
    """Make pytest visit every ``--impulse-scenarios`` config, even outside ``testpaths``."""
    paths = _scenario_paths(config)
    if not paths:
        return
    _fail_on(config)   # a wrong level is a usage error before anything runs
    _inconclusive_mode(config)
    known = {Path(arg.split("::", 1)[0]).resolve() for arg in config.args}
    for path in paths:
        if path not in known:
            config.args.append(str(path))


# ------------------------------------------------------------------------------------------------
# The gate (shared by the fixture and the collected items)
# ------------------------------------------------------------------------------------------------


def _gate_one(results: list[Any], name: str, level: str) -> tuple[str, list[str]]:
    """``(outcome, lines)`` for the results of one scenario at ``level`` (``impulse_evals.gate``)."""
    from impulse_evals import gate

    verdict = gate.verdicts([(name, results)], level)[0]
    lines: list[str] = []
    for attempt in verdict.attempts:
        lines.extend(f"{name}: {problem.describe()}" for problem in attempt.problems)
    return verdict.outcome, lines


def _raise_for(outcome: str, lines: list[str], *, level: str, run_id: str, mode: str,
               failure: type[AssertionError] = AssertionError) -> None:
    detail = "\n".join(f"  - {line}" for line in lines)
    if outcome == "fail":
        raise failure(f"run {run_id}: failed at --fail-on {level}:\n{detail}")
    if outcome == "inconclusive":
        message = f"run {run_id}: no verdict (not a pass, not a judged failure):\n{detail}"
        if mode == "skip":
            pytest.skip(message)
        raise ImpulseInconclusive(message)
    if outcome == "diverged":
        pytest.skip(f"run {run_id}: the replayed call diverged; not a failure:\n{detail}")


# ------------------------------------------------------------------------------------------------
# The impulse fixture
# ------------------------------------------------------------------------------------------------


class ImpulseFixture:
    """What the ``impulse`` fixture returns (see the module doc)."""

    def __init__(self, request: pytest.FixtureRequest) -> None:
        self._request = request
        self.config_path = _default_config(request.config)
        self.fail_on = _fail_on(request.config)
        self.inconclusive = _inconclusive_mode(request.config)
        self.runs: list[Any] = []

    def _config(self, config: Optional[os.PathLike[str] | str]) -> Path:
        if config is not None:
            return Path(config)
        if self.config_path is None:
            raise pytest.UsageError(
                "impulse fixture: no config given; pass one (impulse.run('config.yaml')) or set "
                "--impulse-config / the ini option impulse_config"
            )
        return self.config_path

    def run(self, config: Optional[os.PathLike[str] | str] = None, *, scenario: Optional[str] = None) -> Any:
        """Run the config (or one scenario of it) and return the ``RunResult``; never gates."""
        from impulse_evals.testing import impulse_check

        result = impulse_check(self._config(config), scenario_name=scenario)
        self.runs.append(result)
        self._request.node.user_properties.append(("impulse_run_id", result.run_id))
        return result

    def assert_passed(self, run: Any, fail_on: Optional[str] = None) -> None:
        """Gate ``run`` like ``impulse run --fail-on``: AssertionError for a judged problem at the level,
        ImpulseInconclusive (or a skip) when a scenario got no verdict and nothing failed."""
        from impulse_evals import gate

        level = fail_on or self.fail_on
        if level not in LEVELS:
            raise ValueError(f"fail_on must be critical, high, or any, not {level!r}")
        found = gate.verdicts(gate.single_run_groups(run), level)
        code = gate.exit_code(found)
        if code == gate.EXIT_PASSED:
            if found and not any(verdict.outcome == gate.PASS for verdict in found):   # every one diverged
                _raise_for("diverged", [f"{verdict.name}: diverged" for verdict in found], level=level,
                           run_id=run.run_id, mode=self.inconclusive)
            return
        outcome = "fail" if code == gate.EXIT_FAILED else "inconclusive"
        lines: list[str] = []
        for verdict in found:
            if verdict.outcome == outcome:
                for attempt in verdict.attempts:
                    lines.extend(f"{verdict.name}: {problem.describe()}" for problem in attempt.problems)
        _raise_for(outcome, lines, level=level, run_id=run.run_id, mode=self.inconclusive)

    def check(self, config: Optional[os.PathLike[str] | str] = None, *, scenario: Optional[str] = None,
              fail_on: Optional[str] = None) -> Any:
        """``run`` then ``assert_passed``; returns the ``RunResult`` when it passes."""
        result = self.run(config, scenario=scenario)
        self.assert_passed(result, fail_on)
        return result

    @staticmethod
    def assert_no_critical(run: Any) -> None:
        from impulse_evals.testing import assert_no_critical

        assert_no_critical(run)


@pytest.fixture
def impulse(request: pytest.FixtureRequest) -> Iterator[ImpulseFixture]:
    """Run Impulse configs from a test: ``impulse.check("config.yaml", scenario="refund_flow")``."""
    yield ImpulseFixture(request)


# ------------------------------------------------------------------------------------------------
# Scenarios as test items (opt-in)
# ------------------------------------------------------------------------------------------------


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> Optional[pytest.Collector]:
    if file_path.suffix.lower() not in (".yaml", ".yml"):
        return None
    paths = _scenario_paths(parent.config)
    if not paths or file_path.resolve() not in paths:
        return None
    return ImpulseConfigFile.from_parent(parent, path=file_path)


class ImpulseConfigFile(pytest.File):
    """One Impulse config.yaml: one item per scenario."""

    def collect(self) -> Iterator[pytest.Item]:
        from impulse_evals.config import load_config

        loaded = load_config(self.path)   # a ConfigError here is a collection error naming the field
        for scenario in loaded.scenarios:
            yield ImpulseScenarioItem.from_parent(self, name=scenario.name, scenario_name=scenario.name)


class ImpulseScenarioItem(pytest.Item):
    """One scenario; the config runs once (on the first item) and the result is shared."""

    def __init__(self, *, scenario_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.scenario_name = scenario_name

    def _run_for_config(self) -> Any:
        cache: dict[Path, Any] = self.config.stash.setdefault(_CACHE, {})
        key = self.path.resolve()
        if key not in cache:
            from impulse_evals.testing import impulse_check

            try:
                cache[key] = impulse_check(self.path)
            except Exception as exc:  # noqa: BLE001 - every item of this config reports the same error
                cache[key] = exc
        return cache[key]

    def runtest(self) -> None:
        run = self._run_for_config()
        if isinstance(run, BaseException):
            raise run
        self.user_properties.append(("impulse_run_id", run.run_id))
        results = [result for result in run.scenario_results if result.scenario_name == self.scenario_name]
        if not results:
            raise ImpulseInconclusive(f"run {run.run_id} has no result for scenario {self.scenario_name}")
        level = _fail_on(self.config)
        outcome, lines = _gate_one(results, self.scenario_name, level)
        _raise_for(outcome, lines, level=level, run_id=run.run_id, mode=_inconclusive_mode(self.config),
                   failure=ImpulseScenarioFailure)

    def repr_failure(self, excinfo: pytest.ExceptionInfo[BaseException], style: Any = None) -> Any:
        if isinstance(excinfo.value, (ImpulseScenarioFailure, ImpulseInconclusive)):
            return str(excinfo.value)
        return super().repr_failure(excinfo)

    def reportinfo(self) -> tuple[Path, Optional[int], str]:
        return self.path, None, f"impulse scenario: {self.scenario_name}"

