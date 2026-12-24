# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Detectors on imported production calls (calls with an ``audio_path``).

- ``NoesisCallAnswerClassifier``: Track A's ``CallAnswerClassifier`` for ``impulse dataset triage``,
  backed by the Detectif call-answer detector. ``configure_triage_classifier`` registers it when
  ``--config`` enables ``detectif_call_answer``; calls that reached voicemail, an IVR / hold queue or
  nobody (a carrier announcement) at or above ``min_confidence`` are then excluded from agent
  failures. Any problem is "unknown" ("detector unavailable"), which never excludes a call.
- ``detect_calls``: ``impulse dataset detect``: every enabled detector on every call's recording; the
  results are suggestions to read, never labels.

Audio paths are used as written in the dataset when absolute, else looked up next to the current
folder, the config file and the original dataset file. Recordings are never redacted (they are the
user's own files); text redaction does not apply to audio.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Optional

from impulse_evals.detectors.base import AudioInput, DetectorUnavailable, to_metric

__all__ = [
    "NoesisCallAnswerClassifier",
    "caller_segments",
    "configure_triage_classifier",
    "detect_calls",
    "resolve_audio",
]

MAX_PARALLEL = 4


def resolve_audio(record: Any, bases: Sequence[Path]) -> Optional[Path]:
    """The recording of ``record`` as an existing file, or None."""
    value = getattr(record, "audio_path", None)
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value.strip())
    candidates = [path] if path.is_absolute() else [base / path for base in bases]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def caller_segments(record: Any) -> list[tuple[int, int]]:
    """``(start_ms, end_ms)`` of the caller's turns that carry both times."""
    segments = []
    for turn in getattr(record, "turns", []) or []:
        start, end = getattr(turn, "start_ms", None), getattr(turn, "end_ms", None)
        if turn.speaker == "caller" and isinstance(start, int) and isinstance(end, int) and end > start:
            segments.append((start, end))
    return segments


class NoesisCallAnswerClassifier:
    """``impulse_evals.datasets.call_answer.CallAnswerClassifier`` backed by Detectif Noesis."""

    name = "detectif_call_answer"

    def __init__(self, entry: Any, bases: Sequence[Path], **detector_kwargs: Any) -> None:
        from impulse_evals.detectors.detectif import CallAnswerDetector

        self.entry = entry
        self.bases = list(bases)
        self.detector = CallAnswerDetector(entry, **detector_kwargs)

    async def classify(self, call: Any) -> Any:
        from impulse_evals.datasets.call_answer import NON_HUMAN_LABELS, CallAnswer
        from impulse_evals.detectors.detectif import map_call_answer

        path = resolve_audio(call, self.bases)
        if path is None:
            return CallAnswer("unknown", 0.0, "detector unavailable: no recording (audio_path missing or not found)")
        try:
            result = await self.detector.analyse(AudioInput(kind="dataset", path=path))
        except DetectorUnavailable as exc:
            return CallAnswer("unknown", 0.0, f"detector unavailable: {exc}")
        label, confidence, detail = map_call_answer(result)
        if label in NON_HUMAN_LABELS and confidence < self.entry.min_confidence:
            return CallAnswer("unknown", confidence, f"{detail}; below min_confidence {self.entry.min_confidence:g}, not excluded")
        return CallAnswer(label, confidence, detail)


def _bases(config: Any, dataset: Any) -> list[Path]:
    bases = [Path.cwd()]
    if config is not None and getattr(config, "config_dir", None) is not None:
        bases.append(Path(config.config_dir))
    source = getattr(getattr(dataset, "manifest", None), "source_path", None)
    if isinstance(source, str) and source:
        try:
            folder = Path(source)
            bases.append(folder if folder.is_dir() else folder.parent)
        except (OSError, ValueError):
            pass
    return list(dict.fromkeys(bases))


def configure_triage_classifier(config: Any, dataset: Any, records: Sequence[Any], echo: Callable[[str], None], **detector_kwargs: Any) -> Optional[Any]:
    """Register the Noesis classifier for ``impulse dataset triage`` when ``config`` enables
    ``detectif_call_answer``; prints the privacy notice (first time) and what will be sent. Returns
    the classifier, or None (nothing registered)."""
    if config is None:
        return None
    entry = next((item for item in config.detectors if item.enabled and item.detector == "detectif_call_answer"), None)
    if entry is None:
        return None
    import os

    from impulse_evals.datasets.call_answer import configure_call_answer_classifier
    from impulse_evals.detectors.detectif import KEY_ENV
    from impulse_evals.detectors.notice import notice_lines

    if not os.environ.get(KEY_ENV, "").strip():
        echo(f"Warning: detectif_call_answer is enabled but {KEY_ENV} is not set; triage runs without call-answer detection.")
        return None
    bases = _bases(config, dataset)
    with_audio = sum(1 for record in records if resolve_audio(record, bases) is not None)
    for line in notice_lines([entry]):
        echo(line)
    echo(
        f"Call answer (Detectif): {with_audio} of {len(records)} calls have a recording; up to {with_audio} checks, "
        f"at most {with_audio} audio minutes analysed (the first minute of each). Calls without one are triaged as usual."
    )
    classifier = NoesisCallAnswerClassifier(entry, bases, progress=None, **detector_kwargs)
    configure_call_answer_classifier(classifier)
    return classifier


async def detect_calls(
    config: Any,
    dataset: Any,
    records: Sequence[Any],
    *,
    factory: Optional[Callable[..., Any]] = None,
    progress: Optional[Callable[[str], None]] = None,
    redact: Callable[[str], str] = lambda text: text,
) -> list[dict[str, Any]]:
    """One result per (call with a recording, enabled detector): ``impulse dataset detect``."""
    from impulse_evals.detectors.hook import build_detector, detector_metric_name

    make = factory or build_detector
    bases = _bases(config, dataset)
    entries = [entry for entry in config.detectors if entry.enabled]
    results: list[dict[str, Any]] = []

    async def one(record: Any, entry: Any) -> dict[str, Any]:
        metric_id, name = detector_metric_name(entry)
        item: dict[str, Any] = {"call_id": record.call_id, "detector": entry.detector, "metric_id": metric_id, "name": name}
        path = resolve_audio(record, bases)
        if path is None:
            return {**item, "status": "no_audio", "reason": "no recording (audio_path missing or not found)"}
        audio = AudioInput(kind="dataset", path=path, call_id=record.call_id, caller_segments_ms=caller_segments(record))
        try:
            kwargs = {"progress": progress} if entry.detector.startswith("detectif") else {}
            detector = make(entry, **kwargs)
            detection = await detector.detect(audio)
        except DetectorUnavailable as exc:
            return {**item, "status": "unavailable", "reason": redact(f"detector unavailable: {exc}")}
        except Exception as exc:
            return {**item, "status": "unavailable", "reason": f"detector unavailable: unexpected error ({type(exc).__name__})"}
        metric = to_metric(detector, detection, entry.threshold, value_unit=getattr(detector, "value_unit", ""))
        return {
            **item, "status": "ok", "value": detection.value, "label": detection.label,
            "flagged": bool(detection.flagged or metric.label == "poor"), "summary": redact(detection.summary),
            "details": detection.details,
        }

    # A few at a time: each job holds a decoded recording in memory while it waits for its turn.
    gate = asyncio.Semaphore(MAX_PARALLEL)

    async def bounded(record: Any, entry: Any) -> dict[str, Any]:
        async with gate:
            return await one(record, entry)

    for done in await asyncio.gather(*(bounded(record, entry) for record in records for entry in entries)):
        results.append(done)
    return results
