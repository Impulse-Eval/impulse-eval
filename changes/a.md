# Track A: shared-file text (production datasets, scenario packs, triage, clustering)

Ready-to-paste text for the shared files Track A may not edit. New pages written by Track A:
`docs/production-datasets.md`, `docs/scenario-packs.md`.

## CHANGELOG

Under `## Unreleased` in `docs/changelog.md`:

```markdown
### Added
- **Production datasets.** `impulse dataset import <path> --name <name>` imports previous or production calls (Impulse JSONL, CSV, LiveKit chat history / session report, Pipecat context messages or transcript logs), validates every record (bad lines are reported with line numbers and skipped), and stores only a redacted copy under `.impulse/datasets/<name>/`. Also `impulse dataset list`, `show`, `remove`.
- **Local PII redaction on import**: phone numbers (grouped, spoken digit by digit, with pauses, "double" / "triple"), emails (written and spoken), card numbers, bank / account numbers and IBANs, OTPs, SSN, Aadhaar, PAN and street addresses become typed placeholders (`[PHONE_1]`, `[EMAIL_1]`, ...), consistent within a call; known API keys are removed first. `--no-redact` needs the flag, warns, and is recorded in the manifest and in run reports.
- **Calls to tests.** `impulse dataset to-scenarios <name> [--mode resimulate|replay|both] [--only failed|all] [--per-cluster N] [--sample N]`: re-simulate scenarios (persona, goal, failing turn and expected behaviour extracted by the primary model and judged against the agent's system prompt; `source: production`, `call_id`, `failure_note`) or replay scenarios (the caller's recorded turns sent verbatim).
- **Replay "diverged" outcome.** A replay whose recorded caller turn no longer fits the agent's reply stops as diverged: never a pass or a failure (left out of counts, pass rate, cohorts, `--fail-on`, `impulse compare`, `assert_no_critical`).
- **`datasets:` config block** (`name`, `path`, `format`, `use`, `mode`, `redact`, optional `language`, `domain`, `assertions`, `sample`, `scenarios_file`): dataset scenarios run with the others in `impulse run`; `impulse run --sample N`; `--dry-run` shows the dataset scenario count and an estimate of LLM calls. Reports label production tests and list them in a "Production-derived tests" section with call IDs, failure notes and failure clusters.
- `impulse generate --dataset <name>` gives the generator the production tests as context so it does not duplicate them.
- **Dataset auto-triage.** `impulse dataset triage <name> --system-prompt <file>` flags suspected failures among unlabelled calls with evidence (turn numbers, rule broken) and a confidence; malformed or low-confidence answers are "needs review". Suggestions only: `impulse dataset label <name> <call_id> failed|passed` or `--accept-above <confidence>`. A call-answer classifier hook excludes voicemail / IVR / unanswered calls from agent failures (none configured by default).
- **Failure clustering.** `impulse dataset cluster <name> [--method llm|keywords]` groups failed calls into named failure modes, shown in `dataset show`, in the run report, and used by `to-scenarios --per-cluster N`.
- **Scenario packs.** `scenario_packs:` in config.yaml and `impulse scenario-pack list|show`: `spoken-numbers`, `code-switching` (variants `spanglish`, `hinglish`; no default) and `noisy-callers` (experimental noise simulation). Barge-in is planned, not a pack yet.

### Changed
- `impulse convert-failure` now runs on the shared failed-call engine of the dataset feature (`impulse_evals/datasets/extract.py`); its prompt, output files and exit codes are unchanged.
- New optional scenario keys `source`, `dataset`, `call_id`, `failure_note`, `failure_turn`, `cluster`, `replay` (before, unknown keys were silently ignored; a scenario that used one of these names for something else now fails validation). New result fields: `ScenarioResult.origin`, `ScenarioResult.diverged`, `RunResult.diverged`, `CompareResult.diverged_scenarios`.
```

## ROADMAP

Move to done: "Import production calls / failed calls as tests". Add or keep as planned:

