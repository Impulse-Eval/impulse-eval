# Feature audit, Track A (Steps 3, 5, 15, 17)

Base: `main` at `1fd5158`. Audited 2026-12-19 in worktree `impulse-wt-a` (branch `feat/datasets`).
Repo slug: `Impulse-Eval/impulse-eval`.

| Step | Feature | Status | Evidence / plan |
|---|---|---|---|
| 3 | `impulse dataset import/list/show/to-scenarios/remove` | missing | `impulse_evals/cli.py` registers run, report, compare, doctor, init, generate, convert-failure, calibrate only |
| 3 | Impulse JSONL / CSV readers, format auto-detection, per-line validation | missing | no reader of call datasets anywhere in `impulse_evals/` |
| 3 | LiveKit / Pipecat transcript importers | missing | adapters (`adapters/livekit_adapter.py`, `adapters/pipecat_adapter.py`) talk to live agents only; no log/transcript file format is read. Formats must be confirmed from package source first |
| 3 | Single-call `convert-failure` | exists | `cli.py convert_failure_command`, `regression.py`; tests `tests/test_regression.py`. Becomes a thin wrapper over the new dataset code; its prompt, output and tests stay unchanged |
| 3 | PII pattern redaction (phone incl. spoken digits, email, card, account, OTP, national IDs, addresses) with typed consistent placeholders | missing | `config.py redact()` replaces known secret values only; `transcriber.redact_tool_result` hides sensitive tool-argument keys only |
| 3 | `.impulse/datasets/` ignored by git | exists | `reporter.ensure_impulse_dir` writes `.impulse/.gitignore` = `*` (covers `.impulse/datasets/`); add a test |
| 3 | `datasets:` config block, dataset scenarios in `impulse run`, `--sample N`, dry-run counts | missing | `config.ProjectConfig` has no `datasets`; `cli.run_command` has no `--sample` |
| 3 | `source` / `call_id` / `failure_note` on scenarios and results, report label and filter | missing | `models.Scenario` / `ScenarioResult` have no such fields; `reporter.py` has no source column |
| 3 | Replay mode with a `diverged` outcome that never counts as a failure | missing | no such status in `models.py`, `runner.py`, `compare.py`, `testing.py`, `cli.fail_on_reasons` |
| 3 | Generator receives dataset scenarios as context (no duplicates) | missing | `generator.build_generation_prompt` takes only the system prompt |
| 3 | Docs page `docs/production-datasets.md` | missing | n/a |
| 5 | Built-in scenario pack (spoken numbers/IDs, code-switching Hinglish + Spanglish, noisy callers) | missing | `domains.py` holds domain defaults only; `Scenario.code_switching` exists |
| 5 | Noise simulation to reuse | exists (experimental) | `voice/noise.py`, `voice_config.noise`, `Scenario.noise` |
| 5 | Barge-in / interruptions | cannot be simulated | `runner.py INJECT_EVENTS_NOTE`: `inject_events` are never executed; no adapter sends caller audio while the agent speaks. Document as planned, skip |
| 15 | `impulse dataset triage` / `label` / accept above threshold, cost estimate, `--sample` | missing | n/a |
| 15 | Call-answer (voicemail / IVR / no answer) exclusion hook | missing | Detectif Noesis belongs to Track D; Track A adds a `CallAnswerClassifier` protocol only |
| 17 | `impulse dataset cluster`, clusters in `dataset show` and the run report, `to-scenarios --per-cluster N` | missing | n/a |
