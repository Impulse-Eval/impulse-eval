# Track C progress (QA / SDET: steps 19, 21, 23, 25)

Worktree `C:\Users\HP\Desktop\impulse-wt-c`, branch `feat/qa-ci`.

## Done
- Step 1: inventory in `FEATURE-AUDIT-c.md`.
- Step 19: `impulse_evals/gate.py` (outcome per scenario, exit codes 0/1/2/3), `impulse_evals/junit.py`
  (`--junit-xml`), `run_command` wiring (`_finish_run`), exit 3 for no-verdict-only runs and for an
  infrastructure error that ends the run; `docs/ci-and-pytest.md` (exit codes, JUnit),
  `docs/ci-integration.md` updated; existing exit-code tests updated (1 -> 3 for scenario errors);
  `changes/c.md`. Full suite 3.12 green after the fix of two adapter matrices.

- Step 21: `impulse_evals/repeat.py` (`--repeat N`, grouping, `repeat.json`, flaky warnings), `--pass-rate`
  (threshold in `gate.verdicts`), docs section, `tests/test_repeat_runs.py`. Full suite 3.12: 4655 passed, 15 skipped.
- Step 23: `impulse_evals/pytest_plugin.py` (`pytest11` entry point `impulse`; fixture, `--impulse-scenarios`),
  `tests/test_pytest_plugin.py` (pytester, in-process). Full suite 3.12: 4668 passed, 15 skipped.
- Step 25: `action.yml` (composite), `impulse_evals/github_summary.py` (job summary + annotations),
  `tests/test_github_action.py` (runs the steps with MinGit's bash 5.3: no coreutils, so builtins only).
  Full suite 3.12: 4691 passed, 15 skipped.

- Review pass: added `include-hidden-files: true` to the artifact upload (and to the ci-integration.md workflow), a
  diverged-only run skips (never passes) in pytest, a dry run with --repeat shows no pass rate.
- Final full suites: 3.11 / 3.12 / 3.14: 4692 passed, 15 skipped each.

## Next
- Nothing: track done. Lead: merge, apply changes/c.md, rebuild the skill reference.

## Last commit
- see `git log` (branch feat/qa-ci)
