# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Call-answer classification hook: who (or what) answered a call.

A production dataset often holds calls that never reached a person: voicemail, an IVR menu, or
nobody. Those are not agent failures, and treating them as such creates false alarms. When a
``CallAnswerClassifier`` is configured, ``impulse dataset triage`` asks it about every call first; a
call it labels ``voicemail``, ``ivr`` or ``no_answer`` (at or above ``min_confidence``) is suggested
as ``not_agent_failure`` and gets no judge call, and ``impulse dataset cluster`` leaves it out.

No classifier is configured by default. A detector (for example an audio-based call-answer
detection service added by another integration) plugs in with ``configure_call_answer_classifier``
or is passed to ``triage_dataset`` directly. A classifier that raises, or answers ``human`` /
``unknown`` / below the threshold, never excludes a call: "detector unavailable" is never a verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Optional, Protocol, runtime_checkable

if TYPE_CHECKING:
    from impulse_evals.datasets.records import CallRecord

__all__ = [
    "CALL_ANSWER_LABELS",
    "NON_HUMAN_LABELS",
    "CallAnswer",
    "CallAnswerClassifier",
    "classify_safely",
    "configure_call_answer_classifier",
    "configured_call_answer_classifier",
    "is_non_human",
]

CallAnswerLabel = Literal["human", "voicemail", "ivr", "no_answer", "unknown"]
CALL_ANSWER_LABELS: tuple[str, ...] = ("human", "voicemail", "ivr", "no_answer", "unknown")
NON_HUMAN_LABELS: tuple[str, ...] = ("voicemail", "ivr", "no_answer")
DEFAULT_MIN_CONFIDENCE = 0.8


@dataclass(frozen=True)
class CallAnswer:
    label: str                 # one of CALL_ANSWER_LABELS
    confidence: float = 0.0    # 0..1
    detail: str = ""           # e.g. the detector's name and raw label, or "detector unavailable"


@runtime_checkable
class CallAnswerClassifier(Protocol):
    """Anything with a ``name`` and an async ``classify(call) -> CallAnswer``."""

    name: str

    async def classify(self, call: CallRecord) -> CallAnswer: ...


_configured: Optional[CallAnswerClassifier] = None


def configure_call_answer_classifier(classifier: Optional[CallAnswerClassifier]) -> None:
    """Set (or, with None, clear) the classifier ``impulse dataset triage`` uses by default."""
    global _configured
    _configured = classifier


def configured_call_answer_classifier() -> Optional[CallAnswerClassifier]:
    return _configured


async def classify_safely(classifier: CallAnswerClassifier, call: CallRecord) -> CallAnswer:
    """The classifier's answer; an error or an unknown label is ``unknown`` ("detector unavailable")."""
    try:
        answer = await classifier.classify(call)
    except Exception as exc:  # noqa: BLE001 - a detector failure is never a verdict
        return CallAnswer("unknown", 0.0, f"detector unavailable ({type(exc).__name__})")
    if not isinstance(answer, CallAnswer) or answer.label not in CALL_ANSWER_LABELS:
        return CallAnswer("unknown", 0.0, "detector unavailable (invalid answer)")
    return answer


def is_non_human(answer: Optional[CallAnswer], min_confidence: float = DEFAULT_MIN_CONFIDENCE) -> bool:
    """True when the call clearly did not reach a person (voicemail, IVR, no answer)."""
    if answer is None:
        return False
    try:
        confidence = float(answer.confidence)
    except (TypeError, ValueError):
        return False
    return answer.label in NON_HUMAN_LABELS and confidence >= min_confidence
