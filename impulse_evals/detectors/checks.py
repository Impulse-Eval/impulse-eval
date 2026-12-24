# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Checks for ``impulse doctor`` about the ``detectors:`` block (wired in by the doctor's owner).

``detector_doctor_rows(cfg)`` returns ``(status, label, detail)`` rows (``PASS`` / ``FAIL`` / ``INFO``),
like the doctor's own rows. No network call, no key value: only whether the variables are set.
"""

from __future__ import annotations

import importlib.util
import os
from typing import Any, Optional

__all__ = ["detector_doctor_rows"]


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def detector_doctor_rows(cfg: Any, environ: Optional[dict[str, str]] = None) -> list[tuple[str, str, str]]:
    """One row per enabled detector, plus the Detectif key and audio conversion when needed."""
    from impulse_evals.detectors.detectif import KEY_ENV
    from impulse_evals.detectors.hook import detector_metric_name

    env = environ if environ is not None else os.environ
    entries = [entry for entry in getattr(cfg, "detectors", None) or [] if entry.enabled]
    if not entries:
        return []
    rows: list[tuple[str, str, str]] = []
    voice = getattr(cfg, "voice_config", None) is not None
    for entry in entries:
        metric_id, name = detector_metric_name(entry)
        label = f"detector {metric_id} ({entry.detector})"
        gate = f"threshold {entry.threshold:g}" if entry.threshold is not None else "report-only"
        audio = getattr(entry, "audio", None)
        if audio is not None and not voice:
            rows.append(("INFO", label, f"{gate}; skipped in text mode (it needs voice_config)"))
        elif entry.detector == "snr":
            rows.append(("PASS", label, f"local, {gate}, on the {audio} audio"))
        elif entry.detector == "http":
            key_env = entry.api_key_env
            if key_env and not env.get(key_env, "").strip():
                rows.append(("FAIL", label, f"{key_env} is not set; every check would be 'detector unavailable'"))
            else:
                rows.append(("PASS", label, f"{gate}; posts the {audio} audio to the configured URL" + (f" with {key_env}" if key_env else "")))
        else:
            where = f"on the {audio} audio (synthetic)" if audio else "on real call recordings (impulse dataset detect / triage)"
            keep = "store_audio" if entry.detector == "detectif_deepfake" else "record"
            kept = getattr(entry, "store_audio", None) if keep == "store_audio" else getattr(entry, "record", None)
            rows.append(("PASS", label, f"{gate}; {where}; {keep}={'true (kept 30 days)' if kept else 'false'}"))
    if any(entry.detector.startswith("detectif") for entry in entries):
        if env.get(KEY_ENV, "").strip():
            rows.append(("PASS", KEY_ENV, "set (value not shown); call audio is uploaded to Detectif"))
        else:
            rows.append(("FAIL", KEY_ENV, "not set: create a key at platform.detectif.ai (API keys) and export it"))
        if not _has("pydub"):
            rows.append(("INFO", "audio conversion", 'WAV recordings work as they are; MP3 / M4A / OGG need pip install "impulse-evals[voice]" and ffmpeg'))
    return rows
