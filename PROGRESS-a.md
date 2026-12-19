# Track A progress (branch feat/datasets)

## Done
- Step 1: FEATURE-AUDIT-a.md.
- Step 3: dataset import (JSONL, CSV, LiveKit, Pipecat; formats confirmed from livekit-agents 1.9.6 and
  pipecat-ai 1.12.0 source), local PII redaction (`impulse_evals/pii.py`, composed with key redaction),
  `.impulse/datasets/<name>/`, `impulse dataset import|list|show|to-scenarios|remove`, `datasets:` config
  block, `impulse run --sample`, dry-run counts and LLM estimate, replay mode with "diverged" (never a
  failure: counts, --fail-on, compare, assert_no_critical, report), report source labels and
  production section, `impulse generate --dataset`, convert-failure on the shared extraction engine
  (`datasets/extract.py`), docs/production-datasets.md.
- Step 15: `impulse dataset triage|label`, `CallAnswerClassifier` hook (`datasets/call_answer.py`).
- Step 17: `impulse dataset cluster` (llm / keywords), clusters in show + report, `to-scenarios --per-cluster`.
- Steps 3, 15 and 17 were committed together (one commit), because the dataset CLI module holds all three.

## Next
- Step 5: scenario packs (files written: impulse_evals/scenario_packs/), config wiring, CLI, tests, docs page.
- changes/a.md, review pass, full suite on 3.11 / 3.12 / 3.14.

## Last commit
- (see git log)
