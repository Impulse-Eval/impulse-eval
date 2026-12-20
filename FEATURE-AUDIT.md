!-- SPDX-License-Identifier: Apache-2.0 -->
# Feature audit

Combined at Merge 1 (2026-12-20): the lead's Step 1 inventory of `main` (1fd5158), then each track's audit of its own steps (A, B, C at Merge 1; D, S in the final session). The per-track files are removed in the final step.

## Lead inventory (main, before the build)
Feature audit (Step 1), lead inventory

Repo: `Impulse-Eval/impulse-eval` (from `git remote -v`; use it wherever the spec says `<org>/<repo>`).
Base: `main` at `1fd5158`, version 0.1.0 (unpublished). Audited 2026-12-19.

Notes that apply to every track:
- The changelog lives at `docs/changelog.md` (there is no root `CHANGELOG.md`). `ROADMAP.md` is at the root.
- There is no `PROGRESS.md` on main.
- The existing voice config block is `voice_config` (with `tts` / `stt` sub-blocks and `provider`), not `voice`. Do NOT rename it: map the spec's `voice.stt` / `voice.tts` shape onto `voice_config.stt` / `voice_config.tts`.
- Existing redaction (`impulse_evals/config.py: redact()`, `runner.py: _redact_tree`, `transcriber.py: redact_tool_result`) hides known secret values and sensitive tool-argument keys. It has no PII pattern redaction (phone, email, card, ID numbers).
- Existing exit codes: 0 ok, 1 judged problem (`--fail-on`, default `high`), 2 setup broken (`docs/cli.md#exit-codes`, `docs/ci-integration.md`, `tests/test_cli_exit_codes.py`).
- `inject_events` (barge-in) are parsed and reported but never executed (`runner.py` INJECT_EVENTS_NOTE, ROADMAP "Deliberate barge-in").
- Python for tests on this PC: 3.11 `C:\Users\HP\AppData\Roaming\uv\python\cpython-3.11.16-windows-x86_64-none\python.exe`, 3.12 `C:\Users\HP\AppData\Roaming\uv\python\cpython-3.12.14-windows-x86_64-none\python.exe`, 3.14 `C:\Users\HP\AppData\Local\Python\pythoncore-3.14-64\python.exe`. `py -3.12` does NOT work; use the full paths.

