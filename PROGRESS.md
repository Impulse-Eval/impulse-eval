!-- SPDX-License-Identifier: Apache-2.0 -->
# Progress

Combined from the per-track files PROGRESS-a, -b, -c (Merge 1) and PROGRESS-d, -s (final session). The per-track files are removed in the final step.

## Merge 1 (integration branch)

- `integration` created from `main` (1fd5158).
- Merged `feat/datasets` (Track A, 00e7fbb): clean. Merge commit 29fb93d.
- Merged `feat/qa-ci` (Track C, f2126c9): conflict in `impulse_evals/cli.py` run options (kept both sides). Cross-track fixes: `gate.is_diverged` now reads Track A's `ScenarioResult.diverged` reason string (before, a diverged replay was classified as a normal scenario); JUnit reads `source`, `call_id`, `dataset`, `mode` and `cluster` from `ScenarioResult.origin`; the dataset dry-run LLM-call estimate is multiplied by `--repeat`. Merge commit 0e0db12, follow-up 8f1f77d.
- Merged `feat/realtime-hf` (Track B, 75e7ca8): conflict in `impulse_evals/cli.py` command registrations (kept both). Cross-track fix: Track B's dry-run HF estimate landed inside Track C's `_finish_run` without `toml` (every dry run raised NameError); fixed, and the estimate counts `--repeat` copies. Merge commit 1bd5ef6.
- Full suite on 3.12: 4814 passed, 15 skipped after A + C; 4920 passed, 18 skipped after A + C + B.
- Wave 2 (Track D `feat/api-detectors`, Track S `feat/setup`) started from `integration` at 4dcdac8.

## Track A

Track A progress (branch feat/datasets)

#### Done
- Step 1: FEATURE-AUDIT-a.md.
- Step 3: dataset import (JSONL, CSV, LiveKit, Pipecat; formats confirmed from livekit-agents 1.9.6 and
  pipecat-ai 1.12.0 source), local PII redaction (`impulse_evals/pii.py`, composed with key redaction),
  `.impulse/datasets/<name>/`, `impulse dataset import|list|show|to-scenarios|remove`, `datasets:` config
  block, `impulse run --sample`, dry-run counts and LLM estimate, replay mode with "diverged" (never a
  failure), report source labels and production section, `impulse generate --dataset`, convert-failure on
  the shared extraction engine (`datasets/extract.py`), docs/production-datasets.md.
- Step 15: `impulse dataset triage|label`, `CallAnswerClassifier` hook (`datasets/call_answer.py`).
- Step 17: `impulse dataset cluster` (llm / keywords), clusters in show + report, `to-scenarios --per-cluster`.
- Step 5: scenario packs (`impulse_evals/scenario_packs/`, `scenario_packs:` config, `impulse scenario-pack`), docs/scenario-packs.md.
- Independent review pass (subagent) done; all 14 findings fixed with tests (commit 087417d).
- changes/a.md written.

- Full suite: 3.11, 3.12, 3.14 each 4710 passed, 15 skipped (2026-12-20).

#### Next
- Nothing; track complete. Waiting for the lead's merge.

#### Last commit
- see git log (track complete after "chore: Track A progress final")

## Track B

Track B progress (Steps 1, 11, 13, 14)

Branch `feat/realtime-hf`, worktree `C:\Users\HP\Desktop\impulse-wt-b`.

#### Done
- Step 1: inventory of Steps 11/13/14 and confirmed third-party formats -> `FEATURE-AUDIT-b.md`.
- Step 11: `adapter: realtime` (`impulse_evals/adapters/realtime_adapter.py`), `agent.realtime` config
  block (`config.py`), runner factory / entrypoint / redactor, doctor handshake rows (`cli.py`), extra
  `[realtime]`, tests (`tests/test_realtime_adapter.py` with `tests/realtime_fake.py`, a local fake
  WebSocket server on port 0), `docs/realtime-adapter.md`, `examples/realtime_hf/config.yaml`,
  `changes/b.md`. Full suite 3.12: 4633 passed, 15 skipped.

