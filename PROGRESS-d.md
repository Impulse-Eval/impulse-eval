<!-- SPDX-License-Identifier: Apache-2.0 -->
# Progress, Track D (Steps 27, 29)

Branch `feat/api-detectors` (worktree `impulse-wt-d`), based on `integration` at `4dcdac8`.

## Done
- Step 1: inventory of Steps 27 and 29 in `FEATURE-AUDIT-d.md`, Detectif live docs read and recorded.

- Step 27: `impulse serve` (`impulse_evals/server/`, `impulse_evals/cli_serve.py`, `[server]` extra, also in `dev`), `tests/test_server_api.py` (47), `docs/api-server.md`, `changes/d.md`. `IMPULSE_SERVER_TOKEN` and `DETECTIF_API_KEY` added to the redaction key names (`config.INTEGRATION_KEY_NAMES`).

- Step 29a: `impulse_evals/detectors/` (config, base, audio, snr, http, hook, estimate); `detectors:` in `config.ProjectConfig`; runner hook after evaluation; dry-run lines in `cli._finish_run`; `metrics.base.DETECTOR_METRIC_IDS` (VOICE-041/043/045/047); `tests/test_detectors.py` (43).

- Step 29b: `detectors/detectif.py` (Aletheia VOICE-045, Noesis VOICE-047, streamed answers, 429 backoff, shared limiter), `detectors/datasets.py` (Noesis classifier for triage, `impulse dataset detect`), `detectors/notice.py`, `detectors/checks.py`, `cli_detectors.py`, triage hook in `cli_datasets.py`, notice in `cli.run_command`, packs `deepfake-caller` / `outbound-answering`, `docs/detectors.md`, `changes/d.md`; `tests/test_detectif.py` (47).

- Independent review of the diff (fresh-eyes subagent) and fixes (33a6ace): loopback Host / cross-site Origin checks without a token, last run-ID line plus run.json check, upload overwrite (409) and one import at a time, 413 for chunked bodies, crash = `error`; threshold detectors need voice mode (config error), Noesis 409 retry, malformed Noesis final answers = unavailable, partial reads of long recordings, per-loop limiters.
- Full suite on 3.12 before the review fixes: 5057 passed, 18 skipped.

- Full suite after the review fixes (one at a time): 3.12 5070 passed / 18 skipped; 3.11 5070 / 18; 3.14 5070 / 18.

## Next
- Nothing: Track D is done. Report sent to the lead.

## Last commit
- (see git log)
