# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Verdicts per scenario and the exit code of ``impulse run`` (CI-friendly output, repeat runs).

Every stored scenario result (one *attempt*) gets one outcome at a ``--fail-on`` level:

- ``fail``: a judged problem at or above the level. ``critical``: a failed critical assertion;
  ``high``: also a failed high assertion or a poor UNIV-019 / UNIV-025 (``compare.HIGH_METRICS``);
  ``any``: also any other failed assertion or poor metric (neither skipped nor informational). The
  same problems ``cli.fail_on_reasons`` lists, except that a judged problem wins over a scenario
  error in the same result.
- ``inconclusive``: no judged problem at the level, but no verdict either: the scenario ended with an
  ``error`` (the agent was unreachable or crashed, a simulator / judge / voice provider call failed,
  or the judge gave no usable verdict for a critical check), or, at ``high`` and ``any``, a high
  assertion got no judge verdict. Never counted as a pass or as a fail.
- ``diverged``: a replayed production call whose agent reply no longer fits the next original caller
  turn (replay mode). Never a pass, a fail, or part of a pass-rate denominator.
- ``pass``: none of the above.

A scenario (all its attempts: one per ``--repeat``) then gets one outcome from its pass rate, the
share of attempts with a verdict (pass or fail) that passed, against ``min_pass_rate`` (default 1.0:
every attempt must pass). Inconclusive attempts are never counted as passes or as fails: the
scenario ``fail``s only when it misses the threshold even if every inconclusive attempt had passed,
``pass``es only when it meets it even if every inconclusive attempt had failed, and is
``inconclusive`` otherwise (or when no attempt has a verdict). A scenario whose every attempt
diverged is ``diverged``. A scenario is *flaky* when at least one attempt passed and one failed.

Exit codes (``exit_code``): 1 when any scenario fails; else 3 when any scenario is inconclusive; else
0. Exit code 2 (a usage or configuration error) is decided before any of this.

Only the standard library, Impulse's models and ``impulse_evals.compare`` are imported (no LiteLLM).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from impulse_evals.compare import HIGH_METRICS
from impulse_evals.models import RunResult, ScenarioResult

__all__ = [
    "DIVERGED",
    "EXIT_FAILED",
    "EXIT_INCOMPLETE",
    "EXIT_PASSED",
    "EXIT_SETUP_ERROR",
    "FAIL",
    "FAIL_ON_LEVELS",
    "INCONCLUSIVE",
    "PASS",
    "Attempt",
    "Problem",
    "ScenarioVerdict",
    "classify",
    "describe_verdict",
    "exit_code",
    "gate_lines",
    "is_diverged",
    "is_infrastructure_exception",
    "single_run_groups",
    "verdicts",
]

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_SETUP_ERROR = 2
EXIT_INCOMPLETE = 3

PASS = "pass"
FAIL = "fail"
INCONCLUSIVE = "inconclusive"
DIVERGED = "diverged"
Outcome = Literal["pass", "fail", "inconclusive", "diverged"]

FAIL_ON_LEVELS = ("critical", "high", "any")
_EPSILON = 1e-9


@dataclass(frozen=True)
class Problem:
    """One reason for an attempt's outcome: a failed assertion, a poor metric, a scenario error, or a
    check without a verdict. ``turn_index`` is the 1-based transcript turn the judge named, if any."""

    kind: Literal["assertion", "metric", "error", "no_verdict", "scenario"]
    check_id: Optional[str]
    severity: Optional[str]
    reason: str
    turn_index: Optional[int] = None

    def describe(self) -> str:
        """One line, e.g. ``dpdp.consent_before_pii failed (critical) at turn 3: asked for the ID first``."""
        reason = " ".join(str(self.reason).split())
        turn = f" at turn {self.turn_index}" if isinstance(self.turn_index, int) else ""
        if self.kind == "assertion":
            head = f"{self.check_id} failed ({self.severity}){turn}"
        elif self.kind == "metric":
            head = f"{self.check_id} is poor{turn}"
        elif self.kind == "no_verdict":
            head = f"{self.check_id} got no judge verdict ({self.severity}){turn}"
        elif self.kind == "error":
            head = "scenario error"
        else:
            head = "scenario failed"
        return f"{head}: {reason}" if reason else head


@dataclass(frozen=True)
class Attempt:
    """One stored scenario result and its outcome at a ``--fail-on`` level."""

    result: ScenarioResult
    outcome: Outcome
    summary: str                                  # one line without the scenario name ("" for a pass)
    problems: tuple[Problem, ...] = ()            # why it failed (at the level) or got no verdict
    below_level: tuple[Problem, ...] = ()         # judged problems below the level (never gate)


