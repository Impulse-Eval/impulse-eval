# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The ``detectors:`` block of ``config.yaml`` (docs/detectors.md). Imports only pydantic.

Every detector is **off by default** (an empty list) and **report-only by default**: without
``threshold`` its result is informational (shown in the report and run.json, never counted). There
is no built-in threshold. ``enabled: false`` keeps an entry in the file without running it.

``audio`` says what a detector hears in ``impulse run`` (voice mode only): ``agent`` (the agent's
turns joined), ``caller`` (Impulse's simulated caller's turns joined) or ``recording`` (the stereo
call recording). The two Detectif detectors default to ``audio: none`` (they do not run on a run's
audio, which is all synthetic) and need ``allow_synthetic_audio: true`` to do so; their main use is
recordings of real calls (``impulse dataset detect`` and ``impulse dataset triage``).
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

__all__ = [
    "DETECTOR_METRIC_IDS",
    "DetectifCallAnswerConfig",
    "DetectifDeepfakeConfig",
    "DetectorConfig",
    "HTTPDetectorConfig",
    "SNRDetectorConfig",
]

# Track D: the next free odd VOICE- IDs after VOICE-039 (metrics/base.py KNOWN_METRIC_IDS).
DETECTOR_METRIC_IDS = {
    "snr": "VOICE-041",
    "http": "VOICE-043",
    "detectif_deepfake": "VOICE-045",
    "detectif_call_answer": "VOICE-047",
}

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
AudioSource = Literal["agent", "caller", "recording"]


