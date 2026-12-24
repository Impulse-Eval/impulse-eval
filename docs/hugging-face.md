<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Hugging Face models

Impulse can use Hugging Face models in every model role: the judge, the simulator, the caller's voice and the transcription of the agent's audio, with your own Hugging Face token.

## Quick version

- **Get a token.** Create a fine-grained token with the "Make calls to Inference Providers" permission at https://huggingface.co/settings/tokens and set it as `HF_TOKEN` (or add `HF_TOKEN` to `[keys]` in `.impulse/config.toml`). Impulse never supplies a key.
- **Find models** for a role: `impulse models hf --task llm`, `impulse models hf --task stt` (speech-to-text, STT) or `impulse models hf --task tts` (text-to-speech, TTS). Each line shows the routes that can run the model now, its languages, its licence and whether it is gated.
- **Configure** (one shape for every role):

```yaml
judge:
  primary_model: "huggingface/<provider>/<org>/<model>"   # an LLM through LiteLLM
  fast_model: "huggingface/<org>/<model>"                 # no provider: Hugging Face picks one
simulator:
  model: "huggingface/<provider>/<org>/<model>"
voice_config:
  stt:
    provider: huggingface
    model: openai/whisper-large-v3    # example
    route: auto                       # auto | providers | endpoint | local
    hf_provider: auto                 # which Inference Provider, when the route is providers
    endpoint_url: null
  tts:
    provider: huggingface
    model: <org>/<tts-model>
    route: auto
    voice: null                       # a speaker or voice preset, when the model has them
```

- **Check:** `impulse doctor config.yaml`. For every Hugging Face model it checks that the model exists, that its task fits the role, that the route can serve it, the token and its permission, gated licences, memory for local models, and the model's languages.
- **Estimate, then run:** `impulse run config.yaml --dry-run` prints an upper estimate of hosted Hugging Face calls per role; then `impulse run config.yaml`.
- **What success looks like.** The doctor shows `PASS` rows such as `HF speech-to-text route  providers (<provider>)`. The report's run notes start with `Models used:` and name the model and route of the judge, the simulator, speech-to-text and text-to-speech, with call counts and mean latency for the voice routes.
- **Honest limits.** "Any model" means any Hub model that supports the task through one of the three routes below. Many voice models are not served by any hosted provider and run only locally or on a dedicated endpoint. Small or local judges are weaker than large hosted ones and can give false passes or false failures: use a strong judge for release gates.

## Details

### The three routes

| Route | What it uses | Needs |
|---|---|---|
| `providers` | Hugging Face Inference Providers (hosted, pay as you go) | `HF_TOKEN` with the Inference Providers permission |
| `endpoint` | A dedicated Inference Endpoint you deployed (`endpoint_url`) | `HF_TOKEN`, the endpoint URL |
| `local` | The model on your machine (`transformers` pipelines) | `pip install "impulse-evals[hf-local]"`; PyTorch for text-to-speech |

`route: auto` picks, in order: an Inference Provider that serves this model for this task (read from the Hub at run time, never from a fixed list, because hosted voice support changes often), then `endpoint_url` when it is set, then the local route when `[hf-local]` is installed. Otherwise Impulse stops before the run with an error that says which route to set up.

### Language models (judge, simulator)

Every judge and simulator call goes through LiteLLM, which has a Hugging Face provider:

| Route | Model string | Options |
|---|---|---|
| Inference Providers, one provider | `huggingface/<provider>/<org>/<model>` | none |
| Inference Providers, automatic choice | `huggingface/<org>/<model>` | none |
| Dedicated Inference Endpoint | `huggingface/tgi` | `api_base: "https://<name>.endpoints.huggingface.cloud/v1/"` and `api_key_env: HF_TOKEN` |
| OpenAI-compatible router | `openai/<org>/<model>` (optionally `:<provider>`, `:fastest`, `:cheapest`) | `api_base: "https://router.huggingface.co/v1"` and `api_key_env: HF_TOKEN` |
| Local | an Ollama model (`ollama/<tag>`) | see [Run for free](run-for-free.md) |

