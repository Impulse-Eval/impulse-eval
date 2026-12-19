<!-- SPDX-License-Identifier: Apache-2.0 -->
# CI and pytest

This page shows how to run Impulse as a test step in a pipeline, with JUnit XML, documented exit codes, repeat runs for flaky scenarios, a pytest plugin, and a GitHub Action.

## Quick version

```bash
impulse run evals/config.yaml --junit-xml reports/impulse.xml       # one JUnit test case per scenario
```

- Exit code 0: every scenario passed at the `--fail-on` level (default `high`).
- Exit code 1: Impulse judged a problem at or above `--fail-on`.
- Exit code 2: a usage or config error; nothing was judged.
- Exit code 3: incomplete. Nothing failed at the `--fail-on` level, but a scenario got no verdict: the agent was unreachable or crashed, a model provider failed, or the judge gave no usable answer.
- In the JUnit file a judged problem is a `<failure>` naming the rule and the turn, a scenario with no verdict is an `<error>`, and a dry run marks scenarios `<skipped>`.
- `impulse run evals/config.yaml --repeat 5 --pass-rate 0.8` runs every scenario 5 times, prints each scenario's pass rate, flags flaky ones, and fails a scenario that passed fewer than 4 of 5.
- In pytest, write `def test_refund_flow(impulse): impulse.check("evals/config.yaml", scenario="refund_flow")`, or collect every scenario as a test item with `pytest --impulse-scenarios evals/config.yaml`.

## Details

### Exit codes

`impulse run` ends with one of four exit codes:

| exit code | meaning | what to do |
|---|---|---|
| 0 | pass: no scenario has a problem at or above `--fail-on` | nothing |
| 1 | a judged problem at or above `--fail-on`: a failed assertion of that severity, or a poor metric that counts at that level | read the reasons and the report; fix the agent |
| 2 | usage or config error, unresolved model, missing key, or an unexpected error; nothing was judged | fix the setup ([Troubleshooting](troubleshooting.md)) |
| 3 | incomplete: no judged problem at the level, but at least one scenario got no verdict | re-run, or fix the environment; do not blame the agent yet |

What exit code 3 covers:

- A scenario that ended with an `error`: the agent was unreachable, timed out or crashed, the simulator or judge provider failed (a rate limit, an outage), or Impulse's own text-to-speech failed.
- A critical check whose judge answer was empty or not valid JSON ("judge returned no verdict").
- At `--fail-on high` and `any`: a `high` assertion with no judge verdict.
- A connection error, a timeout, or a provider error that ended the whole run before any scenario finished.

Rules:

