<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# The 5-minute example

This page runs a complete Impulse test, simulated caller and judge included, against a small example agent in about five minutes.

## Quick version

- **What it is.** `examples/quickstart/` holds the phone line of Harbor Bistro, a fictional restaurant: an agent written as plain Python rules (no model, no network), its system prompt, and a config with two short text scenarios (a table booking, and an opening-hours question).
- **What you need.** Python 3.11 or newer, a clone of the repository, and **one language model** for the simulated caller and the judge: either a hosted model and its API key, or [Ollama](https://ollama.com) running locally. The dry run (step 2 below) needs neither.
- **The commands,** from the root of the clone:

```bash
python -m venv .venv                       # Windows: py -m venv .venv
source .venv/bin/activate                  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e .
impulse run examples/quickstart/config.yaml --dry-run
```

Then choose the model (one model for all three roles is fine) and run for real:

```bash
# bash; a hosted model: a LiteLLM provider/model string, plus that provider's key variable
export IMPULSE_MODEL_PRIMARY=openai/YOUR_MODEL IMPULSE_MODEL_FAST=openai/YOUR_MODEL IMPULSE_MODEL_SIMULATOR=openai/YOUR_MODEL
export OPENAI_API_KEY="your-key"
impulse doctor examples/quickstart/config.yaml
impulse run examples/quickstart/config.yaml
```

```powershell
# PowerShell; the same with Ollama (no key): run "ollama pull YOUR_TAG" first
$env:IMPULSE_MODEL_PRIMARY = "ollama/YOUR_TAG"; $env:IMPULSE_MODEL_FAST = "ollama/YOUR_TAG"; $env:IMPULSE_MODEL_SIMULATOR = "ollama/YOUR_TAG"
impulse doctor examples/quickstart/config.yaml
impulse run examples/quickstart/config.yaml
```

- **What success looks like.** The dry run prints `2 scenarios, 2 passed, 0 failed` and exits `0`. `impulse doctor` prints `All checks passed.` (sometimes followed by "Suggestions:"); when a row says FAIL, the "How to fix:" lines under the summary say what to do. The real run writes `.impulse/runs/<run_id>/report.html`.
- **Status: verified offline only.** The dry run, `impulse doctor`, and a full run with the model calls mocked were run on Windows with Python 3.11, 3.12 and 3.14. A run with a real model was **not** made for this release (no key and no Ollama on the build machine); see [What was verified](#what-was-verified).

## Details

### 1. Install

Use a new virtual environment and install from the root of your clone: `pip install -e .` installs Impulse and the `impulse` command. Nothing else is needed for this example: it is a text-mode test, so no speech models or audio tools.

### 2. The dry run (no model, no key)

```bash
impulse run examples/quickstart/config.yaml --dry-run
```

The dry run plays a scripted caller (the scenario's opening line, then "I'd like to book") and skips the judge, so it makes no model call and costs nothing. It proves that Impulse is installed, the config is valid, and the agent answers. The deterministic tool-call check (UNIV-025) still runs: the booking scenario passes only because the agent really calls `book_table`. Results of a dry run are not verdicts.

### 3. Choose a model

Impulse needs a model for three roles: the primary judge, the fast judge and the simulated caller. The example's config leaves them as `YOUR_PRIMARY_MODEL`, `YOUR_FAST_MODEL` and `YOUR_SIMULATOR_MODEL`, so you set them without editing the file:

- the environment variables `IMPULSE_MODEL_PRIMARY`, `IMPULSE_MODEL_FAST` and `IMPULSE_MODEL_SIMULATOR` (as in the quick version), or
- `impulse init`, which asks for them once and saves them in `.impulse/config.toml`, keys included ([Getting started](getting-started.md#4-choose-your-models)).

Model strings are LiteLLM's `provider/model` (for example `openai/...`, `anthropic/...`, `gemini/...`, or `ollama/<tag>` for a model you pulled with Ollama). A hosted model also needs its provider's key variable (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, ...); Ollama needs none.

A small local model is a weak judge: it can pass a bad reply or fail a good one. It is fine for trying Impulse out; use a strong judge before you trust a result ([Calibration](calibration.md)).

### 4. Check the setup

```bash
impulse doctor examples/quickstart/config.yaml
```

Each row is PASS, FAIL or INFO, and every FAIL row gets a plain-language fix under "How to fix:" after the summary. For this example the usual ones are:

| Row | What it means | Fix |
|---|---|---|
| `primary model ... no model configured` | no model set for a role | set `IMPULSE_MODEL_*` or run `impulse init` |
| `primary model ... OPENAI_API_KEY is not set` | the model's key is missing | PowerShell `$env:OPENAI_API_KEY = "your-key"`, bash `export OPENAI_API_KEY="your-key"` |
| `key OPENAI_API_KEY ... wrapped in quotes` | the key was pasted with quotes or a line break | set it again with only the key |
| `primary model ... not reachable: ... Connection refused` | nothing answers at the model server | start Ollama (`ollama serve`) and pull the model |
| `python ... needs Python 3.11 or newer` | the virtual environment uses an old Python | create a new one with Python 3.11+ |

`impulse doctor` makes one 5-token call per configured model to check that it answers; nothing else it does costs money.

### 5. Run for real

```bash
impulse run examples/quickstart/config.yaml
```

The simulated caller plays each scenario (at most 6 and 4 caller turns), the agent answers, and the judge grades the conversation against `examples/quickstart/system_prompt.txt`. A run makes about 10 to 25 model calls in all (11 with the short scripted conversation of the test suite), all of them Impulse's own: the agent itself uses no model.

How long it takes depends on the model, not on Impulse: a hosted model answers each call in a second or a few, so the run takes a minute or two; a local model on a laptop CPU can take several seconds to a minute per call, so pick a small one (around 3 billion parameters) to stay within five minutes. These timings are estimates, not measurements (see below).

Exit code `0` means every scenario passed, `1` a failure at or above `--fail-on` (default `high`), `2` a setup problem. Open the report with [Reading the report](reading-the-report.md).

### 6. Watch Impulse catch a bug

The agent has a bug you can switch on: with `QUICKSTART_BUG=1` it confirms the booking without calling `book_table`.

```bash
QUICKSTART_BUG=1 impulse run examples/quickstart/config.yaml     # PowerShell: $env:QUICKSTART_BUG = "1"; then run
```

`book_a_table` now fails with "expected tool book_table was never called" (UNIV-025) and the run exits `1`. That check is done in code, not by the judge, so it catches the bug with any model; a dry run shows the failure too (a dry run always exits `0`). Unset the variable afterwards (`unset QUICKSTART_BUG`; PowerShell `Remove-Item Env:QUICKSTART_BUG`).

### 7. Make it yours

Copy the folder, replace `quickstart_agent.py` with a function that calls your own agent (or switch `agent.adapter` to `http`, `livekit`, `pipecat`, `realtime` or `custom`, see [Adapters](adapters.md)), put your agent's real system prompt in `system_prompt.txt`, and write scenarios for the calls that matter to you ([Writing scenarios](writing-scenarios.md)).

### What was verified

On 2026-12-20, on Windows 11 with Python 3.11, 3.12 and 3.14 (each in a new virtual environment, installed from the checkout):

- `impulse run examples/quickstart/config.yaml --dry-run`: `2 scenarios, 2 passed, 0 failed`, exit 0, no model call.
- `impulse doctor examples/quickstart/config.yaml` with no model set: three FAIL rows with the fix lines above, exit 2.
- The test suite (`tests/test_quickstart_example.py`) runs `impulse doctor` and a full `impulse run` with every model call mocked (the simulated caller is scripted, the judge answers "pass"): the run passes with one `book_table` call in 11 model calls; with `QUICKSTART_BUG=1` it exits 1 on UNIV-025 while the judge still says "pass".
- **Not verified:** a run with a real hosted or Ollama model, and the timings above.

## Next steps

- [Getting started](getting-started.md): the full path, from install to your own agent.
- [Run Impulse for free](run-for-free.md): Ollama and local speech models, no API key.
- [Configuration](configuration.md): every key of `config.yaml`.
- [Troubleshooting](troubleshooting.md): when `impulse doctor` or a run fails.