```markdown
- **Deliberate barge-in (interruptions).** Still planned: no adapter can make the simulated caller talk over the agent (`inject_events` are noted, not executed), so there is no barge-in scenario pack yet.
- **Vapi / Retell / Bland importers.** Today: convert their exports to Impulse JSONL (cookbook in docs/production-datasets.md). Planned: direct importers once their export formats are confirmed from official docs.
- **Personal-name redaction.** Pattern redaction does not catch names; an optional local NER step is planned.
- **Spoken numbers split across turns** are not joined by redaction yet.
- **Audio redaction** for imported recordings (`audio_path`) is not done; audio is kept as a reference only.
- **Hindi / other-language spoken digits** in redaction (e.g. "nau aath saat"): planned; English digit words only today.
```

## README

In the feature list near the top:

```markdown
- **Turn real failed calls into tests.** `impulse dataset import prod_calls.jsonl --name prod` redacts personal data on your machine, then `impulse dataset to-scenarios prod` turns each failed call into a test that re-enacts the caller (or replays them word for word). Unlabelled calls? `impulse dataset triage` flags suspected failures; `impulse dataset cluster` names the failure modes. See [Production datasets](docs/production-datasets.md).
- **Ready-made hard cases**: spoken phone numbers and IDs, callers who mix languages, noisy lines. See [Scenario packs](docs/scenario-packs.md).
```

## docs index

Add both pages to the docs navigation in `docs/index.md` (after "Writing scenarios"):

```markdown
- [Production datasets](production-datasets.md): import real calls, redact them locally, and turn failures into tests (re-simulate or replay), with auto-triage and failure clusters.
- [Scenario packs](scenario-packs.md): ready-made scenarios for spoken numbers, code-switching and noisy callers.
```

Nav footer wiring (if the `<!-- docs-nav -->` footers are kept): put `production-datasets.md` and `scenario-packs.md` between `writing-scenarios.md` and the page that follows it. The new pages have no footer yet. Add both to `DOC_PAGES` in `tests/test_docs_examples.py` once the README links them (that test requires the README to link every page in the list).

## CLI reference

For `docs/cli.md`:

```markdown
### impulse dataset

Production call datasets ([Production datasets](production-datasets.md)). Exit codes: 0 success; 1 when an LLM step fails (an answer still invalid after one retry, or the model call raised); 2 for a usage, file or configuration error.

| command | options |
|---|---|
| `impulse dataset import PATH --name NAME` | `--format auto\|jsonl\|csv\|livekit\|pipecat` (default auto), `--no-redact` |
| `impulse dataset list` | |
| `impulse dataset show NAME` | |
| `impulse dataset to-scenarios NAME` | `--mode resimulate\|replay\|both` (default resimulate), `--only failed\|all` (default failed), `--out DIR` (default `scenarios/production/` next to `--config`, else in the current folder), `--per-cluster N`, `--sample N`, `--system-prompt FILE`, `--config FILE`, `--language CODE`, `--offline`, `--yes` |
| `impulse dataset remove NAME` | `--yes` (required without a terminal) |
| `impulse dataset triage NAME` | `--system-prompt FILE` or `--config FILE` (one is required), `--sample N`, `--min-confidence X` (default 0.6), `--yes` |
| `impulse dataset label NAME [CALL_ID failed\|passed]` | `--accept-above X`, `--include-passed` |
| `impulse dataset cluster NAME` | `--method llm\|keywords` (default llm), `--config FILE`, `--yes` |

Models: the primary model from `--config`, else `IMPULSE_MODEL_PRIMARY` / `.impulse/config.toml` (as `impulse generate`). LLM steps print a cost estimate first and ask on a terminal (`--yes` skips the question; without a terminal they go on).

### impulse scenario-pack

`impulse scenario-pack list` lists the built-in packs; `impulse scenario-pack show NAME [--variant V] [--language CODE]` prints a pack as YAML for `scenarios:`. Exit 2 for an unknown pack, variant or language.

### New options on existing commands

- `impulse run --sample N`: run at most N calls of each `datasets:` entry (deterministic). With `--dry-run`, the output adds "Dataset scenarios: N (...)" and an estimate of the LLM calls a real run makes. The summary line adds ", N diverged (not counted)" when replays diverged; a diverged scenario's line shows `DIVERGED` and the reason.
- `impulse generate --dataset NAME` (repeatable): production tests the model must not duplicate.
- `impulse compare` prints "Diverged replays (not compared, never a regression): ..." when a scenario diverged in either run.
```

