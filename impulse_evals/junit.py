# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""JUnit XML for ``impulse run --junit-xml PATH`` (one test case per scenario).

The file has one ``<testsuites>`` element with one ``<testsuite>`` (the run) and one ``<testcase>``
per scenario, in config order. With ``--repeat N`` a scenario is still one test case; its
properties carry the pass rate and the flaky flag. A test case's status follows the gate of
``impulse run`` (``impulse_evals.gate``), at the run's ``--fail-on`` level:

- ``fail`` -> ``<failure>``: the message names the first rule broken and its turn
  (``dpdp.consent_before_pii failed (critical) at turn 3: ...``); the text lists every problem.
- ``inconclusive`` -> ``<error>``: the scenario ended with an error (agent unreachable, provider
  outage, a judge without a usable verdict); never a failure, never a pass.
- ``diverged`` (replay mode) -> ``<skipped>``; a dry run -> ``<skipped>`` too (nothing was judged),
  except a scenario error, which stays an ``<error>``.
- ``pass`` -> no child element. Problems below the ``--fail-on`` level go to ``<system-out>``.

Every text is passed through the caller's ``redact`` (the CLI's key redactor) BEFORE it is cut to
``MAX_TEXT_CHARS`` and before characters XML 1.0 does not allow are removed. No transcript text is
written, only the judge's reasons, scenario errors, and the report path. No host name is written.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Optional

from impulse_evals.gate import (
    DIVERGED,
    FAIL,
    INCONCLUSIVE,
    PASS,
    Attempt,
    ScenarioVerdict,
)
from impulse_evals.models import RunResult

__all__ = ["DRY_RUN_SKIP_MESSAGE", "MAX_TEXT_CHARS", "render_junit", "write_junit"]

MAX_TEXT_CHARS = 2000      # one reason, error, or message
MAX_MESSAGE_CHARS = 500    # the message attribute
MAX_LINES = 50             # lines in one failure, error, or system-out text
DRY_RUN_SKIP_MESSAGE = "dry run: judge metrics and assertions were skipped; not a verdict"
_INVALID_XML = re.compile("[^\u0009\u000a\u000d -퟿-�\U00010000-\U0010ffff]")


def _clean(text: Any, redact: Callable[[str], str], limit: int = MAX_TEXT_CHARS) -> str:
    """Redacted first, then cut, then stripped of characters XML 1.0 forbids."""
    value = redact(str(text))
    if len(value) > limit:
        value = value[: limit - 3] + "..."
    return _INVALID_XML.sub("", value)


def _join(lines: Sequence[str], redact: Callable[[str], str]) -> str:
    """Each line redacted and cut on its own (``_clean``), at most ``MAX_LINES`` lines."""
    shown = [_clean(line, redact) for line in lines[:MAX_LINES]]
    if len(lines) > MAX_LINES:
        shown.append(f"... and {len(lines) - MAX_LINES} more")
    return "\n".join(shown)


def _seconds(attempts: Sequence[Attempt]) -> float:
    total = 0
    for attempt in attempts:
        duration = attempt.result.transcript.duration_ms
        if isinstance(duration, int) and duration > 0:
            total += duration
    return total / 1000.0


def _attempt_label(index: int, count: int) -> str:
    return f"repeat {index} of {count}: " if count > 1 else ""


def _problem_lines(verdict: ScenarioVerdict, outcome: str) -> list[str]:
    lines: list[str] = []
    count = len(verdict.attempts)
    for index, attempt in enumerate(verdict.attempts, start=1):
        if attempt.outcome != outcome:
            continue
        for problem in attempt.problems:
            lines.append(_attempt_label(index, count) + problem.describe())
    return lines


def _below_lines(verdict: ScenarioVerdict, level: str) -> list[str]:
    lines: list[str] = []
    count = len(verdict.attempts)
    for index, attempt in enumerate(verdict.attempts, start=1):
        for problem in attempt.below_level:
            lines.append(f"{_attempt_label(index, count)}below --fail-on {level}: {problem.describe()}")
    return lines


def _source_properties(verdict: ScenarioVerdict, scenario: Any) -> dict[str, str]:
    """``source`` and ``call_id`` of production-derived scenarios, when the scenario or its result has
    them (read with ``getattr``: those fields come with dataset import)."""
    found: dict[str, str] = {}
    result = verdict.attempts[0].result if verdict.attempts else None
    # ScenarioResult.origin (models.ScenarioOrigin) carries source / call_id for production scenarios.
    holders = (scenario, getattr(result, "origin", None) if result is not None else None, result)
    for name in ("source", "call_id", "dataset", "mode", "cluster"):
        for holder in holders:
            value = getattr(holder, name, None) if holder is not None else None
            if isinstance(value, str) and value.strip():
                found[name] = value
                break
    return found


def _add_properties(parent: ET.Element, values: dict[str, Any], redact: Callable[[str], str]) -> None:
    if not values:
        return
    properties = ET.SubElement(parent, "properties")
    for name, value in values.items():
        ET.SubElement(properties, "property", name=name, value=_clean(value, redact, MAX_MESSAGE_CHARS))


