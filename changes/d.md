# Track D: shared-file text (API server, detectors, Detectif)

Ready-to-paste text for the shared files Track D may not edit. New pages written by Track D:
`docs/api-server.md`, `docs/detectors.md`.

## CHANGELOG

Under `## Unreleased` in `docs/changelog.md`:

```markdown
### Added
- **Self-hosted API: `impulse serve`** (extra `impulse-evals[server]`: FastAPI, uvicorn, python-multipart). `POST /runs` (a config file in the server folder, optional uploaded dataset, `dry_run`, `fail_on`, `sample`, `repeat`), `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/report?format=json|html`, `POST /datasets` (the same import and local PII redaction as `impulse dataset import`, always redacted), `GET /health`; OpenAPI at `/docs`. Runs are `impulse run` in a background worker (at most `--max-concurrent-runs` at a time) with statuses `passed` / `failed` / `inconclusive` / `config_error` / `validated` / `error` that follow its exit codes; an uncertain run is never `passed`. Bearer token from `IMPULSE_SERVER_TOKEN`; binds 127.0.0.1 by default and refuses a public address without a token (unless `--allow-no-token`). Request bodies are size-limited; config paths cannot leave the server folder. Self-hosted and single-tenant.
- **Optional audio detectors** (`detectors:` in config.yaml; off by default, report-only by default, no built-in threshold): VOICE-041 local signal-to-noise estimate, VOICE-043 a vendor-neutral HTTP detector template (any detection service: multipart upload, one number from the JSON answer, Idempotency-Key, 429 backoff), VOICE-045 Detectif deepfake (Aletheia), VOICE-047 Detectif call answer (Noesis). Results are informational in the report and run.json until a `threshold` is set; a detector that fails is "detector unavailable", never a pass or a fail (with a threshold, the scenario has no verdict). `impulse run --dry-run` lists detector checks and audio minutes.
- **Detectif integration** (`DETECTIF_API_KEY`, REST only): `store_audio=false` / `record=false` by default, a rate-limited queue with backoff on HTTP 429, speech measured locally so too-short audio is never sent, non-WAV audio converted locally for Noesis, streamed Noesis answers with progress. Not run on Impulse's own synthetic audio unless asked (`allow_synthetic_audio`). A one-time notice says that call audio leaves the machine and that text redaction does not apply to audio.
- `impulse dataset detect NAME --config FILE`: detectors on the recordings (`audio_path`) of imported calls; results in `.impulse/datasets/NAME/detectors.json` (findings, never labels).
- `impulse dataset triage --config FILE` with `detectif_call_answer` enabled: calls that reached voicemail, an IVR / hold queue or a carrier announcement are suggested `not_agent_failure` and get no judge call.
- Scenario packs `deepfake-caller` (a synthetic-voice caller pushing for a sensitive action) and `outbound-answering` (voicemail greeting, full mailbox, spoken menu, call screener).
- `IMPULSE_SERVER_TOKEN` and `DETECTIF_API_KEY` are redacted like the provider keys.
```

## ROADMAP

Move to done: "Self-hosted API", "Optional detection metrics (plugin interface + Detectif.ai)". Add or keep as planned:

```markdown
- **API server: multi-user access and HTTPS built in.** Today `impulse serve` is single-tenant with one bearer token and plain HTTP (put it behind a reverse proxy for HTTPS). Per-user tokens, scopes and run cancellation are planned.
- **Detectors on live calls.** Detectif's WebSocket streams (live deepfake verdicts, live call-answer events, close code 4429) are not used; Impulse uploads finished recordings over REST only.
- **Cloned-voice caller.** The `deepfake-caller` pack uses Impulse's own synthetic voice; cloning a specific speaker's voice for the test is planned.
- **Machine-answered outbound calls, more realistic.** A real beep tone, keypad (DTMF) menus, hold music, and a voicemail greeting that starts before the agent speaks are planned for `outbound-answering`.
- **Detector results in `impulse dataset show` and the run report's production section.** Today `impulse dataset detect` prints them and writes `detectors.json`.
```

## README

In the feature list:

```markdown
- **Run Impulse as a service.** `impulse serve` (extra `[server]`) gives your platform a small self-hosted API to start runs, fetch reports and upload production calls (redacted locally). See [API server](docs/api-server.md).
- **Optional audio detectors.** A local noise check, any HTTP detection service, and Detectif's deepfake and "who answered" checks: report-only unless you set a threshold, and voicemail / IVR calls stop counting as agent failures in triage. See [Detectors](docs/detectors.md).
```

## docs index

Add to the docs navigation in `docs/index.md`:

```markdown
- [API server](api-server.md): `impulse serve`, a self-hosted API to start runs, read reports and upload production calls.
- [Detectors](detectors.md): optional audio checks (SNR, HTTP template, Detectif deepfake and call answer), report-only unless you set a threshold.
```

Suggested places: API server after "CI and pytest"; Detectors after "Voice testing". The new pages have no `<!-- docs-nav -->` footer. Add both to `DOC_PAGES` in `tests/test_docs_examples.py` once the README links them.