- The token: Impulse reads `HF_TOKEN` (environment first, then `[keys]` in `.impulse/config.toml`) for `huggingface/...` models, the variable LiteLLM itself reads first, and `HUGGINGFACE_API_KEY` when only that one is set. The token stored by `hf auth login` is used by the voice provider and the Hub checks, but not for judge and simulator calls. To use another variable, set `api_key_env` in the role's options (for example `api_key_env: HUGGINGFACE_API_KEY`).
- With an `api_base`, Impulse requires no key of its own, so name the token with `api_key_env: HF_TOKEN`, as in the table.

### Speech-to-text and text-to-speech

- **Inference Providers and endpoints** run through `huggingface_hub`'s `InferenceClient` (installed with LiteLLM). Text-to-speech audio that is not WAV (FLAC, MP3) is converted with the `voice` extra and ffmpeg.
- **Local** runs the existing `local_hf` code: a `transformers` text-to-speech pipeline for TTS; for STT a faster-whisper model (a size such as `small`, or a `faster-whisper` repository) uses faster-whisper, and any other Hub speech-to-text model a `transformers` pipeline. Before the first download of a model, Impulse prints its approximate download size and the cache folder (`HF_HOME`).
- **Which extra?** `[hf-local]` installs `transformers`, `soundfile` and `huggingface_hub`: enough for any Hub model on the local route. The older `[local]` extra installs `transformers`, `soundfile` and `faster-whisper` for the `local_hf` provider. Install both to run faster-whisper models through `provider: huggingface`. Neither installs PyTorch: pick the CPU or GPU build yourself.
- **Latency** of every Hugging Face voice call is recorded per route and shown in the run notes. Impulse's own speech time never counts as agent latency.

### Accuracy: weak speech-to-text causes false failures

In voice mode the judge reads what Impulse's speech-to-text heard the agent say. A weak STT model can mishear the agent and make a correct reply look wrong. Use a strong STT model for release gates, and watch the round-trip check: VOICE-011 measures the word error rate (WER) of Impulse's STT on its own caller audio, and the run warns when it is high. A transcription failure keeps the turn and is reported as a warning, never as a verdict.

### Gated models and licences

Some models are gated: you must accept their licence on the model page while logged in with the account that owns `HF_TOKEN`. `impulse doctor` checks this and shows the page to visit. `impulse models hf` shows each model's licence: some voice models are non-commercial, so check that the licence allows your use.

### Costs and free-tier limits

Inference Providers are pay as you go at the provider's price, with no Hugging Face markup. PRO, Team and Enterprise accounts include monthly credits; see https://huggingface.co/docs/inference-providers/pricing for the current allowance of a free account. `impulse run --dry-run` prints an upper estimate of hosted calls per role before you spend anything. Dedicated endpoints are billed by the hour while they run.

### Local performance

Local voice models can be slow on a laptop CPU: a large speech-to-text model can take longer than the call itself. Raise `voice_config.timeout_s`, prefer smaller models for local runs, and use a GPU when you have one (`device: auto` picks it). `impulse doctor` compares each local model's approximate size with this machine's memory.

### A fully Hugging Face example

[`examples/realtime_hf/config.fully-hf.yaml`](../examples/realtime_hf/config.fully-hf.yaml) uses Hugging Face for every role: the speech-to-speech pipeline as the agent (see [Realtime adapter](realtime-adapter.md)), Inference Providers for the judge and the simulator, and Hugging Face speech-to-text and text-to-speech for the caller. It has **not been tested end to end**; every part is tested on its own with mocked Hugging Face services. Nothing in this setup is "fully local" unless you choose local routes and local language models, and that combination is untested too.

### How good is the judge?

The judge's verdicts are only as good as the judge model. Impulse already warns when a judge model name says 14B parameters or fewer and the run has a critical check.

- For release gates, use the strongest judge you can afford, and keep the same judge across the runs you compare.
- A smaller judge is fine for exploring and smoke tests. Calibrate it first: [Calibration](calibration.md).
- A judge error, an empty answer or an answer that is not JSON is never counted as a pass or a fail: the check is skipped and reported.

## Next steps

- [Realtime adapter](realtime-adapter.md): test the Hugging Face speech-to-speech pipeline.
- [Voice testing](voice-testing.md): the voice pipeline and its metrics.
- [Calibration](calibration.md): measure how often the judge agrees with you.
- [Run for free](run-for-free.md): local models through Ollama.
