<!-- SPDX-License-Identifier: Apache-2.0 -->
# Feature audit, Track D (Steps 27, 29)

Worktree `impulse-wt-d`, branch `feat/api-detectors`, based on `integration` at `4dcdac8` (Tracks A, B and C merged). Audited 2026-12-20. Repo slug: `Impulse-Eval/impulse-eval`.

## Inventory

| Step | Feature | Status at start | Evidence |
|---|---|---|---|
| 27 | `impulse serve` command | missing | `impulse_evals/cli.py` registers run, report, compare, doctor, init, generate, convert-failure, calibrate, dataset, scenario-pack, models; no `serve` |
| 27 | `impulse-evals[server]` extra (FastAPI, uvicorn) | missing | `pyproject.toml` extras: livekit, pipecat, voice, local, light, dev, realtime, hf-local |
| 27 | Run code path to reuse | exists | `cli.run_command` (exit codes 0 pass / 1 judged failure / 2 config error / 3 no verdict, `gate.py`), writes `.impulse/runs/<run_id>/run.json` and `report.html` (`reporter.write_run_files`) |
| 27 | Dataset import + PII redaction to reuse for uploads | exists | `datasets/store.py import_dataset` (redaction with `pii.PiiRedactor`, secrets first), `datasets/formats.py read_dataset` / `FORMATS` |
| 27 | Key redaction to reuse | exists | `config.redact`, `config.secret_values` (standard names, `*_API_KEY` wildcard), `cli._redact` |
| 29a | Detector plugin interface | missing | no `detector` anywhere in `impulse_evals/` |
| 29a | Local SNR / noise detector | missing (noise *simulation* exists) | `voice/noise.py` mixes noise at a target SNR; nothing measures SNR of recorded audio |
| 29a | HTTP detector template | missing | n/a |
| 29a | Metric IDs | highest is VOICE-039 | `metrics/base.py KNOWN_METRIC_IDS` (UNIV-001..025, VOICE-001..015, 027..039, CHAT-001..005; odd only). Gaps VOICE-017..025 and VOICE-033 are referenced nowhere but are not reused. New IDs: VOICE-041, 043, 045, 047 |
| 29a | Per-scenario audio to analyse | exists (voice mode only) | `runner._VoiceSession`: `Turn.audio_path` per turn (`audio/<stem>_<n>_user.wav` / `_agent.wav`), `CallTranscript.recording_path` (stereo: caller left, agent right) |
| 29a | Report-only results in report and run.json | exists (pattern) | `MetricResult.informational` is shown with an "informational" badge (`reporter.py`) and never counted (`models.compute_passed`, `gate._poor`) |
| 29b | Detectif deepfake (Aletheia) provider | missing | n/a |
| 29b | Detectif call-answer (Noesis) provider | missing | n/a |
| 29b | Call-answer hook in dataset triage | exists (Track A) | `datasets/call_answer.py` (`CallAnswerClassifier`, `configure_call_answer_classifier`, `classify_safely`, labels human / voicemail / ivr / no_answer / unknown); `cli_datasets.triage_command` uses `configured_call_answer_classifier()`; nothing configures one |
| 29b | Dry-run estimates hook | exists | `cli._finish_run` (`hf.report.dry_run_lines`, Track B) and `cli_datasets.print_dry_run_estimate` (Track A) |
| 29b | Scenario packs to extend | exists (Track A) | `scenario_packs/__init__.py PACK_FILES`, YAML per pack |
| 29b | Doctor | owned by Track S now | do not edit `doctor_command`; expose check functions instead |

## Third-party formats confirmed (live docs win over the spec)

Read 2026-12-20 from https://platform.detectif.ai/docs/ (HTML), https://platform.detectif.ai/docs/deepfake-detection.md and https://platform.detectif.ai/docs/noesis.md (the WebFetch tool could not connect; the pages were downloaded with PowerShell `Invoke-WebRequest`).

