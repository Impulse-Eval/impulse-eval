<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Impulse Evals documentation

These pages show how to install Impulse Evals (formerly PULSE), point it at your agent, run it for free, and read its report.

## Contents

1. [Getting started](getting-started.md)
2. [The 5-minute example](quickstart-5-minutes.md): a complete run (simulated caller and judge) against a small example agent, plus a planted bug to catch.
3. [Run Impulse for free](run-for-free.md)
4. [Concepts](concepts.md)
5. [Configuration](configuration.md)
6. [Writing scenarios](writing-scenarios.md)
7. [Production datasets](production-datasets.md): import real calls, redact them locally, and turn failures into tests (re-simulate or replay), with auto-triage and failure clusters.
8. [Scenario packs](scenario-packs.md): ready-made scenarios for spoken numbers, code-switching, noisy callers, deepfake callers and machine-answered outbound calls.
9. [Adapters](adapters.md)
10. [Realtime adapter](realtime-adapter.md): OpenAI Realtime protocol agents, including Hugging Face speech-to-speech.
11. [Voice testing](voice-testing.md)
12. [Hugging Face models](hugging-face.md): Hugging Face models for every role (judge, simulator, caller voice, transcription).
13. [Metrics](metrics.md)
14. [Detectors](detectors.md): optional audio checks (signal-to-noise, an HTTP template, Detectif deepfake and call answer), report-only unless you set a threshold.
15. [Compliance packs](compliance-packs.md)
16. [Reading the report](reading-the-report.md)
17. [CLI reference](cli.md)
18. [CI integration](ci-integration.md)
19. [CI and pytest](ci-and-pytest.md): JUnit XML, exit codes (0 / 1 / 2 / 3), repeat runs and flaky scenarios, the pytest plugin, and the GitHub Action.
20. [API server](api-server.md): `impulse serve`, a self-hosted API to start runs, read reports and upload production calls.
21. [Calibration](calibration.md)
22. [Cookbook](cookbook.md)
23. [Troubleshooting](troubleshooting.md)
24. [FAQ](faq.md)
25. [Known limitations](known-limitations.md)
26. [Privacy and security](privacy-and-security.md)
27. [Architecture](architecture.md)
28. [Contributing](contributing.md)
29. [Verified setups](verified-setups.md)
30. [Changelog](changelog.md)
31. [Roadmap](../ROADMAP.md)
32. [Agent skill](skill.md): let Claude Code, Codex or the Claude apps set up, run and read Impulse for you.

## Quick version

- **What it is.** A pytest-style evaluation framework for AI voice and chat agents. A simulated caller talks to your agent, in text or voice. An LLM judge grades every call against your agent's own system prompt. Any language, any stack, any industry.
- **The first command**, from the root of a clone after `pip install -e .` (no model and no key needed):

  ```bash
  impulse run examples/config.yaml --dry-run
  ```

- **What success looks like.** Exit code 0, `6 scenarios, 6 passed, 0 failed`, and a report at `.impulse/runs/<run_id>/report.html` (verified).
- **Where to go next.** [Getting started](getting-started.md) for a first real run, or [Run Impulse for free](run-for-free.md) with no paid key.

## Details

### What Impulse does

- **Plays a simulated caller against your agent**, in text or in voice. In voice mode the caller's words go to your agent through text-to-speech (TTS), and your agent's audio comes back through speech-to-text (STT).
- **Judges every conversation against your agent's own system prompt**, plus a small universal safety floor. A sales agent is judged on its sales instructions, an interview agent on its interview rules. There is no rubric to write and no domain-specific judge code.
- **Checks tool calls**:
  - the right tool with the right arguments (UNIV-023, judged);
  - exact per-scenario expectations such as "one `book_slot` call with a date and a phone number" (UNIV-025, checked by code);
  - no "you're booked" when the booking call failed or was never made.
- **Measures latency on the agent only**: Impulse's own TTS and STT time never enters the numbers.
- **Reports every language and accent as its own cohort**, never blended. The examples include Indian, US English and Mexican Spanish scenarios.
- **Diffs two runs** with `impulse compare`, with an exit code a CI pipeline can act on.
- **Writes a report you can listen to**: the call recording and a player per turn. Each failed check has a "Hear turn N" link.
- **Adds optional compliance packs.** India's packs are one example:
  - the Digital Personal Data Protection (DPDP) Act;
  - the Reserve Bank of India's Know Your Customer (KYC) guidance;
  - the Telecom Regulatory Authority of India (TRAI) rules for commercial calls, with their Distributed Ledger Technology (DLT) framework.

  An opt-in HIPAA pack covers US healthcare. When `impulse generate` drafts scenarios, it adds the India packs only for languages with the region IN. Every result is a technical signal only, not legal certification.