@dataclass
class ScenarioVerdict:
    """All attempts of one scenario and the outcome against the pass-rate threshold."""

    name: str
    attempts: list[Attempt]
    outcome: Outcome
    min_pass_rate: float = 1.0
    extra: dict[str, Any] = field(default_factory=dict)

    def _count(self, outcome: str) -> int:
        return sum(1 for attempt in self.attempts if attempt.outcome == outcome)

    @property
    def passed(self) -> int:
        return self._count(PASS)

    @property
    def failed(self) -> int:
        return self._count(FAIL)

    @property
    def inconclusive(self) -> int:
        return self._count(INCONCLUSIVE)

    @property
    def diverged(self) -> int:
        return self._count(DIVERGED)

    @property
    def judged(self) -> int:
        """Attempts with a verdict (pass or fail): the pass-rate denominator."""
        return self.passed + self.failed

    @property
    def pass_rate(self) -> Optional[float]:
        """Passed / judged attempts; None when no attempt has a verdict."""
        return self.passed / self.judged if self.judged else None

    @property
    def flaky(self) -> bool:
        return self.passed > 0 and self.failed > 0

    def first(self, outcome: str) -> Optional[Attempt]:
        return next((attempt for attempt in self.attempts if attempt.outcome == outcome), None)


def is_diverged(result: Any) -> bool:
    """True for a replayed call that diverged (replay mode). ``ScenarioResult.diverged`` holds the
    reason the replay stopped (``models.is_diverged``: not None = diverged); a ``True`` flag or an
    ``outcome`` / ``status`` equal to ``"diverged"`` counts too."""
    value = getattr(result, "diverged", None)
    if value is True or isinstance(value, str):
        return True
    return any(getattr(result, name, None) == DIVERGED for name in ("outcome", "status"))


def _poor(metric: Any) -> bool:
    return metric.label == "poor" and not metric.skipped and not metric.informational


def _assertion_problem(score: Any) -> Problem:
    return Problem("assertion", score.rule_id, score.severity, score.reason, score.turn_index)


def _metric_problem(metric: Any) -> Problem:
    return Problem("metric", metric.metric_id, "high" if metric.metric_id in HIGH_METRICS else None,
                   metric.reason, metric.turn_index)


def classify(result: ScenarioResult, level: str) -> Attempt:
    """The outcome of one scenario result at ``--fail-on {level}`` (see the module doc). ``summary``
    uses the wording of ``cli.fail_on_reasons`` (without the leading ``{name}: ``)."""
    if level not in FAIL_ON_LEVELS:
        raise ValueError(f"unknown --fail-on level {level!r}")
    if is_diverged(result):
        stored = getattr(result, "diverged", None)
        reason = str(
            getattr(result, "divergence_note", None)
            or (stored if isinstance(stored, str) and stored.strip() else None)
            or "the agent's reply no longer fits the recorded call"
        )
        return Attempt(result, DIVERGED, f"diverged: {' '.join(reason.split())}",
                       (Problem("scenario", None, None, reason),))

    failed = [score for score in result.assertion_results if score.result == "fail"]
    poor = [metric for metric in result.metric_results if _poor(metric)]
    critical = [score for score in failed if score.severity == "critical"]
    high = [score for score in failed if score.severity == "high"]
    other = [score for score in failed if score.severity not in ("critical", "high")]
    poor_high = [metric for metric in poor if metric.metric_id in HIGH_METRICS]
    poor_other = [metric for metric in poor if metric.metric_id not in HIGH_METRICS]
    gating_high = level in ("high", "any")

    at_level: list[Problem] = [_assertion_problem(score) for score in critical]
    below: list[Problem] = []
    summary = ""
    if critical:
        summary = f"critical assertion failed: {', '.join(score.rule_id for score in critical)}"
    for scores, metrics, gates in ((high, poor_high, gating_high), (other, poor_other, level == "any")):
        problems = [_assertion_problem(score) for score in scores] + [_metric_problem(m) for m in metrics]
        (at_level if gates else below).extend(problems)
    if not summary and gating_high and high:
        summary = f"high assertion failed: {', '.join(score.rule_id for score in high)}"

    if not summary and gating_high and poor_high:
        ids = [metric_id for metric_id in HIGH_METRICS if any(m.metric_id == metric_id for m in poor_high)]
        summary = (f"{ids[0]} is poor (counts as severity high)" if len(ids) == 1
                   else f"{' and '.join(ids)} are poor (count as severity high)")
    if not summary and at_level:
        summary = "scenario failed"
    if at_level:
        return Attempt(result, FAIL, summary, tuple(at_level), tuple(below))

    no_verdict = [
        score for score in result.assertion_results
        if score.severity == "high" and score.result == "skip" and score.no_verdict
    ] if gating_high else []
    missing: list[Problem] = []
    if result.error is not None:
        missing.append(Problem("error", None, None, result.error))
    missing.extend(Problem("no_verdict", s.rule_id, s.severity, s.reason, s.turn_index) for s in no_verdict)
    if missing:
        text = (f"scenario error: {result.error}" if result.error is not None
                else f"high assertion had no verdict: {', '.join(s.rule_id for s in no_verdict)}")
        return Attempt(result, INCONCLUSIVE, text, tuple(missing), tuple(below))
    if level == "any" and not result.passed:   # a stored result marked failed for no listed reason
        return Attempt(result, FAIL, "scenario failed", (Problem("scenario", None, None, ""),), tuple(below))
    return Attempt(result, PASS, "", (), tuple(below))


