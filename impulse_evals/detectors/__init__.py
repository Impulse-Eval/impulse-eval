# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Optional audio detectors (docs/detectors.md): a plugin interface and the built-in detectors.

Off by default (no ``detectors:`` block) and report-only by default (no ``threshold``): results are
shown in the report and run.json and never change pass / fail until a threshold is set. A detector
that fails is "detector unavailable", never a pass or a fail.

- ``config``: the ``detectors:`` block (imports only pydantic; ``impulse_evals.config`` uses it).
- ``base``: ``Detector``, ``Detection``, ``AudioInput``, ``DetectorUnavailable``, ``to_metric``.
- ``snr``: VOICE-041, a local signal-to-noise estimate (the reference detector).
- ``http``: VOICE-043, the vendor-neutral HTTP detector template, plus rate limits and retries.
- ``detectif``: VOICE-045 (Detectif deepfake / Aletheia) and VOICE-047 (Detectif call answer / Noesis).
- ``hook``: what ``impulse run`` calls per scenario; ``datasets``: ``impulse dataset detect`` and
  the call-answer classifier for ``impulse dataset triage``; ``estimate``: dry-run counts;
  ``notice``: the first-use privacy notice; ``checks``: rows for ``impulse doctor``.

Importing this package imports nothing else.
"""

__all__: list[str] = []
