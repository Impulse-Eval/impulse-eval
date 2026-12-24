# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""LLM calls of the dataset features (scenario extraction, replay fit checks, triage, clustering).

Every call goes through ``DatasetLLM.ask``, which calls ``litellm.acompletion`` through the module
(tests patch it) at temperature 0. When the dataset was redacted on import, ``ask`` runs the PII
redaction once more over every non-system message before sending it (a safety net: the text is
already redacted, so this normally changes nothing). The agent's system prompt, which is the user's
own configuration and the rubric, travels in the system message and is sent unchanged.

``parse_json_object`` reads the one JSON object of an answer (tolerant of fences and prose around
it); anything else is None, which every caller treats as "needs review" / "diverged", never as a
verdict.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Optional

from impulse_evals.pii import PiiRedactor

__all__ = ["DatasetLLM", "LLMCallError", "parse_json_object"]


class LLMCallError(Exception):
    """The LLM call itself raised (connection, authentication, rate limit, ...). ``error`` is the original."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(error)
        self.error = error


def _content(response: Any) -> str:
    try:
        raw = response.choices[0].message.content
    except (AttributeError, IndexError, KeyError, TypeError):
        return ""
    if raw is None:
        return ""
    if isinstance(raw, list):
        raw = "".join(str(part.get("text") or "") for part in raw if isinstance(part, Mapping))
    return str(raw).strip()


def parse_json_object(text: Optional[str], required_key: str) -> Optional[dict]:
    """The single top-level JSON object of ``text`` that has ``required_key``; None when there is
    none, more than one, or the JSON is malformed (``litellm_judge`` rules)."""
    if not text:
        return None
    from impulse_evals.judge.litellm_judge import _json_objects

    candidates = [data for data in _json_objects(text) if required_key in data]
    return candidates[0] if len(candidates) == 1 else None


class DatasetLLM:
    """One model role (with its resolved options) used by a dataset command."""

    def __init__(self, model: str, options: Optional[Mapping[str, Any]] = None, *, pii_guard: bool = True) -> None:
        self.model = model
        self.options: dict[str, Any] = dict(options or {})
        self.pii_guard = pii_guard
        self.calls = 0

    def guard(self, messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """The messages to send: non-system contents PII-redacted again when ``pii_guard`` is on."""
        guarded: list[dict[str, Any]] = []
        redactor = PiiRedactor()
        for message in messages:
            if isinstance(message.get("content"), str):
                redactor.reserve_existing(message["content"])
        for message in messages:
            item = dict(message)
            if self.pii_guard and item.get("role") != "system" and isinstance(item.get("content"), str):
                item["content"] = redactor.redact(item["content"])
            guarded.append(item)
        return guarded

    async def ask(self, messages: Sequence[Mapping[str, Any]]) -> str:
        """The answer text ("" when the answer has no content). Raises ``LLMCallError`` when the call
        itself fails."""
        import litellm  # lazy: heavy import; called through the module so tests can patch it

        from impulse_evals.judge.litellm_judge import completion_kwargs

        litellm.suppress_debug_info = True
        kwargs = completion_kwargs(self.options)   # model, messages, temperature, stream are fixed
        self.calls += 1
        try:
            response = await litellm.acompletion(
                model=self.model, messages=self.guard(messages), temperature=0, **kwargs
            )
        except Exception as exc:  # noqa: BLE001 - LiteLLM and provider SDKs raise many types
            raise LLMCallError(exc) from exc
        return _content(response)
