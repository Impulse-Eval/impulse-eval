# Feature audit, Track C (QA / SDET workflows: steps 19, 21, 23, 25)

Branch `feat/qa-ci`, based on `main` at `1fd5158`. Audited 2026-12-20. Repo slug: `Impulse-Eval/impulse-eval`.

| Step | Feature | Status | Evidence |
|---|---|---|---|
| 19 | `impulse run --junit-xml <path>` | missing | no `junit` anywhere in `impulse_evals/`; `run_command` in `impulse_evals/cli.py` has `--reporter`, `--dry-run`, `--concurrency`, `--fail-on`, `--embed-audio` only |
| 19 | Exit code 0 (pass) | exists | `cli.py run_command` returns normally when `fail_on_reasons` is empty; dry runs always 0 |
| 19 | Exit code 1 (failures at/above `--fail-on`) | exists | `cli.py fail_on_reasons`, `run_command` raises `typer.Exit(1)`; `docs/ci-integration.md#--fail-on`, `tests/test_cli_exit_codes.py` (`MATRIX`) |
| 19 | Exit code 2 (config / usage error) | exists | `cli.py _fail` (default code 2), `_guarded` (unexpected error -> 2); `tests/test_cli_exit_codes.py` |
| 19 | Distinct exit code for infrastructure errors | missing | an agent that is unreachable or crashes, a simulator / judge provider outage (LiteLLM error), or a judge that returns no usable verdict for a critical check all become `ScenarioResult.error` (`runner.py _run_scenario`, `EVALUATION_FAILED_ERROR`, `NO_VERDICT_ERROR`); `fail_on_reasons` counts any scenario error at every level, so they exit **1**, the same code as a judged failure. `docs/ci-integration.md` warns about this ("Environment errors count too"). An infrastructure exception raised outside a scenario (not a `ConfigError`) exits 2 through `_guarded` ("unexpected error") |
| 21 | `impulse run --repeat N`, per-scenario pass rate, flaky flag | missing | ROADMAP "Repeated samples per scenario"; no repeat option in `run_command`; `config.py` rejects duplicate scenario names (`duplicate scenario name`), `reporter.scenario_file_stem` keeps file names unique |
| 21 | `--fail-on` pass-rate threshold | missing | `FailOn` enum in `cli.py` is `critical|high|any` only |
| 23 | pytest helpers | exists | `impulse_evals/testing.py` (`impulse_check`, `assert_no_critical`, `UnknownScenarioError`), `tests/test_testing_api.py`, `docs/ci-integration.md#from-pytest` |
| 23 | pytest plugin via `pytest11` entry point, `impulse` fixture | missing | `pyproject.toml` has only `[project.scripts]`; no `pytest11`; pytest is a base dependency so the plugin will load in every session |
| 23 | Collect scenarios as pytest items | missing | n/a |
| 25 | Composite GitHub Action `action.yml` | missing | only `.github/workflows/ci.yml` (the project's own CI) |
| 25 | Example workflow in docs | partial | `docs/ci-integration.md#a-github-actions-workflow`: hand-written, marked "Not verified", handles `bash -e` with `set +e`, finds the run folder with `ls -td .impulse/runs/*/ | head -n 1`, uploads with `if: always()`; no JUnit, no action |

Notes for this track:
- `diverged` (replay mode) and `source` / `call_id` (Track A) do not exist on this branch: `models.ScenarioResult` and `models.Scenario` have neither. Read them defensively with `getattr`.
- Docs I may not edit: `docs/cli.md` (its "Exit codes" bullets say 1 = "found a problem"), `docs/configuration.md`, `docs/faq.md`, `docs/index.md`, `docs/changelog.md`, README, ROADMAP, SKILL.md and the generated skill reference. Text for them goes to `changes/c.md`.
- `docs/ci-integration.md` is not a shared reference page: update its exit-code text in place and point to the new page.
