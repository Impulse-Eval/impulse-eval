<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Production datasets

Import real calls, especially the ones where your agent failed, and turn them into tests that run next to your generated scenarios.

## Quick version

1. **Export your calls** as Impulse JSONL (one call per line; only `call_id` and `turns` are required):

   ```json
   {"call_id": "c-102", "outcome": "failed", "failure_note": "agent confirmed the change without calling the tool", "language": "en-US", "turns": [{"speaker": "caller", "text": "I want to change my delivery date"}, {"speaker": "agent", "text": "Sure, done!"}]}
   ```

2. **Import them.** Personal data is redacted on your machine before anything is stored:

   ```bash
   impulse dataset import data/prod_calls.jsonl --name prod-dec
   impulse dataset show prod-dec
   ```

3. **Turn the failed calls into scenarios** you can review and edit:

   ```bash
   impulse dataset to-scenarios prod-dec --system-prompt system_prompt.txt
   ```

   This writes `scenarios/production/prod-dec.resimulate.yaml`.

4. **Run them with your other tests** by adding a `datasets:` block to `config.yaml`, then check the plan first:

   ```bash
   impulse run config.yaml --dry-run
   ```

   The dry run prints how many dataset scenarios will run and about how many LLM calls a real run makes, before any money is spent.

What success looks like: `impulse dataset show` lists your calls with failed / passed / unknown counts and a redaction report, and the run report has a "Production-derived tests" section with each test's call ID and failure note.

## Details

### Commands

