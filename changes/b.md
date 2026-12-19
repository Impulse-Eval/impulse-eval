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
```

## ROADMAP

- Realtime adapter: WebRTC transport (`POST /v1/realtime/calls`); deliberate barge-in over Realtime
  (`input_audio_buffer.speech_started` while the agent speaks); a documented list of the voice names the
  Hugging Face speech-to-speech TTS engines accept (today `agent.realtime.voice` is passed through
  unchanged, TODO in `impulse_evals/adapters/realtime_adapter.py`).

## README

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

## metrics

No metric changes.

## FAQ

```markdown
### Can Impulse test the Hugging Face speech-to-speech pipeline?
Yes, with `agent.adapter: realtime` pointed at `ws://localhost:8765/v1/realtime` (`speech-to-speech serve`).
The pipeline is the agent under test; its language model is your choice. See docs/realtime-adapter.md.
```

## SKILL.md

Add to the adapter list:

```markdown
- `realtime`: OpenAI Realtime protocol over WebSocket (Hugging Face `speech-to-speech serve` at
  `ws://localhost:8765/v1/realtime`, or OpenAI). Config `agent.realtime.url`; run with `--concurrency 1`
  for the Hugging Face server. Tool results come from `agent.realtime.tool_outputs`.
```

## Needs from other tracks

- None for Step 11.

## Questions for the user

- None yet.
