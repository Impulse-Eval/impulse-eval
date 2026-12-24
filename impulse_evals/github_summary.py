# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Post ``impulse run --junit-xml`` results in GitHub Actions (used by the composite ``action.yml``).

``python -m impulse_evals.github_summary JUNIT [--summary FILE] [--max-annotations N]``

- Appends a Markdown table (one row per test case: scenario, result, details) to ``FILE``, normally
  ``$GITHUB_STEP_SUMMARY``, so the job page shows the results without extra permissions or
  third-party actions.
- Prints one workflow command per problem to stdout: ``::error`` for a failed scenario, ``::warning``
  for a scenario with no verdict. At most ``N`` (default 10) of each, the number GitHub shows per step.
- A missing or unreadable JUnit file is not an error: the summary says so (``impulse run`` exited
  before writing it, for example with exit code 2), and the exit code is 0. The gate step of the
  action fails the job, not this one.

The JUnit file is Impulse's own output (already key-redacted); texts are escaped for Markdown/HTML and
for workflow commands, so a judge reason cannot inject markup or another command.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

__all__ = ["annotations", "main", "markdown"]

DEFAULT_MAX_ANNOTATIONS = 10
_CELL_CHARS = 300


def _data(text: str) -> str:
    """Escape the message part of a workflow command."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _property(text: str) -> str:
    """Escape a workflow command property (``title=...``)."""
    return _data(text).replace(":", "%3A").replace(",", "%2C")


def _cell(text: str) -> str:
    """One Markdown table cell: one line, HTML-escaped, pipes escaped, shortened."""
    value = " ".join(str(text).split())
    if len(value) > _CELL_CHARS:
        value = value[: _CELL_CHARS - 3] + "..."
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return value.replace("|", "\\|")


def _cases(root: ET.Element) -> list[tuple[str, str, str]]:
    """``(name, status, message)`` per test case; status is passed, failed, no verdict, or skipped."""
    found: list[tuple[str, str, str]] = []
    for case in root.iter("testcase"):
        name = case.get("name") or "(unnamed)"
        for tag, status in (("failure", "failed"), ("error", "no verdict"), ("skipped", "skipped")):
            element = case.find(tag)
            if element is not None:
                found.append((name, status, element.get("message") or ""))
                break
        else:
            found.append((name, "passed", ""))
    return found


def _suite_properties(root: ET.Element) -> dict[str, str]:
    suite = root.find("testsuite") if root.tag == "testsuites" else root
    if suite is None or suite.find("properties") is None:
        return {}
    return {p.get("name") or "": p.get("value") or "" for p in suite.find("properties").findall("property")}


def markdown(root: ET.Element) -> str:
    """The job summary text for a parsed JUnit document."""
    cases = _cases(root)
    props = _suite_properties(root)
    counts = {status: sum(1 for _, s, _ in cases if s == status) for status in ("passed", "failed", "no verdict", "skipped")}
    head = ", ".join(f"{count} {status}" for status, count in counts.items() if count) or "no scenarios"
    lines = ["## Impulse results", ""]
    details = [f"run `{_cell(props['run_id'])}`" if props.get("run_id") else ""]
    if props.get("fail_on"):
        details.append(f"--fail-on {_cell(props['fail_on'])}")
    if props.get("repeat"):
        details.append(f"--repeat {_cell(props['repeat'])}")
    if props.get("exit_code"):
        details.append(f"exit code {_cell(props['exit_code'])}")
    lines.append(f"{head} ({'; '.join(d for d in details if d)})" if any(details) else head)
    lines += ["", "| scenario | result | details |", "|---|---|---|"]
    lines += [f"| {_cell(name)} | {status} | {_cell(message)} |" for name, status, message in cases]
    return "\n".join(lines) + "\n"


def annotations(root: ET.Element, limit: int = DEFAULT_MAX_ANNOTATIONS) -> list[str]:
    """``::error`` lines for failed scenarios and ``::warning`` lines for scenarios with no verdict."""
    errors: list[str] = []
    warnings: list[str] = []
    for name, status, message in _cases(root):
        if status == "failed" and len(errors) < limit:
            errors.append(f"::error title={_property('Impulse: ' + name)}::{_data(message)}")
        elif status == "no verdict" and len(warnings) < limit:
            warnings.append(f"::warning title={_property('Impulse (no verdict): ' + name)}::{_data(message)}")
    return errors + warnings


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m impulse_evals.github_summary", description=__doc__.split("\n")[0])
    parser.add_argument("junit", type=Path)
    parser.add_argument("--summary", type=Path, default=None, help="File to append the Markdown summary to.")
    parser.add_argument("--max-annotations", type=int, default=DEFAULT_MAX_ANNOTATIONS)
    args = parser.parse_args(argv)
    try:
        root = ET.fromstring(args.junit.read_bytes())
    except (OSError, ET.ParseError) as exc:
        text = (f"## Impulse results\n\nNo JUnit results at `{_cell(str(args.junit))}` "
                f"({_cell(type(exc).__name__)}): `impulse run` stopped before writing them; see the job log.\n")
    else:
        text = markdown(root)
        for line in annotations(root, max(0, args.max_annotations)):
            print(line)
    if args.summary is not None:
        with args.summary.open("a", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
