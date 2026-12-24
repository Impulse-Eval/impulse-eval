# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse run --repeat N``: run every scenario N times, then report a pass rate per scenario and
flag flaky ones.

The config is expanded before the run: scenario ``refund`` becomes ``refund #1`` ... ``refund #N``
(a ``'`` is appended while a name is already taken), all repeats of a scenario next to each other,
so one ``impulse run`` writes one run folder with every attempt in it (``run.json``,
``scenarios/<name>.json``, ``report.html``). After the run the results are grouped back under the
original names and judged by ``impulse_evals.gate`` (pass rate, flaky, outcome). A result whose name
is not in the plan (for example a scenario added inside the run) is its own group.

``repeat.json`` in the run folder holds the per-scenario numbers; flaky scenarios also get a run
warning, so ``report.html`` shows them in its header.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Optional

from impulse_evals.gate import (
    DIVERGED,
    FAIL,
    INCONCLUSIVE,
    PASS,
    ScenarioVerdict,
    verdicts,
)
from impulse_evals.models import RunResult, ScenarioResult

__all__ = [
    "REPEAT_FILE",
    "RepeatPlan",
    "flaky_warnings",
    "group_results",
    "plan_repeats",
    "repeat_document",
    "repeat_verdicts",
    "summary_lines",
]

REPEAT_FILE = "repeat.json"
FLAKY_WARNING = "Flaky scenario {name}: passed {passed} and failed {failed} of {count} repeats at --fail-on {level}"
_OUTCOME_WORDS = {PASS: "PASS", FAIL: "FAIL", INCONCLUSIVE: "NO VERDICT", DIVERGED: "DIVERGED"}


@dataclass
class RepeatPlan:
    """The config to run and, per original scenario name, the names of its repeats in order."""

    config: Any
    repeat: int
    names: dict[str, list[str]] = field(default_factory=dict)

    def base_name(self, name: str) -> Optional[str]:
        for base, expanded in self.names.items():
            if name in expanded:
                return base
        return None


def plan_repeats(config: Any, repeat: int) -> RepeatPlan:
    """The expanded config for ``--repeat {repeat}`` (the config itself when ``repeat`` is 1)."""
    if repeat < 1:
        raise ValueError(f"--repeat must be at least 1, not {repeat}")
    scenarios = list(config.scenarios)
    if repeat == 1:
        return RepeatPlan(config, 1, {scenario.name: [scenario.name] for scenario in scenarios})
    taken = {scenario.name for scenario in scenarios}
    expanded: list[Any] = []
    names: dict[str, list[str]] = {}
    for scenario in scenarios:
        for index in range(1, repeat + 1):
            name = f"{scenario.name} #{index}"
            while name in taken:
                name += "'"
            taken.add(name)
            expanded.append(scenario.model_copy(update={"name": name}, deep=True))
            names.setdefault(scenario.name, []).append(name)
    return RepeatPlan(config.model_copy(update={"scenarios": expanded}), repeat, names)


def group_results(plan: RepeatPlan, run: RunResult) -> list[tuple[str, list[ScenarioResult]]]:
    """``(original name, its results)`` in first-seen order; unknown names form their own group."""
    groups: dict[str, list[ScenarioResult]] = {}
    for result in run.scenario_results:
        base = plan.base_name(result.scenario_name) or result.scenario_name
        groups.setdefault(base, []).append(result)
    return list(groups.items())


def repeat_verdicts(
    plan: RepeatPlan, run: RunResult, level: str, min_pass_rate: Optional[float] = None
) -> list[ScenarioVerdict]:
    """``gate.verdicts`` of the grouped results."""
    return verdicts(group_results(plan, run), level, min_pass_rate)


def flaky_warnings(found: Sequence[ScenarioVerdict], level: str) -> list[str]:
    """One run warning per flaky scenario (at least one repeat passed and one failed)."""
    return [
        FLAKY_WARNING.format(
            name=verdict.name, passed=verdict.passed, failed=verdict.failed, count=len(verdict.attempts), level=level
        )
        for verdict in found
        if verdict.flaky
    ]


def _rate_text(verdict: ScenarioVerdict) -> str:
    rate = verdict.pass_rate
    text = f"{verdict.passed}/{verdict.judged} passed" + ("" if rate is None else f" ({rate:.0%})")
    if verdict.inconclusive:
        text += f", {verdict.inconclusive} no verdict"
    if verdict.diverged:
        text += f", {verdict.diverged} diverged"
    return text


def summary_lines(
    found: Sequence[ScenarioVerdict], *, repeat: int, level: str, min_pass_rate: Optional[float], dry_run: bool = False
) -> list[str]:
    """The console block printed after the run summary (a dry run judged nothing: no pass rates)."""
    if dry_run:
        return [f"Repeat runs: {repeat} per scenario (dry run: nothing was judged, so there is no pass rate)"]
    threshold = f", --pass-rate {min_pass_rate:g}" if min_pass_rate is not None else ""
    lines = [
        f"Repeat runs: {repeat} per scenario, pass rate at --fail-on {level}{threshold} "
        "(repeats with no verdict or a divergence are not counted)"
    ]
    width = max((len(verdict.name) for verdict in found), default=0)
    for verdict in found:
        word = _OUTCOME_WORDS.get(verdict.outcome, verdict.outcome.upper()).ljust(10)
        flaky = "  FLAKY" if verdict.flaky else ""
        lines.append(f"  {word}  {verdict.name.ljust(width)}  {_rate_text(verdict)}{flaky}".rstrip())
    flaky_count = sum(1 for verdict in found if verdict.flaky)
    lines.append(f"Flaky scenarios: {flaky_count}")
    return lines


def repeat_document(
    found: Sequence[ScenarioVerdict], *, run_id: str, repeat: int, level: str, min_pass_rate: Optional[float],
    dry_run: bool = False,
) -> dict[str, Any]:
    """The content of ``repeat.json`` (``dry_run: true``: nothing was judged; the outcomes are not verdicts)."""
    return {
        "run_id": run_id,
        "dry_run": dry_run,
        "repeat": repeat,
        "fail_on": level,
        "min_pass_rate": 1.0 if min_pass_rate is None else min_pass_rate,
        "scenarios": [
            {
                "name": verdict.name,
                "outcome": verdict.outcome,
                "passed": verdict.passed,
                "failed": verdict.failed,
                "inconclusive": verdict.inconclusive,
                "diverged": verdict.diverged,
                "pass_rate": verdict.pass_rate,
                "flaky": verdict.flaky,
                "attempts": [
                    {"scenario_name": attempt.result.scenario_name, "outcome": attempt.outcome, "summary": attempt.summary}
                    for attempt in verdict.attempts
                ],
            }
            for verdict in found
        ],
    }
