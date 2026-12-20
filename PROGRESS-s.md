<!-- SPDX-License-Identifier: Apache-2.0 -->
# Track S progress (Step 7: easier setup)

Branch `feat/setup`, worktree `C:\Users\HP\Desktop\impulse-wt-s`.

## Done
- Step 1: inventory of Step 7 -> `FEATURE-AUDIT-s.md`.
- 7a: `impulse_evals/doctor_checks.py` (key shapes, dataset files via Track A's validator, audio tools,
  LiveKit server TCP check, realtime extra, newer Python) + "How to fix:" lines after the doctor summary;
  `tests/test_doctor_setup.py`. Existing doctor tests unchanged and passing.
- 7b: `examples/quickstart/` (rule-based Harbor Bistro agent, 2 text scenarios, `QUICKSTART_BUG=1`),
  `docs/quickstart-5-minutes.md`, `tests/test_quickstart_example.py` (dry run, doctor, mocked full run:
  11 model calls; planted bug caught by UNIV-025).
- 7c: pyproject (URLs, classifiers, keywords, sdist excludes), `.gitignore` `.venv*/`,
  `tests/test_packaging.py` additions, `RELEASE-CHECKLIST.md`. `python -m build` clean, `twine check --strict`
  PASSED (wheel + sdist), dists built to the scratchpad and deleted.
- 7d: fresh-venv walkthrough (below); README fixes in `changes/s.md`.
- `changes/s.md` written.

## Fresh-venv walkthrough (2026-12-20, Windows 11, PowerShell 5.1)

As a new user, from a clean clone of this branch (`git clone <worktree> <scratchpad>\walk\impulse-eval`,
commit 6f2b361), following README.md "60-second quickstart" and "Your first real run":

| Step | Command | Result |
|---|---|---|
| venv | `python -m venv .venv-fresh` (Python 3.12.14 by full path: `python` on this PC is the Microsoft Store alias) | ok; README has no venv step (fix 1 in changes/s.md) |
| install | `pip install -e .` | exit 0, **454 s** (README says "60-second"; fix 1b) |
| help | `impulse --help` | ok |
| dry run | `impulse run examples/config.yaml --dry-run` | exit 0, `6 scenarios, 6 passed, 0 failed`, wrote `.impulse\runs\<id>\report.html`: matches the README |
| 5-minute example | `impulse run examples/quickstart/config.yaml --dry-run` | exit 0, `2 scenarios, 2 passed, 0 failed` |
| doctor | `impulse doctor examples/config.yaml` (no models set) | exit 2, three FAIL model rows, one grouped "How to fix:" line: matches the README ("exits 2 until no row says FAIL") |
| init | `impulse init` (no terminal) | prompts for the language, then "Aborted." exit 2: interactive only, as documented; not walked further |
| real run | not run | no key and no Ollama on this machine |

Nothing in code or example files broke; the fixes are README text (changes/s.md, README section).

- Independent review pass (subagent, read-only): 14 findings; fixed (commit 5c88611): false FAIL for keys
  that still work, dataset rows crash-proof and path-shortened, 3.13 counted as tested, realtime fix line,
  five example-agent parsing / loop bugs (with tests), docs wording; docs/cli.md text moved to changes/s.md.

- Full suites (2026-12-20, one at a time, separate venvs, each installed with `pip install -e ".[dev]"`):
  3.12 5014 passed, 11 skipped; 3.11 5014 passed, 11 skipped; 3.14 5014 passed, 11 skipped.
  `impulse run examples/config.yaml --dry-run` and `examples/quickstart/config.yaml --dry-run` exit 0 in
  each venv (6/6 and 2/2 passed).
- Cleanup: `.venv311`, `.venv314`, the fresh-venv clone and all dist output deleted; only the track's own
  `.venv` remains (git-ignored).

## Next
- Nothing; track complete. Waiting for the lead's merge.

## Last commit
- see `git log` (Track S).