## CLI reference

For `docs/cli.md`:

```markdown
### impulse serve

The self-hosted API ([API server](api-server.md)); needs `pip install "impulse-evals[server]"`. Token: `IMPULSE_SERVER_TOKEN`.

| option | default | meaning |
|---|---|---|
| `--host` | `127.0.0.1` | address to listen on |
| `--port` | `8787` | port (`0`: any free port) |
| `--root` | `.` | project folder (configs; `.impulse/` for runs and datasets) |
| `--max-concurrent-runs` | `1` | runs at the same time |
| `--max-upload-mb` | `50` | largest dataset upload |
| `--run-timeout` | `3600` | seconds before a run is stopped |
| `--allow-no-token` | off | listen on a non-loopback address without a token (unsafe) |

Exit 2 when the extra is missing, `--root` is not a folder, or a non-loopback `--host` has no token without `--allow-no-token`. `POST /datasets` takes `overwrite=true` to replace an existing dataset (409 otherwise).

### impulse dataset detect

`impulse dataset detect NAME --config FILE [--sample N] [--yes]`: the enabled `detectors:` of FILE on each call's recording ([Detectors](detectors.md)). Prints what will be sent and asks on a terminal (`--yes` skips). Writes `.impulse/datasets/NAME/detectors.json`. Exit 0 when the checks ran (unavailable detectors are listed as such); 2 when FILE enables no detector or no call has a recording that can be found.

New option behaviour: `impulse dataset triage NAME --config FILE` uses `detectif_call_answer` from FILE when it is enabled (non-human calls become `not_agent_failure`). `impulse run --dry-run` adds "Detectors ..." lines (checks and audio minutes per detector).
```

## configuration

For `docs/configuration.md`:

```markdown
### detectors

Optional audio detectors ([Detectors](detectors.md)); none by default. A list; every entry has `detector` and the common keys:

| key | default | meaning |
|---|---|---|
| `detector` | required | `snr`, `http`, `detectif_deepfake`, `detectif_call_answer` |
| `enabled` | `true` | `false` keeps the entry without running it |
| `name` | none | label in the report |
| `threshold` | none | none = report-only; a number makes the result count (see the detector) |
| `audio` | `agent` (snr), `recording` (http), none (Detectif) | what it hears in `impulse run`: `agent`, `caller`, `recording` |

`http`: `url` (required, http/https, no credentials or key in it), `api_key_env`, `auth_header` (`Authorization`), `file_field` (`file`), `form` (`{}`), `score_field` (`score`), `label_field`, `flag_labels` (`[]`), `fail_when` (`above` / `below`), `timeout_s` (60), `max_retries` (2), `max_concurrent` (2), `idempotency_key` (`true`).

`detectif_deepfake` and `detectif_call_answer`: `allow_synthetic_audio` (`false`; required with `audio`), `remote_channel` (0 / 1, stereo recordings), `max_per_minute` (10), `max_concurrent` (3), `max_retries` (3), `base_url`. Deepfake: `store_audio` (`false`), `min_speech_s` (2, at least 2), `timeout_s` (300), `threshold` 0-1. Call answer: `record` (`false`), `language` (`en` / `hi`), `min_confidence` (0.8, at least 0.8), `timeout_s` (180, at least 120); no `threshold`.

Environment: `DETECTIF_API_KEY` (Detectif), and the variable named by an `http` detector's `api_key_env`; all redacted from every output.
```

Also, under the server: no `config.yaml` keys. Environment: `IMPULSE_SERVER_TOKEN` (bearer token of `impulse serve`; redacted from every output).

## metrics

