# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The detector plugin interface (docs/detectors.md).

A detector looks at audio and returns a ``Detection`` (a number, an optional label, a one-line
summary). Anything that goes wrong raises ``DetectorUnavailable``; ``to_metric`` turns either into a
``MetricResult``:

- unavailable: ``skipped`` with the reason "detector unavailable: ..." (never a pass or a fail);
- no ``threshold`` (the default): ``informational`` (report-only, never counted), label ``warning``
  when the provider itself flagged the audio (for example a ``fake`` verdict), else ``good``;
- with ``threshold``: ``poor`` when the value crosses it, else ``good``; counted like any metric.

A third-party detector implements ``Detector`` (``name``, ``metric_id``, ``metric_name``,
``async detect(audio) -> Detection``); the built-in ones are built by ``build_detector``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional, Protocol, runtime_checkable

from impulse_evals.plugin_types import MetricResult

__all__ = [
    "DETECTOR_UNAVAILABLE",
    "AudioInput",
    "Detection",
    "Detector",
    "DetectorUnavailable",
    "to_metric",
    "unavailable_metric",
]

DETECTOR_UNAVAILABLE = "detector unavailable"


class DetectorUnavailable(Exception):
    """The detector gave no usable answer (missing key, network error, rate limit after retries,
    malformed response, audio too short, ...). Never a verdict."""


@dataclass
class AudioInput:
    """What a detector hears: a WAV file, or WAV bytes, and where it came from."""

    kind: Literal["agent", "caller", "recording", "dataset"]
    path: Optional[Path] = None
    wav: Optional[bytes] = None
    synthetic: bool = False               # Impulse's simulated caller or an agent's text-to-speech
    call_id: Optional[str] = None
    caller_segments_ms: list[tuple[int, int]] = field(default_factory=list)   # dataset calls: caller turns

    def read_bytes(self, max_seconds: Optional[float] = None) -> bytes:
        """The audio file's bytes; with ``max_seconds``, a PCM WAV file is read only up to that point
        (long call recordings are never loaded whole when a detector needs only their start)."""
        if self.wav is not None:
            return self.wav
        if self.path is None:
            raise DetectorUnavailable("no audio")
        if max_seconds is not None:
            prefix = _wav_prefix(self.path, max_seconds)
            if prefix is not None:
                return prefix
        try:
            return self.path.read_bytes()
        except OSError as exc:
            raise DetectorUnavailable(f"cannot read the audio file ({type(exc).__name__})") from None


def _wav_prefix(path: Path, max_seconds: float) -> Optional[bytes]:
    """The first ``max_seconds`` of a PCM WAV file as WAV bytes, or None (not a WAV the standard
    library reads: the caller then reads the whole file)."""
    import io
    import wave

    try:
        with wave.open(str(path), "rb") as source:
            params = source.getparams()
            frames = source.readframes(min(source.getnframes(), int(max_seconds * source.getframerate()) + 1))
    except (OSError, EOFError, wave.Error):
        return None
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setnchannels(params.nchannels)
        target.setsampwidth(params.sampwidth)
        target.setframerate(params.framerate)
        target.writeframes(frames)
    return buffer.getvalue()


@dataclass
class Detection:
    value: Optional[float]                # the number a threshold is compared with
    label: Optional[str] = None           # provider label (real / fake, voicemail, ...)
    confidence: Optional[float] = None
    flagged: bool = False                 # the provider itself flagged the audio
    summary: str = ""                     # one line for the report
    details: dict[str, Any] = field(default_factory=dict)
    can_fail: bool = True                 # False: the threshold cannot be crossed (e.g. a "real" verdict)


@runtime_checkable
class Detector(Protocol):
    name: str
    metric_id: str
    metric_name: str
    fail_when: Literal["above", "below"]

    async def detect(self, audio: AudioInput) -> Detection: ...


def _metric(metric_id: str, name: str, **fields: Any) -> MetricResult:
    return MetricResult(metric_id=metric_id, name=name, category="voice", requires_audio=True, **fields)


def unavailable_metric(metric_id: str, name: str, reason: str, *, report_only: bool) -> MetricResult:
    """A skipped result: "detector unavailable: <reason>"."""
    return _metric(
        metric_id, name, score=0.0, label="skipped", skipped=True, informational=report_only,
        reason=f"{DETECTOR_UNAVAILABLE}: {reason}",
    )


def skipped_metric(metric_id: str, name: str, reason: str, *, report_only: bool) -> MetricResult:
    """A skipped result that is not an error (text mode, nothing to analyse)."""
    return _metric(metric_id, name, score=0.0, label="skipped", skipped=True, informational=report_only, reason=reason)


def crossed(value: float, threshold: float, fail_when: str) -> bool:
    return value < threshold if fail_when == "below" else value >= threshold


def to_metric(
    detector: Detector, detection: Detection, threshold: Optional[float], *, value_unit: str = ""
) -> MetricResult:
    """The ``MetricResult`` of one detection (see the module docstring)."""
    unit = f" {value_unit}" if value_unit else ""
    value = detection.value
    if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
        value = None
    summary = detection.summary or (f"{value:.2f}{unit}" if value is not None else "no value")
    if threshold is None:
        label = "warning" if detection.flagged else "good"
        return _metric(
            detector.metric_id, detector.metric_name, score=1.0 if label == "good" else 0.5, label=label,
            raw_value=value, informational=True, reason=f"report only (no threshold set): {summary}",
        )
    if value is None:
        return unavailable_metric(detector.metric_id, detector.metric_name, f"no value to compare ({summary})", report_only=False)
    bad = detection.can_fail and crossed(value, threshold, detector.fail_when)
    side = "below" if detector.fail_when == "below" else "at or above"
    verdict = f"{side} the threshold {threshold:g}{unit}" if bad else f"within the threshold {threshold:g}{unit}"
    return _metric(
        detector.metric_id, detector.metric_name, score=0.0 if bad else 1.0, label="poor" if bad else "good",
        raw_value=value, reason=f"{summary}; {verdict}",
    )
