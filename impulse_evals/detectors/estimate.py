# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse run --dry-run``: how many detector checks and how much audio a real run would use.

One check per scenario (``--repeat`` copies and dataset scenarios included: the caller passes the
expanded config) and per enabled detector that runs on the run's audio. Audio is an upper bound:
``max_turns`` caller turns and as many agent turns of about ``SECONDS_PER_TURN`` seconds each,
capped where the service caps it (Detectif deepfake: 300 s per upload; Detectif call answer: only the
first 60 s is analysed and billed).
"""

from __future__ import annotations

from typing import Any

__all__ = ["SECONDS_PER_TURN", "dry_run_lines"]

SECONDS_PER_TURN = 6.0
CAPS_S = {"detectif_deepfake": 300.0, "detectif_call_answer": 60.0}


def _scenario_seconds(scenario: Any, audio: str) -> float:
    turns = max(1, int(getattr(scenario, "max_turns", 1) or 1))
    sides = 2 if audio == "recording" else 1
    return turns * sides * SECONDS_PER_TURN


def dry_run_lines(config: Any) -> list[str]:
    """Lines for the dry run (none without enabled detectors)."""
    entries = [entry for entry in getattr(config, "detectors", None) or [] if entry.enabled]
    if not entries:
        return []
    from impulse_evals.detectors.hook import detector_metric_name

    scenarios = list(getattr(config, "scenarios", None) or [])
    voice = getattr(config, "voice_config", None) is not None
    lines = ["Detectors (report-only unless a threshold is set):"]
    for entry in entries:
        metric_id, name = detector_metric_name(entry)
        audio = getattr(entry, "audio", None)
        head = f"  {metric_id} {name}"
        if audio is None:
            lines.append(f"{head}: not run on this run's synthetic audio; 0 checks (use impulse dataset detect on real recordings).")
            continue
        if not voice:
            lines.append(f"{head}: skipped in text mode; 0 checks.")
            continue
        seconds = sum(min(_scenario_seconds(scenario, audio), CAPS_S.get(entry.detector, float("inf"))) for scenario in scenarios)
        where = "local, no network" if entry.detector == "snr" else ("sent to Detectif" if entry.detector.startswith("detectif") else "sent to your HTTP detector")
        gate = f"threshold {entry.threshold:g}" if entry.threshold is not None else "report-only"
        lines.append(
            f"{head}: {len(scenarios)} checks of the {audio} audio, up to about {seconds / 60:.1f} audio minutes ({where}; {gate})."
        )
    return lines
