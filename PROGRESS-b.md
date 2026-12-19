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

## Next
- Step 14: `impulse_evals/hf/` (config, hub, routes, voice, doctor, models command, dry-run estimate,
  run notes), `[hf-local]` extra, `local_hf.LocalHFPipelineSTT`, docs/hugging-face.md, fully-HF example.
  Work in progress is already in the tree (uncommitted): hf/__init__, config, hub, routes, voice, doctor.

## Last commit
- see `git log -1`