- **Connects to your agent** in five ways:
  - by calling a Python function (generic adapter);
  - as a client of a running LiveKit agent or Pipecat bot;
  - over JSON HTTP, for an agent in any language (`adapter: http`);
  - over the OpenAI Realtime protocol, for example the Hugging Face speech-to-speech pipeline (`adapter: realtime`);
  - through your own adapter class (`adapter: custom`).
- **Turns real calls into tests.** Import production calls, redact personal data on your machine, and turn the failures into scenarios ([Production datasets](production-datasets.md)).

You bring the language models as LiteLLM model strings. With Ollama and local speech models, no paid key is ever needed.

### Where to start

| You want to | Read |
|---|---|
| Install, make a dry run, and run the example agent | [Getting started](getting-started.md) and [The 5-minute example](quickstart-5-minutes.md) |
| Test your agent on real calls that went wrong | [Production datasets](production-datasets.md) |
| Use Hugging Face models, or test a Realtime voice agent | [Hugging Face models](hugging-face.md) and [Realtime adapter](realtime-adapter.md) |
| Run Impulse from CI, pytest or your own service | [CI and pytest](ci-and-pytest.md) and [API server](api-server.md) |
| Do it all with no API key | [Run Impulse for free](run-for-free.md) |
| Understand what the report shows, and hear a failed turn | [Reading the report](reading-the-report.md) |
| Learn how scenarios, the simulated caller, the judge and pass logic fit together | [Concepts](concepts.md) |
| Set up `config.yaml` and `.impulse/config.toml` | [Configuration](configuration.md) |
| Look up a command, flag or exit code | [CLI reference](cli.md) |
| Write scenarios, tool expectations, `seed` and `inject_events` | [Writing scenarios](writing-scenarios.md) |
| See every check Impulse runs | [Metrics](metrics.md) and [Compliance packs](compliance-packs.md) |
| Test in voice, or connect LiveKit, Pipecat, HTTP or your own adapter | [Voice testing](voice-testing.md) and [Adapters](adapters.md) |
| Gate merges, and measure how far to trust the judge | [CI integration](ci-integration.md) and [Calibration](calibration.md) |
| Copy a recipe: ecommerce, Talk2Neo, healthcare, BFSI | [Cookbook](cookbook.md) |
| Know what Impulse cannot do yet, with workarounds | [Known limitations](known-limitations.md) |
| Fix an error | [Troubleshooting](troubleshooting.md) and [FAQ](faq.md) |
| Check privacy, internals or how to contribute | [Privacy and security](privacy-and-security.md), [Architecture](architecture.md), [Contributing](contributing.md) |
| See what was really run, and what changed | [Verified setups](verified-setups.md) and the [Changelog](changelog.md) |

### What has been verified

The commands, flags, keys, defaults, and outputs on these pages were checked against the code of this release. Please report any difference you find.

- Run offline while writing the docs (Windows, Python 3.14), and marked "verified":
  - the dry run `impulse run examples/config.yaml --dry-run`;
  - `impulse init --profile free --non-interactive --language en-IN`;
  - `impulse doctor` without models;
  - `impulse compare` and `impulse report` on dry runs;
  - a custom adapter in a dry run.
- Real runs on the maintainer's PC: LiveKit and Pipecat test bots with hosted models, in text and voice (2026-10-24 and 2026-10-25). On 2026-10-26: the light local voice round trip, Deepgram speech-to-text through `provider: litellm`, and the HTTP adapter against the example server on localhost.
- Not verified yet: the free path with Ollama models, `local_hf` speech on real hardware, and LiveKit Cloud. The Pipecat websocket mode is not verified against a live bot either.
- New in this release and covered by offline tests only: production datasets, scenario packs, the Realtime adapter, Hugging Face models and voice, `impulse serve`, the detectors, the pytest plugin, the GitHub Action, and the 5-minute example with a real model.

[Verified setups](verified-setups.md) lists the dates, versions, models and results.

### Licensing

- All of Impulse, including the plugin API and the compliance packs (`dpdp`, `rbi_kyc`, `trai_dlt`, `hipaa`), is under the Apache License 2.0. Copyright VITAF Technologies.
- You may use, modify, and embed it, and offer it as a service, including commercially. Keep the `LICENSE` and `NOTICE` files when you redistribute it.
- The licence does not grant rights to the name "Impulse" or the Impulse logo.
- Releases already published on PyPI keep the licence they were published under.

[LICENSING.md](../LICENSING.md) explains this in plain language.

## Next steps

- [Getting started](getting-started.md): install and make a first run.
- [Run Impulse for free](run-for-free.md): the whole path with no API key.
- [Reading the report](reading-the-report.md): what each part of the report shows.
- [Known limitations](known-limitations.md): what to expect before you rely on a result.
- [README](../README.md): the project overview.

---

<!-- docs-nav -->
[← Previous: Overview](../README.md) | **Docs home** | [Next: Getting started →](getting-started.md)
