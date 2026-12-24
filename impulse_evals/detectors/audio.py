# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Audio helpers for detectors, on top of ``impulse_evals.voice.audio_utils`` (numpy, stdlib wave;
other formats through pydub + ffmpeg when the ``voice`` extra is installed).

- ``load_mono``: any readable file or WAV bytes as a mono float signal and its rate.
- ``join``: several clips as one signal (resampled to the first clip's rate).
- ``cut_segments``: parts of a signal (``(start_ms, end_ms)``), joined, at most ``max_s`` seconds.
- ``speech_seconds``: a simple energy estimate of how much of a signal is speech (used so too-short
  audio is never sent to a service that needs a minimum of speech).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Optional

from impulse_evals.detectors.base import DetectorUnavailable

__all__ = ["FRAME_MS", "cut_segments", "join", "load_mono", "speech_seconds", "to_wav"]

FRAME_MS = 20


def load_mono(data: bytes) -> tuple[Any, int]:
    """``(float32 mono samples, rate)``; raises ``DetectorUnavailable`` for audio it cannot decode."""
    from impulse_evals.voice import audio_utils

    try:
        samples, rate = audio_utils.decode_wav(audio_utils.ensure_wav(data))
    except Exception as exc:
        hint = "" if audio_utils.is_wav(data) else ' (non-WAV audio needs the voice extra and ffmpeg: pip install "impulse-evals[voice]")'
        raise DetectorUnavailable(f"cannot decode the audio ({type(exc).__name__}){hint}") from None
    if rate <= 0:
        raise DetectorUnavailable("the audio has no sample rate")
    return audio_utils.to_mono(samples), int(rate)


def _decoded(data: bytes) -> tuple[Any, int]:
    from impulse_evals.voice import audio_utils

    try:
        samples, rate = audio_utils.decode_wav(audio_utils.ensure_wav(data))
    except Exception as exc:
        raise DetectorUnavailable(f"cannot decode the audio ({type(exc).__name__})") from None
    return samples, int(rate)


def load_stereo(data: bytes) -> Optional[tuple[Any, int]]:
    """``(float32 (frames, 2) samples, rate)`` of a two-channel recording, or None for mono audio."""
    samples, rate = _decoded(data)
    if getattr(samples, "ndim", 1) == 2 and samples.shape[1] == 2:
        return samples, rate
    return None


def join(clips: Iterable[tuple[Any, int]]) -> tuple[Any, int]:
    """Clips joined end to end at the first clip's rate."""
    import numpy as np

    from impulse_evals.voice.audio_utils import resample

    clips = list(clips)
    if not clips:
        raise DetectorUnavailable("no audio")
    rate = clips[0][1]
    parts = [np.asarray(samples, dtype=np.float32) if clip_rate == rate else resample(samples, clip_rate, rate) for samples, clip_rate in clips]
    return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32), rate


def cut_segments(samples: Any, rate: int, segments_ms: Sequence[tuple[int, int]], max_s: float) -> Any:
    """The given parts of ``samples`` (in order, overlapping parts merged), joined, at most ``max_s`` s."""
    import numpy as np

    limit = int(max_s * rate)
    pieces: list[Any] = []
    total = 0
    last_end = -1
    for start_ms, end_ms in sorted(segments_ms):
        start = max(int(start_ms * rate / 1000), last_end, 0)
        end = min(int(end_ms * rate / 1000), len(samples))
        if end <= start:
            continue
        piece = samples[start:end][: max(0, limit - total)]
        pieces.append(piece)
        total += len(piece)
        last_end = end
        if total >= limit:
            break
    return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)


def frame_levels(samples: Any, rate: int) -> Any:
    """Mean power of each 20 ms frame (float64)."""
    import numpy as np

    size = max(1, int(rate * FRAME_MS / 1000))
    count = len(samples) // size
    if count == 0:
        return np.zeros(0)
    frames = np.asarray(samples[: count * size], dtype=np.float64).reshape(count, size)
    return np.mean(frames * frames, axis=1)


def speech_seconds(samples: Any, rate: int) -> float:
    """Seconds of 20 ms frames clearly louder than the quietest frames (an energy estimate of speech:
    at least 10 dB above the 10th percentile frame and above -50 dBFS)."""
    import numpy as np

    levels = frame_levels(samples, rate)
    if len(levels) == 0:
        return 0.0
    floor = float(np.percentile(levels, 10))
    gate = max(floor * 10.0, 1e-5)   # +10 dB over the noise floor; -50 dBFS absolute minimum
    return float(np.sum(levels > gate)) * FRAME_MS / 1000.0


def to_wav(samples: Any, rate: int) -> bytes:
    """Mono 16-bit PCM WAV."""
    from impulse_evals.voice.audio_utils import encode_wav

    return encode_wav(samples, rate)
