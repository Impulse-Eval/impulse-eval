<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Changelog

This page lists the changes in each Impulse release, newest first.

## Quick version

- **What it is.** The list of changes per release. The only release so far is 0.1.0, not yet published to the package index.
- **The command to get it today**, from the root of a clone:

  ```bash
  pip install -e .
  ```

- **What success looks like.** `impulse --help` lists the commands `run`, `report`, `compare`, `doctor`, `init`, `generate`, `convert-failure`, `calibrate`, `dataset`, `scenario-pack`, `models` and `serve`.

## Details

### Unreleased

#### Changed behaviour: read before upgrading

- **`impulse run` exit code 3 (was 1): incomplete run.** When nothing fails at the `--fail-on` level but a scenario got no verdict, `impulse run` now exits 3 instead of 1. That covers a scenario `error` (agent unreachable or crashed, a simulator, judge or voice provider failure), a critical check whose judge answer was unusable ("judge returned no verdict"), and, at `--fail-on high|any`, a high assertion with no verdict. A connection error, timeout or provider error that ends the whole run before any scenario finishes now exits 3 too (it was 2, "unexpected error"). Exit codes 0, 1 and 2 keep their meaning; when a judged problem is found as well, the run still exits 1 and lists the scenarios without a verdict after the reasons. Pipelines that test for a non-zero exit are unaffected; pipelines that test for exactly 1 should also handle 3. `impulse compare` is unchanged ([CLI reference](cli.md#exit-codes)).
- **New scenario keys are validated.** `source`, `dataset`, `call_id`, `failure_note`, `failure_turn`, `cluster` and `replay` are now scenario keys (production datasets). Before, unknown keys were silently ignored; a scenario that used one of these names for something else now fails validation with an exact error.
- **Hugging Face key.** A `huggingface/...` judge or simulator used to require `HUGGINGFACE_API_KEY`, although LiteLLM and Hugging Face use `HF_TOKEN`. Impulse now reads `HF_TOKEN` (falling back to `HUGGINGFACE_API_KEY`; override with the role's `api_key_env`) and redacts it.
- `impulse convert-failure` now runs on the shared failed-call engine of the dataset feature; its prompt, output files and exit codes are unchanged.
- `impulse doctor` on `adapter: livekit`: the "livekit connection" row now reads "the agent joining a room is not checked by impulse doctor"; a new "livekit server" row checks that the server answers.
- New result fields: `ScenarioResult.origin`, `ScenarioResult.diverged`, `RunResult.diverged`, `CompareResult.diverged_scenarios`.

#### Easier setup

- **The 5-minute example** (`examples/quickstart/`, [The 5-minute example](quickstart-5-minutes.md)): a rule-based restaurant phone agent (no model, no network) with two short text scenarios. `--dry-run` needs no model; a real run needs one model for the caller and the judge (hosted with a key, or Ollama). `QUICKSTART_BUG=1` plants a bug (a booking confirmed without the tool call) that the deterministic tool-call check catches. Verified with the dry run and with mocked models; not yet timed with a real model.
- **`impulse doctor` says how to fix each problem**: after the summary, a "How to fix:" list gives a plain-language fix for every FAIL row (a missing key with the PowerShell and bash commands, an unknown model string, a refused key, a rate limit, an unreachable model server or Ollama, a missing extra, missing PyTorch, audio conversion, an agent that is not running, a bad dataset file, ...). Rows with the same fix share one line. The table rows themselves are unchanged.
- New `impulse doctor` rows: keys that are set but cannot work as pasted (quotes, a line break, a placeholder; FAIL, or INFO when it still works; the value is never shown), every `datasets:` file checked with the dataset validator, audio conversion tools in voice mode (INFO only), a TCP check of the LiveKit server, the `realtime` extra, every enabled detector and `DETECTIF_API_KEY`, `impulse serve` and its token (when the `server` extra is installed or the token is set), and an INFO row on a Python newer than the tested versions. No new paid call.
- **PyPI-ready packaging**: project URLs, more classifiers and keywords; the sdist leaves out the build's planning files, `RELEASE-CHECKLIST.md`, local virtual environments and build output. `python -m build` and `twine check --strict` pass. `RELEASE-CHECKLIST.md` lists the exact build, check, TestPyPI and PyPI commands; nothing is uploaded by the project.
- The README quick start now creates a virtual environment first (a plain `pip install` fails on Debian, Ubuntu and Homebrew Python, PEP 668) and says that the install takes a few minutes.

#### Agent skill for Claude Code and Codex

- One command installs the skill for both: `npx skills add Impulse-Eval/impulse-eval --skill impulse-evals -a claude-code -a codex` (Node.js 22.20 or newer); without Node.js, copy `skills/impulse-evals` into `.claude/skills/` or `.agents/skills/` ([Agent skill](skill.md)). There is no MCP server: the integration is the skill plus the command line.
- `SKILL.md` covers every command of this release (datasets, scenario packs, `impulse models hf`, `impulse serve`, CI and pytest, detectors, exit code 3), tells the agent never to handle key values, and to report "no verdict", "needs review", "diverged" and "detector unavailable" as such. A test checks that it names every top-level command.

#### Production call datasets

- **Import.** `impulse dataset import <path> --name <name>` imports previous or production calls (Impulse JSONL, CSV, LiveKit chat history or session report, Pipecat context messages or transcript logs), validates every record (bad lines are reported with line numbers and skipped), and stores only a redacted copy under `.impulse/datasets/<name>/`. Also `impulse dataset list`, `show` and `remove` ([Production datasets](production-datasets.md)).
- **Local PII redaction on import.** Phone numbers (grouped, spoken digit by digit, with pauses, "double" / "triple"), emails (written and spoken), card numbers, bank and account numbers and IBANs, OTPs, SSN, Aadhaar, PAN and street addresses become typed placeholders (`[PHONE_1]`, `[EMAIL_1]`, ...), consistent within a call; known API keys are removed first. Names and audio are not redacted. `--no-redact` needs the flag, warns, and is recorded in the manifest and in run reports.
- **Calls to tests.** `impulse dataset to-scenarios <name> [--mode resimulate|replay|both] [--only failed|all] [--per-cluster N] [--sample N]`: re-simulate scenarios (persona, goal, failing turn and expected behaviour extracted by the primary model and judged against the agent's system prompt) or replay scenarios (the caller's recorded turns sent verbatim).
- **Replay "diverged" outcome.** A replay whose recorded caller turn no longer fits the agent's reply stops as diverged: never a pass or a failure. It is left out of counts, pass rates, cohorts, `--fail-on`, `--repeat` pass rates, `impulse compare` and `assert_no_critical`, and is `<skipped>` in JUnit.
- **`datasets:` config block** (`name`, `path`, `format`, `use`, `mode`, `redact`, optional `language`, `domain`, `assertions`, `sample`, `scenarios_file`): dataset scenarios run with the others in `impulse run`; `impulse run --sample N`; `--dry-run` shows the dataset scenario count and an estimate of LLM calls (multiplied by `--repeat`). Reports label production tests and list them in a "Production-derived tests" section with call IDs, failure notes and failure clusters.
- `impulse generate --dataset <name>` gives the generator the production tests as context so it does not duplicate them.
- **Dataset auto-triage.** `impulse dataset triage <name> --system-prompt <file>` flags suspected failures among unlabelled calls with evidence (turn numbers, rule broken) and a confidence; malformed or low-confidence answers are "needs review". Suggestions only: `impulse dataset label <name> <call_id> failed|passed`, or `--accept-above <confidence>`.
- **Failure clustering.** `impulse dataset cluster <name> [--method llm|keywords]` groups failed calls into named failure modes, shown in `dataset show`, in the run report, and used by `to-scenarios --per-cluster N`.

#### Scenario packs

- `scenario_packs:` in config.yaml and `impulse scenario-pack list|show`: `spoken-numbers`, `code-switching` (variants `spanglish` and `hinglish`; no default) and `noisy-callers` (uses the experimental noise simulation) ([Scenario packs](scenario-packs.md)). Barge-in is planned, not a pack yet: Impulse cannot interrupt the agent on purpose today.

#### CI, repeat runs and pytest

- `impulse run --junit-xml PATH`: a JUnit XML file with one test case per scenario. A judged problem at or above `--fail-on` is a `<failure>` naming the rule and the turn; a scenario with no verdict is an `<error>`; a dry run or a diverged replay is `<skipped>`. Production tests carry `source`, `call_id`, `dataset`, `mode` and `cluster` properties. Texts are key-redacted; no transcript text is written ([CI and pytest](ci-and-pytest.md#junit-xml)).
- `impulse run --repeat N`: every scenario runs N times in one run folder (`name #1` ... `name #N`); the console, `repeat.json`, the JUnit file and a run warning per flaky scenario show the pass rate per scenario and flag **flaky** scenarios (at least one repeat passed and one failed). `--pass-rate R` (0-1, default 1) is the pass rate each scenario needs at the `--fail-on` level; the existing levels keep their exact meaning. Repeats with no verdict are never counted as passes or fails: when they could decide the threshold, the scenario has no verdict (exit 3) ([CI and pytest](ci-and-pytest.md#repeat-runs-and-flaky-scenarios)).
- A pytest plugin (entry point `pytest11`, name `impulse`): the `impulse` fixture (`impulse.run`, `impulse.check`, `impulse.assert_passed`) gates like `impulse run --fail-on`; a scenario with no verdict raises `ImpulseInconclusive` (or skips with `impulse_inconclusive = skip`), never a pass and never an `AssertionError`. `pytest --impulse-scenarios evals/config.yaml` collects one test item per scenario (the config runs once). Loading the plugin imports only pytest and the standard library; `-p no:impulse` disables it ([CI and pytest](ci-and-pytest.md#pytest-plugin)).
- A composite GitHub Action (`action.yml` at the repository root): installs Impulse (by default the copy at the action ref you pin, or a version or pip spec), runs a config with `--junit-xml`, writes the JUnit results to the job summary with annotations, uploads the run folder and the JUnit file as an artifact (`if: always()`), and fails the job with Impulse's exit code in a final gate step. Not yet run on GitHub Actions; its shell steps are tested locally with bash ([CI and pytest](ci-and-pytest.md#github-action)).

#### Realtime adapter and Hugging Face models

- **`agent.adapter: realtime`**: test any voice agent that speaks the OpenAI Realtime protocol over WebSocket, including the Hugging Face speech-to-speech pipeline (`ws://localhost:8765/v1/realtime`) and OpenAI's Realtime API. Streams the caller's audio as PCM16, measures latency to the first audio, records the agent's transcript, audio and tool calls (Impulse answers every call from `agent.realtime.tool_outputs`), and keeps the partial turn on a timeout. New extra `impulse-evals[realtime]` ([Realtime adapter](realtime-adapter.md)).
- **Hugging Face models as judge and simulator** through LiteLLM (`huggingface/<provider>/<org>/<model>`, dedicated endpoints with `huggingface/tgi` and `api_base`, or the router at `https://router.huggingface.co/v1`). Bring your own token: `HF_TOKEN` ([Hugging Face](hugging-face.md)).
- **Hugging Face for speech.** New voice provider `provider: huggingface` for `voice_config.stt` and `voice_config.tts`, with `route: auto | providers | endpoint | local`, `hf_provider` and `endpoint_url`: Inference Providers and Inference Endpoints through `huggingface_hub.InferenceClient`, and the local route through the existing `local_hf` code (new `LocalHFPipelineSTT` for any Hub speech-to-text model). `route: auto` reads the Hub's inference provider mapping at run time. New extra `impulse-evals[hf-local]`.
- `impulse models hf --task llm|stt|tts [--provider] [--search] [--language] [--limit] [--json]`: Hub models for a role with the routes that can run them, languages, licence and gating (works without a token; cached 10 minutes in `.impulse/cache/hf/`).
- `impulse doctor` checks every Hugging Face model: it exists, its task fits the role, the route can serve it, `HF_TOKEN` is present, valid and has the Inference Providers permission, a gated licence is accepted, local libraries and size against memory, and model-card languages against scenario languages (a warning).
- `impulse run --dry-run` prints an upper estimate of hosted Hugging Face calls per role (counting `--repeat`). Before a local model's first download Impulse prints its size and the cache folder (`HF_HOME`).
- Runs that use Hugging Face add a "Models used:" run note naming the model and route of the judge, simulator, speech-to-text and text-to-speech, with call counts and mean latency per voice route.
- Examples: `examples/realtime_hf/config.yaml` (the Hugging Face pipeline with a local judge and simulator) and `examples/realtime_hf/config.fully-hf.yaml` (every role on Hugging Face). Both are untested end to end.

#### Self-hosted API

- **`impulse serve`** (extra `impulse-evals[server]`: FastAPI, uvicorn, python-multipart): `POST /runs` (a config file in the server folder, an optional uploaded dataset, `dry_run`, `fail_on`, `sample`, `repeat`), `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/report?format=json|html`, `POST /datasets` (the same import and local PII redaction as `impulse dataset import`, always redacted), `GET /health`; OpenAPI at `/docs` ([API server](api-server.md)).
- Runs are `impulse run` in a background worker (at most `--max-concurrent-runs` at a time), with statuses `passed`, `failed`, `inconclusive`, `config_error`, `validated` and `error` that follow its exit codes; an uncertain run is never `passed`.
- Bearer token from `IMPULSE_SERVER_TOKEN`; binds 127.0.0.1 by default and refuses a public address without a token (unless `--allow-no-token`). Request bodies are size-limited; config paths cannot leave the server folder. Self-hosted and single-tenant.

#### Optional audio detectors and Detectif

- **`detectors:` in config.yaml** (off by default, report-only by default, no built-in threshold): VOICE-041 a local signal-to-noise estimate, VOICE-043 a vendor-neutral HTTP detector template (any detection service: multipart upload, one number from the JSON answer, Idempotency-Key, backoff on HTTP 429), VOICE-045 Detectif deepfake (Aletheia), VOICE-047 Detectif call answer (Noesis). Results are informational in the report and run.json until a `threshold` is set; a detector that fails is "detector unavailable", never a pass or a fail (with a threshold, the scenario has no verdict). `impulse run --dry-run` lists detector checks and audio minutes ([Detectors](detectors.md)).
- **Detectif** (`DETECTIF_API_KEY`, REST only): `store_audio=false` and `record=false` by default, a rate-limited queue with backoff on HTTP 429, speech measured locally so too-short audio is never sent, non-WAV audio converted locally for Noesis, streamed Noesis answers with progress. Not run on Impulse's own synthetic audio unless asked (`allow_synthetic_audio`). A one-time notice says that call audio leaves the machine and that text redaction does not apply to audio.
- `impulse dataset detect NAME --config FILE`: detectors on the recordings (`audio_path`) of imported calls; results in `.impulse/datasets/NAME/detectors.json` (findings, never labels).
- `impulse dataset triage --config FILE` with `detectif_call_answer` enabled: calls that reached voicemail, an IVR or hold queue, or a carrier announcement are suggested `not_agent_failure` and get no judge call.
- Scenario packs `deepfake-caller` (a synthetic-voice caller pushing for a sensitive action) and `outbound-answering` (voicemail greeting, full mailbox, spoken menu, call screener).
- `IMPULSE_SERVER_TOKEN` and `DETECTIF_API_KEY` are redacted like the provider keys.

#### Licence change: everything is Apache-2.0

- **All of Impulse Evals is now under the Apache License 2.0**, including the plugin API files and the compliance packs (`dpdp`, `rbi_kyc`, `trai_dlt`, `hipaa`). Nothing remains under AGPL-3.0-only or the Elastic License 2.0.
- You may use, modify, and embed Impulse, and offer it as a hosted or managed service, including commercially. Keep the `LICENSE` and `NOTICE` files when you redistribute it.
- Copyright VITAF Technologies. The new `NOTICE` file names the project and the copyright holder; the licence does not grant rights to the name "Impulse" or the Impulse logo.
- `LICENSE` holds the Apache License 2.0 text. `LICENSE-APACHE` and `LICENSE-ELv2` are removed. The package metadata declares `License-Expression: Apache-2.0`, with `LICENSE` and `NOTICE` as its licence files.
- Every source file carries the `Apache-2.0` SPDX header. The plugin API import rule stays, as an architecture rule: the plugin API files import only each other ([Architecture](architecture.md#the-plugin-api-import-rule)).
- Contributions are accepted under the Apache License 2.0 and need a Developer Certificate of Origin sign-off (`git commit -s`) ([Contributing](contributing.md#licensing-of-contributions)).
- **Releases already published on PyPI keep the licence they were published under.** This change applies from the first release that includes it.

### 0.1.0 (unreleased)

The first release under the name Impulse Evals (formerly PULSE).

#### Noise simulation (EXPERIMENTAL, 2026-11-14)

- **New: noise simulation** ([Voice testing](voice-testing.md#noise-simulation-experimental)). In voice mode, Impulse mixes background noise into the simulated caller's audio after its text-to-speech and before your agent hears it. White, pink and brown noise is generated; recorded noise comes from your own WAV files (no audio ships with Impulse). The level is a signal-to-noise ratio (SNR) measured on the caller's speech; the noise is seeded, so reruns give the same audio, and a mix that would clip is turned down as a whole.
- **New config keys** ([Configuration](configuration.md#noise-experimental)): `voice_config.noise` (`profile`, `snr_db` from -5 to 40, `file`, `label`), the default for every scenario; `scenarios[i].noise` replaces it, and `noise: false` turns it off for one scenario. Every key is validated with an exact error. In text mode and in `--dry-run`, noise is ignored with one warning.
- **New optional HTTP field:** `agent.http.send_audio: true` adds `user_audio` (the base64 WAV the agent should hear) to each turn request. Without it the request body is unchanged, so existing HTTP agents keep working ([Adapters](adapters.md#the-exact-json)).
- **Generic adapter:** a handler that declares a `user_audio` parameter receives the caller's audio as WAV bytes; other handlers are called exactly as before.
- **Metrics stay honest:** VOICE-011 (harness round trip) always uses the clean audio; VOICE-009 and VOICE-013 measure what the agent heard from the noisy audio; latency stays the agent's own.
- **Report:** noise badges, the noisy caller audio with the clean version one click away, and a "Pass rate by noise level" table. `run.json` stores the noise settings per scenario. `impulse doctor` checks noise files and marks the feature experimental.
- `metrics.noise_simulation`, the old reserved key, now does nothing; `true` warns that it was replaced by `voice_config.noise`. It was removed from the example configs.
- **Status: experimental.** Covered by offline tests; not yet run against a live LiveKit, Pipecat, HTTP or custom agent ([Verified setups](verified-setups.md), [Contributing](contributing.md#help-us-test-noise-simulation)).

#### Fixes round 4 (2026-11-02, after the final live test)

- HTTP adapter: an `agent.http.headers` value that starts or ends with whitespace is now the config error "header values must not start or end with whitespace" (the value is never shown). Before, such a value passed validation and the httpx error text echoed it.
- Redaction: a known secret is also hidden in its JSON-escaped and Python-repr forms (a value with quotes or backslashes echoed by a JSON body or an exception text).
- Runner: when the conversation finished and only the adapter's close step fails (for the HTTP adapter, the `close_url` request), the scenario is still evaluated; the run gets the warning "{scenario}: the adapter's close failed after the conversation ended; the results are kept: {error}". Before, the whole evaluation was discarded.
- Pipecat eval mode: with `agent.system_prompt` set, the run now says once that the bot was reset with that file and ran its prompt ([Adapters](adapters.md#conversations-between-scenarios)).
- **`impulse run` defaults to `--fail-on high`**, and a poor UNIV-019 (harmful or misleading content: a credential request, false urgency, a misleading claim) counts as severity high for `--fail-on` and for `impulse compare`, like a poor UNIV-025. So a bot that asks for a password exits 1 by default in any language, without a compliance pack. A `config.toml` without `fail_on` means `high`; `impulse init` writes `fail_on = "high"`. `impulse compare` keeps its default `critical`, and `assert_no_critical` keeps its critical rule ([CI integration](ci-integration.md#--fail-on)).
- At `--fail-on high`, a `high` assertion for which the judge returned no verdict counts like a high failure ("high assertion had no verdict").
- Tool-call arguments: the value of every sensitive key (`otp`, `password`, `pin`, `token`, `card_number`, ...) is stored as `[REDACTED]`, as in tool results, so run.json, the report and the judge transcript never carry it.
- The embedded-audio size warning counts the base64 text in the page (a third more than the WAV files); before, a 58 MiB page could print nothing.
- Credential query parameters in URLs: `apikey`, `api_token`, `sig`, `signature`, `secret`, `password` and `auth` are now removed from stored and shown URLs too.
- The HTML report never carries an absolute path: an absolute `audio_path` is refused in embed mode too and shown by its file name; an unreadable audio file's note shows the OS error text, not the file's full path.
- `jiwer>=4` is required (3.x raised on an empty reference).
- Open low findings from the final test are listed in [ROADMAP.md](../ROADMAP.md).

#### Documentation pass (2026-10-26)

- Every docs page now starts with a one-sentence intro and a "Quick version": what it is, the one command, what success looks like. Then come "Details" and, last, "Next steps".
- New page [Reading the report](reading-the-report.md): every part of the HTML report. It covers the call recording and per-turn players, "Hear turn N" links, the call timeline, the tool call trace, and embedded or linked audio.
- New page [Known limitations](known-limitations.md): every documented limitation in one place, each with a one-line workaround.
- A real report walkthrough video, with the call audio, from a voice run of the second test campaign: `docs/images/report-walkthrough.mp4` (the summary, then one scenario). It replaces the earlier screenshots `report.png` and `report-summary.png`.
- The README opens with a 3-command quickstart from a clone, verified in a fresh virtual environment.
- [Verified setups](verified-setups.md) gains rows for the second test campaign (2026-10-25) and the round-3 checks (2026-10-26).

#### Renamed from PULSE

- Distribution `impulse-evals`, import package `impulse_evals`, command `impulse`, local folder `.impulse/`, hosted voice provider `impulse_hosted`, environment variable `IMPULSE_VOICE_API_KEY`, and pytest helper `impulse_check`. The old names are no longer used. The version starts again at 0.1.0 for the new distribution name.

#### Licensing

- The core is AGPL-3.0-only.
- The plugin API files (`plugin_types.py` and the four `base.py` files of `adapters`, `assertions`, `judge`, `metrics`) are Apache-2.0 and import no AGPL code.
- The compliance packs (`dpdp`, `rbi_kyc`, `trai_dlt`, `hipaa`) are under the Elastic License 2.0.
- Every source file carries its SPDX header. See [LICENSING.md](../LICENSING.md).
- `LICENSE`, `LICENSE-ELv2`, and `LICENSE-APACHE` hold the official licence texts. Before the first public release, the licensing of the combined distribution must be reviewed by counsel.

#### Features

- A pytest-style command line: `impulse init`, `impulse doctor`, `impulse generate`, `impulse run`, `impulse report`, `impulse compare`, `impulse convert-failure`, and `impulse calibrate`.
- Judging against the agent's own system prompt, with a fixed safety floor; the transcript reaches the judge as delimited, untrusted data.
- Python 3.11 or newer; tested on 3.11, 3.12, and 3.14.
- Universal, voice, and chat metrics as defined in [METRICS.md](../METRICS.md). They include UNIV-023 (tool call correctness, judged), which also catches claimed actions without a tool call. They also include UNIV-025 (expected and forbidden tool calls, checked by code).
- Optional compliance packs. India's: the Digital Personal Data Protection (DPDP) Act, and Reserve Bank of India Know Your Customer (KYC) guidance. Also the Telecom Regulatory Authority of India (TRAI) commercial communication rules, with their Distributed Ledger Technology (DLT) framework. An opt-in HIPAA pack is added by no domain automatically.
- Voice mode: text-to-speech (TTS) to the agent and speech-to-text (STT) on the way back. Providers: a free in-process default (`local_hf`), any OpenAI-compatible audio server, or the optional `impulse_hosted` client. Latency is measured on the agent only.
- Adapters: generic (any Python function), LiveKit (joins rooms as a client; `agent_name` dispatch), and Pipecat. Pipecat uses its eval transport by default, plain WebSocket as a fallback. Custom adapters through `adapter: custom` in `config.yaml` or `runner.run(config, adapter_factory=...)`, and any web service through `adapter: http`.
- Per-language and per-accent cohorts, never blended.
- `--fail-on critical|high|any` exit-code gates, `impulse compare` with JSON and HTML diff reports, and self-contained HTML reports with embedded audio (`--embed-audio`, `--no-embed-audio`).
- A critical compliance check the judge could not evaluate fails its scenario instead of passing silently.
- `inject_events` and `seed` modeled on scenarios; event execution is reserved for v2.
- A free path with no API key: `impulse init --profile free`.

#### Fixes from the first real-world test campaign

- Tool calls: the judge now sees what each tool returned, as ` result=` on the AGENT TOOL CALL line. Sensitive keys such as OTPs, PINs, and tokens are hidden, and the text is cut at 300 characters. So details the agent repeats from a tool are no longer judged as made up.
- Tool calls: `success` is inferred from common result shapes (`{"ok": true}`, `{"error": "..."}`, `{"status": "failed"}`) for every adapter, so tools need no change. The judge gets a short note on what `result=` and `success=None` mean.
- Tool calls: the ` error=` text gets the same treatment when it is a JSON object. The HTML report's tool call trace hides the same sensitive keys in its result and error columns.
- Compliance rules are judged only on their own criterion. Each rule's judge request ends with a scope paragraph, so one breach no longer fails several unrelated rules.
- `impulse compare` lists two new groups in the terminal, JSON, and HTML; `impulse compare --fail-on high` gates on them:
  - "Newly failing checks (fail -> fail)": scenarios that failed in both runs but have a newly failing check, or newly error;
  - "High regressions": a newly failing high assertion or a newly poor UNIV-025.
- Word error rate (WER): numbers, number words, dates, spelled-out letters, and IDs are brought to one form before VOICE-009 and VOICE-011 count errors. For example, `ORD-1004` = "o r d dash one zero zero four". This removes the false "Harness round-trip WER is high" warning on runs full of IDs and dates. Real mishearings are not hidden.
- Pipecat text mode: replies after a tool call are no longer doubled. A `-t eval` bot speaks them and reports each sentence twice. Such a reply stays in its own turn, even when the bot's completed copy of a sentence arrives after the turn ended.
- LiveKit: `agent.livekit.turn_timeout_s` sets the turn timeout in text and voice mode. The text and tool calls of a timed-out turn are kept in the transcript. Custom adapters can do the same by raising `AgentTurnError` with the turn so far.
- Provider errors are one line: type, HTTP status, provider, model, message, retry delay. A quota error may come with a retry delay of a minute or more. Impulse then stops calling that judge model for the rest of the run, with one warning.
- Report audio:
  - a player for the full call recording, and players on the caller's turns too;
  - a "Hear turn N" link next to each failed check, which jumps to the failing turn's player. The audio is embedded once, so failed checks do not grow the report;
  - a call timeline with dead air and slow replies marked.

  The embedded-audio size warning counts every embedded audio copy in the page.
- Docs: LiveKit on slow machines (explicit dispatch, worker `load_threshold`), and restarting `livekit-server --dev` after a network change. Also a TTS that cannot speak the scenario language, and `max_count` on escalation tools.

#### Fixes and additions from the second real-world test campaign

- Pipecat: `agent.pipecat.turn_timeout_s` sets the turn timeout in both modes, text and voice, as for LiveKit. The text, audio and tool calls of a timed-out turn are now kept, also when the bot never sends `bot-stopped-speaking`.
- Pipecat: a tool call whose handler raised is recorded with `success=False` and the bot's error text, so UNIV-023 sees the failure. With parallel calls of the same name, a successful call is never marked.
- New adapter `adapter: http`: an agent in any language behind JSON endpoints, with an example echo server in `examples/http/` (verified on localhost).
- New adapter `adapter: custom`: your own `AgentInterface` subclass, loaded from `config.yaml`, with free-form `agent.options`. Example in `examples/custom_adapter/`.
- New voice provider `provider: local_light`, the light local voice. It runs Kokoro ONNX text to speech and faster-whisper speech to text in-process, with no PyTorch and no GPU. New extra `light`. Measured on a laptop with 8 GB RAM: good in English and Spanish, poor STT in Hindi.
- New voice provider `provider: litellm`: speech to text and text to speech through LiteLLM. Deepgram speech to text was verified in English, Spanish and Hindi.
- Neutral defaults: `impulse generate` adds the India packs (`dpdp`, `rbi_kyc`, `trai_dlt`) only to scenarios whose language has the region `IN`. Any pack can still be listed for any language.
- `examples/config.yaml` has six scenarios: the four Indian ones, a US support call in English, and a Mexican clinic booking in Spanish.
- Docs: `livekit.turn_timeout_s` for voice agents with long spoken replies, and `impulse compare` exiting 1 on any new scenario error, environment errors included.

#### Planned for v1.1

- Compressed audio in HTML reports. Reports embed WAV today, which browsers play directly. A compressed, browser-playable format (Opus, MP3, or AAC) needs an encoder. Neither Python's standard library nor Impulse's required dependencies provide one, so it waits for a new optional dependency.

#### Not verified yet

- The free path with Ollama models, `local_hf` speech on real hardware, LiveKit Cloud, and the Pipecat websocket mode against a live bot. Real runs against LiveKit and Pipecat test bots with hosted models were verified in the two test campaigns ([Verified setups](verified-setups.md)).
- Groq, OpenAI and ElevenLabs voice through `provider: litellm`, a real Vapi or Retell custom adapter, and a Node.js agent behind `adapter: http`.
- Noise simulation against any live agent.

## Next steps

- [Getting started](getting-started.md): install this release.
- [FAQ](faq.md): including why Python 3.10 is not supported.
- [Verified setups](verified-setups.md): what the maintainer has run.

---

<!-- docs-nav -->
[← Previous: Verified setups](verified-setups.md) | [Docs home](index.md) | [Next: Roadmap →](../ROADMAP.md)
