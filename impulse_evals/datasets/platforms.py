# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""LiveKit Agents and Pipecat transcript files as call records.

The shapes below were confirmed from the installed package sources (livekit-agents 1.9.6 and
pipecat-ai 1.12.0); they are what those frameworks themselves produce. One file is one call; the
call ID is the room / job ID when the file holds one, else the file name without its extension.
Outcomes are ``unknown`` (label them with ``impulse dataset label`` or ``impulse dataset triage``).

LiveKit (``--format livekit``), a ``.json`` file holding either

- ``session.history.to_dict()`` (``livekit.agents.llm.ChatContext.to_dict``): ``{"items": [...]}``,
  or
- the session report (``livekit.agents.voice.report.SessionReport.to_dict``): ``{"job_id",
  "room_id", "room", "chat_history": {"items": [...]}, "timestamp", ...}``.

Items of ``type`` ``message`` with ``role`` ``user`` become caller turns and ``assistant`` agent
turns (``system`` / ``developer`` are skipped); ``content`` is a list whose strings are joined (an
``audio_content`` entry's ``transcript`` is used when there is no string). ``metrics.
started_speaking_at`` / ``stopped_speaking_at`` (epoch seconds) give the turn times. A
``function_call`` (``name``, ``arguments`` as JSON text, ``call_id``) goes on the next agent turn,
and its ``function_call_output`` (same ``call_id``; ``output``, ``is_error``) gives the result.

Pipecat (``--format pipecat``):

- a ``.json`` file holding the LLM context messages (``LLMContext.get_messages()``, OpenAI chat
  format: ``role`` / ``content`` / ``tool_calls``, ``tool`` messages with ``tool_call_id``), as a list
  or under a ``messages`` key; the turn messages of the ``on_user_turn_stopped`` /
  ``on_assistant_turn_stopped`` events (``content``, ``timestamp``) with a ``role`` added fit the same
  shape;
- a ``.log`` / ``.txt`` file with the transcript lines of Pipecat's own bot template
  (``Transcript: [<timestamp>] user: <text>`` / ``... assistant: <text>``, as logged by the
  ``transcription_handler`` macro of ``pipecat/cli/templates``); other log lines are ignored.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from impulse_evals.datasets.records import CallRecord, RecordError, parse_record

if TYPE_CHECKING:
    from impulse_evals.datasets.formats import ParsedDataset

__all__ = ["livekit_record", "looks_like_livekit", "looks_like_pipecat", "pipecat_record", "read_platform_file"]

_PIPECAT_LINE_RE = re.compile(r"Transcript:\s*(?:\[(?P<ts>[^\]]*)\]\s*)?(?P<role>user|assistant):\s?(?P<text>.*)$")


# ------------------------------------------------------------------------------------------------
# Detection
# ------------------------------------------------------------------------------------------------


def _livekit_items(value: Any) -> Optional[list]:
    if isinstance(value, Mapping):
        history = value.get("chat_history")
        if isinstance(history, Mapping) and isinstance(history.get("items"), list):
            return history["items"]
        if isinstance(value.get("items"), list):
            return value["items"]
    return None


def looks_like_livekit(value: Any) -> bool:
    items = _livekit_items(value)
    return bool(items) and all(isinstance(item, Mapping) and "type" in item for item in items)


def _pipecat_messages(value: Any) -> Optional[list]:
    if isinstance(value, Mapping) and isinstance(value.get("messages"), list):
        value = value["messages"]
    if isinstance(value, list) and value and all(isinstance(item, Mapping) and "role" in item for item in value):
        return value
    return None


def looks_like_pipecat(value: Any) -> bool:
    return _pipecat_messages(value) is not None


# ------------------------------------------------------------------------------------------------
# Conversion
# ------------------------------------------------------------------------------------------------


def _text_of(content: Any) -> str:
    """Text of a LiveKit content list or an OpenAI content value (string or parts)."""
    if isinstance(content, str):
        return content
    if not isinstance(content, Sequence):
        return ""
    texts = [part for part in content if isinstance(part, str)]
    for part in content:
        if isinstance(part, Mapping) and part.get("type") == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
    if not texts:
        for part in content:
            if isinstance(part, Mapping) and isinstance(part.get("transcript"), str):
                texts.append(part["transcript"])
    return "\n".join(texts)


def _arguments(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def _ms(value: Any, origin: Optional[float]) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or origin is None:
        return None
    milliseconds = (float(value) - origin) * 1000
    if not math.isfinite(milliseconds):   # json accepts NaN / Infinity
        return None
    return max(0, round(milliseconds))


def _iso_seconds(value: Any) -> Optional[float]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def livekit_record(value: Any, fallback_id: str) -> CallRecord:
    """One call from a LiveKit ``ChatContext.to_dict()`` / ``SessionReport.to_dict()`` value."""
    items = _livekit_items(value) or []
    starts = [
        item.get("metrics", {}).get("started_speaking_at")
        for item in items
        if isinstance(item, Mapping) and isinstance(item.get("metrics"), Mapping)
    ]
    numbers = [start for start in starts if isinstance(start, (int, float)) and not isinstance(start, bool)]
    origin = min(numbers) if numbers else None
    turns: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    by_call_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        kind = item.get("type")
        if kind == "message" and item.get("role") in ("user", "assistant"):
            metrics = item.get("metrics") if isinstance(item.get("metrics"), Mapping) else {}
            turn = {
                "speaker": "caller" if item["role"] == "user" else "agent",
                "text": _text_of(item.get("content")),
                "start_ms": _ms(metrics.get("started_speaking_at"), origin),
                "end_ms": _ms(metrics.get("stopped_speaking_at"), origin),
                "tool_calls": [],
            }
            if turn["speaker"] == "agent" and pending:
                turn["tool_calls"], pending = pending, []
            turns.append(turn)
        elif kind == "function_call":
            call = {"name": str(item.get("name") or ""), "arguments": _arguments(item.get("arguments"))}
            pending.append(call)
            if isinstance(item.get("call_id"), str):
                by_call_id[item["call_id"]] = call
        elif kind == "function_call_output":
            call = by_call_id.get(item.get("call_id")) if isinstance(item.get("call_id"), str) else None
            if call is not None:
                call["result"] = item.get("output")
                call["success"] = not bool(item.get("is_error"))
    if pending:   # tool calls after the last agent message: an agent turn of their own
        turns.append({"speaker": "agent", "text": "", "tool_calls": pending})
    call_id = fallback_id
    metadata: dict[str, Any] = {"imported_from": "livekit"}
    if isinstance(value, Mapping):
        for key in ("room_id", "job_id"):
            if isinstance(value.get(key), str) and value[key].strip():
                call_id = value[key].strip()
                break
        if isinstance(value.get("room"), str):
            metadata["room"] = value["room"]
    return parse_record({"call_id": call_id, "turns": turns, "metadata": metadata})


def pipecat_record(messages: Sequence[Mapping[str, Any]], fallback_id: str) -> CallRecord:
    """One call from Pipecat LLM context messages (OpenAI chat format) or turn messages."""
    times = [_iso_seconds(message.get("timestamp")) for message in messages]
    known = [value for value in times if value is not None]
    origin = min(known) if known else None
    turns: list[dict[str, Any]] = []
    by_call_id: dict[str, dict[str, Any]] = {}
    for message, seconds in zip(messages, times, strict=True):
        role = message.get("role")
        if role in ("user", "assistant"):
            calls = []
            for raw in message.get("tool_calls") or []:
                if not isinstance(raw, Mapping):
                    continue
                function = raw.get("function") if isinstance(raw.get("function"), Mapping) else {}
                call = {"name": str(function.get("name") or ""), "arguments": _arguments(function.get("arguments"))}
                calls.append(call)
                if isinstance(raw.get("id"), str):
                    by_call_id[raw["id"]] = call
            turns.append(
                {
                    "speaker": "caller" if role == "user" else "agent",
                    "text": _text_of(message.get("content")),
                    "start_ms": _ms(seconds, origin),
                    "tool_calls": calls,
                }
            )
        elif role == "tool":
            call = by_call_id.get(message.get("tool_call_id")) if isinstance(message.get("tool_call_id"), str) else None
            if call is not None:
                call["result"] = _text_of(message.get("content"))
    return parse_record({"call_id": fallback_id, "turns": turns, "metadata": {"imported_from": "pipecat"}})


def _pipecat_log_messages(text: str) -> list[dict[str, Any]]:
    messages = []
    for line in text.splitlines():
        match = _PIPECAT_LINE_RE.search(line)
        if match:
            messages.append({"role": match.group("role"), "content": match.group("text"), "timestamp": match.group("ts")})
    return messages


def read_platform_file(path: Path, text: str, fmt: str, prefix: str, parsed: ParsedDataset) -> Iterator[tuple[str, CallRecord]]:
    """The one call of a LiveKit / Pipecat file (problems go to ``parsed``)."""
    where = f"{prefix}file {path.name}" if not prefix else prefix.rstrip(": ")
    parsed.seen += 1
    value: Any = None
    if fmt == "pipecat" and path.suffix.lower() in (".log", ".txt"):
        messages = _pipecat_log_messages(text)
        if not messages:
            parsed.problem(f"{where}: no 'Transcript: ... user:/assistant:' lines found")
            return
        value = messages
    else:
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            parsed.problem(f"{where}: invalid JSON ({exc.msg} at line {exc.lineno})")
            return
    try:
        if fmt == "livekit":
            if not looks_like_livekit(value):
                raise RecordError("not a LiveKit chat history (expected items or chat_history.items)")
            yield where, livekit_record(value, path.stem)
        else:
            messages = _pipecat_messages(value)
            if messages is None:
                raise RecordError("not a list of Pipecat messages with role and content")
            yield where, pipecat_record(messages, path.stem)
    except RecordError as exc:
        parsed.problem(f"{where}: {exc}")