def _scenario_outcome(attempts: Sequence[Attempt], min_pass_rate: float) -> Outcome:
    passed = sum(1 for a in attempts if a.outcome == PASS)
    failed = sum(1 for a in attempts if a.outcome == FAIL)
    unknown = sum(1 for a in attempts if a.outcome == INCONCLUSIVE)
    counted = passed + failed + unknown
    if counted == 0:
        return DIVERGED if attempts else PASS
    if passed + failed == 0:
        return INCONCLUSIVE
    best = (passed + unknown) / counted     # every inconclusive attempt counted as a pass
    worst = passed / counted                # every inconclusive attempt counted as a fail
    if best < min_pass_rate - _EPSILON:
        return FAIL
    if worst >= min_pass_rate - _EPSILON:
        return PASS
    return INCONCLUSIVE


def verdicts(
    groups: Iterable[tuple[str, Sequence[ScenarioResult]]], level: str, min_pass_rate: Optional[float] = None
) -> list[ScenarioVerdict]:
    """One ``ScenarioVerdict`` per ``(scenario name, its results)`` group, in the given order.
    ``min_pass_rate`` (0..1) defaults to 1.0: every attempt with a verdict must pass."""
    rate = 1.0 if min_pass_rate is None else float(min_pass_rate)
    if not 0.0 <= rate <= 1.0:
        raise ValueError(f"min_pass_rate must be between 0 and 1, not {min_pass_rate!r}")
    found: list[ScenarioVerdict] = []
    for name, results in groups:
        attempts = [classify(result, level) for result in results]
        found.append(ScenarioVerdict(name, attempts, _scenario_outcome(attempts, rate), rate))
    return found


def single_run_groups(run: RunResult) -> list[tuple[str, list[ScenarioResult]]]:
    """Each scenario result of ``run`` as its own group (a run without ``--repeat``)."""
    return [(result.scenario_name, [result]) for result in run.scenario_results]


def exit_code(found: Iterable[ScenarioVerdict]) -> int:
    """1 when any scenario fails; else 3 when any is inconclusive; else 0."""
    outcomes = {verdict.outcome for verdict in found}
    if FAIL in outcomes:
        return EXIT_FAILED
    if INCONCLUSIVE in outcomes:
        return EXIT_INCOMPLETE
    return EXIT_PASSED


def is_infrastructure_exception(exc: BaseException) -> bool:
    """True for an error of the infrastructure rather than of the setup or of Impulse: a LiteLLM
    provider error, a connection error, or a timeout (``impulse run`` exits 3 for these when they
    end the whole run; inside a scenario they are that scenario's error)."""
    from impulse_evals.provider_errors import is_litellm_error

    if is_litellm_error(exc) or isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    module = getattr(type(exc), "__module__", "") or ""
    return module.split(".", 1)[0] in ("httpx", "httpcore", "websockets", "aiohttp")


def gate_lines(found: Sequence[ScenarioVerdict], level: str, code: int) -> list[str]:
    """What ``impulse run`` prints after its summary for exit code ``code`` (nothing for 0)."""
    failed = [verdict for verdict in found if verdict.outcome == FAIL]
    missing = [verdict for verdict in found if verdict.outcome == INCONCLUSIVE]
    lines: list[str] = []
    if code == EXIT_FAILED:
        lines.append(f"--fail-on {level}: exit 1")
        lines.extend(f"  - {describe_verdict(verdict, level)}" for verdict in failed)
        if missing:
            lines.append(f"No verdict for {len(missing)} scenario(s) (alone, this would exit 3):")
            lines.extend(f"  - {describe_verdict(verdict, level)}" for verdict in missing)
    elif code == EXIT_INCOMPLETE:
        lines.append(
            f"--fail-on {level}: exit 3 (incomplete: {len(missing)} scenario(s) got no verdict; "
            f"nothing judged failed at --fail-on {level})"
        )
        lines.extend(f"  - {describe_verdict(verdict, level)}" for verdict in missing)
    return lines


def describe_verdict(verdict: ScenarioVerdict, level: str) -> str:
    """One console / reason line for a failed or inconclusive scenario."""
    if len(verdict.attempts) == 1:
        return f"{verdict.name}: {verdict.attempts[0].summary}"
    counts = f"passed {verdict.passed} of {verdict.judged} repeats with a verdict"
    if verdict.inconclusive:
        counts += f", {verdict.inconclusive} inconclusive"
    if verdict.diverged:
        counts += f", {verdict.diverged} diverged"
    target = f"--pass-rate {verdict.min_pass_rate:g}"
    example = verdict.first(FAIL if verdict.outcome == FAIL else INCONCLUSIVE)
    detail = f"; first: {example.summary}" if example is not None and example.summary else ""
    if verdict.outcome == FAIL:
        return f"{verdict.name}: {counts}, below {target} at --fail-on {level}{detail}"
    return f"{verdict.name}: {counts}; the inconclusive repeats decide {target} at --fail-on {level}{detail}"
