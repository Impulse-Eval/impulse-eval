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

## Next steps

- [CI integration](ci-integration.md): `--fail-on` levels, `impulse compare`, and a baseline workflow.
- [CLI reference](cli.md): every flag of `impulse run`.
- [Reading the report](reading-the-report.md): what the report attached to a failed job shows.
- [Troubleshooting](troubleshooting.md): exit code 2 messages.