def _finite(value: Optional[float], field: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    name: Optional[str] = None            # label in the report (default: the detector's own name)
    threshold: Optional[float] = None     # None = report-only (no built-in threshold)

    @field_validator("threshold", mode="before")
    @classmethod
    def _threshold(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("threshold must be a number, not a boolean")
        return value

    @field_validator("threshold")
    @classmethod
    def _finite_threshold(cls, value: Optional[float]) -> Optional[float]:
        return _finite(value, "threshold")


class SNRDetectorConfig(_Base):
    """VOICE-041, local: estimated signal-to-noise ratio in dB. ``threshold``: fails BELOW it."""

    detector: Literal["snr"]
    audio: AudioSource = "agent"


class HTTPDetectorConfig(_Base):
    """VOICE-043, a template for any HTTP detection service: POST the audio as multipart, read one
    number from the JSON answer. ``threshold``: fails when the number is above it (``fail_when:
    above``, the default) or below it (``fail_when: below``)."""

    detector: Literal["http"]
    url: str
    audio: AudioSource = "recording"
    api_key_env: Optional[str] = None     # NAME of the variable holding the key (sent as Bearer)
    auth_header: str = "Authorization"    # with api_key_env: "Authorization: Bearer <key>", else "<header>: <key>"
    file_field: str = "file"
    form: dict[str, str] = {}             # extra form fields (no secrets: they are not redacted)
    score_field: str = "score"            # dotted path in the JSON answer, e.g. result.score
    label_field: Optional[str] = None     # dotted path of a label to show, e.g. result.verdict
    flag_labels: list[str] = []           # labels that mark the audio as flagged (report-only "warning")
    fail_when: Literal["above", "below"] = "above"
    timeout_s: float = Field(60.0, gt=0, le=900)
    max_retries: int = Field(2, ge=0, le=6)
    max_concurrent: int = Field(2, ge=1, le=32)
    idempotency_key: bool = True          # send an Idempotency-Key header (safe retries)

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        from urllib.parse import urlsplit

        value = value.strip()
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("url must be an http:// or https:// URL")
        if parts.username or parts.password:
            raise ValueError("url must not hold credentials; put the key in an environment variable named by api_key_env")
        if re.search(r"(?i)(^|&)(api[_-]?key|key|token|secret|access[_-]?token)=", parts.query or ""):
            raise ValueError("url must not hold a key in its query; put it in an environment variable named by api_key_env")
        return value

    @field_validator("api_key_env")
    @classmethod
    def _env(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        if not _ENV_NAME.fullmatch(value.strip()):
            raise ValueError("api_key_env must be the NAME of an environment variable, such as MY_DETECTOR_API_KEY")
        return value.strip()


class _DetectifBase(_Base):
    """Shared Detectif settings. The key is ``DETECTIF_API_KEY``; limits are per Detectif account
    (10 checks a minute and 3 at the same time before buying credits, 60 and 10 after)."""

    audio: Optional[AudioSource] = None   # runs: none by default (Impulse's audio is synthetic)
    allow_synthetic_audio: bool = False   # required to run on a run's (synthetic) audio
    # Stereo recordings of real calls (impulse dataset detect / triage): the channel of the other party
    # (the caller of an inbound agent, the callee of an outbound one). None: mono mix, and the deepfake
    # check cuts the caller's turns by their timestamps instead.
    remote_channel: Optional[Literal[0, 1]] = None
    max_per_minute: int = Field(10, ge=1, le=600)
    max_concurrent: int = Field(3, ge=1, le=50)
    max_retries: int = Field(3, ge=0, le=8)

    @model_validator(mode="after")
    def _synthetic(self) -> Any:
        if self.audio is not None and not self.allow_synthetic_audio:
            raise ValueError(
                "audio is set, but a run's audio is synthetic (Impulse's simulated caller and the agent's "
                "text-to-speech always look generated); add allow_synthetic_audio: true if you really want "
                "this, or leave audio out and use impulse dataset detect on real call recordings"
            )
        return self


class DetectifDeepfakeConfig(_DetectifBase):
    """VOICE-045, Detectif Aletheia: is the speech AI-generated? ``threshold`` (0-1): fails when the
    verdict is ``fake`` and its score is at or above it."""

    detector: Literal["detectif_deepfake"]
    base_url: str = "https://platform.detectif.ai"
    store_audio: bool = False             # Detectif's default is true (kept 30 days); Impulse sends false
    min_speech_s: float = Field(2.0, ge=2.0, le=300.0)   # never send less (Detectif's minimum is 2 s)
    timeout_s: float = Field(300.0, gt=0, le=900)

    @field_validator("threshold")
    @classmethod
    def _score(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and not 0.0 <= value <= 1.0:
            raise ValueError("threshold must be between 0 and 1 (Detectif's score)")
        return value


class DetectifCallAnswerConfig(_DetectifBase):
    """VOICE-047, Detectif Noesis: who answered the call (person, voicemail, IVR, ...). Report-only
    in runs (no ``threshold``); in ``impulse dataset triage``, ``min_confidence`` decides which
    non-human calls are excluded from agent failures."""

    detector: Literal["detectif_call_answer"]
    base_url: str = "https://api.noesis.detectif.ai"
    record: bool = False                  # Detectif's default is true (kept 30 days); Impulse sends false
    language: Optional[Literal["en", "hi"]] = None
    # Triage excludes a non-human call at or above this confidence; never below the triage default 0.8.
    min_confidence: float = Field(0.8, ge=0.8, le=1.0)
    timeout_s: float = Field(180.0, ge=120.0, le=1800)   # the answer takes about as long as the call (<= 1 min analysed)

    @field_validator("threshold")
    @classmethod
    def _no_threshold(cls, value: Optional[float]) -> Optional[float]:
        if value is not None:
            raise ValueError(
                "detectif_call_answer has no threshold: its label is shown in reports and used by "
                "impulse dataset triage (min_confidence); it never fails a scenario"
            )
        return value


def detector_config_problems(detectors: list[Any], voice_mode: bool) -> list[tuple[str, str]]:
    """``(field, message)`` for entries that cannot work as configured: a detector with a threshold
    that runs on a run's audio needs voice mode (in text mode it would never have a verdict)."""
    problems = []
    for index, entry in enumerate(detectors):
        if entry.enabled and entry.threshold is not None and getattr(entry, "audio", None) is not None and not voice_mode:
            problems.append((
                f"detectors[{index}].threshold",
                "a detector with a threshold needs voice mode (voice_config): text mode has no audio, so it "
                "could never give a verdict; remove the threshold (report-only) or add voice_config",
            ))
    return problems


DetectorConfig = Annotated[
    Union[SNRDetectorConfig, HTTPDetectorConfig, DetectifDeepfakeConfig, DetectifCallAnswerConfig],
    Field(discriminator="detector"),
]