def _testcase(
    suite: ET.Element,
    verdict: ScenarioVerdict,
    *,
    classname: str,
    level: str,
    dry_run: bool,
    scenario: Any,
    redact: Callable[[str], str],
) -> str:
    """Add one ``<testcase>``; returns its status (``passed``, ``failure``, ``error``, ``skipped``)."""
    case = ET.SubElement(
        suite,
        "testcase",
        name=_clean(verdict.name, redact, MAX_MESSAGE_CHARS),
        classname=classname,
        time=f"{_seconds(verdict.attempts):.3f}",
    )
    count = len(verdict.attempts)
    properties: dict[str, Any] = {}
    if count > 1:
        rate = verdict.pass_rate
        properties.update(
            repeats=count,
            passed=verdict.passed,
            failed=verdict.failed,
            inconclusive=verdict.inconclusive,
            diverged=verdict.diverged,
            pass_rate="n/a" if rate is None else f"{rate:.4f}",
            flaky="true" if verdict.flaky else "false",
        )
    properties.update(_source_properties(verdict, scenario))
    _add_properties(case, properties, redact)

    outcome = verdict.outcome
    if dry_run:   # a dry run judges nothing: only a scenario error is reported, as an error
        errors = [
            _attempt_label(index, count) + f"scenario error: {' '.join(str(attempt.result.error).split())}"
            for index, attempt in enumerate(verdict.attempts, start=1)
            if attempt.result.error is not None
        ]
        outcome = "dry_run_error" if errors else "dry_run"

    status = "passed"
    if outcome == "dry_run_error":
        element = ET.SubElement(case, "error", message=_clean("no verdict: " + errors[0], redact, MAX_MESSAGE_CHARS),
                                type="inconclusive")
        element.text = _join(errors, redact)
        status = "error"
    elif outcome == FAIL:
        lines = _problem_lines(verdict, FAIL)
        message = lines[0] if lines else "scenario failed"
        if count > 1:
            rate = verdict.pass_rate
            shown = "n/a" if rate is None else f"{rate:.0%}"
            message = (f"pass rate {shown} ({verdict.passed} of {verdict.judged}) is below "
                       f"{verdict.min_pass_rate:.0%}; {message}")
        element = ET.SubElement(case, "failure", message=_clean(message, redact, MAX_MESSAGE_CHARS),
                                type=f"fail-on-{level}")
        element.text = _join(lines, redact)
        status = "failure"
    elif outcome == INCONCLUSIVE:
        lines = _problem_lines(verdict, INCONCLUSIVE)
        message = "no verdict: " + (lines[0] if lines else "the scenario could not be judged")
        element = ET.SubElement(case, "error", message=_clean(message, redact, MAX_MESSAGE_CHARS), type="inconclusive")
        element.text = _join(lines, redact)
        status = "error"
    elif outcome == DIVERGED:
        lines = _problem_lines(verdict, DIVERGED)
        message = "diverged: " + (lines[0] if lines else "the replayed call diverged; not a failure")
        ET.SubElement(case, "skipped", message=_clean(message, redact, MAX_MESSAGE_CHARS))
        status = "skipped"
    elif outcome == "dry_run":
        ET.SubElement(case, "skipped", message=DRY_RUN_SKIP_MESSAGE)
        status = "skipped"

    out: list[str] = []
    if count > 1:
        for index, attempt in enumerate(verdict.attempts, start=1):
            summary = f": {attempt.summary}" if attempt.summary else ""
            out.append(f"repeat {index} of {count} ({attempt.result.scenario_name}): {attempt.outcome}{summary}")
        if verdict.flaky:
            out.append(f"flaky: passed {verdict.passed} and failed {verdict.failed} of {count} repeats")
    if outcome in (PASS, FAIL, INCONCLUSIVE):
        out.extend(_below_lines(verdict, level))
    if out:
        system_out = ET.SubElement(case, "system-out")
        system_out.text = _join(out, redact)
    return status


def render_junit(
    run: RunResult,
    found: Sequence[ScenarioVerdict],
    *,
    level: str,
    dry_run: bool = False,
    min_pass_rate: Optional[float] = None,
    repeat: int = 1,
    exit_code: Optional[int] = None,
    suite_name: str = "impulse",
    classname: str = "impulse",
    scenarios: Optional[dict[str, Any]] = None,
    report_path: Optional[str] = None,
    redact: Callable[[str], str] = lambda text: text,
) -> bytes:
    """The JUnit XML document (UTF-8 bytes with an XML declaration) for one run."""
    suites = ET.Element("testsuites", name=suite_name)
    suite = ET.SubElement(suites, "testsuite", name=_clean(suite_name, redact, MAX_MESSAGE_CHARS),
                          timestamp=_clean(run.timestamp, redact, 64))
    suite_properties: dict[str, Any] = {"run_id": run.run_id, "fail_on": level}
    if dry_run:
        suite_properties["dry_run"] = "true"
    if repeat > 1:
        suite_properties["repeat"] = repeat
    if min_pass_rate is not None:
        suite_properties["min_pass_rate"] = f"{min_pass_rate:g}"
    if exit_code is not None:
        suite_properties["exit_code"] = exit_code
    if report_path:
        suite_properties["report"] = report_path
    _add_properties(suite, suite_properties, redact)

    counts = {"failure": 0, "error": 0, "skipped": 0, "passed": 0}
    total_time = 0.0
    for verdict in found:
        scenario = (scenarios or {}).get(verdict.name)
        status = _testcase(suite, verdict, classname=classname, level=level, dry_run=dry_run,
                           scenario=scenario, redact=redact)
        counts[status] += 1
        total_time += _seconds(verdict.attempts)
    for element in (suites, suite):
        element.set("tests", str(len(found)))
        element.set("failures", str(counts["failure"]))
        element.set("errors", str(counts["error"]))
        element.set("skipped", str(counts["skipped"]))
        element.set("time", f"{total_time:.3f}")
    ET.indent(suites)
    body = ET.tostring(suites, encoding="unicode")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n").encode("utf-8")


def write_junit(path: Path, data: bytes) -> Path:
    """Write the document atomically (missing parent folders are created)."""
    from impulse_evals.reporter import write_bytes_atomic

    return write_bytes_atomic(path, data)
