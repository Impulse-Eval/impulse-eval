# Track C: text for shared files (QA / SDET workflows, steps 19, 21, 23, 25)

Ready-to-paste text for the files Track C may not edit. Each block says where it goes.

Shared files Track C changed (small, grouped): `impulse_evals/cli.py` (three options at the end of `run_command`, one `except` for infrastructure errors, `plan_repeats` before `runner.run`, and `_scenario_verdicts` / `_finish_run` after it; `fail_on_reasons` is unchanged), `pyproject.toml` (the `pytest11` entry point), and the exit-code expectations in `tests/test_cli_exit_codes.py`, `tests/test_custom_adapter.py`, `tests/test_http_adapter.py` (scenario errors: 1 -> 3). New: `impulse_evals/gate.py`, `junit.py`, `repeat.py`, `pytest_plugin.py`, `github_summary.py`, `action.yml`, `docs/ci-and-pytest.md`; `docs/ci-integration.md` updated.

## CHANGELOG

For `docs/changelog.md`, under "Unreleased":

```markdown
### Added

- `impulse run --junit-xml PATH`: a JUnit XML file with one test case per scenario. A judged problem at or above `--fail-on` is a `<failure>` naming the rule and the turn; a scenario with no verdict is an `<error>`; a dry run marks scenarios `<skipped>`. Texts are key-redacted; no transcript text is written. See [CI and pytest](ci-and-pytest.md#junit-xml).

- `impulse run --repeat N`: every scenario runs N times in one run folder (`name #1` ... `name #N`); the console, `repeat.json`, the JUnit file and a run warning per flaky scenario show the pass rate per scenario and flag **flaky** scenarios (at least one repeat passed and one failed). `--pass-rate R` (0-1, default 1) is the pass rate each scenario needs at the `--fail-on` level; the existing levels keep their exact meaning. Repeats with no verdict are never counted as passes or fails: when they could decide the threshold, the scenario has no verdict (exit 3). See [CI and pytest](ci-and-pytest.md#repeat-runs-and-flaky-scenarios).
- A pytest plugin (entry point `pytest11`, name `impulse`): the `impulse` fixture (`impulse.run`, `impulse.check`, `impulse.assert_passed`) gates like `impulse run --fail-on`; a scenario with no verdict raises `ImpulseInconclusive` (or skips with `impulse_inconclusive = skip`), never a pass and never an `AssertionError`. `pytest --impulse-scenarios evals/config.yaml` collects one test item per scenario (the config runs once). Loading the plugin imports only pytest and the standard library; `-p no:impulse` disables it. See [CI and pytest](ci-and-pytest.md#pytest-plugin).
- A composite GitHub Action (`action.yml` at the repository root): installs Impulse (by default the copy at the action ref you pin; or a version / pip spec), runs a config with `--junit-xml`, writes the JUnit results to the job summary with error / warning annotations (`python -m impulse_evals.github_summary`), uploads the run folder and the JUnit file as an artifact (`if: always()`), and fails the job with Impulse's exit code in a final gate step. Not yet run on GitHub Actions; its shell steps are tested locally with bash. See [CI and pytest](ci-and-pytest.md#github-action).

### Changed

- **`impulse run` exit code 3 (was 1): incomplete run.** When nothing fails at the `--fail-on` level but a scenario got no verdict, `impulse run` now exits 3 instead of 1. That covers a scenario `error` (agent unreachable or crashed, a simulator / judge / voice provider failure), a critical check whose judge answer was unusable ("judge returned no verdict"), and, at `--fail-on high|any`, a high assertion with no verdict. A connection error, timeout or provider error that ends the whole run before any scenario finishes now exits 3 too (it was 2, "unexpected error"). Exit codes 0, 1 and 2 keep their meaning; when a judged problem is found as well, the run still exits 1 and lists the scenarios without a verdict after the reasons. Pipelines that test for `-ne 0` are unaffected; pipelines that test for `== 1` should also handle 3. `impulse compare` is unchanged.
```

## ROADMAP

- In "What comes first", drop "Repeated samples per scenario, " (built: `impulse run --repeat N --pass-rate R`).
- Remove the table row "Repeated samples per scenario" (built). If the roadmap keeps a "Done" list, add: "Repeat runs with a pass rate per scenario and flaky flags (`--repeat`, `--pass-rate`)".
- Keep as planned (honest): "Repeat runs: interleave repeats over time / a per-scenario `repeat:` key in config.yaml" (not built; only the CLI flag exists).
- Add as planned: "GitHub Action: verify on real GitHub runners (Linux, macOS, Windows) and publish it to the Marketplace once a release is tagged" (the action exists but has not run on GitHub Actions).
- Add as planned: "`impulse compare`: a separate exit code for newly erroring scenarios" (only if the user answers the question below with yes).

## README

Suggested addition to the README feature list (QA / CI part):

```markdown
- **CI-ready.** `impulse run --junit-xml` for any CI test tab, documented exit codes (0 pass, 1 failure, 2 setup error, 3 no verdict), `--repeat N --pass-rate 0.8` for flaky agents, a pytest plugin (`def test_refund(impulse): impulse.check("evals/config.yaml", scenario="refund")`), and a GitHub Action. See [CI and pytest](docs/ci-and-pytest.md).
```

## docs index

Add to the docs navigation in `docs/index.md`, next to "CI integration":

```markdown
- [CI and pytest](ci-and-pytest.md): JUnit XML, exit codes (0 / 1 / 2 / 3), repeat runs and flaky scenarios, the pytest plugin, and the GitHub Action.
```

Also: `action.yml` is a new root file. The sdist exclude list in `pyproject.toml` does not exclude it (harmless); `.github/workflows/ci.yml` is unchanged (no job runs the action).

Nav footer for `docs/ci-and-pytest.md` (not added, because it needs the neighbouring pages' footers changed too): place it after `ci-integration.md` (Previous: CI integration, Next: Calibration), and change the footer of `docs/ci-integration.md` to point Next to `ci-and-pytest.md`.

`scripts/build_skill_reference.py`: add `("docs/ci-and-pytest.md", None)` to `ORDER` after `docs/ci-integration.md` (otherwise it is appended alphabetically), then rebuild `skills/impulse-evals/references/documentation.md`. This track changed `docs/ci-integration.md` and added `docs/ci-and-pytest.md`, so the reference needs rebuilding.

## CLI reference

For `docs/cli.md`.

In "Quick version", replace the exit-code bullets with:

```markdown
- Exit code 0 means success.
- Exit code 1 means Impulse ran and found a problem. For `impulse run`, that is the `--fail-on` condition, met by a judged problem.
- Exit code 2 means a usage or setup problem.
- Exit code 3 (`impulse run` only) means the run is incomplete: nothing failed at the `--fail-on` level, but a scenario got no verdict (agent unreachable, provider outage, no usable judge answer).
```

In the `impulse run` flag table, add:

```markdown
| `--junit-xml PATH` | none | Also write JUnit XML: one test case per scenario; `<failure>` for a judged problem at the `--fail-on` level (rule and turn in the message), `<error>` for a scenario with no verdict, `<skipped>` in a dry run. See [CI and pytest](ci-and-pytest.md#junit-xml). |
| `--repeat N` | 1 | Run every scenario N times in one run (`name #1` ... `name #N`); print the pass rate per scenario, flag flaky scenarios, write `repeat.json` in the run folder. See [CI and pytest](ci-and-pytest.md#repeat-runs-and-flaky-scenarios). |
| `--pass-rate R` | 1 | With `--repeat`: the pass rate (0-1) each scenario needs at the `--fail-on` level; below it the run exits 1. Repeats with no verdict are not counted; when they could decide it, exit 3. |
```

In the exit-code section of `impulse run` (and the `#--fail-on` section), add:

```markdown
- Exit code 3: no judged problem at the `--fail-on` level, but at least one scenario has no verdict: a scenario `error` (the agent was unreachable or crashed, a simulator / judge / voice provider call failed), a critical check the judge could not evaluate, or (at `high` and `any`) a high assertion with no verdict. Also when a connection error, timeout or provider error ends the whole run. Exit code 1 wins when a judged problem is found too. Before this release these cases exited 1 (2 for an error that ended the whole run).
```

## configuration

No `config.yaml` or `config.toml` keys were added or changed by this track. The pytest plugin reads pytest ini options (`impulse_config`, `impulse_fail_on`, `impulse_scenarios`, `impulse_inconclusive`); they are documented in `docs/ci-and-pytest.md#pytest-plugin`. If the configuration page has a "Other files" section, add one line:

```markdown
- pytest ini options of the Impulse pytest plugin (`impulse_config`, `impulse_fail_on`, `impulse_scenarios`, `impulse_inconclusive`): see [CI and pytest](ci-and-pytest.md#pytest-plugin).
```

## metrics

No metric was added or changed by this track.

## FAQ

```markdown
### Why did `impulse run` exit 3?

Nothing failed at your `--fail-on` level, but at least one scenario got no verdict: the agent was not reachable or crashed, a model provider returned an error (a rate limit, an outage), or the judge's answer could not be read. The lines after `--fail-on ...: exit 3` name each scenario and its error. Fix the environment and run again; exit 3 is never a judgement about your agent. See [CI and pytest](ci-and-pytest.md#exit-codes).
```

## SKILL.md

Add to the "reading results" / exit-code part of `skills/impulse-evals/SKILL.md`:

```markdown
- `impulse run` exit codes: 0 pass; 1 a judged problem at or above `--fail-on`; 2 setup/config error (nothing judged); 3 incomplete: a scenario got no verdict (agent unreachable, provider outage, unusable judge answer) and nothing judged failed. Never report exit 3 as "the agent failed": read the `scenario error:` lines and re-run.
- `--junit-xml PATH` writes one JUnit test case per scenario (failure = judged problem with rule and turn; error = no verdict; skipped = dry run).
- Flaky results: `impulse run CONFIG --repeat 3` (one run folder; `repeat.json` has the pass rate per scenario and a `flaky` flag). Gate with `--pass-rate 0.67` to tolerate one failure in three. Suggest `--dry-run --repeat N` first: N repeats cost N times the model calls.
- pytest: the `impulse` fixture is available in every test once impulse-evals is installed: `impulse.check("evals/config.yaml", scenario="name")` (fails on a judged problem at `--fail-on high`; raises `ImpulseInconclusive` when there is no verdict). `pytest --impulse-scenarios evals/config.yaml` runs every scenario as a test item.
- GitHub Actions: `uses: Impulse-Eval/impulse-eval@<sha or tag>` with `config:`, `fail-on:`, `args:` (see docs/ci-and-pytest.md#github-action); keys go in the job `env:` from secrets. Say plainly that the action has not been verified on GitHub Actions yet.
```

## Needs from other tracks

- **Track A (replay mode, `diverged`):** `impulse_evals/gate.py:is_diverged` reads a replayed result defensively: `result.diverged is True`, or `result.outcome == "diverged"`, or `result.status == "diverged"`, and an optional `result.divergence_note` for the message. A diverged attempt is never a pass or a fail, is left out of every pass-rate denominator, does not change the exit code, and is `<skipped>` in JUnit. Please expose one of those field names on `ScenarioResult` (or tell the lead which one to map). Also make sure `ScenarioResult.passed` / `error` of a diverged result do not mark it failed elsewhere (`cli.fail_on_reasons` and `compare` still read `passed` / `error`).
- **Track A (`source`, `call_id`):** `impulse_evals/junit.py` adds `source` and `call_id` test-case properties when the scenario (from `config.scenarios`) or its result has them as non-empty strings (read with `getattr`).
- **Track A (`--sample N`, dataset scenarios in `impulse run`):** the run command's new options are grouped at the end of `run_command`'s signature, and the post-run logic is one call, `_finish_run(...)`. If dataset scenarios are added to `cfg.scenarios` before `runner.run`, they get JUnit test cases automatically.
- **PII redaction (Track A, Step 3):** JUnit text goes through the CLI's `_redact` (key values). When the PII redaction lands, the lead may want to chain it into the `redact=` argument of `render_junit`, since judge reasons can quote the caller.

## Questions for the user

- **Exit code 3 for no-verdict runs.** Following the lead's instruction, scenario errors and unusable judge answers moved from exit 1 to a new exit 3 (and an infrastructure error that ends the whole run from 2 to 3). Exit 1 now means only "judged problem". A high assertion with no verdict (`--fail-on high|any`) also moved to 3. Keep this, or keep no-verdict cases on 1?
- **Option name `--pass-rate`.** The threshold flag is `impulse run --pass-rate R` (with `--repeat N`). `--min-pass-rate` was tried first, but its longer name widened the option column of `impulse run --help` and broke the existing help-wrapping test `test_run_help_names_high_as_the_default`. Rename (and adjust that test) if you prefer `--min-pass-rate`.
- **`impulse compare`** still treats a newly erroring scenario as a critical regression with exit 1 (unchanged). Should compare get the same exit 3 split?
