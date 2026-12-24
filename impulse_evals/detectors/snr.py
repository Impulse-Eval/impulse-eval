# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""VOICE-041: a local signal-to-noise ratio (SNR) estimate, the reference detector.

The signal is cut into 20 ms frames; the noise level is the 10th percentile of the frame powers and
the speech level the 90th percentile. SNR = 10 log10(speech / noise) in dB, capped at 60 dB (a clip
with digital silence between words has no measurable noise). It is a rough, offline estimate meant
as a reference implementation of the detector interface and a sanity check of audio quality: it
cannot tell background speech from the speaker, and it needs some pauses to see the noise floor.
A clip shorter than 1 s, or without a 3 dB gap between its quiet and loud frames, is "detector
unavailable" rather than a number.
"""

from __future__ import annotations

import math
from typing import Literal

from impulse_evals.detectors.audio import frame_levels, load_mono
from impulse_evals.detectors.base import AudioInput, Detection, DetectorUnavailable

__all__ = ["MAX_SNR_DB", "SNRDetector", "estimate_snr_db"]

MAX_SNR_DB = 60.0
MIN_SECONDS = 1.0
MIN_SPREAD_DB = 3.0
MAX_SECONDS = 600.0   # the estimate uses at most the first 10 minutes of a recording


def estimate_snr_db(samples, rate: int) -> float:
    """The estimate (see the module docstring); raises ``DetectorUnavailable``."""
    import numpy as np

    if len(samples) < rate * MIN_SECONDS:
        raise DetectorUnavailable(f"less than {MIN_SECONDS:g} s of audio")
    levels = frame_levels(samples, rate)
    noise = float(np.percentile(levels, 10))
    speech = float(np.percentile(levels, 90))
    if speech <= 1e-10:
        raise DetectorUnavailable("the audio is silent")
    if noise <= speech * 10 ** (-MAX_SNR_DB / 10):
        return MAX_SNR_DB
    snr = 10.0 * math.log10(speech / noise)
    if snr < MIN_SPREAD_DB:
        raise DetectorUnavailable("no pauses to measure the noise floor (the level is the same throughout)")
    return min(snr, MAX_SNR_DB)


class SNRDetector:
    name = "snr"
    metric_id = "VOICE-041"
    metric_name = "Signal-to-noise ratio (estimate)"
    fail_when: Literal["above", "below"] = "below"
    value_unit = "dB"

    async def detect(self, audio: AudioInput) -> Detection:
        samples, rate = load_mono(audio.read_bytes(max_seconds=MAX_SECONDS))
        snr = estimate_snr_db(samples, rate)
        capped = " (no measurable noise)" if snr >= MAX_SNR_DB else ""
        return Detection(value=round(snr, 1), summary=f"estimated SNR {snr:.1f} dB of the {audio.kind} audio{capped}")