For `docs/metrics.md` (new rows; the IDs follow VOICE-039, odd only; they come from `detectors:`, not from a scenario's `metrics:` list):

```markdown
### Detector metrics (optional, docs/detectors.md)

Produced only by a `detectors:` entry. Without `threshold` they are informational (shown, never counted); a detector that fails is skipped with "detector unavailable: ...", never a pass or a fail.

| ID | name | value | with `threshold` |
|---|---|---|---|
| VOICE-041 | Signal-to-noise ratio (estimate) | estimated SNR in dB (local; capped at 60) | poor when below the threshold |
| VOICE-043 | HTTP detector | the number at `score_field` of your service's answer | poor when above (or, with `fail_when: below`, below) the threshold |
| VOICE-045 | AI-generated speech (Detectif) | Detectif's score 0-1; verdict `real` / `fake` | poor when the verdict is `fake` and the score is at or above the threshold |
| VOICE-047 | Who answered (Detectif) | confidence of the final answer (human, voicemail, ivr, hold, call_screener, ai_agent, announcement, unknown) | no threshold: always informational |

With a threshold, a poor detector result fails the scenario (it gates at `--fail-on any`); an unavailable one leaves the scenario without a verdict (exit 3 when nothing else failed).
```

## FAQ

```markdown
### Can my platform call Impulse over HTTP?
Yes: `impulse serve` (extra `[server]`) is a small self-hosted API for one team. Start runs of the configs in its folder, poll their status, download `report.html` or `run.json`, and upload production calls (redacted on the server, like `impulse dataset import`). See [API server](api-server.md).

### Why does Impulse not run the deepfake check on my test calls?
Impulse's simulated caller and your agent's text-to-speech are both synthetic, so a deepfake detector always calls them "fake". That is noise, not a finding. Run it on real call recordings (`impulse dataset detect`), or set `audio` with `allow_synthetic_audio: true` if you really want it. See [Detectors](detectors.md).

### Does my call audio leave my machine?
Only with a Detectif detector or an HTTP detector enabled: then the recordings go to that service. Text redaction does not apply to audio. Impulse asks Detectif not to keep the audio (`store_audio=false`, `record=false`). See [Detectors](detectors.md).
```

## SKILL.md

```markdown
### API server
- `impulse serve` (needs `pip install "impulse-evals[server]"`; token in `IMPULSE_SERVER_TOKEN`; 127.0.0.1 by default). Never suggest `--allow-no-token` or a public `--host` without a token and HTTPS in front.
- Statuses: `passed` / `failed` / `inconclusive` (exit 3: not a pass) / `config_error` / `validated` (dry run) / `error`.

### Detectors (optional)
- `detectors:` in config.yaml: `snr` (VOICE-041), `http` (VOICE-043), `detectif_deepfake` (VOICE-045), `detectif_call_answer` (VOICE-047). Off by default; report-only unless the user sets `threshold` (never invent a threshold).
- "detector unavailable" is not a result: never report it as a pass or a fail.
- Detectif needs `DETECTIF_API_KEY` and uploads audio (text redaction does not apply): tell the user before enabling it. Do not run the deepfake check on Impulse's own synthetic audio; use `impulse dataset detect <name> --config config.yaml` on real recordings.
- Triage of outbound datasets: `impulse dataset triage <name> --config config.yaml` with `detectif_call_answer` enabled leaves voicemail / IVR / unanswered calls out of agent failures.
```

## Needs from other tracks

- **Track S / lead (doctor):** add to `impulse doctor`:
  - `impulse_evals.server.checks.server_doctor_rows()`: the server extra and whether `IMPULSE_SERVER_TOKEN` is set (never its value). Imports no FastAPI.
  - `impulse_evals.detectors.checks.detector_doctor_rows(cfg)`: one row per enabled detector (report-only or threshold, key variable set or not, `store_audio` / `record`), `DETECTIF_API_KEY` set or not, and an INFO row when pydub is missing (non-WAV recordings). No network call. Empty list when the config has no detectors.
  - Both return `(status, label, detail)` tuples with status `PASS` / `FAIL` / `INFO`; pass the texts through the doctor's redactor as usual. Suggested place: after the voice / noise rows.
- **Track A (datasets):** `impulse dataset show` could list `detectors.json` (written by `impulse dataset detect`) next to triage and clusters; Track D did not edit `show_command`. The triage hook is wired in `cli_datasets.triage_command` (one call to `impulse_evals.detectors.datasets.configure_triage_classifier`, before the cost question).
- **Lead / merge:** shared files touched (small, grouped, commented "Track D"): `pyproject.toml` (`server` extra; the same packages added to `dev` so CI runs the server tests), `impulse_evals/config.py` (`INTEGRATION_KEY_NAMES` in `secret_values` / `static_key_names`; `detectors:` field and its import), `impulse_evals/metrics/base.py` (`DETECTOR_METRIC_IDS`), `impulse_evals/runner.py` (detector hook after evaluation; detector key names in the config redactor), `impulse_evals/cli.py` (Detectif notice in `run_command`, detector lines in the `_finish_run` dry-run block, `serve` and `dataset detect` registrations at the end), `impulse_evals/cli_datasets.py` (triage hook), `impulse_evals/scenario_packs/__init__.py` (two `PACK_FILES` entries).

## Questions for the user

- `POST /runs` accepts only config files already in the server folder (a config names agent code that Impulse imports, so accepting configs over HTTP would let any token holder run code). Is that the right default, or should an opt-in `--allow-inline-config` exist?
- Noesis answers `final: null` when no speech was heard. Impulse treats that as `unknown` (the call is triaged as usual) rather than `no_answer`, because a recording with only silence may still be an agent problem. Should "no speech heard" count as `no_answer` and be excluded?
- The call-answer labels `call_screener` and `ai_agent` (in the live docs, not in the spec) stay `unknown` in triage (not excluded). Should an AI agent or a call screener answering count as "did not reach a person"?
- A detector with a threshold fails a scenario only at `--fail-on any` (detector metrics are not severity high), but when it is unavailable the scenario has no verdict at every level (exit 3), so a broken gating detector never goes unnoticed. Keep this, or should detectors get a `severity` (so a crossing can gate at `high` too, and an unavailable one only at that level)?
- The deepfake check on real recordings sends only the caller's speech (by turn timestamps, or a stereo channel via `remote_channel`); mono recordings without timestamps are not sent. OK, or should a mixed recording be sent with a warning?
```
