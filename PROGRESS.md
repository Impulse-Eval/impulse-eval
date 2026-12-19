<!-- SPDX-License-Identifier: Apache-2.0 -->
# Progress

Combined at Merge 1 (2026-12-20) from PROGRESS-a.md, PROGRESS-b.md and PROGRESS-c.md. The per-track files are removed in the final step.

## Merge 1 (integration branch)

- `integration` created from `main` (1fd5158).
- Merged `feat/datasets` (Track A, 00e7fbb): clean. Merge commit 29fb93d.
- Merged `feat/qa-ci` (Track C, f2126c9): conflict in `impulse_evals/cli.py` run options (kept both sides). Cross-track fixes: `gate.is_diverged` now reads Track A's `ScenarioResult.diverged` reason string (before, a diverged replay was classified as a normal scenario); JUnit reads `source`, `call_id`, `dataset`, `mode` and `cluster` from `ScenarioResult.origin`; the dataset dry-run LLM-call estimate is multiplied by `--repeat`. Merge commit 0e0db12, follow-up 8f1f77d.
- Merged `feat/realtime-hf` (Track B, 75e7ca8): conflict in `impulse_evals/cli.py` command registrations (kept both). Cross-track fix: Track B's dry-run HF estimate landed inside Track C's `_finish_run` without `toml` (every dry run raised NameError); fixed, and the estimate counts `--repeat` copies. Merge commit 1bd5ef6.
- Full suite on 3.12: 4814 passed, 15 skipped after A + C; 4920 passed, 18 skipped after A + C + B.
- Next: Wave 2 (Track D `feat/api-detectors`, Track S `feat/setup`), both from `integration`.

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
