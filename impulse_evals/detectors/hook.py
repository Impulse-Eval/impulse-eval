# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Detectors in ``impulse run``: called by the runner once per scenario, after the judge.

Nothing happens without a ``detectors:`` block (the default), and nothing in a dry run. Each enabled
detector adds one ``MetricResult`` to the scenario (``base.to_metric``). A detector whose
``threshold`` is set and which is unavailable makes the scenario's ``error`` "detector ... unavailable"
(no verdict: the scenario is inconclusive, never passed or failed by it); without a threshold an
unavailable detector is only a skipped, informational result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from impulse_evals.detectors.base import (
    DETECTOR_UNAVAILABLE,
    AudioInput,
    DetectorUnavailable,
    skipped_metric,
    to_metric,
    unavailable_metric,
)
from impulse_evals.plugin_types import MetricResult

__all__ = ["DetectorOutcome", "build_detector", "detector_metric_name", "run_detectors"]

TEXT_MODE_REASON = "no audio in text mode: detectors need voice mode (voice_config)"
TEXT_MODE_WARNING = "detectors: are skipped in text mode (they need audio; add voice_config to run them)."
RUN_AUDIO_NOTE = (
    "{detector} is not run on this run's audio: Impulse's simulated caller and the agent's speech are "
    "synthetic. Use it on real call recordings (impulse dataset detect), or see docs/detectors.md."
)


@dataclass
class DetectorOutcome:
    metrics: list[MetricResult] = field(default_factory=list)
    error: Optional[str] = None
    warnings: list[str] = field(default_factory=list)


def build_detector(config: Any, **kwargs: Any) -> Any:
    """The detector object for one ``detectors:`` entry."""
    kind = config.detector
    if kind == "snr":
        from impulse_evals.detectors.snr import SNRDetector

        return SNRDetector()
    if kind == "http":
        from impulse_evals.detectors.http import HTTPDetector

        return HTTPDetector(config, **kwargs)
    if kind == "detectif_deepfake":
        from impulse_evals.detectors.detectif import DeepfakeDetector

        return DeepfakeDetector(config, **kwargs)
    if kind == "detectif_call_answer":
        from impulse_evals.detectors.detectif import CallAnswerDetector

        return CallAnswerDetector(config, **kwargs)
    raise ValueError(f"unknown detector {kind!r}")


def detector_metric_name(config: Any) -> tuple[str, str]:
    from impulse_evals.detectors.config import DETECTOR_METRIC_IDS

    names = {
        "snr": "Signal-to-noise ratio (estimate)",
        "http": "HTTP detector",
        "detectif_deepfake": "AI-generated speech (Detectif)",
        "detectif_call_answer": "Who answered (Detectif)",
    }
    name = names[config.detector]
    if config.name:
        name = f"{name} ({config.name})"
    return DETECTOR_METRIC_IDS[config.detector], name


def _turn_audio(transcript: Any, run_dir: Path, speaker: str) -> Optional[bytes]:
    from impulse_evals.detectors.audio import join, load_mono, to_wav

    clips = []
    for turn in transcript.turns:
        if turn.speaker == speaker and turn.audio_path:
            path = run_dir / turn.audio_path
            try:
                clips.append(load_mono(path.read_bytes()))
            except OSError:
                continue
    if not clips:
        return None
    samples, rate = join(clips)
    return to_wav(samples, rate)


def run_audio(kind: str, transcript: Any, run_dir: Optional[Path]) -> Optional[AudioInput]:
    """The audio of one scenario for ``kind`` (agent / caller / recording), or None."""
    if run_dir is None or not transcript.voice_mode:
        return None
    if kind == "recording":
        if not transcript.recording_path:
            return None
        return AudioInput(kind="recording", path=run_dir / transcript.recording_path, synthetic=True)
    wav = _turn_audio(transcript, run_dir, "agent" if kind == "agent" else "user")
    return AudioInput(kind=kind, wav=wav, synthetic=True) if wav is not None else None   # type: ignore[arg-type]


async def run_detectors(
    config: Any,
    transcript: Any,
    *,
    run_dir: Optional[Path],
    dry_run: bool,
    redact: Callable[[str], str] = lambda text: text,
    factory: Callable[..., Any] = build_detector,
) -> DetectorOutcome:
    """The detector results of one scenario (see the module docstring); never raises."""
    outcome = DetectorOutcome()
    entries = [entry for entry in getattr(config, "detectors", None) or [] if entry.enabled]
    if not entries or dry_run:
        return outcome
    for entry in entries:
        metric_id, name = detector_metric_name(entry)
        report_only = entry.threshold is None
        kind = getattr(entry, "audio", None)
        if kind is None:   # the Detectif detectors: real recordings only, unless asked
            outcome.warnings.append(RUN_AUDIO_NOTE.format(detector=entry.detector))
            continue
        if not transcript.voice_mode:   # report-only here: load_config refuses a threshold without voice mode
            outcome.metrics.append(skipped_metric(metric_id, name, TEXT_MODE_REASON, report_only=report_only))
            outcome.warnings.append(TEXT_MODE_WARNING)
            if not report_only and outcome.error is None:   # belt and braces: never a silent pass
                outcome.error = f"detector {metric_id} has a threshold but there is no audio in text mode: no verdict"
            continue
        try:
            audio = run_audio(kind, transcript, run_dir)
            if audio is None:
                raise DetectorUnavailable(f"no {kind} audio was saved for this scenario (voice_config.save_audio / save_recording)")
            detector = factory(entry)
            detection = await detector.detect(audio)
            metric = to_metric(detector, detection, entry.threshold, value_unit=getattr(detector, "value_unit", ""))
            metric = metric.model_copy(update={"name": name, "reason": redact(metric.reason)})
        except DetectorUnavailable as exc:
            metric = unavailable_metric(metric_id, name, redact(str(exc)), report_only=report_only)
        except Exception as exc:
            metric = unavailable_metric(metric_id, name, f"unexpected error ({type(exc).__name__})", report_only=report_only)
        outcome.metrics.append(metric)
        if metric.reason.startswith(DETECTOR_UNAVAILABLE) and not report_only and outcome.error is None:
            detail = metric.reason.removeprefix(f"{DETECTOR_UNAVAILABLE}: ")
            outcome.error = f"detector {metric_id} unavailable (it has a threshold, so this scenario has no verdict): {detail}"
    return outcome
