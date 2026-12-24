<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Impulse Evals

**Automated voice-to-voice testing, tool-call verification, and CI gates for AI agents.**

Stop testing voice agents with manual phone calls or text-only mocks. Impulse Evals simulates real callers (with TTS/STT audio and background noise), grades conversations against your agent's own system prompt, and generates playable HTML audio reports—100% locally or in CI.

https://github.com/user-attachments/assets/a7272d6c-41a7-4efa-af84-4b815421a5e6

## What's new

| | Try it |
|---|---|
| **[Production calls as tests](docs/production-datasets.md)**: import real calls, with personal data redacted on your machine, and turn the failures into tests | `impulse dataset import calls.jsonl --name prod` |
| **[Triage and failure clusters](docs/production-datasets.md#auto-triage)**: find likely failures among unlabelled calls, and name the failure modes | `impulse dataset triage prod --system-prompt system_prompt.txt` |
| **[Scenario packs](docs/scenario-packs.md)**: spoken phone numbers, mixed languages, noisy lines, deepfake callers, voicemail and phone menus | `impulse scenario-pack list` |
| **[Realtime agents](docs/realtime-adapter.md)**: any OpenAI Realtime-compatible server, including Hugging Face speech-to-speech | `adapter: realtime` |
| **[Hugging Face models](docs/hugging-face.md)** for the judge, the caller, speech-to-text and text-to-speech | `impulse models hf --task stt` |
| **[Flaky-agent checks and JUnit](docs/ci-and-pytest.md)**: repeat runs, a pass rate per scenario, results in your CI test tab | `impulse run config.yaml --repeat 5 --pass-rate 0.8 --junit-xml results.xml` |
| **[pytest plugin and GitHub Action](docs/ci-and-pytest.md#pytest-plugin)**: run scenarios as tests | `pytest --impulse-scenarios config.yaml` |
| **[Self-hosted API](docs/api-server.md)**: start runs and fetch reports from your own platform | `impulse serve` |
| **[Audio detectors](docs/detectors.md)**: noise level, deepfake speech, and who answered the call | `detectors:` in `config.yaml` |
| **[Setup help](docs/cli.md#impulse-doctor)**: every failed check now says how to fix it | `impulse doctor config.yaml` |
| **[Skill for Claude Code and Codex](docs/skill.md)**: let your coding agent set up, run and read Impulse | `npx skills add Impulse-Eval/impulse-eval --skill impulse-evals -a claude-code -a codex` |

Every change is in the [changelog](docs/changelog.md).
## Use it from Claude Code or Codex

One command gives your coding agent the Impulse skill (needs Node.js 22.20 or newer):

```bash
npx skills add Impulse-Eval/impulse-eval --skill impulse-evals -a claude-code -a codex
```

Start a new session, then ask in plain words:

- "Set up Impulse for my LiveKit agent and run a dry run."
- "Import the failed calls in `calls.jsonl` and turn them into tests."
- "Why did this scenario fail?"

No Node.js? Copy the skill folder from a clone instead: `mkdir -p .claude/skills && cp -r skills/impulse-evals .claude/skills/` for Claude Code, or the same with `.agents/skills` for Codex. More in [Agent skill](docs/skill.md).
## Quickstart (no API key needed)

Requires Python 3.11 or newer. The install takes a few minutes (LiteLLM and its dependencies); the dry run then takes seconds.

```bash
git clone https://github.com/Impulse-Eval/impulse-eval
cd impulse-eval
python -m venv .venv                  # Windows: py -m venv .venv
source .venv/bin/activate             # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e .
impulse run examples/config.yaml --dry-run
```

On Windows, if `python` opens the Microsoft Store, install Python from python.org and use `py`. If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope Process Bypass` first (this terminal only).

**What success looks like:** the command exits with code `0`, prints `6 scenarios, 6 passed, 0 failed`, and writes `.impulse/runs/<run_id>/report.html`. Open it in a browser. The dry run talks to a tiny echo agent with a scripted caller and makes zero LLM calls: it proves the install and config work, and skips the judge.

**Next: [the 5-minute example](docs/quickstart-5-minutes.md).** A small restaurant agent, two scenarios, a real simulated caller and judge: one model (hosted with your key, or Ollama) and about five minutes. It also shows Impulse catching a planted bug.

Only need the package, not the examples?

```bash
pip install "git+https://github.com/Impulse-Eval/impulse-eval"
```

### Your first real run

```bash
impulse init                          # pick a language and a LiteLLM model per role; writes .impulse/config.toml
impulse doctor examples/config.yaml   # exits 2 until no row says FAIL; "How to fix:" says what to do
impulse run examples/config.yaml      # exit 0 = pass, 1 = --fail-on condition met, 2 = config error, 3 = no verdict
```

**No paid API key?** [Run Impulse for free](docs/run-for-free.md) with Ollama for the language models and local speech models for voice. Hugging Face models work too (judge, simulator, and the caller's voice), with your own `HF_TOKEN` ([Hugging Face](docs/hugging-face.md)). Impulse sends no telemetry; your system prompt and transcripts go only to the providers you configure ([Privacy and security](docs/privacy-and-security.md)).

### Turn real calls into tests

Bring the calls you already have, above all the ones that went wrong:

| Your calls are in | Import them with |
|---|---|
| JSONL, one call per line | `impulse dataset import calls.jsonl --name prod` |
| CSV, one row per turn | `impulse dataset import calls.csv --name prod` |
| LiveKit chat history or session reports | `impulse dataset import livekit_calls/ --name prod --format livekit` |
| Pipecat context messages or bot logs | `impulse dataset import pipecat_logs/ --name prod --format pipecat` |
| Vapi, Retell or anything else | convert them to JSONL first ([how to](docs/production-datasets.md)) |

A call in JSONL looks like this. Only `call_id` and `turns` are required:

```json
{"call_id": "c-102", "outcome": "failed", "failure_note": "said the date was changed without calling the tool", "language": "en-US", "turns": [{"speaker": "caller", "text": "Please move my delivery to Friday. My number is 415 555 0134."}, {"speaker": "agent", "text": "Sure, done!"}]}
```

Phone numbers, emails, card and ID numbers, one-time codes and addresses are replaced on your machine (`[PHONE_1]`) before anything is stored or sent to a model. Names and audio are not redacted.

```bash
impulse dataset show prod                                               # what was imported and what was redacted
impulse dataset to-scenarios prod --system-prompt system_prompt.txt     # one test per failed call (uses your primary model)
impulse dataset to-scenarios prod --mode replay                         # or replay the caller's exact words (no model needed)
```

Then add the dataset to your `config.yaml`, and it runs with your other scenarios:

```yaml
datasets:
  - name: prod
    path: calls.jsonl
```

All the details, including triage of unlabelled calls: [Production datasets](docs/production-datasets.md).
## Why Impulse Evals?

| | |
|---|---|
| **Any stack** | LiveKit and Pipecat (Impulse joins your running agent as a client), any OpenAI Realtime-compatible voice agent including the Hugging Face speech-to-speech pipeline ([Realtime adapter](docs/realtime-adapter.md)), HTTP/JSON for an agent in any language, a plain Python function (`generic`), or a `custom` adapter class for Vapi, Retell or an in-house platform. |
| **Production calls as tests** | Import real calls (JSONL, CSV, LiveKit, Pipecat), redact personal data locally, and turn the failures into tests: re-simulated callers or word-for-word replays. Ready-made [scenario packs](docs/scenario-packs.md) add spoken numbers, mixed languages and noisy lines. |
| **Zero-rubric LLM judge** | Grades every conversation against your agent's own `system_prompt.txt` plus a small universal safety floor. No rubric to write, no domain-specific judge code. Every language and accent is reported as its own cohort. |
| **Tool-call & hallucination checks** | `UNIV-025` checks expected and forbidden tool calls and their arguments, deterministically, in code. `UNIV-019` and `UNIV-023` flag a "you're booked" after a failed or missing booking call, misleading claims, and credential requests. |
| **Honest agent latency** | Latency is measured on your agent only, never on Impulse's own TTS or STT time. |
| **Playable audio reports** | One self-contained `report.html` per run: the full call audio, a player per turn, slow replies as red spikes on the timeline, and a "Hear turn N" link on every failed check. |
| **Built-in compliance packs** | For India: DPDP (Digital Personal Data Protection Act), RBI KYC (Reserve Bank of India Know Your Customer rules) and TRAI DLT (the Telecom Regulatory Authority of India's Distributed Ledger Technology registration of commercial calls). An opt-in HIPAA pack covers US healthcare. Technical signals, not legal certification. |
| **CI/CD regression gates** | `--fail-on` exit codes (0 pass, 1 failure, 2 setup error, 3 no verdict), `impulse run --junit-xml` for any CI test tab, `--repeat N --pass-rate 0.8` for flaky agents, `impulse compare` to diff two runs and block regressions, a pytest plugin (`def test_refund(impulse): impulse.check("evals/config.yaml", scenario="refund")`), and a GitHub Action ([CI and pytest](docs/ci-and-pytest.md)). |
| **Run it as a service** | `impulse serve` (extra `server`) gives your platform a small self-hosted API to start runs, fetch reports and upload production calls, redacted locally ([API server](docs/api-server.md)). |
| **Optional audio detectors** | A local noise check, any HTTP detection service, and Detectif's deepfake and "who answered" checks: report-only unless you set a threshold, and voicemail or IVR calls stop counting as agent failures in triage ([Detectors](docs/detectors.md)). |

## Install extras

Requires Python 3.11 or newer (tested on 3.11, 3.12 and 3.14). Python 3.10 is not supported.

```bash
pip install "impulse-evals[livekit,pipecat,local] @ git+https://github.com/Impulse-Eval/impulse-eval"
```

The extras are `local`, `light`, `voice`, `livekit`, `pipecat`, `realtime`, `hf-local`, `server` and `dev`; what each adds is in [Getting started](docs/getting-started.md#optional-extras). Package `impulse-evals`, command `impulse`, import package `impulse_evals` (formerly PULSE).

## Documentation

- [Getting started](docs/getting-started.md): install, dry run, first real run, then your own agent
- [The 5-minute example](docs/quickstart-5-minutes.md): a real run in five minutes, and a planted bug to catch
- [Production datasets](docs/production-datasets.md): import real calls, redact them locally, and turn failures into tests
- [Configuration](docs/configuration.md): `config.yaml`, `.impulse/config.toml`, and where models and keys come from
- [Adapters](docs/adapters.md): generic, LiveKit, Pipecat, HTTP, Realtime and custom; returning `heard_text` and `tool_calls`
- [Run Impulse for free](docs/run-for-free.md): Ollama and local speech models, no API key
- [Metrics](docs/metrics.md): universal, voice and chat metrics, including UNIV-023 and UNIV-025
- [CI and pytest](docs/ci-and-pytest.md): JUnit XML, exit codes, repeat runs, the pytest plugin and the GitHub Action
- [Verified setups](docs/verified-setups.md): exactly what has been run, with dates and versions
- [Roadmap](ROADMAP.md): what is planned next

More: [docs home](docs/index.md) · [Concepts](docs/concepts.md) · [CLI reference](docs/cli.md) · [Writing scenarios](docs/writing-scenarios.md) · [Scenario packs](docs/scenario-packs.md) · [Cookbook](docs/cookbook.md) (incl. Talk2Neo on LiveKit) · [Compliance packs](docs/compliance-packs.md) · [Voice testing](docs/voice-testing.md) · [Realtime adapter](docs/realtime-adapter.md) · [Hugging Face](docs/hugging-face.md) · [Detectors](docs/detectors.md) · [Reading the report](docs/reading-the-report.md) · [CI integration](docs/ci-integration.md) · [API server](docs/api-server.md) · [Calibration](docs/calibration.md) · [Troubleshooting](docs/troubleshooting.md) · [Known limitations](docs/known-limitations.md) · [Architecture](docs/architecture.md) · [Agent skill](docs/skill.md) · [FAQ](docs/faq.md) · [Changelog](docs/changelog.md)

## Status

Version `0.1.0`, the first public release (alpha). Dates and versions are in [Verified setups](docs/verified-setups.md).

- **Verified:** real runs with hosted Gemini models against a LiveKit agent and a Pipecat `-t eval` bot, in text and voice; the HTTP adapter; the light local voice; the dry run and the test suite.
- **Experimental:** noise simulation. Its mixer, config and report are verified offline, not yet against a live agent.
- **New in this release, covered by offline tests only:** production datasets, the Realtime adapter, Hugging Face models and voice, `impulse serve`, the detectors (Detectif included), the pytest plugin and the GitHub Action (the action itself has not run on GitHub's runners yet).
- **Not verified:** the free path with Ollama models, `local_hf` speech, LiveKit Cloud, the 5-minute example with a real model, and any other model or provider.

## Contributing

Contributions are welcome. **New here? Pick one of the [good first issues](https://github.com/Impulse-Eval/impulse-eval/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)**, then read [CONTRIBUTING.md](CONTRIBUTING.md). Set up from the root of your clone and run the tests:

```bash
pip install -e ".[dev]"
python -m pytest -q
```

The most useful help right now is to **[test noise simulation](docs/contributing.md#help-us-test-noise-simulation) on your own voice agent**; testers are added to [CONTRIBUTORS.md](CONTRIBUTORS.md). Report security problems privately ([SECURITY.md](SECURITY.md)), and follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

All of Impulse Evals, including the plugin API and the compliance packs, is under the Apache License 2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)). Use, modify, embed and offer it as a service, commercially too; keep `LICENSE` and `NOTICE` when you redistribute it. Trademark: the licence grants no rights to the "Impulse" name or logo. Plain-language summary: [LICENSING.md](LICENSING.md).

**Need help setting up custom adapters, CI pipelines, or DPDP / RBI KYC / HIPAA compliance suites for your voice agents?** Reach out at **shrikant.s@testvoiceai.live**. Bug reports, feature requests and ideas are welcome there too.
