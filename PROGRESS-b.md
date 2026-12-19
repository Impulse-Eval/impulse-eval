# Track B progress (Steps 1, 11, 13, 14)

Branch `feat/realtime-hf`, worktree `C:\Users\HP\Desktop\impulse-wt-b`.

## Done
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

## Next
- Track B done; waiting for the lead (merge, shared-docs text in changes/b.md, questions for the user).

## Last commit
- see `git log -1`
