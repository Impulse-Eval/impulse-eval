# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The notice shown the first time a Detectif detector is used in a folder: call audio leaves the
machine. Recorded in ``.impulse/.detectif_notice_shown`` (git-ignored with the rest of .impulse/)."""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

__all__ = ["DETECTIF_NOTICE", "detectif_entries", "notice_lines"]

MARKER = Path(".impulse") / ".detectif_notice_shown"
DETECTIF_NOTICE = (
    "Notice: a Detectif detector is enabled. Call audio leaves this machine: it is uploaded to Detectif "
    "(platform.detectif.ai, api.noesis.detectif.ai) with your DETECTIF_API_KEY. Impulse's text redaction "
    "does not apply to audio: names, numbers and anything else said in a recording are in what is sent. "
    "Impulse asks Detectif not to keep the audio (store_audio=false for deepfake checks, record=false for "
    "call-answer checks); if you turn that on, Detectif keeps uploads for 30 days. Detectif keeps results "
    "(not audio) for 30 days. Details: docs/detectors.md. (Shown once per folder.)"
)


def detectif_entries(config: Any, *, run_audio_only: bool = False) -> list[Any]:
    """The enabled Detectif entries of ``config`` (with ``run_audio_only``: those that run on a run's
    audio, i.e. with ``audio`` set)."""
    entries = []
    for entry in getattr(config, "detectors", None) or []:
        if entry.enabled and entry.detector.startswith("detectif"):
            if run_audio_only and getattr(entry, "audio", None) is None:
                continue
            entries.append(entry)
    return entries


def notice_lines(entries: Iterable[Any], *, marker: Path = MARKER) -> list[str]:
    """The notice (once per folder) when ``entries`` is not empty; writes the marker."""
    if not list(entries):
        return []
    try:
        if marker.exists():
            return []
    except OSError:
        pass
    with contextlib.suppress(OSError):
        from impulse_evals.reporter import ensure_impulse_dir

        ensure_impulse_dir(marker.parent)
        marker.write_text(DETECTIF_NOTICE + "\n", encoding="utf-8")
    return [DETECTIF_NOTICE]