- Step 13: HF LLMs through LiteLLM: `PROVIDER_KEY_NAMES["huggingface"] = "HF_TOKEN"` (config.py),
  `impulse_evals/hf/{__init__,config,hub}.py` foundation, `tests/test_hf_llm.py` (11 + 1 live skipped),
  `docs/hugging-face.md` (LLM part), changes/b.md.

- Step 14 (in progress, tests green): hf/{routes,voice,doctor,models_cli,report}.py, local_hf
  LocalHFPipelineSTT, factories, VOICE_PROVIDERS + voice keys, [hf-local] extra, cli doctor/dry-run/models,
  runner redactor + "Models used:" note, docs/hugging-face.md, examples/realtime_hf/config.fully-hf.yaml,
  tests test_hf_voice.py / test_hf_doctor_models.py. Review findings fixed (response ownership in the
  realtime adapter, absolute audio pacing, HUGGINGFACE_API_KEY fallback, no silent local fallback on Hub
  errors, public endpoints, download notice before the run, malformed local STT output, cache key).

- Final full suite (commit 19da3dd): 3.11 4695 passed / 18 skipped; 3.12 4695 / 18; 3.14 4695 / 18.
  Skipped include the 3 opt-in live Hugging Face smoke tests (need HF_TOKEN + IMPULSE_HF_LIVE_*).

#### Next
- Track B done; waiting for the lead (merge, shared-docs text in changes/b.md, questions for the user).

#### Last commit
- see `git log -1`

## Track C

Track C progress (QA / SDET: steps 19, 21, 23, 25)

Worktree `C:\Users\HP\Desktop\impulse-wt-c`, branch `feat/qa-ci`.

#### Done
- Step 1: inventory in `FEATURE-AUDIT-c.md`.
- Step 19: `impulse_evals/gate.py` (outcome per scenario, exit codes 0/1/2/3), `impulse_evals/junit.py`
  (`--junit-xml`), `run_command` wiring (`_finish_run`), exit 3 for no-verdict-only runs and for an
  infrastructure error that ends the run; `docs/ci-and-pytest.md` (exit codes, JUnit),
  `docs/ci-integration.md` updated; existing exit-code tests updated (1 -> 3 for scenario errors);
  `changes/c.md`. Full suite 3.12 green after the fix of two adapter matrices.

- Step 21: `impulse_evals/repeat.py` (`--repeat N`, grouping, `repeat.json`, flaky warnings), `--pass-rate`
  (threshold in `gate.verdicts`), docs section, `tests/test_repeat_runs.py`. Full suite 3.12: 4655 passed, 15 skipped.
- Step 23: `impulse_evals/pytest_plugin.py` (`pytest11` entry point `impulse`; fixture, `--impulse-scenarios`),
  `tests/test_pytest_plugin.py` (pytester, in-process). Full suite 3.12: 4668 passed, 15 skipped.