| Step | Feature | Status | Evidence |
|---|---|---|---|
| 3 | Bulk dataset import (JSONL, CSV, LiveKit, Pipecat) | missing | no `dataset` command in `impulse_evals/cli.py` (commands: run, report, compare, doctor, init, generate, convert-failure, calibrate) |
| 3 | Single-call `convert-failure` | exists | `cli.py` `@_command("convert-failure")`, `impulse_evals/regression.py`; must become a thin wrapper over the new code |
| 3 | PII redaction (phone, email, card, account, OTP, national IDs, addresses) with typed placeholders | missing | `config.py redact()` only hides known secret values; `transcriber.py` hides sensitive tool-arg keys |
| 3 | `.impulse/` gitignore | partial | `.impulse/.gitignore` with `*` is written by `cli.py` (`GITIGNORE_PATH`), so `.impulse/datasets/` is already ignored; confirm and test |
| 3 | `datasets:` config block, run integration, `--sample`, source labels in report | missing | `config.py ProjectConfig` has no `datasets`; `models.Scenario` has no `source`/`call_id` |
| 3 | Replay mode with "diverged" status | missing | no such status in `models.py` / `runner.py` |
| 5 | Built-in scenario pack (spoken numbers/IDs, code-switching, noisy callers) | missing | `domains.py` holds domain defaults only; no scenario packs |
| 5 | Noise simulation (to reuse) | exists (experimental) | `impulse_evals/voice/noise.py`, `voice_config.noise`, `scenarios[i].noise` |
| 5 | Barge-in / interruptions | missing, cannot be simulated today | `inject_events` not executed (`runner.py`); ROADMAP "Deliberate barge-in"; document as planned unless an adapter can truly do it |
| 7 | `impulse doctor`: Python, config, models, agent, voice, noise | partial | `cli.py doctor_command` (`_python_row`, `_model_rows`, `_agent_rows`, `_voice_rows`, `_noise_rows`); needs plain-language fixes per check, missing-extras, audio deps, dataset validation |
| 7 | 5-minute end-to-end example | partial | `examples/sample_agent.py`, `examples/config.yaml` (dry-run in CI), `examples/free/config.yaml` (needs Ollama + local models) |
| 7 | PyPI-ready packaging | partial | `pyproject.toml` (hatchling, `requires-python >=3.11`, classifiers, Apache-2.0), `tests/test_packaging.py`; no `twine check` step, no `RELEASE-CHECKLIST.md` |
| 9 | Claude skill | partial | `skills/impulse-evals/SKILL.md`, `skills/impulse-evals/references/documentation.md`, `scripts/build_skill_reference.py`, `docs/skill.md` (manual `cp -r` install only; no `npx skills add`, no Codex path, no command-coverage test) |
| 11 | `adapter: realtime` (OpenAI Realtime / HF speech-to-speech) | missing | `config.py AgentConfig.adapter` is `Literal["generic","livekit","pipecat","custom","http"]` |
| 13 | HF models as judge/simulator via LiteLLM, doctor `HF_TOKEN` check | missing (works implicitly through LiteLLM, undocumented/untested) | `judge/litellm_judge.py`; no HF mention in `cli.py` doctor |
| 14 | HF voice (providers / endpoint / local routes), `impulse models hf`, doctor HF checks | partial | `impulse_evals/voice/local_hf.py` = local transformers TTS + faster-whisper STT (the local route: EXTEND it, don't add a second local HF provider); no hosted/endpoint route, no `models` command |
| 15 | `impulse dataset triage` / `label` | missing | n/a |
| 17 | `impulse dataset cluster`, `to-scenarios --per-cluster` | missing | n/a |
| 19 | `--junit-xml` | missing | no junit in `impulse_evals/` |
| 19 | Documented exit codes | partial | 0/1/2 in `docs/cli.md#exit-codes`; no separate infrastructure-error code |
| 21 | `--repeat N`, flaky detection | missing | ROADMAP "Repeated samples per scenario" |
| 23 | pytest plugin via entry points | partial | `impulse_evals/testing.py` (`impulse_check`, `assert_no_critical`); no `pytest11` entry point or fixture |
| 25 | GitHub composite action `action.yml` | missing | only `.github/workflows/ci.yml`; `docs/ci-integration.md` has a hand-written workflow (unverified) |
| 27 | `impulse serve` | missing | n/a |
| 29 | Detector plugin interface, SNR detector, HTTP template, Detectif | missing | highest metric ID in `impulse_evals/metrics/voice.py` is VOICE-039 (re-check the registry before assigning) |
| 31 | Docs/changelog/skill pass | n/a until the end | `docs/index.md`, `docs/cli.md`, `docs/configuration.md`, `docs/metrics.md`, `docs/faq.md` |
| 33 | Final checks, secret scan, RELEASE-CHECKLIST.md | missing | no `RELEASE-CHECKLIST.md`; CI matrix 3.11-3.14 in `.github/workflows/ci.yml` |

## Track A

Feature audit, Track A (Steps 3, 5, 15, 17)

Base: `main` at `1fd5158`. Audited 2026-12-19 in worktree `impulse-wt-a` (branch `feat/datasets`).
Repo slug: `Impulse-Eval/impulse-eval`.

| Step | Feature | Status | Evidence / plan |
|---|---|---|---|
| 3 | `impulse dataset import/list/show/to-scenarios/remove` | missing | `impulse_evals/cli.py` registers run, report, compare, doctor, init, generate, convert-failure, calibrate only |
| 3 | Impulse JSONL / CSV readers, format auto-detection, per-line validation | missing | no reader of call datasets anywhere in `impulse_evals/` |
| 3 | LiveKit / Pipecat transcript importers | missing | adapters (`adapters/livekit_adapter.py`, `adapters/pipecat_adapter.py`) talk to live agents only; no log/transcript file format is read. Formats must be confirmed from package source first |
| 3 | Single-call `convert-failure` | exists | `cli.py convert_failure_command`, `regression.py`; tests `tests/test_regression.py`. Becomes a thin wrapper over the new dataset code; its prompt, output and tests stay unchanged |
| 3 | PII pattern redaction (phone incl. spoken digits, email, card, account, OTP, national IDs, addresses) with typed consistent placeholders | missing | `config.py redact()` replaces known secret values only; `transcriber.redact_tool_result` hides sensitive tool-argument keys only |
| 3 | `.impulse/datasets/` ignored by git | exists | `reporter.ensure_impulse_dir` writes `.impulse/.gitignore` = `*` (covers `.impulse/datasets/`); add a test |
| 3 | `datasets:` config block, dataset scenarios in `impulse run`, `--sample N`, dry-run counts | missing | `config.ProjectConfig` has no `datasets`; `cli.run_command` has no `--sample` |
| 3 | `source` / `call_id` / `failure_note` on scenarios and results, report label and filter | missing | `models.Scenario` / `ScenarioResult` have no such fields; `reporter.py` has no source column |
| 3 | Replay mode with a `diverged` outcome that never counts as a failure | missing | no such status in `models.py`, `runner.py`, `compare.py`, `testing.py`, `cli.fail_on_reasons` |
| 3 | Generator receives dataset scenarios as context (no duplicates) | missing | `generator.build_generation_prompt` takes only the system prompt |
| 3 | Docs page `docs/production-datasets.md` | missing | n/a |
| 5 | Built-in scenario pack (spoken numbers/IDs, code-switching Hinglish + Spanglish, noisy callers) | missing | `domains.py` holds domain defaults only; `Scenario.code_switching` exists |
| 5 | Noise simulation to reuse | exists (experimental) | `voice/noise.py`, `voice_config.noise`, `Scenario.noise` |
| 5 | Barge-in / interruptions | cannot be simulated | `runner.py INJECT_EVENTS_NOTE`: `inject_events` are never executed; no adapter sends caller audio while the agent speaks. Document as planned, skip |
| 15 | `impulse dataset triage` / `label` / accept above threshold, cost estimate, `--sample` | missing | n/a |
| 15 | Call-answer (voicemail / IVR / no answer) exclusion hook | missing | Detectif Noesis belongs to Track D; Track A adds a `CallAnswerClassifier` protocol only |
| 17 | `impulse dataset cluster`, clusters in `dataset show` and the run report, `to-scenarios --per-cluster N` | missing | n/a |

## Track B

Feature audit, Track B (Steps 11, 13, 14)

Worktree `impulse-wt-b`, branch `feat/realtime-hf`, base `main` at `1fd5158`. Audited 2026-12-20.
Lead audit: `../impulse-build/FEATURE-AUDIT.md`.

#### Inventory

| Step | Feature | Status at start | Evidence |
|---|---|---|---|
| 11 | `agent.adapter: realtime` (OpenAI Realtime protocol over WebSocket) | missing | `impulse_evals/config.py` `AgentConfig.adapter` is `Literal["generic","livekit","pipecat","custom","http"]`; no realtime module under `impulse_evals/adapters/` |
| 11 | `impulse-evals[realtime]` extra | missing | `pyproject.toml` extras: livekit, pipecat, voice, local, light, dev. `websockets` is already a base dependency (used by the Pipecat websocket mode) |
| 11 | Partial turn kept on timeout | exists for Pipecat / LiveKit (pattern to reuse) | `adapters/pipecat_adapter.py` `PipecatTurnTimeout(PipecatError, AgentTurnError)`; `adapters/base.py` `AgentTurnError.reply`; `tests/test_pipecat_turn_timeout.py` |
| 11 | Example config for HF speech-to-speech | missing | `examples/` has custom_adapter, free, http, pipecat, talk2neo |
| 13 | HF models as judge / simulator through LiteLLM | partial: works implicitly (LiteLLM routes `huggingface/...`), undocumented and untested | `judge/litellm_judge.py` passes any model string to LiteLLM; `config.key_name_for_model` asks LiteLLM for the key name (no HF-specific code) |
| 13 | `impulse doctor` checks `HF_TOKEN` for HF models | partial | `cli.py _model_rows` resolves the key LiteLLM names for the model and pings; nothing HF-specific (Hub existence, gating, token permission) |
| 13 | Honest docs on weak judges | partial | `judge/litellm_judge.py small_judge_warning`; `docs/calibration.md`; nothing HF-specific |
| 14 | Local HF voice route (transformers TTS, faster-whisper STT) | exists (extend it) | `impulse_evals/voice/local_hf.py` (`LocalHFTTS`, `LocalHFSTT`), extra `[local]` = faster-whisper, transformers, soundfile |
| 14 | Hosted HF voice (Inference Providers) | missing | no `huggingface_hub` use anywhere in `impulse_evals/` |
| 14 | Inference Endpoints voice | missing (indirectly possible) | `voice/openai_compatible.py` can call any OpenAI-style `/audio/*` server, but not the `InferenceClient` endpoint shape |
| 14 | `voice_config.{stt,tts}.provider: huggingface` with `route`, `hf_provider`, `endpoint_url` | missing | `config.VOICE_PROVIDERS = ("local_hf","local_light","openai_compatible","impulse_hosted","litellm")`; `TTSConfig` / `STTConfig` have no route keys |
| 14 | `impulse models hf` | missing | no `models` command in `cli.py` |
| 14 | Doctor HF checks (exists, task, route, token, gated, RAM, languages) | missing | `cli.py _voice_rows` covers the existing providers only |
| 14 | Dry-run estimate of hosted HF calls; download size + `HF_HOME` notice | missing | `cli.py run_command` dry run prints the summary only |
| 14 | Report shows model and route per role | partial | `RunResult.judge_model`, `tts_provider`, `stt_provider` (provider name only, no model or route) |
| 14 | Judge treats transcripts as STT output | exists (keep) | `judge/prompts.py` / `litellm_judge.py` (voice transcripts are labelled as speech-to-text output) |

#### Third-party formats confirmed (docs win over the spec)

OpenAI Realtime API (GA), read 2026-12-20:
- Client events: https://developers.openai.com/api/reference/resources/realtime/client-events
  - `session.update` with `session.type: "realtime"`, `audio.input.format` / `audio.output.format` = `{type: "audio/pcm", rate: 24000}` (PCM16 mono, 24 kHz is the only PCM rate OpenAI accepts), `audio.input.turn_detection` (`server_vad`, `semantic_vad`, or `null`), `audio.output.voice`, `instructions`, `tools`, `output_modalities`.
  - `input_audio_buffer.append` (`audio`: base64, max 15 MiB per event, no ack), `input_audio_buffer.commit` (not needed with server VAD), `conversation.item.create` (user message `input_text`; `function_call_output` with `call_id` + `output`), `response.create`, `response.cancel`.
- Server events: https://developers.openai.com/api/reference/resources/realtime/server-events
  - `session.created`, `session.updated`, `error` (`error.type`, `code`, `message`), `input_audio_buffer.speech_started` / `speech_stopped` / `committed`, `conversation.item.input_audio_transcription.completed` (`transcript`), `response.output_audio.delta` (`delta` base64), `response.output_audio.done`, `response.output_audio_transcript.delta` / `.done` (`transcript`), `response.output_text.delta` / `.done` (`text`), `response.function_call_arguments.done` (`call_id`, `name`, `arguments` JSON string), `response.done` (`response.status`: `completed`, `cancelled`, `failed`, `incomplete`; `status_details.reason`, `status_details.error`).
- Connection: https://developers.openai.com/api/docs/guides/realtime-websocket : `wss://api.openai.com/v1/realtime?model=<model>`, header `Authorization: Bearer <key>`. The guide does not mention an `OpenAI-Beta` header for GA, so Impulse sends none.

Hugging Face speech-to-speech (https://github.com/huggingface/speech-to-speech, README and `src/speech_to_speech/api/openai_realtime/README.md`, `service.py`, `handlers/audio.py`, `scripts/synthetic_conversation_realtime_client.py`, main branch read 2026-12-20):
- Install `pip install speech-to-speech`; `speech-to-speech serve` starts the server (binds `127.0.0.1` by default; `--host 0.0.0.0` to expose it); endpoint `ws://127.0.0.1:8765/v1/realtime` (the spec's `localhost:8765` is the same server). `--mode realtime` is deprecated (maps to `serve`). Defaults: STT Parakeet TDT (`--stt`), TTS Qwen3-TTS (`--tts`), LLM `--llm_backend` (transformers / mlx-lm locally, or `responses-api` / `chat-completions` with `--responses_api_base_url`, `--responses_api_api_key`, `--model_name`).
- No authentication on the WebSocket (the server's own docs say so); Impulse sends a Bearer header only when `api_key_env` is set.
- Client events accepted (`service.py _EVENT_TYPE_TO_MODEL`): `input_audio_buffer.append`, `input_audio_buffer.commit`, `output_audio_buffer.clear`, `session.update`, `conversation.item.create` / `.delete` / `.truncate` / `.retrieve`, `response.create`, `response.cancel`.
- Server events: `session.created`, `session.updated`, `error`, `input_audio_buffer.speech_started` / `speech_stopped` / `committed`, `conversation.item.input_audio_transcription.delta` / `.completed`, `response.created`, `response.output_audio.delta` / `.done`, `response.output_audio_transcript.delta` / `.done`, `response.function_call_arguments.done`, `response.done`.
- Audio: base64 PCM16 mono. Input rate = `session.audio.input.format.rate`, default 16000 (pipeline rate `PIPELINE_SAMPLE_RATE = 16000`; other rates are resampled). Output rate = `session.audio.output.format.rate`, default 16000. Impulse therefore always sends `session.update` with both formats set to the configured `sample_rate` (default 24000, which OpenAI requires and HF resamples).
- Turn detection: server VAD (plus a "smart turn" model) ends the user turn; the reference client streams the audio then trailing silence and waits for `response.done`. `conversation.item.create` with `input_text` does not trigger generation; `response.create` does.
- Tools: declared by the client in `session.update` (`tools`); calls arrive as `response.function_call_arguments.done`; the client answers with `conversation.item.create` `function_call_output` and then `response.create`. A call without an output is shown to the model as "still running", so Impulse always answers every call.
- The server states it implements "a tested core subset, not a claim of full OpenAI Realtime API equivalence". WebRTC (`POST /v1/realtime/calls`) is out of scope.

Hugging Face Inference Providers and Hub API:
- https://huggingface.co/docs/inference-providers/index : fine-grained token with "Make calls to Inference Providers"; OpenAI-compatible router `https://router.huggingface.co/v1`; suffixes `:fastest`, `:cheapest`, `:<provider>`; pay-as-you-go with monthly included credits for PRO / Team / Enterprise.
- https://huggingface.co/docs/inference-providers/routing : speech endpoints `POST https://router.huggingface.co/v1/audio/transcriptions` and `/v1/audio/speech`; provider suffix pinning works for speech; `:fastest` / `:cheapest` only for language models.
- https://huggingface.co/docs/inference-providers/hub-api : `GET https://huggingface.co/api/models?inference_provider=<name|all>&pipeline_tag=<tag>`; `GET https://huggingface.co/api/models/<id>?expand[]=inferenceProviderMapping` returns `{provider: {status: live|staging|error, providerId, task, isModelAuthor}}`; `expand[]=inference` returns `"warm"` or nothing.
- https://huggingface.co/docs/huggingface_hub/guides/inference : `InferenceClient(provider=..., model=..., api_key|token=..., timeout=..., bill_to=...)`; `provider="auto"` picks the first provider by the user's order in https://hf.co/settings/inference-providers; a URL as `model` targets an Inference Endpoint (URL and provider are mutually exclusive); `InferenceTimeoutError` on timeout. Method signatures were read from the installed `huggingface_hub` source (see PROGRESS-b.md).
- LiteLLM, https://docs.litellm.ai/docs/providers/huggingface : `huggingface/<provider>/<org>/<model>` (provider optional), token from `HF_TOKEN`; dedicated endpoints with `model: huggingface/tgi` plus `api_base: https://<endpoint>.endpoints.huggingface.cloud/v1/`.

Read from installed sources (venv, 2026-12-20):
- `huggingface_hub` 2.8.0 `inference/_client.py`: `InferenceClient(model=None, *, provider=None, token=None,
  timeout=None, headers=None, cookies=None, bill_to=None, base_url=None, api_key=None)`;
  `automatic_speech_recognition(audio, *, model=None, extra_body=None) -> AutomaticSpeechRecognitionOutput`
  (`.text`, `.chunks`); `text_to_speech(text, *, model=None, ..., extra_body=None) -> bytes`. Errors:
  `InferenceTimeoutError`, `HfHubHTTPError`. `hf_api.InferenceProviderMapping` (provider, providerId,
  status `live|staging|error`, task). `huggingface_hub` is installed with LiteLLM (a LiteLLM requirement).
- LiteLLM 1.114.2: `litellm/main.py` Hugging Face chat key = `api_key or litellm.huggingface_key or
  HF_TOKEN or HUGGINGFACE_API_KEY`; `validate_environment` names `HUGGINGFACE_API_KEY` only, which made
  Impulse ask for the wrong variable (fixed in Step 13). `llms/huggingface/chat/transformation.py`: router
  `https://router.huggingface.co/v1/chat/completions`, provider routes, and a Hub provider-mapping lookup.

Not confirmed (built against our own documented format, TODO in code, ROADMAP entry in `changes/b.md`):
- Whether the HF speech-to-speech server honours `audio.output.voice` for Qwen3-TTS presets (the README lists voice in `session.update` but not the accepted names). Impulse passes `voice` through unchanged when set.

## Track C

Feature audit, Track C (QA / SDET workflows: steps 19, 21, 23, 25)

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

## Track D

!-- SPDX-License-Identifier: Apache-2.0 -->
### Feature audit, Track D (Steps 27, 29)

Worktree `impulse-wt-d`, branch `feat/api-detectors`, based on `integration` at `4dcdac8` (Tracks A, B and C merged). Audited 2026-12-20. Repo slug: `Impulse-Eval/impulse-eval`.

#### Inventory

| Step | Feature | Status at start | Evidence |
|---|---|---|---|
| 27 | `impulse serve` command | missing | `impulse_evals/cli.py` registers run, report, compare, doctor, init, generate, convert-failure, calibrate, dataset, scenario-pack, models; no `serve` |
| 27 | `impulse-evals[server]` extra (FastAPI, uvicorn) | missing | `pyproject.toml` extras: livekit, pipecat, voice, local, light, dev, realtime, hf-local |
| 27 | Run code path to reuse | exists | `cli.run_command` (exit codes 0 pass / 1 judged failure / 2 config error / 3 no verdict, `gate.py`), writes `.impulse/runs/<run_id>/run.json` and `report.html` (`reporter.write_run_files`) |
| 27 | Dataset import + PII redaction to reuse for uploads | exists | `datasets/store.py import_dataset` (redaction with `pii.PiiRedactor`, secrets first), `datasets/formats.py read_dataset` / `FORMATS` |
| 27 | Key redaction to reuse | exists | `config.redact`, `config.secret_values` (standard names, `*_API_KEY` wildcard), `cli._redact` |
| 29a | Detector plugin interface | missing | no `detector` anywhere in `impulse_evals/` |
| 29a | Local SNR / noise detector | missing (noise *simulation* exists) | `voice/noise.py` mixes noise at a target SNR; nothing measures SNR of recorded audio |
| 29a | HTTP detector template | missing | n/a |
| 29a | Metric IDs | highest is VOICE-039 | `metrics/base.py KNOWN_METRIC_IDS` (UNIV-001..025, VOICE-001..015, 027..039, CHAT-001..005; odd only). Gaps VOICE-017..025 and VOICE-033 are referenced nowhere but are not reused. New IDs: VOICE-041, 043, 045, 047 |
| 29a | Per-scenario audio to analyse | exists (voice mode only) | `runner._VoiceSession`: `Turn.audio_path` per turn (`audio/<stem>_<n>_user.wav` / `_agent.wav`), `CallTranscript.recording_path` (stereo: caller left, agent right) |
| 29a | Report-only results in report and run.json | exists (pattern) | `MetricResult.informational` is shown with an "informational" badge (`reporter.py`) and never counted (`models.compute_passed`, `gate._poor`) |
| 29b | Detectif deepfake (Aletheia) provider | missing | n/a |
| 29b | Detectif call-answer (Noesis) provider | missing | n/a |
| 29b | Call-answer hook in dataset triage | exists (Track A) | `datasets/call_answer.py` (`CallAnswerClassifier`, `configure_call_answer_classifier`, `classify_safely`, labels human / voicemail / ivr / no_answer / unknown); `cli_datasets.triage_command` uses `configured_call_answer_classifier()`; nothing configures one |
| 29b | Dry-run estimates hook | exists | `cli._finish_run` (`hf.report.dry_run_lines`, Track B) and `cli_datasets.print_dry_run_estimate` (Track A) |
| 29b | Scenario packs to extend | exists (Track A) | `scenario_packs/__init__.py PACK_FILES`, YAML per pack |
| 29b | Doctor | owned by Track S now | do not edit `doctor_command`; expose check functions instead |

#### Third-party formats confirmed (live docs win over the spec)

Read 2026-12-20 from https://platform.detectif.ai/docs/ (HTML), https://platform.detectif.ai/docs/deepfake-detection.md and https://platform.detectif.ai/docs/noesis.md (the WebFetch tool could not connect; the pages were downloaded with PowerShell `Invoke-WebRequest`).

Shared (https://platform.detectif.ai/docs/, "Requests per account", "Stored audio", "Errors"):
- Auth `Authorization: Bearer <key>`; a key in a URL (`?api_key=`) is refused with `400 api_key_in_url`.
- Limits per account, all APIs together: before buying credits 10 checks a minute, 3 checks at the same time, 3 Noesis calls at once; after buying credits 60 / 10 / 10. "Checks a minute counts every check from REST, MCP and the dashboard, and every Noesis call or recording started." Over a limit: `429` with `Retry-After`; `503` busy also carries `Retry-After`; retry with the same `Idempotency-Key`.
- Error body: `{"error": {"type", "code", "message", "param"}, "request_id"}`; use `error.code`.
- `Idempotency-Key` (1-128 characters, 24 h): a retry returns the stored result, not billed again (`idempotent_replay: true`).

Deepfake / Aletheia (https://platform.detectif.ai/docs/deepfake-detection.md):
- `POST https://platform.detectif.ai/v1/deepfake/detect`, multipart field `file`, form field `store_audio` (default **true**; Impulse sends `false`).
- Formats: WAV, MP3, FLAC, OGG/Opus, WebM, M4A/AAC, AIFF; at most 100 MB; up to 300 s (`422 audio_too_long`); at least 2 s of speech (`422 insufficient_speech`, not charged); 10 s+ of speech gives far fewer false alarms (4.2% vs 0.45% false "fake" on the first 4 vs 10 s).
- Response: `result.verdict` `real` | `fake` (`not_sure` is listed for old clients and "never returned"; Impulse treats it, or any other value, as detector unavailable), `result.score` 0-1 (higher = more likely AI), `result.duration_seconds`, `result.scored_seconds`, optional `result.segments`, `operation_id`, `request_id`, `model.name` / `model.version`, `credits`, `idempotent_replay`.
- Differs from the spec: also accepts AIFF; 408 upload timeout (whole file within 120 s); 502 / 504 failures (no credits used).
- Retention: an uploaded file is stored 30 days unless `store_audio=false` (then the audio is discarded after the check; the result is kept 30 days).

Call answer / Noesis (https://platform.detectif.ai/docs/noesis.md):
- `POST https://api.noesis.detectif.ai/v1/detect/file`, multipart field `file`; form fields `call_id` (<= 200 characters), `language` (`en` / `hi`, optional), `remote_channel` (0 / 1, stereo), `transcripts` (default true; Impulse sends `false`), `record` (default **true**; Impulse sends `false`).
- WAV only: 8/16/24/32-bit PCM, 32/64-bit float, G.711 mu-law / A-law; any sample rate; mono or stereo; 1 s to 15 min; at most 50 MB. Only the first minute is analysed and billed.
- The `200` response sends a newline about every 5 s, then one JSON object: `{"type": "result", "session_id", "call_id", "file", "first", "final", "timeline": [{"seq", "t", "label", "category", "confidence", "previous_label", "change", "reason"?}], "transcript"?, "usage"?, "operation_id", "billed_seconds", "credits"?, "idempotent_replay"}` or `{"type": "error", "code", "error", "status"}`. `first` / `final` are `null` when no speech was heard. Set a total timeout of at least 2 minutes.
- Labels (differs from the spec): `human`, `ivr`, `hold`, `ai_agent`, `call_screener`, `voicemail`, `announcement` (busy / invalid number / switched off), `unknown`; categories `human` / `machine` / `unknown`. There is no `unavailable` or `machine` label in the live docs; Impulse still maps them if they appear.
- Errors: 400, 401, 402, 403, 408, 409 (same key still running), 413, 415 (not WAV), 422 (`audio_too_short`, `audio_too_long`, `idempotency_key_reuse`), 429 (`concurrency_limited`, `rate_limited`, `Retry-After`), 500, 503.
- Retention: recorded (audio and transcript) for 30 days unless `record=false`; the answers stay in the session.

Not used: Noesis WebSocket stream (`wss://api.noesis.detectif.ai/v1/detect/stream`, close code 4429), the deepfake live stream, MCP, Eidos (out of scope). Impulse only uploads finished recordings over REST.

#### Plan (additive)

- `impulse_evals/server/` (new): FastAPI app, job manager (subprocess `python -m impulse_evals run`, the same code path and exit codes as `impulse run`), auth, size limits; `impulse serve` registered from `impulse_evals/cli_serve.py`.
- `impulse_evals/detectors/` (new): interface, config models, SNR and HTTP detectors, Detectif clients, run hook, Noesis call-answer classifier, notice, dry-run estimate, doctor check functions.
- Shared files, small and grouped with a "Track D" comment: `pyproject.toml` (`server` extra), `config.py` (`detectors:` block, two key names for redaction), `metrics/base.py` (four IDs), `runner.py` (one call after evaluation), `cli.py` (registration, dry-run lines), `cli_datasets.py` (triage uses the configured detector), `scenario_packs/__init__.py` (two packs).

## Track S

!-- SPDX-License-Identifier: Apache-2.0 -->
### Feature audit, Track S (Step 7: easier setup)

Worktree `impulse-wt-s`, branch `feat/setup`, based on `integration` at `4dcdac8` (Tracks A, B and C
merged). Audited 2026-12-20. Repo slug: `Impulse-Eval/impulse-eval`.

| Step | Feature | Status at start | Evidence |
|---|---|---|---|
| 7 | Doctor: unsupported Python | exists (no fix text) | `cli.py _python_row` (FAIL below 3.11); nothing for a Python newer than the tested 3.14 |
| 7 | Doctor: missing keys | exists (no fix text) | `cli.py _model_rows` (ConfigError "X is not set ..."), `_key_row` (LiveKit, HTTP, Realtime keys) |
| 7 | Doctor: invalid keys | partial | only through the 5-token ping (`_Pinger`): a rejected key is a FAIL with the provider's text; no offline check for keys pasted with quotes, spaces or line breaks, or a left-in placeholder |
| 7 | Doctor: missing optional extras | partial | `livekit extra` row, `pipecat.evals` row (eval mode), `local_hf` / `local_light` ConfigError texts in the voice rows, Track B `[hf-local]` rows (`hf/doctor.py`); nothing for the `realtime` extra (websockets >= 13) |
| 7 | Doctor: audio dependencies | missing | pydub / ffmpeg (needed for non-WAV audio, `voice/audio_utils.ensure_wav`) never checked; `audioop` is gone from Python 3.13+ (the `voice` extra adds `audioop-lts`) |
| 7 | Doctor: unreachable agent URL | partial | HTTP (TCP connect, `_http_rows`), Pipecat and Realtime (handshakes); LiveKit says "not checked by impulse doctor" |
| 7 | Doctor: dataset files that fail validation | missing | no `datasets` rows; Track A offers `impulse_evals.datasets.formats.validate_dataset_file` (changes/a.md, Needs from other tracks) |
| 7 | Doctor: a plain-language fix for each check | missing | rows carry the error only; some texts include a command (`pip install ...`), most do not say what to do |
| 7 | 5-minute example agent + config | partial | `examples/config.yaml` + `examples/sample_agent.py` is an echo agent (dry run only: a real run grades an echo, which fails most checks); `examples/free/config.yaml` needs Ollama and local speech models (voice, slow, not verified) |
| 7 | PyPI metadata (urls, readme, classifiers, keywords, requires-python) | partial | `pyproject.toml`: readme, requires-python `>=3.11`, classifiers, keywords, licence; no `[project.urls]`, no `authors`, no OS / licence-family / topic classifiers |
| 7 | Extras from Tracks A-C declared | exists, to check | `realtime`, `hf-local`, `[project.entry-points.pytest11]` in `pyproject.toml` |
| 7 | sdist / wheel contents | partial | sdist excludes the old planning files and `.github/`; not the new `PROGRESS-*.md`, `FEATURE-AUDIT*.md`, `changes/`, `RELEASE-CHECKLIST.md`, `action.yml` question open; `tests/test_packaging.py` checks the old list |
| 7 | `twine check` / clean `python -m build` | missing | never run; README uses relative links (render as broken links on PyPI) |
| 7 | `RELEASE-CHECKLIST.md` | missing | n/a |
| 7 | Fresh-venv walkthrough of the README quick start | missing | not recorded anywhere |

Not in scope for Track S (Track D builds them now): doctor checks for `impulse serve` and the detectors.
