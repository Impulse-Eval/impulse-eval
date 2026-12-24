# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Call records: the normalised form of one imported production call (docs/production-datasets.md).

The canonical on-disk shape is Impulse JSONL, one call per line::

    {"call_id": "c-102", "outcome": "failed", "failure_note": "...", "language": "en-US",
     "started_at": "2026-12-01T10:22:00Z",
     "turns": [{"speaker": "caller", "text": "...", "start_ms": 0, "end_ms": 2100},
               {"speaker": "agent", "text": "...", "tool_calls": [{"name": "update_order",
                "arguments": {}, "result": null, "success": false}]}],
     "audio_path": null, "metadata": {}}

Only ``call_id`` and ``turns`` are required. ``speaker`` accepts ``caller`` / ``agent`` and the
common aliases (``user``, ``customer``, ``human`` / ``assistant``, ``bot``, ``ai``). Unknown keys are
kept in ``metadata`` (call level) or ignored (turn level), never an error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from impulse_evals.config import LANGUAGE_PATTERN

__all__ = [
    "OUTCOMES",
    "SPEAKER_ALIASES",
    "CallRecord",
    "CallToolCall",
    "CallTurn",
    "RecordError",
    "parse_record",
]

OUTCOMES = ("failed", "passed", "unknown")
SPEAKER_ALIASES = {
    "caller": "caller", "user": "caller", "customer": "caller", "human": "caller", "client": "caller",
    "agent": "agent", "assistant": "agent", "bot": "agent", "ai": "agent", "system_agent": "agent",
}
_LANGUAGE_RE = re.compile(LANGUAGE_PATTERN)
_CALL_FIELDS = ("call_id", "outcome", "failure_note", "language", "started_at", "turns", "audio_path", "metadata")


class RecordError(ValueError):
    """A record that cannot be imported. The message names the field, never its value."""


class CallToolCall(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    arguments: Any = None
    result: Any = None
    success: Optional[bool] = None
    error: Optional[str] = None


class CallTurn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    speaker: Literal["caller", "agent"]
    text: str = ""
    start_ms: Optional[int] = Field(default=None, ge=0)
    end_ms: Optional[int] = Field(default=None, ge=0)
    tool_calls: list[CallToolCall] = []

    @field_validator("speaker", mode="before")
    @classmethod
    def _alias(cls, value: Any) -> Any:
        if isinstance(value, str):
            return SPEAKER_ALIASES.get(value.strip().lower(), value)
        return value

    @field_validator("text", mode="before")
    @classmethod
    def _none_text(cls, value: Any) -> Any:
        return "" if value is None else value


class CallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str
    outcome: Literal["failed", "passed", "unknown"] = "unknown"
    failure_note: Optional[str] = None
    language: Optional[str] = None
    started_at: Optional[str] = None
    turns: list[CallTurn]
    audio_path: Optional[str] = None
    metadata: dict[str, Any] = {}

    @field_validator("call_id", mode="before")
    @classmethod
    def _call_id(cls, value: Any) -> Any:
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("call_id must not be blank")
        return value

    @field_validator("outcome", mode="before")
    @classmethod
    def _outcome(cls, value: Any) -> Any:
        if value is None:
            return "unknown"
        if isinstance(value, str):
            lowered = value.strip().lower()
            return {"fail": "failed", "failure": "failed", "pass": "passed", "success": "passed", "": "unknown"}.get(
                lowered, lowered
            )
        return value

    @field_validator("language", mode="before")
    @classmethod
    def _language(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            if not _LANGUAGE_RE.fullmatch(value):
                raise ValueError(f"must be a language code such as en-US (pattern {LANGUAGE_PATTERN})")
        return value

    @field_validator("turns")
    @classmethod
    def _turns(cls, value: list[CallTurn]) -> list[CallTurn]:
        if not value:
            raise ValueError("a call needs at least one turn")
        if not any(turn.speaker == "caller" and turn.text.strip() for turn in value):
            raise ValueError("a call needs at least one caller turn with text")
        return value

    # -- helpers ------------------------------------------------------------------------------------
    def caller_turns(self) -> list[str]:
        return [turn.text for turn in self.turns if turn.speaker == "caller" and turn.text.strip()]


def _error_text(exc: ValidationError) -> str:
    """The first pydantic error as ``location: message`` (input values never shown: they may hold PII)."""
    first = exc.errors(include_url=False, include_context=False, include_input=False)[0]
    location = ""
    for part in first["loc"]:
        location += f"[{part}]" if isinstance(part, int) else (f".{part}" if location else str(part))
    message = first["msg"]
    if first["type"] == "extra_forbidden":
        message = "unknown field"
    return f"{location}: {message}" if location else str(message)


def parse_record(data: Any) -> CallRecord:
    """One call from a decoded JSON value; raises ``RecordError`` naming the first problem.

    Unknown call-level keys move into ``metadata`` (they are kept, and redacted like the rest)."""
    if not isinstance(data, Mapping):
        raise RecordError("a call must be a JSON object")
    known = {key: value for key, value in data.items() if key in _CALL_FIELDS}
    extra = {str(key): value for key, value in data.items() if key not in _CALL_FIELDS}
    if "call_id" not in known:
        raise RecordError("call_id: field required")
    if "turns" not in known:
        raise RecordError("turns: field required")
    if extra:
        metadata = known.get("metadata")
        merged = dict(metadata) if isinstance(metadata, Mapping) else {}
        for key, value in extra.items():
            merged.setdefault(key, value)
        known["metadata"] = merged
    try:
        return CallRecord.model_validate(known)
    except ValidationError as exc:
        raise RecordError(_error_text(exc)) from None
