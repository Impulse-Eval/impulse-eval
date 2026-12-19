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

- Hugging Face for every model role. New voice provider `provider: huggingface` for
  `voice_config.stt` / `voice_config.tts` with `route: auto | providers | endpoint | local`, `hf_provider`
  and `endpoint_url`: Inference Providers and Inference Endpoints through `huggingface_hub.InferenceClient`,
  and the local route through the existing `local_hf` code (new `LocalHFPipelineSTT` for any Hub
  speech-to-text model; faster-whisper models keep using faster-whisper). `route: auto` reads the Hub's
  inference provider mapping at run time. New extra `impulse-evals[hf-local]`.
- `impulse models hf --task llm|stt|tts [--provider] [--search] [--language] [--limit] [--json]`: Hub
  models for a role with the routes that can run them, languages, licence and gating (works without a
  token; cached 10 minutes in `.impulse/cache/hf/`).
- `impulse doctor` checks every Hugging Face model: exists, task fits the role, the route can serve it,
  `HF_TOKEN` present / valid / has the Inference Providers permission, gated licence accepted, local
  libraries and size against memory, model-card languages against scenario languages (warning).
- `impulse run --dry-run` prints an upper estimate of hosted Hugging Face calls per role. Before a local
  model's first download Impulse prints its size and the cache folder (`HF_HOME`).
- Runs that use Hugging Face add a "Models used:" run note naming the model and route of the judge,
  simulator, speech-to-text and text-to-speech, with call counts and mean latency per voice route.
- `examples/realtime_hf/config.fully-hf.yaml`: every role on Hugging Face (untested end to end).