## configuration

For `docs/configuration.md`:

```markdown
### datasets

Production datasets that feed `impulse run` ([Production datasets](production-datasets.md)). A list; each entry:

| key | default | meaning |
|---|---|---|
| `name` | required | dataset name (letters, digits, `.`, `_`, `-`; unique, case-insensitive) |
| `path` | required | file or folder, relative to the config file's folder |
| `format` | `auto` | `auto`, `jsonl`, `csv`, `livekit`, `pipecat` |
| `use` | `failed_only` | `failed_only` or `all` |
| `mode` | `resimulate` | `resimulate`, `replay`, or `both` |
| `redact` | `true` | `false` stores raw text: warned about and recorded in reports |
| `language` | none | language code for calls without one |
| `domain` | `general` | domain of the scenarios |
| `assertions` | `[]` | assertion IDs for every scenario of the dataset |
| `sample` | none | at most this many calls (`--sample` overrides) |
| `scenarios_file` | `scenarios/production/<name>.resimulate.yaml` if it exists | reviewed re-simulate scenarios |

### scenario_packs

Built-in packs ([Scenario packs](scenario-packs.md)): a list of pack names, or mappings with `name`, optional `language` and `variant`. `code-switching` needs `variant: spanglish` or `variant: hinglish`. `barge-in` is planned and is a config error today.

### New scenario keys

Set by `impulse dataset to-scenarios` (all optional): `source` (`generated` or `production`), `dataset`, `call_id`, `failure_note`, `failure_turn`, `cluster`, and `replay` (a list of `{speaker: caller|agent, text}`; present = replay mode).
```

## metrics

No new metric IDs. For `docs/metrics.md`, under how results are counted:

```markdown
A replayed production call that **diverged** (the agent's reply no longer fit the recorded caller's next turn) is not evaluated: no metric or assertion runs on it, and it is neither a pass nor a failure.
```

## FAQ

```markdown
### Can I test my agent on real calls that went wrong?
Yes. Export them as JSONL or CSV (or point Impulse at LiveKit / Pipecat transcripts), run `impulse dataset import`, then `impulse dataset to-scenarios`. Personal data is redacted on your machine before anything is stored or sent to a model. See [Production datasets](production-datasets.md).

### Why is a replayed call "diverged" instead of failed?
Replay sends the caller's original words. When your agent answers differently, the original next line may no longer make sense, so continuing would test a conversation no caller would have. Impulse stops and marks it diverged, which never counts as a failure. Use re-simulate mode to test those calls.

### Does redaction catch everything?
No. It catches phone numbers, emails, card, account and ID numbers, OTPs and street addresses in many spoken and written forms, but not personal names, and audio is never redacted. Review a sample with `impulse dataset show` before sharing anything.
```

## SKILL.md

Add to `skills/impulse-evals/SKILL.md` (commands section):