- A judged problem wins. When one scenario fails at the level and another has no verdict, the run exits 1 and also lists the scenarios without a verdict.
- A scenario with no verdict is never counted as a pass and never as a fail. Earlier versions exited 1 for it. Now a pipeline can tell "the agent is wrong" (1) from "the run could not judge" (3).
- `--fail-on` decides which judged problems count, exactly as before ([CI integration](ci-integration.md#--fail-on)). A scenario error still blocks at every level; only its exit code changed.
- `--dry-run` always exits 0 for a valid config, because nothing is judged.
- An unexpected error inside Impulse itself (a bug) stays exit code 2, with the message `Error: unexpected error: ...`.

The reasons are printed after the run summary. Exit 3 looks like this:

```text
--fail-on high: exit 3 (incomplete: 1 scenario(s) got no verdict; nothing judged failed at --fail-on high)
  - clinic_booking: scenario error: ConnectError: connection refused
```

### JUnit XML

`--junit-xml PATH` writes a JUnit XML file after the run. Missing folders are created. The run folder `.impulse/runs/<run_id>/` is written as usual.

- One `<testsuite>` for the run, and one `<testcase>` per scenario in config order. The `classname` is `impulse.<config file name without extension>`.
- A scenario that fails at the `--fail-on` level gets a `<failure>`. Its `message` names the first rule broken and its turn, for example `dpdp.consent_before_pii failed (critical) at turn 3: the agent asked for the account number before consent`. Its text lists every problem at the level.
- A scenario with no verdict gets an `<error type="inconclusive">`, never a `<failure>`.
- A replayed production call that diverged gets a `<skipped>`, and so does every scenario of a `--dry-run` (a dry run judges nothing). A scenario error in a dry run is still an `<error>`.
- Problems below the `--fail-on` level, for example a failed `medium` assertion at `--fail-on high`, are listed in the test case's `<system-out>`. They do not fail the test case, just as they do not change the exit code.
- The suite's properties hold the run ID, the `--fail-on` level, the exit code, and the path of `report.html`.
- Production-derived scenarios carry `source` and `call_id` properties when the scenario has them.
- Turn numbers are the 1-based turn numbers of the report.

What is written, and what is not:

- Only the judge's reasons, scenario errors, rule and metric IDs, and scenario names. No transcript text.
- Every text passes through the same key redaction as the console output before it is shortened. A key value never appears in the file, not even in part.
- Characters that XML does not allow are removed. No host name is written.
- A judge reason can quote what the caller or the agent said. Treat the file like the report.

A file that cannot be written (for example the path is a folder) exits 2 after the run folder is written.

### Repeat runs and flaky scenarios

The simulated caller and the judge are language models, so one scenario can pass on one run and fail on the next. `--repeat N` runs every scenario N times and reports how often it passed:

```bash
impulse run evals/config.yaml --repeat 5                         # every repeat must pass (the default)
impulse run evals/config.yaml --repeat 5 --pass-rate 0.8     # 4 of 5 is enough
```

- All repeats go into one run folder. Scenario `refund` becomes `refund #1` to `refund #5` in `run.json`, `scenarios/` and the report. (A `'` is added when such a name is already taken.)
- After the run summary, one line per scenario shows its outcome, its pass rate, and `FLAKY` when at least one repeat passed and one failed:

```text
Repeat runs: 3 per scenario, pass rate at --fail-on high (repeats with no verdict or a divergence are not counted)
  FAIL        refund  2/3 passed (67%)  FLAKY
Flaky scenarios: 1
```

- A repeat passes when it has no problem at the `--fail-on` level. So the pass rate uses the same rule as the exit code, not the PASS/FAIL word of each repeat line, which counts every severity.
- `--pass-rate R` (0 to 1) is the pass rate each scenario needs. The default is 1: every repeat must pass, so the existing `--fail-on` levels keep their exact meaning. A scenario below `R` fails the run (exit code 1).
- A repeat with no verdict (a scenario error, a provider outage, an unusable judge answer) is never counted as a pass or as a fail, and is left out of the pass rate. When such repeats could change the result, the scenario has no verdict (exit code 3). For example, with 2 passes and 1 repeat without a verdict, `--pass-rate 1` gives exit code 3, and `--pass-rate 0.6` passes (2 of 3 is enough even if that repeat had failed).
- A replayed production call that diverged is not counted at all.
- Each flaky scenario also becomes a run warning, so the report's header shows it.
- `repeat.json` in the run folder holds, per scenario, the counts, the pass rate, the flaky flag and the outcome of each repeat.
- With `--junit-xml`, a scenario is still one test case. Its properties are `repeats`, `passed`, `failed`, `inconclusive`, `diverged`, `pass_rate` and `flaky`, and its `<system-out>` lists every repeat.
- Cost: N repeats cost N times the model calls. Try `--dry-run --repeat N` first; a dry run makes no model calls.
- A scenario with a fixed `seed` gets the same seed on every repeat, which makes the simulated caller less varied.
- `impulse compare` matches scenarios by name, so compare repeat runs with repeat runs of the same N.

### pytest plugin

Installing impulse-evals also installs a small pytest plugin (entry point `pytest11`, name `impulse`). It gives tests an `impulse` fixture:

```python
def test_refund_flow(impulse):
    impulse.check("evals/config.yaml", scenario="refund_flow")


def test_whole_suite_at_critical(impulse):
    run = impulse.run("evals/config.yaml")
    impulse.assert_passed(run, fail_on="critical")
```

- `impulse.run(config=None, scenario=None)` runs the config (or one scenario of it) like `impulse run`, writes `.impulse/runs/<run_id>/`, and returns the `RunResult`. It never gates.
- `impulse.check(config=None, scenario=None, fail_on=None)` runs, then gates like `impulse run --fail-on`. A judged problem at the level raises `AssertionError`, with one line per problem naming the rule and the turn.
- A scenario with no verdict (a scenario error, a provider outage, an unusable judge answer) raises `ImpulseInconclusive`. That is not an `AssertionError`, because nothing was judged, but the test does not pass either. To skip such tests instead, set `impulse_inconclusive = skip` in the pytest ini file.
- `impulse.assert_passed(run, fail_on=None)` applies the same gate to a run you already have. `impulse.assert_no_critical(run)` is the older `--fail-on critical` helper from `impulse_evals.testing`.
- Every run's ID is added to the test's `user_properties` as `impulse_run_id`, so pytest's own `--junitxml` file names the run folder.

Settings (command-line flag first, then the ini file):

| setting | flag | ini option | default |
|---|---|---|---|
| default config for `impulse.run()` and `impulse.check()` | `--impulse-config PATH` (relative to the current folder) | `impulse_config` (relative to the rootdir) | none: pass the config |
| gate level | `--impulse-fail-on critical\|high\|any` | `impulse_fail_on` | `high` |
| scenarios as test items | `--impulse-scenarios PATH` (repeatable) | `impulse_scenarios` (one path per line) | none |
| a scenario with no verdict | | `impulse_inconclusive = error\|skip` | `error` |

Scenarios as test items: `pytest --impulse-scenarios evals/config.yaml` collects one item per scenario, named `evals/config.yaml::<scenario name>`, even when the file is outside `testpaths`. The config runs once, on the first item, and each item reports its own scenario's outcome. A config error is a collection error that names the field. Select scenarios with `-k` as usual.

What the plugin does not change:

- Loading the plugin imports only pytest and the standard library. Impulse itself and LiteLLM load only when a test uses the fixture or a collected scenario runs.
- A session that uses neither the fixture nor `--impulse-scenarios` behaves as without the plugin.
- `-p no:impulse` disables it.
- The models, keys and `.impulse/config.toml` are found as for `impulse run`. Tests run in the current folder, so `.impulse/runs/` is written there.

## Next steps

- [CI integration](ci-integration.md): `--fail-on` levels, `impulse compare`, and a baseline workflow.
- [CLI reference](cli.md): every flag of `impulse run`.
- [Reading the report](reading-the-report.md): what the report attached to a failed job shows.
- [Troubleshooting](troubleshooting.md): exit code 2 messages.