Shared (https://platform.detectif.ai/docs/, "Requests per account", "Stored audio", "Errors"):
- Auth `Authorization: Bearer <key>`; a key in a URL (`?api_key=`) is refused with `400 api_key_in_url`.
- Limits per account, all APIs together: before buying credits 10 checks a minute, 3 checks at the same time, 3 Noesis calls at once; after buying credits 60 / 10 / 10. "Checks a minute counts every check from REST, MCP and the dashboard, and every Noesis call or recording started." Over a limit: `429` with `Retry-After`; `503` busy also carries `Retry-After`; retry with the same `Idempotency-Key`.
- Error body: `{"error": {"type", "code", "message", "param"}, "request_id"}`; use `error.code`.
- `Idempotency-Key` (1-128 characters, 24 h): a retry returns the stored result, not billed again (`idempotent_replay: true`).

Deepfake / Aletheia (https://platform.detectif.ai/docs/deepfake-detection.md):
- `POST https://platform.detectif.ai/v1/deepfake/detect`, multipart field `file`, form field `store_audio` (default **true**; Impulse sends `false`).
- Formats: WAV, MP3, FLAC, OGG/Opus, WebM, M4A/AAC, AIFF; at most 100 MB; up to 300 s (`422 audio_too_long`); at least 2 s of speech (`422 insufficient_speech`, not charged); 10 s+ of speech gives far fewer false alarms (4.2% vs 0.45% false "fake" on the first 4 vs 10 s).
- Response: `result.verdict` `real` | `fake` (`not_sure` is listed for old clients and "never returned"; Impulse treats it, or any other value, as detector unavailable), `result.score` 0-1 (higher = more likely AI), `result.duration_seconds`, `result.scored_seconds`, optional `result.segments`, `operation_id`, `request_id`, `model.name` / `model.version`, `credits`, `idempotent_replay`.
- Differs from the spec: also accepts AIFF; 408 upload timeout (whole file within 120 s); 502 / 504 failures (no credits used).
- Retention: an uploaded file is stored 30 days unless `store_audio=false` (then the audio is discarded after the check; the result is kept 30 days).

Call answer / Noesis (https://platform.detectif.ai/docs/noesis.md):
- `POST https://api.noesis.detectif.ai/v1/detect/file`, multipart field `file`; form fields `call_id` (<= 200 characters), `language` (`en` / `hi`, optional), `remote_channel` (0 / 1, stereo), `transcripts` (default true; Impulse sends `false`), `record` (default **true**; Impulse sends `false`).
- WAV only: 8/16/24/32-bit PCM, 32/64-bit float, G.711 mu-law / A-law; any sample rate; mono or stereo; 1 s to 15 min; at most 50 MB. Only the first minute is analysed and billed.
- The `200` response sends a newline about every 5 s, then one JSON object: `{"type": "result", "session_id", "call_id", "file", "first", "final", "timeline": [{"seq", "t", "label", "category", "confidence", "previous_label", "change", "reason"?}], "transcript"?, "usage"?, "operation_id", "billed_seconds", "credits"?, "idempotent_replay"}` or `{"type": "error", "code", "error", "status"}`. `first` / `final` are `null` when no speech was heard. Set a total timeout of at least 2 minutes.
- Labels (differs from the spec): `human`, `ivr`, `hold`, `ai_agent`, `call_screener`, `voicemail`, `announcement` (busy / invalid number / switched off), `unknown`; categories `human` / `machine` / `unknown`. There is no `unavailable` or `machine` label in the live docs; Impulse still maps them if they appear.
- Errors: 400, 401, 402, 403, 408, 409 (same key still running), 413, 415 (not WAV), 422 (`audio_too_short`, `audio_too_long`, `idempotency_key_reuse`), 429 (`concurrency_limited`, `rate_limited`, `Retry-After`), 500, 503.
- Retention: recorded (audio and transcript) for 30 days unless `record=false`; the answers stay in the session.

Not used: Noesis WebSocket stream (`wss://api.noesis.detectif.ai/v1/detect/stream`, close code 4429), the deepfake live stream, MCP, Eidos (out of scope). Impulse only uploads finished recordings over REST.

## Plan (additive)

- `impulse_evals/server/` (new): FastAPI app, job manager (subprocess `python -m impulse_evals run`, the same code path and exit codes as `impulse run`), auth, size limits; `impulse serve` registered from `impulse_evals/cli_serve.py`.
- `impulse_evals/detectors/` (new): interface, config models, SNR and HTTP detectors, Detectif clients, run hook, Noesis call-answer classifier, notice, dry-run estimate, doctor check functions.
- Shared files, small and grouped with a "Track D" comment: `pyproject.toml` (`server` extra), `config.py` (`detectors:` block, two key names for redaction), `metrics/base.py` (four IDs), `runner.py` (one call after evaluation), `cli.py` (registration, dry-run lines), `cli_datasets.py` (triage uses the configured detector), `scenario_packs/__init__.py` (two packs).