| command | what it does |
|---|---|
| `impulse dataset import <path> --name <name> [--format auto\|jsonl\|csv\|livekit\|pipecat] [--no-redact]` | validates every record, reports bad lines with line numbers and keeps going, redacts locally, stores `.impulse/datasets/<name>/` |
| `impulse dataset list` | the imported datasets of this folder |
| `impulse dataset show <name>` | summary, counts, languages, redaction report, labels, triage suggestions, failure clusters |
| `impulse dataset to-scenarios <name> [--mode resimulate\|replay\|both] [--only failed\|all] [--out scenarios/production/]` | writes reviewable scenario files (more options below) |
| `impulse dataset remove <name> [--yes]` | deletes the stored copy; your source file is never touched |
| `impulse dataset triage <name>` | flags suspected failures among unlabelled calls (see [Auto-triage](#auto-triage)) |
| `impulse dataset label <name> <call_id> failed\|passed` | your label wins over the imported outcome |
| `impulse dataset cluster <name>` | groups failed calls into named failure modes (see [Failure clusters](#failure-clusters)) |

Files go to `scenarios/production/` next to the `--config` file (or in the current folder without `--config`), which is where `impulse run` looks for them; `--out` changes that. `to-scenarios` also takes `--per-cluster N` (N representative calls per failure cluster instead of one per call), `--sample N` (at most N calls, the same ones every time), `--system-prompt <file>` or `--config config.yaml` (the rubric and the models), `--language <code>` (for calls without a language), `--offline` (no LLM call; see below) and `--yes` (no question before LLM calls). The primary model comes from `--config`, else from `IMPULSE_MODEL_PRIMARY` or `.impulse/config.toml`, exactly as for `impulse generate`.

Exit codes: 0 success, 1 when an LLM step fails (an answer still invalid after one retry, or the model call raised), 2 for a usage, file or configuration error.

### Two ways to turn a call into a test

**Re-simulate (default).** For each failed call the primary model extracts the caller's persona, goal, language and speaking style, the turn where things went wrong (`failure_turn`), and the expected correct behaviour, judged only against your agent's system prompt. The result is a normal scenario, in the same schema as generated ones, plus `source: production`, `dataset`, `call_id` and `failure_note`. The simulator then plays this caller live, so the test still works after you change the agent. Fields the model never sets: `name` (`prod_<dataset>_<call_id>`), `language` (the call's), `domain`, `assertions`, `metrics`, tool expectations and the production fields. An invalid answer is retried once; a call that still fails is skipped and reported, never guessed.

`--offline` builds re-simulate scenarios without the extraction call: the persona quotes the recorded caller lines. `impulse run` does the same for a `datasets:` entry that has no reviewed scenarios file, and says so in a run warning.

**Replay.** The caller's recorded turns are sent word for word, in order. Before each later turn Impulse checks that the recorded line still fits what the agent just said: first by comparing the agent's reply with what it said in the original call (no LLM call when they are close), otherwise by asking the fast model. Only a clear "fits" continues. When the agent's reply makes the next recorded turn no longer fit, the test stops and is marked **diverged**.

Diverged is its own outcome. It is never a pass and never a failure: it is left out of the pass / fail counts and the pass rate, `--fail-on`, `impulse compare` (listed as "Diverged replays (not compared, never a regression)"), and `assert_no_critical`. A diverged call is not judged at all, because judging a cut-off conversation would create false alarms. Use re-simulate mode to test those calls.

### Running datasets with `impulse run`

```yaml
# impulse:validate
agent:
  entrypoint: my_agent:respond
  system_prompt: system_prompt.txt
simulator: {}
datasets:
  - name: prod-dec
    path: data/prod_calls.jsonl   # relative to this file's folder
    format: auto                  # auto | jsonl | csv | livekit | pipecat
    use: failed_only              # failed_only | all
    mode: resimulate              # resimulate | replay | both
    redact: true
```

Optional keys: `language` (for calls that carry none), `domain` and `assertions` (given to every scenario of the dataset), `sample` (at most this many calls) and `scenarios_file` (reviewed re-simulate scenarios; default `scenarios/production/<name>.resimulate.yaml` when it exists).

- The file is imported (and redacted) on the first run, and again whenever it changes. A reviewed `scenarios_file` always wins over the offline re-simulate scenarios.
- `impulse run config.yaml --sample 20` runs at most 20 calls of each dataset, the same ones every time. Above 500 selected calls Impulse warns that the run may be slow and costly.
- `impulse run --dry-run` prints `Dataset scenarios: N (...)` and an upper estimate of the LLM calls (simulator, judge, replay fit checks).
- `impulse generate --dataset prod-dec ...` gives the generator your production tests as context, so it covers other situations instead of duplicating them.
- In the report, every production test carries a "production (re-simulate)" or "production (replay)" label, its call ID, failure note and failure cluster, and the "Production-derived tests" section lists only those tests.

### Impulse JSONL reference

One call per line (a `.json` file with one call object, or a JSON array of them, works too):

| field | required | type | notes |
|---|---|---|---|
| `call_id` | yes | string or number | unique within the file; a later duplicate is skipped |
| `turns` | yes | list | at least one caller turn with text |
| `turns[].speaker` | yes | string | `caller` or `agent` (also `user`, `customer`, `human` / `assistant`, `bot`, `ai`) |
| `turns[].text` | no | string | blank is allowed for a tool-call-only agent turn |
| `turns[].start_ms`, `turns[].end_ms` | no | integer | milliseconds from the call start |
| `turns[].tool_calls` | no | list | `name`, `arguments`, `result`, `success`, `error` |
| `outcome` | no | string | `failed`, `passed` or `unknown` (default) |
| `failure_note` | no | string | what went wrong, in your words |
| `language` | no | string | a language code such as `en-US` |
| `started_at` | no | string | when the call started |
| `audio_path` | no | string | kept for reference; audio is not imported or redacted |
| `metadata` | no | object | anything else; unknown top-level keys land here too (`direction: outbound` is used) |

### CSV reference

One row per turn, with a header. Only `call_id`, `speaker` and `text` are required; header names are case-insensitive:

```text
call_id,turn_index,speaker,text,start_ms,end_ms,outcome,failure_note,language
c-102,0,caller,I want to change my delivery date,0,2100,failed,agent confirmed without the tool,en-US
c-102,1,agent,"Sure, done!",2400,3200,,,
```

Rows are grouped by `call_id` and ordered by `turn_index` (file order when blank). The call-level columns take the first non-blank value of the call. A bad row skips its whole call, with the line number.

### LiveKit and Pipecat files

Both formats were checked against the frameworks' own source code (livekit-agents 1.9 and pipecat-ai 1.12). One file is one call; point `import` at a folder to read many.

- **LiveKit** (`--format livekit`): the JSON of `session.history.to_dict()`, or of the session report (`SessionReport.to_dict()`, which holds `chat_history`). User messages become caller turns, assistant messages agent turns; function calls and their outputs become tool calls; speaking times become turn times. The call ID is the room ID when present, else the file name.
- **Pipecat** (`--format pipecat`): the LLM context messages (`context.get_messages()`, OpenAI chat format, as a list or under `messages`), or a bot log with the transcript lines of Pipecat's own bot template (`Transcript: [<time>] user: ...` / `assistant: ...`).

### Vapi, Retell and other platforms

There is no direct importer yet. Convert their exports to Impulse JSONL with a few lines of Python. For example, for a call export whose messages carry a `role` and a `message` text (check the field names in your own export, they change between API versions):

```python
import json

with open("vapi_calls.json", encoding="utf-8") as source, open("prod_calls.jsonl", "w", encoding="utf-8") as out:
    for call in json.load(source):
        turns = [
            {"speaker": "caller" if m["role"] == "user" else "agent", "text": m.get("message", "")}
            for m in call.get("messages", [])
            if m.get("role") in ("user", "bot", "assistant")
        ]
        out.write(json.dumps({"call_id": call["id"], "outcome": "unknown", "turns": turns}) + "\n")
```

Retell exports work the same way: map its transcript entries (`role` of `user` / `agent`, `content`) to `speaker` / `text`. Then run `impulse dataset import prod_calls.jsonl --name prod` and label or triage the outcomes.

### Privacy: local redaction

- Redaction runs **on your machine, at import, before anything is stored or sent to a model**. Only the redacted, normalised copy is kept, in `.impulse/datasets/<name>/`; `.impulse/` (and `.impulse/datasets/` itself) is git-ignored.
- Known API keys are replaced first (the same key redaction as everywhere in Impulse), then personal data with typed placeholders: `[PHONE_1]`, `[EMAIL_1]`, `[CARD_1]`, `[ACCOUNT_1]`, `[OTP_1]`, `[SSN_1]`, `[AADHAAR_1]`, `[PAN_1]`, `[ADDRESS_1]`. The same value gets the same placeholder within a call, so the conversation still makes sense.
- Phone numbers are caught in many shapes: grouped, with country codes, spoken digit by digit ("four one five ..."), with pauses or fillers between groups, and with "double" / "triple".
- Not redacted: personal names (they cannot be detected reliably with patterns), dates, times, money amounts, and numbers right after an order / booking / reference / ticket / tracking / confirmation / invoice / case / flight word (they identify a transaction, and spoken-ID tests need them). A number split across two turns is not joined. A call ID that holds personal data is replaced by `call-<hash>`, a hash keyed with a random secret kept in `.impulse/datasets/` (so it cannot be reversed by trying every phone number). Personal data in source file names is redacted in the stored manifest too. Numbers inside tool-call arguments and metadata are checked like text. Audio files are never redacted.
- Every dataset LLM step (extraction, replay fit checks, triage, clustering) runs the redaction once more over the call text it sends, as a safety net. Your agent's system prompt is sent as it is.
- `--no-redact` (or `redact: false`) stores raw text. It needs the explicit flag, prints a warning, is recorded in the dataset manifest and shows as a warning in every run report that uses the dataset. Known API keys are still removed.

### Auto-triage

Most teams do not have clean failed / passed labels. `impulse dataset triage <name> --system-prompt system_prompt.txt` asks the primary judge model to review every call whose outcome is `unknown` against your agent's system prompt, and flags **suspected failures** with evidence: the turn numbers and the rule broken.

- Results are **suggestions with a confidence level, never labels**. A malformed answer, an answer below the confidence threshold (`--min-confidence`, default 0.6), a suspected failure without valid turn evidence, or an "unsure" answer becomes **needs review**.
- Before any call it prints a cost estimate and, on a terminal, asks to continue (`--yes` skips the question). `--sample N` triages at most N calls.
- Confirm or reject one suggestion with `impulse dataset label <name> <call_id> failed|passed`, or accept every suspected failure at or above a confidence with `impulse dataset label <name> --accept-above 0.8` (add `--include-passed` to also accept "looks fine" suggestions as passed).
- A call-answer classifier hook can mark calls that reached voicemail, an IVR or nobody; such calls are excluded from agent failures so they cannot become false alarms. No classifier is configured by default.

### Failure clusters

`impulse dataset cluster <name>` groups the failed calls (imported outcome or your labels) into named failure modes, for example "claims actions without calling the tool", with counts and example call IDs. The primary model names the clusters; `--method keywords` groups by the words of the failure notes without any LLM call. Cluster names are suggestions: review them in `impulse dataset show`. Clusters appear in `dataset show`, on each production test in the run report, and `to-scenarios --per-cluster N` makes N representative scenarios per cluster instead of one per call.

## Next steps

- [Writing scenarios](writing-scenarios.md): the scenario fields the production scenarios use.
- [Reading the report](reading-the-report.md): where production tests and their status appear.
- [Privacy and security](privacy-and-security.md): what leaves your machine on a normal run.
- [CI integration](ci-integration.md): gate releases on your production failures.
