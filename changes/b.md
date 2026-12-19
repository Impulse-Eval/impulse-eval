<!-- SPDX-License-Identifier: Apache-2.0 -->
# Track B: shared-docs text (Steps 11, 13, 14)

Ready-to-paste text for the shared files this track must not edit. New pages owned by this track:
`docs/realtime-adapter.md`, `docs/hugging-face.md`. New examples: `examples/realtime_hf/`.

## CHANGELOG

Under `## Unreleased` in `docs/changelog.md`:

```markdown
### Added
- `agent.adapter: realtime`: test any voice agent that speaks the OpenAI Realtime protocol over WebSocket,
  including the Hugging Face speech-to-speech pipeline (`speech-to-speech serve`,
  `ws://localhost:8765/v1/realtime`) and OpenAI's Realtime API. Streams the caller's audio as PCM16,
  measures latency to the first audio, records the agent's transcript, audio and tool calls (Impulse
  answers every call from `agent.realtime.tool_outputs`), and keeps the partial turn on a timeout.
  New extra `impulse-evals[realtime]`. See docs/realtime-adapter.md.
- `examples/realtime_hf/config.yaml`: the Hugging Face pipeline with a local judge and simulator
  (untested end to end).
- Hugging Face models as judge and simulator through LiteLLM (`huggingface/<provider>/<org>/<model>`,
  dedicated endpoints with `huggingface/tgi` + `api_base`, or the router at
  `https://router.huggingface.co/v1`). Bring your own token: `HF_TOKEN`. See docs/hugging-face.md.

### Fixed
- A `huggingface/...` judge or simulator required `HUGGINGFACE_API_KEY`, although LiteLLM and Hugging Face
  use `HF_TOKEN`; Impulse now asks for `HF_TOKEN` (override with the role's `api_key_env`), and redacts it.
```

## ROADMAP

- Realtime adapter: WebRTC transport (`POST /v1/realtime/calls`); deliberate barge-in over Realtime
  (`input_audio_buffer.speech_started` while the agent speaks); a documented list of the voice names the
  Hugging Face speech-to-speech TTS engines accept (today `agent.realtime.voice` is passed through
  unchanged, TODO in `impulse_evals/adapters/realtime_adapter.py`).

## README

In the models / "bring your own key" paragraph:

```markdown
Hugging Face models work too (judge, simulator, and the caller's voice), with your own `HF_TOKEN`:
see [docs/hugging-face.md](docs/hugging-face.md).
```

In the adapters / "Works with" list:

```markdown
- **Any OpenAI Realtime-compatible voice agent** (`adapter: realtime`), including the Hugging Face
  speech-to-speech pipeline. See [docs/realtime-adapter.md](docs/realtime-adapter.md).
```

## docs index

Add to the navigation of `docs/index.md` (and the `<!-- docs-nav -->` footer if the lead keeps one), after
"Adapters":

```markdown
- [Realtime adapter](realtime-adapter.md): OpenAI Realtime protocol agents, including Hugging Face speech-to-speech.
- [Hugging Face models](hugging-face.md): Hugging Face models for every role (judge, simulator, caller voice, transcription).
```

One-line pointer for `docs/adapters.md` (in its list of adapters):

```markdown
- `realtime`: any OpenAI Realtime-compatible WebSocket server (Hugging Face speech-to-speech, OpenAI). See [Realtime adapter](realtime-adapter.md).
```

## CLI reference

No new command in Step 11. In `docs/cli.md`, `impulse doctor` section, add:

```markdown
- `adapter: realtime`: connects to `agent.realtime.url`, waits for `session.created`, sends
  `session.update` and waits for `session.updated`, then closes (no turn is sent). Also checks the
  `agent.realtime.api_key_env` variable when one is named.
```

## configuration

Add to `docs/configuration.md` under `agent`:

```markdown
- `agent.adapter` also accepts `realtime`.
- `agent.realtime` (used only when `adapter: realtime`; ignored otherwise):
  `url` (required, `ws://` or `wss://`), `model` (added as `?model=` when the URL has none), `voice`,
  `api_key_env` (sent as `Authorization: Bearer <value>`), `turn_timeout_s` (default:
  `voice_config.timeout_s`, else 30), `sample_rate` (8000..48000, default 24000), `turn_detection`
  (`server_vad` default, or `manual`), `chunk_ms` (10..1000, default 20), `realtime_pacing` (default
  true), `trailing_silence_ms` (default 800), `handshake_timeout_s` (default 10), `send_instructions`
  (default true), `tools` (Realtime function definitions, each with a `name`), `tool_outputs` (tool name
  to result), `max_tool_rounds` (default 5, at least 1). Full table: docs/realtime-adapter.md.
```

In `docs/configuration.md`, keys section (Step 13):

```markdown
- A `huggingface/...` model string (judge or simulator) reads its key from `HF_TOKEN` (environment, then
  `[keys]` in `.impulse/config.toml`). Set the role's `api_key_env` to use another variable.
```

## metrics

No metric changes.

## FAQ

```markdown
### Can Impulse test the Hugging Face speech-to-speech pipeline?
Yes, with `agent.adapter: realtime` pointed at `ws://localhost:8765/v1/realtime` (`speech-to-speech serve`).
The pipeline is the agent under test; its language model is your choice. See docs/realtime-adapter.md.
```

```markdown
### Can I use Hugging Face models as the judge?
Yes: `huggingface/<provider>/<org>/<model>` through LiteLLM, with your own `HF_TOKEN`. Small or local
judges are weaker and can give false passes or failures; use a strong judge for release gates and
calibrate a small one first. See docs/hugging-face.md.
```

## SKILL.md

Add to the adapter list:

```markdown
- `realtime`: OpenAI Realtime protocol over WebSocket (Hugging Face `speech-to-speech serve` at
  `ws://localhost:8765/v1/realtime`, or OpenAI). Config `agent.realtime.url`; run with `--concurrency 1`
  for the Hugging Face server. Tool results come from `agent.realtime.tool_outputs`.
```

Hugging Face (Step 13):

```markdown
- Hugging Face judge / simulator: `huggingface/<provider>/<org>/<model>` (LiteLLM), key `HF_TOKEN`.
  Never invent a token; ask the user to set `HF_TOKEN`. Recommend a strong judge for release gates.
```

## Needs from other tracks

- None for Step 11.

## Questions for the user

- The lead's brief says the judge "already treats transcripts as STT output". It does not say so in
  its prompt: `judge/prompts.py` (marked "copied word for word from the spec; do not edit") shows the
  transcript without saying the agent's words in voice mode may be speech-to-text output. Track B did
  not change the judge prompt (it would change calibrated behaviour). Proposal, for a maintainer
  decision: an additive note, like `TOOL_CALL_NOTE`, added only in voice runs: "In voice runs the AGENT
  lines may be speech-to-text output: a misheard word is not an agent error unless the meaning
  changed." Until then, the docs recommend a strong STT model for release gates and point at the
  VOICE-011 round-trip check.
- `PROVIDER_KEY_NAMES["huggingface"] = "HF_TOKEN"` changes the key Impulse asks for with a
  `huggingface/...` model from `HUGGINGFACE_API_KEY` (LiteLLM's table) to `HF_TOKEN` (what LiteLLM's
  chat path reads first and Hugging Face documents). A user who set only `HUGGINGFACE_API_KEY` now needs
  `api_key_env: HUGGINGFACE_API_KEY`. Keep this, or accept either variable?
