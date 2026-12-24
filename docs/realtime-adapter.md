<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Realtime adapter (OpenAI Realtime protocol, Hugging Face speech-to-speech)

The `realtime` adapter tests any voice agent that speaks the OpenAI Realtime protocol over WebSocket, such as the Hugging Face speech-to-speech pipeline or OpenAI's own Realtime API.

## Quick version

- **What it is.** Impulse connects to your running Realtime server as a client, plays the simulated caller into it, and records what the agent says, its audio, its latency and its tool calls. The server is the agent under test: Impulse does not choose or install its models.
- **Install:** `pip install "impulse-evals[realtime]"`.
- **Start the agent.** For the Hugging Face pipeline, in its own environment:

```bash
pip install speech-to-speech
speech-to-speech serve
```

  It listens on `ws://127.0.0.1:8765/v1/realtime` (`localhost` works too). Point its language model at any OpenAI-compatible server with its own flags (`--llm_backend`, `--responses_api_base_url`, `--model_name`); see the speech-to-speech README.
- **Configure Impulse:**

```yaml
agent:
  type: voice
  adapter: realtime
  system_prompt: system_prompt.txt
  realtime:
    url: "ws://localhost:8765/v1/realtime"
```

- **Check and run:** `impulse doctor config.yaml`, then `impulse run config.yaml --concurrency 1`.
- **What success looks like.** `impulse doctor` shows `PASS realtime handshake: session.created and session.updated received from ws://localhost:8765/v1/realtime`. A run shows the agent's replies in the report, with its audio when `voice_config` is set.
- **Example:** [`examples/realtime_hf/config.yaml`](../examples/realtime_hf/config.yaml): the Hugging Face pipeline with a local judge and simulator. That full combination is **untested end to end**; each part is tested on its own (the adapter against a scripted local Realtime server).

## Details

### Settings (`agent.realtime`)

| Key | Default | Meaning |
|---|---|---|
| `url` | required | `ws://` or `wss://` address of the Realtime endpoint. |
| `model` | `null` | Added to the URL as `?model=` when the URL has none (OpenAI needs it; the Hugging Face server ignores it). |
| `voice` | `null` | `session.audio.output.voice`; `null` keeps the server's default voice. |
| `api_key_env` | `null` | Name of an environment variable (or a `[keys]` entry in `.impulse/config.toml`) sent as `Authorization: Bearer <value>`. The Hugging Face server has no authentication; OpenAI needs one. |
| `turn_timeout_s` | `null` | Seconds one agent turn may take; `null` uses `voice_config.timeout_s`, else 30 s. |
| `sample_rate` | `24000` | PCM16 mono rate in both directions. OpenAI accepts 24000 only; the Hugging Face server resamples any rate to its 16 kHz pipeline. |
| `turn_detection` | `server_vad` | `server_vad`: Impulse sends the caller's audio and then `trailing_silence_ms` of silence, and the server's voice activity detection ends the turn. `manual`: Impulse turns the server's detection off and sends `input_audio_buffer.commit` and `response.create` itself. |
| `trailing_silence_ms` | `800` | `server_vad` only. Raise it if the server answers before the caller finished, or never answers. |
| `chunk_ms`, `realtime_pacing` | `20`, `true` | Audio is sent in chunks of this length, paced in real time. |
| `handshake_timeout_s` | `10` | Time allowed for `session.created` and `session.updated`. |
| `send_instructions` | `true` | Sends `agent.system_prompt` as the session instructions. Set it to `false` when the server already holds the agent's instructions. Either way the judge grades against `agent.system_prompt`. |
| `tools` | `[]` | Function definitions (Realtime format: `name`, `description`, `parameters`) declared to the server in `session.update`. |
| `tool_outputs` | `{}` | Tool name to the result Impulse returns when the agent calls that tool. |
| `max_tool_rounds` | `5` | Tool call, output and follow-up response rounds allowed in one turn. |

### How a conversation maps onto the protocol

- **Session.** One WebSocket connection per scenario. Impulse waits for `session.created`, sends `session.update` (PCM16 at `sample_rate` in both directions, the voice, the instructions and tools), and waits for `session.updated`.
- **Voice turns** (when `voice_config` is set): the caller's audio goes out as `input_audio_buffer.append` chunks. Latency runs from the end of the caller's speech to the first `response.output_audio.delta`. What the server says it heard (`conversation.item.input_audio_transcription.completed`) is kept as the turn's `heard_text`.
- **Text turns** (no `voice_config`): a user `input_text` message (`conversation.item.create`) followed by `response.create`.
- **Outbound calls:** the opener is a `response.create`, so the agent speaks first.
- **Reply text** is the agent's own transcript (`response.output_audio_transcript.*`, or `response.output_text.*`). In voice mode Impulse's speech-to-text (STT) also transcribes the agent's audio for the voice metrics.
- **End of turn** is `response.done`. A response that calls tools does not end the turn: Impulse answers every call with a `function_call_output` (from `tool_outputs`, or an error output plus a run warning when none is configured, so the agent is never left waiting on a call) and asks for the follow-up response. "Speak, call a tool, speak again" is one turn.

### Timeouts and errors never become verdicts

- A turn that runs past `turn_timeout_s` keeps what the agent produced so far (text, tool calls, audio) as a partial turn and ends the scenario with an error, the same rule as the Pipecat adapter. Nothing is judged as a pass or a fail because of a timeout.
- An `error` event, a `failed` response, or a connection closed with a code other than 1000 / 1001 is a scenario error with the partial turn kept. A close with 1000 or 1001 means the agent hung up: the conversation ends normally and is evaluated.
- An `incomplete` response (for example the server's token limit) is kept as the reply and noted in the run warnings and in the transcript metadata (`realtime.incomplete_responses`).
- Error texts never show the bearer key or the credentials in the URL.

### One session at a time

The Hugging Face server runs a fixed number of pipelines (`--num_pipelines`, one by default) and refuses extra sessions with `session_limit_reached`. Run with `--concurrency 1`, or start more pipelines. Impulse explains this in the error when it happens.

### OpenAI's Realtime API

Set `url: "wss://api.openai.com/v1/realtime"`, `model:` to a Realtime model name from OpenAI's documentation, and `api_key_env: OPENAI_API_KEY`. Keep `sample_rate: 24000`. OpenAI bills every turn; check `impulse run --dry-run` first.

### Limits

- WebSocket only. The WebRTC handshake (`POST /v1/realtime/calls`) is not supported.
- The Hugging Face server implements "a tested core subset" of the protocol, in its own words. Events outside that subset are ignored by Impulse.
- The voice names the Hugging Face text-to-speech (TTS) engines accept are not documented; `voice` is passed through unchanged.
- Barge-in is not simulated: Impulse waits for each reply before the caller speaks again.

## Next steps

- [Hugging Face models](hugging-face.md): Hugging Face models as the judge, the simulator and the caller's voice.
- [Voice testing](voice-testing.md): the voice pipeline and its metrics.
- [Adapters](adapters.md): the other ways to connect an agent.
- [Troubleshooting](troubleshooting.md).
