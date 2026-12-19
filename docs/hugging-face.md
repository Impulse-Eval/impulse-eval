<!-- SPDX-License-Identifier: Apache-2.0 -->
# Hugging Face models

Impulse can use Hugging Face models as the judge and the simulator, with your own Hugging Face token.

## Quick version

- **Get a token.** Create a fine-grained token with the "Make calls to Inference Providers" permission at https://huggingface.co/settings/tokens and set it as `HF_TOKEN` (or add `HF_TOKEN` to `[keys]` in `.impulse/config.toml`). Impulse never supplies a key.
- **Pick models.** Any Hugging Face chat model that an Inference Provider serves:

```yaml
judge:
  primary_model: "huggingface/together/<org>/<model>"   # <provider>/<org>/<model>
  fast_model: "huggingface/<org>/<model>"               # no provider: Hugging Face picks one
simulator:
  model: "huggingface/<provider>/<org>/<model>"
```

- **Check and run:** `impulse doctor config.yaml`, then `impulse run config.yaml`.
- **What success looks like.** The doctor's model rows show `PASS ... reachable (5-token ping)` for each role. A missing token shows `HF_TOKEN is not set` and exit code 2.
- **Honest warning.** Small or local judges are weaker than large hosted ones. They can pass a call that should fail, or fail a good one. Use a strong judge for release gates, and run [`impulse calibrate`](calibration.md) before you trust a small one.

## Details

### Model strings (through LiteLLM)

Impulse sends every judge and simulator call through LiteLLM, which has a Hugging Face provider:

| Route | Model string | Options |
|---|---|---|
| Inference Providers, one provider | `huggingface/<provider>/<org>/<model>` (for example `huggingface/together/<org>/<model>`) | none |
| Inference Providers, automatic choice | `huggingface/<org>/<model>` | none |
| Dedicated Inference Endpoint | `huggingface/tgi` | `api_base: "https://<name>.endpoints.huggingface.cloud/v1/"` and `api_key_env: HF_TOKEN` |
| OpenAI-compatible router | `openai/<org>/<model>` (optionally `:<provider>`, `:fastest`, `:cheapest`) | `api_base: "https://router.huggingface.co/v1"` and `api_key_env: HF_TOKEN` |

- The token: Impulse reads `HF_TOKEN` (environment first, then `[keys]` in `.impulse/config.toml`) for `huggingface/...` models, the variable LiteLLM itself reads first. To use another variable, set `api_key_env` in the role's options (for example `api_key_env: HUGGINGFACE_API_KEY`).
- With an `api_base`, Impulse requires no key of its own, so name the token with `api_key_env: HF_TOKEN`, as in the table.
- Token values are redacted from every log, error, report and run file.

### Costs and free-tier limits

Inference Providers are pay as you go at the provider's price, with monthly included credits for PRO, Team and Enterprise accounts (see https://huggingface.co/docs/inference-providers/pricing). A run makes one simulator call per caller turn and several judge calls per scenario. Check `impulse run --dry-run` before a large run.

### How good is the judge?

The judge's verdicts are only as good as the judge model. Impulse already warns when a judge model name says 14B parameters or fewer and the run has a critical check. Some guidance:

- For release gates, use the strongest judge you can afford, and keep the same judge across the runs you compare.
- A smaller judge is fine for exploring and for smoke tests. Calibrate it first: [Calibration](calibration.md).
- A judge error, an empty answer or an answer that is not JSON is never counted as a pass or a fail: the check is skipped and reported.

## Next steps

- [Calibration](calibration.md): measure how often the judge agrees with you.
- [Run for free](run-for-free.md): local models through Ollama.
- [Configuration](configuration.md): every config key.
