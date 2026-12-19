# Feature audit, Track B (Steps 11, 13, 14)

Worktree `impulse-wt-b`, branch `feat/realtime-hf`, base `main` at `1fd5158`. Audited 2026-12-20.
Lead audit: `../impulse-build/FEATURE-AUDIT.md`.

## Inventory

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

## Third-party formats confirmed (docs win over the spec)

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
