# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Production call datasets (docs/production-datasets.md).

Modules: ``records`` (the call record), ``formats`` (JSONL / CSV readers and
``validate_dataset_file``), ``platforms`` (LiveKit / Pipecat transcript files), ``store``
(``.impulse/datasets/<name>/``, import with local redaction), ``scenarios`` (calls -> scenarios,
re-simulate and replay), ``replay`` (the replay caller and its "diverged" outcome), ``extract`` (the
failed-call -> scenario engine shared with ``impulse convert-failure``), ``triage`` (suspected
failures in unlabelled calls), ``call_answer`` (the voicemail / IVR classifier hook), ``cluster``
(failure modes) and ``llm`` (the PII-guarded LLM calls). Nothing is imported here, so importing one
module stays light.
"""