- Step 25: `action.yml` (composite), `impulse_evals/github_summary.py` (job summary + annotations),
  `tests/test_github_action.py` (runs the steps with MinGit's bash 5.3: no coreutils, so builtins only).
  Full suite 3.12: 4691 passed, 15 skipped.

- Review pass: added `include-hidden-files: true` to the artifact upload (and to the ci-integration.md workflow), a
  diverged-only run skips (never passes) in pytest, a dry run with --repeat shows no pass rate.
- Final full suites: 3.11 / 3.12 / 3.14: 4692 passed, 15 skipped each.

#### Next
- Nothing: track done. Lead: merge, apply changes/c.md, rebuild the skill reference.

#### Last commit
- see `git log` (branch feat/qa-ci)

## Final session (integration branch)

- Merged `feat/api-detectors` (Track D, f0ce952): clean. Merge commit 81e886b. Full suite on 3.12: 5070 passed, 18 skipped.
- Merged `feat/setup` (Track S, cd18a34): clean (auto-merged `impulse_evals/cli.py` and `pyproject.toml`). Merge commit e6f7053.
- Needs from other tracks: Track D's `detector_doctor_rows` and `server_doctor_rows` wired into Track S's `impulse doctor` with fix lines (31f57a8). Full suite on 3.12: 5156 passed, 23 skipped.
- Step 9 (agent skill, 4342068): SKILL.md covers every command; `npx skills add` for Claude Code and Codex plus a no-Node fallback in docs/skill.md; `tests/test_skill_commands.py`.
- Step 31 (docs): every `changes/*.md` text applied to README.md, docs/index.md, docs/changelog.md, ROADMAP.md, docs/cli.md, docs/configuration.md, docs/metrics.md, docs/faq.md, docs/getting-started.md, docs/adapters.md and SKILL.md; exit code 3 corrected in docs/compliance-packs.md and docs/concepts.md; the new pages added to `DOC_PAGES` and to the skill reference order; `changes/` and the per-track PROGRESS / FEATURE-AUDIT files removed.

### Decisions taken on the open questions (the user said: go with what you think is best)

Each is the conservative choice and can be reversed:

- Exit code 3 for "no verdict" is kept, including a high assertion with no verdict; `impulse compare` exit codes are unchanged (no exit 3 there).
- The flag stays `--pass-rate` (not `--min-pass-rate`).
- The judge prompt is unchanged (no speech-to-text note for voice runs); listed as "under consideration" in ROADMAP.md.
- `HF_TOKEN` is the documented key, with the `HUGGINGFACE_API_KEY` fallback kept.
- Unknown scenario keys named `source`, `dataset`, `call_id`, `failure_note`, `failure_turn`, `cluster` or `replay` stay validated (documented in the changelog under "Changed behaviour").
- No helper that writes LiveKit / Pipecat transcript files; no name-recognition extra yet (personal-name redaction is on the roadmap).
- Detectors: a crossed threshold gates at `--fail-on any` only, an unavailable gating detector leaves the scenario without a verdict at every level; Noesis "no speech heard" stays `unknown`; `call_screener` / `ai_agent` are not excluded from agent failures; `POST /runs` accepts only config files already in the server folder; mono recordings without caller timestamps are not sent to the deepfake check.
- README links stay relative; switching to absolute links is a pre-upload step in RELEASE-CHECKLIST.md. No authors added to `pyproject.toml`. The version stays 0.1.0 until the maintainer chooses.
- For the maintainer: time the 5-minute example once with a real model and add a row to docs/verified-setups.md.
## Track D

!-- SPDX-License-Identifier: Apache-2.0 -->
### Progress, Track D (Steps 27, 29)

Branch `feat/api-detectors` (worktree `impulse-wt-d`), based on `integration` at `4dcdac8`.

#### Done
- Step 1: inventory of Steps 27 and 29 in `FEATURE-AUDIT-d.md`, Detectif live docs read and recorded.

- Step 27: `impulse serve` (`impulse_evals/server/`, `impulse_evals/cli_serve.py`, `[server]` extra, also in `dev`), `tests/test_server_api.py` (47), `docs/api-server.md`, `changes/d.md`. `IMPULSE_SERVER_TOKEN` and `DETECTIF_API_KEY` added to the redaction key names (`config.INTEGRATION_KEY_NAMES`).

- Step 29a: `impulse_evals/detectors/` (config, base, audio, snr, http, hook, estimate); `detectors:` in `config.ProjectConfig`; runner hook after evaluation; dry-run lines in `cli._finish_run`; `metrics.base.DETECTOR_METRIC_IDS` (VOICE-041/043/045/047); `tests/test_detectors.py` (43).

- Step 29b: `detectors/detectif.py` (Aletheia VOICE-045, Noesis VOICE-047, streamed answers, 429 backoff, shared limiter), `detectors/datasets.py` (Noesis classifier for triage, `impulse dataset detect`), `detectors/notice.py`, `detectors/checks.py`, `cli_detectors.py`, triage hook in `cli_datasets.py`, notice in `cli.run_command`, packs `deepfake-caller` / `outbound-answering`, `docs/detectors.md`, `changes/d.md`; `tests/test_detectif.py` (47).

- Independent review of the diff (fresh-eyes subagent) and fixes (33a6ace): loopback Host / cross-site Origin checks without a token, last run-ID line plus run.json check, upload overwrite (409) and one import at a time, 413 for chunked bodies, crash = `error`; threshold detectors need voice mode (config error), Noesis 409 retry, malformed Noesis final answers = unavailable, partial reads of long recordings, per-loop limiters.
- Full suite on 3.12 before the review fixes: 5057 passed, 18 skipped.

- Full suite after the review fixes (one at a time): 3.12 5070 passed / 18 skipped; 3.11 5070 / 18; 3.14 5070 / 18.

#### Next
- Nothing: Track D is done. Report sent to the lead.

#### Last commit
- (see git log)

## Track S

!-- SPDX-License-Identifier: Apache-2.0 -->
### Track S progress (Step 7: easier setup)

Branch `feat/setup`, worktree `C:\Users\HP\Desktop\impulse-wt-s`.

#### Done
- Step 1: inventory of Step 7 -> `FEATURE-AUDIT-s.md`.
- 7a: `impulse_evals/doctor_checks.py` (key shapes, dataset files via Track A's validator, audio tools,
  LiveKit server TCP check, realtime extra, newer Python) + "How to fix:" lines after the doctor summary;
  `tests/test_doctor_setup.py`. Existing doctor tests unchanged and passing.
- 7b: `examples/quickstart/` (rule-based Harbor Bistro agent, 2 text scenarios, `QUICKSTART_BUG=1`),
  `docs/quickstart-5-minutes.md`, `tests/test_quickstart_example.py` (dry run, doctor, mocked full run:
  11 model calls; planted bug caught by UNIV-025).
- 7c: pyproject (URLs, classifiers, keywords, sdist excludes), `.gitignore` `.venv*/`,
  `tests/test_packaging.py` additions, `RELEASE-CHECKLIST.md`. `python -m build` clean, `twine check --strict`
  PASSED (wheel + sdist), dists built to the scratchpad and deleted.
- 7d: fresh-venv walkthrough (below); README fixes in `changes/s.md`.
- `changes/s.md` written.

#### Fresh-venv walkthrough (2026-12-20, Windows 11, PowerShell 5.1)

As a new user, from a clean clone of this branch (`git clone <worktree> <scratchpad>\walk\impulse-eval`,
commit 6f2b361), following README.md "60-second quickstart" and "Your first real run":

| Step | Command | Result |
|---|---|---|
| venv | `python -m venv .venv-fresh` (Python 3.12.14 by full path: `python` on this PC is the Microsoft Store alias) | ok; README has no venv step (fix 1 in changes/s.md) |
| install | `pip install -e .` | exit 0, **454 s** (README says "60-second"; fix 1b) |
| help | `impulse --help` | ok |
| dry run | `impulse run examples/config.yaml --dry-run` | exit 0, `6 scenarios, 6 passed, 0 failed`, wrote `.impulse\runs\<id>\report.html`: matches the README |
| 5-minute example | `impulse run examples/quickstart/config.yaml --dry-run` | exit 0, `2 scenarios, 2 passed, 0 failed` |
| doctor | `impulse doctor examples/config.yaml` (no models set) | exit 2, three FAIL model rows, one grouped "How to fix:" line: matches the README ("exits 2 until no row says FAIL") |
| init | `impulse init` (no terminal) | prompts for the language, then "Aborted." exit 2: interactive only, as documented; not walked further |
| real run | not run | no key and no Ollama on this machine |

Nothing in code or example files broke; the fixes are README text (changes/s.md, README section).

- Independent review pass (subagent, read-only): 14 findings; fixed (commit 5c88611): false FAIL for keys
  that still work, dataset rows crash-proof and path-shortened, 3.13 counted as tested, realtime fix line,
  five example-agent parsing / loop bugs (with tests), docs wording; docs/cli.md text moved to changes/s.md.

- Full suites (2026-12-20, one at a time, separate venvs, each installed with `pip install -e ".[dev]"`):
  3.12 5014 passed, 11 skipped; 3.11 5014 passed, 11 skipped; 3.14 5014 passed, 11 skipped.
  `impulse run examples/config.yaml --dry-run` and `examples/quickstart/config.yaml --dry-run` exit 0 in
  each venv (6/6 and 2/2 passed).
- Cleanup: `.venv311`, `.venv314`, the fresh-venv clone and all dist output deleted; only the track's own
  `.venv` remains (git-ignored).

#### Next
- Nothing; track complete. Waiting for the lead's merge.

#### Last commit
- see `git log` (Track S).

