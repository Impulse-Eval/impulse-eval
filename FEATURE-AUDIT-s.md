<!-- SPDX-License-Identifier: Apache-2.0 -->
# Feature audit, Track S (Step 7: easier setup)

Worktree `impulse-wt-s`, branch `feat/setup`, based on `integration` at `4dcdac8` (Tracks A, B and C
merged). Audited 2026-12-20. Repo slug: `Impulse-Eval/impulse-eval`.

| Step | Feature | Status at start | Evidence |
|---|---|---|---|
| 7 | Doctor: unsupported Python | exists (no fix text) | `cli.py _python_row` (FAIL below 3.11); nothing for a Python newer than the tested 3.14 |
| 7 | Doctor: missing keys | exists (no fix text) | `cli.py _model_rows` (ConfigError "X is not set ..."), `_key_row` (LiveKit, HTTP, Realtime keys) |
| 7 | Doctor: invalid keys | partial | only through the 5-token ping (`_Pinger`): a rejected key is a FAIL with the provider's text; no offline check for keys pasted with quotes, spaces or line breaks, or a left-in placeholder |
| 7 | Doctor: missing optional extras | partial | `livekit extra` row, `pipecat.evals` row (eval mode), `local_hf` / `local_light` ConfigError texts in the voice rows, Track B `[hf-local]` rows (`hf/doctor.py`); nothing for the `realtime` extra (websockets >= 13) |
| 7 | Doctor: audio dependencies | missing | pydub / ffmpeg (needed for non-WAV audio, `voice/audio_utils.ensure_wav`) never checked; `audioop` is gone from Python 3.13+ (the `voice` extra adds `audioop-lts`) |
| 7 | Doctor: unreachable agent URL | partial | HTTP (TCP connect, `_http_rows`), Pipecat and Realtime (handshakes); LiveKit says "not checked by impulse doctor" |
| 7 | Doctor: dataset files that fail validation | missing | no `datasets` rows; Track A offers `impulse_evals.datasets.formats.validate_dataset_file` (changes/a.md, Needs from other tracks) |
| 7 | Doctor: a plain-language fix for each check | missing | rows carry the error only; some texts include a command (`pip install ...`), most do not say what to do |
| 7 | 5-minute example agent + config | partial | `examples/config.yaml` + `examples/sample_agent.py` is an echo agent (dry run only: a real run grades an echo, which fails most checks); `examples/free/config.yaml` needs Ollama and local speech models (voice, slow, not verified) |
| 7 | PyPI metadata (urls, readme, classifiers, keywords, requires-python) | partial | `pyproject.toml`: readme, requires-python `>=3.11`, classifiers, keywords, licence; no `[project.urls]`, no `authors`, no OS / licence-family / topic classifiers |
| 7 | Extras from Tracks A-C declared | exists, to check | `realtime`, `hf-local`, `[project.entry-points.pytest11]` in `pyproject.toml` |
| 7 | sdist / wheel contents | partial | sdist excludes the old planning files and `.github/`; not the new `PROGRESS-*.md`, `FEATURE-AUDIT*.md`, `changes/`, `RELEASE-CHECKLIST.md`, `action.yml` question open; `tests/test_packaging.py` checks the old list |
| 7 | `twine check` / clean `python -m build` | missing | never run; README uses relative links (render as broken links on PyPI) |
| 7 | `RELEASE-CHECKLIST.md` | missing | n/a |
| 7 | Fresh-venv walkthrough of the README quick start | missing | not recorded anywhere |

Not in scope for Track S (Track D builds them now): doctor checks for `impulse serve` and the detectors.