### Fixed
- A `huggingface/...` judge or simulator required `HUGGINGFACE_API_KEY`, although LiteLLM and Hugging Face
  use `HF_TOKEN`; Impulse now reads `HF_TOKEN` (falling back to `HUGGINGFACE_API_KEY`; override with the
  role's `api_key_env`), and redacts it.
```

## ROADMAP

- Hugging Face voice: per-language model selection for `provider: huggingface` TTS on hosted routes
  (`models_by_language` is used by the local route only); a language hint for hosted speech-to-text
  (the `InferenceClient` call sends none today, because providers differ); word timings from hosted
  speech-to-text when a provider returns them in another shape than `chunks`.
- Judge prompt note for voice runs ("AGENT lines may be speech-to-text output"), pending the
  maintainer decision in "Questions for the user".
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

New command (Step 14), for `docs/cli.md`:

```markdown
### impulse models hf

`impulse models hf --task llm|stt|tts [--provider NAME] [--search TEXT] [--language CODE] [--limit N] [--json]`

Lists Hugging Face Hub models for a role (`llm`: judge and simulator; `stt`: speech-to-text; `tts`:
text-to-speech), filtered by pipeline tag and, with `--provider`, by Inference Provider. Each line shows
the routes that can run the model (the Inference Providers serving it now, and `local` when it runs with
`impulse-evals[hf-local]`), its languages, its licence and whether it is gated. Works without a token;
`HF_TOKEN` is sent when set. Answers are cached for 10 minutes in `.impulse/cache/hf/`.
Exit code 0, or 2 when the Hub cannot be reached.
```

`impulse run --dry-run` (add): "When a role uses a hosted Hugging Face model, also prints an upper
estimate of the hosted calls a real run would make, per role."

`impulse doctor` (add): "For every Hugging Face model (judge, simulator, `provider: huggingface` voice):
the model exists on the Hub, its task fits the role, the route can serve it, `HF_TOKEN` is set, valid and
allowed to call Inference Providers, a gated model's licence is accepted, local libraries and model size
against memory, and the model card's languages against the scenario languages (a warning). It never
makes a paid call or downloads a model."

In Step 11, `impulse doctor` section, add:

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

Voice providers (Step 14), in `docs/configuration.md` under `voice_config`:

```markdown
- `voice_config.tts.provider` / `voice_config.stt.provider` also accept `huggingface`, with:
  - `model`: a Hugging Face model id (required unless `route: endpoint`);
  - `route`: `auto` (default) | `providers` | `endpoint` | `local`;
  - `hf_provider`: the Inference Provider for the `providers` route (`auto`, default: the first provider the
    Hub lists as serving the model for the task);
  - `endpoint_url`: a dedicated Inference Endpoint URL (`http://` or `https://`; required for `route: endpoint`);
  - `voice` (TTS): a speaker / voice preset sent to the provider when set;
  - `device` (local route): `auto`, `cpu`, `cuda`, ...
  The token is `HF_TOKEN` (environment, `[keys]` in `.impulse/config.toml`, or `hf auth login`).
  See docs/hugging-face.md.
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
### Can I use any Hugging Face voice model?
Any Hub model that supports the task through one of three routes: an Inference Provider that serves it,
a dedicated Inference Endpoint you deploy, or locally with `impulse-evals[hf-local]`. Many voice models are
not served by any hosted provider; local voice models can be slow on a laptop CPU; some have
non-commercial licences (shown by `impulse models hf`).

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
- Hugging Face voice: `voice_config.stt|tts.provider: huggingface`, `model: <org>/<model>`,
  `route: auto|providers|endpoint|local`. Find models with `impulse models hf --task stt|tts|llm`; run
  `impulse doctor` before a run (it checks task, route, token, gated licence); `impulse run --dry-run`
  shows the hosted calls per role. A weak speech-to-text model causes false failures: prefer a strong one.
```

## Needs from other tracks

- None. Merge notes for the lead (small, additive edits other tracks may also touch):
  - `cli.py run_command`: three lines in the `if dry_run:` branch print `hf.report.dry_run_lines(cfg, toml)`
    before "Dry run: --fail-on is not applied." (Tracks A and C also add dry-run output there).
  - `runner.py run()`: two lines after `warnings.extend(setup.judge.get_warnings())` add the
    "Models used:" note (`hf.report.model_note`); `_config_redactor` gains a realtime block and an HF block.
  - `cli.py`: the `impulse models` group is registered at the end of the file (`app.add_typer`).
  - `tests/test_litellm_voice.py`: its pinned `PROVIDERS` tuple / text gained `huggingface` (the only
    existing test changed).
  - `config.py api_key_for_role`: a 3-line `HF_TOKEN` -> `HUGGINGFACE_API_KEY` fallback.
  - `config.py`: `RealtimeConfig` + `AgentConfig.realtime`, `_check_realtime`, the HF voice keys on
    `TTSConfig` / `STTConfig`, `VOICE_PROVIDERS` + `huggingface`, `_check_huggingface_voice`, and
    `PROVIDER_KEY_NAMES["huggingface"]`.

## Questions for the user

- The lead's brief says the judge "already treats transcripts as STT output". It does not say so in
  its prompt: `judge/prompts.py` (marked "copied word for word from the spec; do not edit") shows the
  transcript without saying the agent's words in voice mode may be speech-to-text output. Track B did
  not change the judge prompt (it would change calibrated behaviour). Proposal, for a maintainer
  decision: an additive note, like `TOOL_CALL_NOTE`, added only in voice runs: "In voice runs the AGENT
  lines may be speech-to-text output: a misheard word is not an agent error unless the meaning
  changed." Until then, the docs recommend a strong STT model for release gates and point at the
  VOICE-011 round-trip check.
- `PROVIDER_KEY_NAMES["huggingface"] = "HF_TOKEN"`: a `huggingface/...` model now reads `HF_TOKEN`
  (what LiteLLM's chat path reads first and Hugging Face documents), and falls back to
  `HUGGINGFACE_API_KEY` (LiteLLM's table name, which Impulse required before) when only that is set, so
  existing setups keep working. A missing key is now reported as "HF_TOKEN is not set". OK to keep?