```markdown
### Production datasets (real calls as tests)
- `impulse dataset import <file> --name <name>`: import calls (JSONL / CSV / LiveKit / Pipecat); PII is redacted locally before storing. Never pass `--no-redact` unless the user asks for it explicitly.
- `impulse dataset show <name>`: counts, languages, redaction report, labels, triage suggestions, clusters.
- `impulse dataset triage <name> --system-prompt <file> --yes`: suspected failures among unlabelled calls (suggestions with confidence, never labels); confirm with `impulse dataset label <name> <call_id> failed|passed`.
- `impulse dataset cluster <name> --yes`: named failure modes.
- `impulse dataset to-scenarios <name> --system-prompt <file> --yes`: writes `scenarios/production/<name>.resimulate.yaml` (review it with the user); `--mode replay` for word-for-word replays.
- In config.yaml: `datasets: [{name, path, mode}]`; check with `impulse run config.yaml --dry-run` (shows dataset scenario count and LLM-call estimate) before a real run.
- Reading results: `DIVERGED` replays are not failures; report them separately and suggest re-simulate mode.
- `scenario_packs: [spoken-numbers, {name: code-switching, variant: spanglish}, noisy-callers]` adds ready-made hard cases.
```

## Needs from other tracks

- **Track D (Detectif / Noesis):** implement `impulse_evals.datasets.call_answer.CallAnswerClassifier` (an object with `name` and `async classify(call: CallRecord) -> CallAnswer(label, confidence, detail)`, labels `human | voicemail | ivr | no_answer | unknown`; map Noesis `voicemail`, `ivr`, `unavailable` (-> `no_answer`), `hold` / `announcement` / `machine` / `ai_agent` as you see fit) and register it with `configure_call_answer_classifier(...)` when the detector is enabled in config. `impulse dataset triage` then marks non-human calls `not_agent_failure` (no judge call) and `impulse dataset cluster` leaves them out. A detector error must come back as `unknown` ("detector unavailable"); `classify_safely` already maps exceptions to that. Tests: `tests/test_datasets_triage_cluster.py` (`_FakeClassifier`). The call's audio is at `CallRecord.audio_path` (not redacted, not uploaded by Track A).
- **Track S (doctor):** dataset validation for `impulse doctor`: `from impulse_evals.datasets.formats import validate_dataset_file`; `validate_dataset_file(path, format="auto") -> ValidationReport(path, format, calls, skipped, problems, error)`, never raises; `report.ok` is False when nothing is readable or no call is valid. For each `cfg.datasets` entry: FAIL with `report.error`, INFO with the first problems when `report.skipped`. Problem texts carry line numbers and field names, never values (still pass them through the CLI redactor).
- **Track C (`--junit-xml`, `--repeat`):**
  - `--junit-xml`: a diverged scenario (`result.diverged is not None`, or `models.is_diverged(result)`) should be a `<skipped message="diverged: ...">` test case, never `<failure>`; production tests can carry `<property name="source" value="production"/>`, `call_id`, `dataset`, `mode`, `cluster` from `result.origin`.
  - `--repeat N` / pass rate per scenario: leave diverged attempts out of both numerator and denominator (a scenario whose attempts all diverged has no pass rate and must not be flagged flaky or failing). `--fail-on` with a pass-rate threshold must ignore diverged attempts. `RunResult.failed` already excludes them (`passed + failed + diverged == total_scenarios`).
  - Shared-file overlap: Track A added the `--sample` option and two dataset calls in `cli.run_command` (just before the privacy notice), a `diverged` skip at the top of the loop in `cli.fail_on_reasons`, a `DIVERGED` status in `_scenario_line`, and a diverged count in `_print_run_summary`; in `reporter.py` a `_production_section` after the scenario table and badges in `_status_badge` / scenario table / details. Please keep those when merging.
- **Lead / merge:** `tests/test_models.py` field tables were extended additively for the new model fields.

## Questions for the user

- New scenario keys (`source`, `dataset`, `call_id`, `failure_note`, `failure_turn`, `cluster`, `replay`) were previously ignored if present in a config; now they are validated (e.g. `source: manual` fails). OK, or should unknown `source` values be accepted and ignored?
- The LiveKit and Pipecat importers read the frameworks' own JSON shapes (checked in livekit-agents 1.9.6 / pipecat-ai 1.12.0 source). Should Impulse also ship a tiny helper (a snippet in the docs is there today) that writes these files from a running bot?
- PII redaction is pattern-based and does not catch personal names. Is an optional local NER extra (for example a small spaCy model) wanted for a later release?
