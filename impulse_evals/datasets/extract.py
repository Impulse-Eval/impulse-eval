# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Failed call -> one scenario through the primary model: the engine shared by ``impulse
convert-failure`` (one stored run result) and ``impulse dataset to-scenarios`` (many production calls).

``parse_single_scenario`` reads one ``Scenario`` from an LLM answer (a YAML mapping, a one-item list,
or ``scenarios: [one]``; fenced or not), drops the fields the caller never takes from the model, fills
defaults, applies the fields the caller fixes, validates it with pydantic and the ``config.yaml``
scenario rules, and raises ``generator.InvalidAnswer`` with the text for the one retry.

``complete_scenario`` asks the model and retries once on an invalid answer (the generator's rule).
Without ``llm`` it is exactly ``generator.complete_with_retry`` (one user message; what
``convert-failure`` has always sent). With a ``DatasetLLM`` (dataset commands) the request goes
through its PII guard as a system + user message pair, at temperature 0.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Optional, TypeVar

from pydantic import ValidationError

from impulse_evals.config import ConfigError, check_scenarios
from impulse_evals.generator import (
    GenerationError,
    InvalidAnswer,
    ModelCallError,
    complete_with_retry,
    load_answer_yaml,
    strip_fence,
)
from impulse_evals.models import Scenario

__all__ = ["complete_scenario", "parse_single_scenario", "validation_errors"]

T = TypeVar("T")
_MAX_ERROR_CHARS = 2000


def validation_errors(exc: ValidationError) -> str:
    """Every pydantic error as ``location: message`` (input values are never shown)."""
    parts = []
    for error in exc.errors(include_url=False, include_context=False, include_input=False):
        location = ""
        for part in error["loc"]:
            location += f"[{part}]" if isinstance(part, int) else (f".{part}" if location else str(part))
        parts.append(f"{location}: {error['msg']}" if location else str(error["msg"]))
    return "; ".join(parts)


def parse_single_scenario(
    text: Optional[str],
    *,
    fixed: Mapping[str, Any],
    defaults: Mapping[str, Any] = {},  # noqa: B006 - read only
    dropped: tuple[str, ...] = ("seed", "inject_events"),
    finish: Optional[Callable[[Scenario], Scenario]] = None,
    warnings: Optional[list[str]] = None,
) -> Scenario:
    """The one scenario of an LLM answer (see the module docstring). ``defaults`` fill keys the answer
    leaves out or blank (strings); ``fixed`` always win; ``finish`` runs on the validated scenario
    before the ``config.yaml`` rules. Unknown-domain warnings go to ``warnings``."""
    body = strip_fence((text or "").strip()).strip()
    if not body:
        raise InvalidAnswer("the answer was empty")
    data = load_answer_yaml(body)   # YAML, ValueError and RecursionError failures: InvalidAnswer (retried)
    if isinstance(data, Mapping) and isinstance(data.get("scenarios"), list):
        data = data["scenarios"]
    if isinstance(data, list):
        if len(data) != 1:
            raise InvalidAnswer(f"the answer must hold exactly one scenario, not {len(data)}")
        data = data[0]
    if not isinstance(data, Mapping):
        raise InvalidAnswer("the answer must be one scenario: a YAML mapping of Scenario fields")
    fields = {key: value for key, value in data.items() if key not in dropped}
    for key, value in defaults.items():
        current = fields.get(key)
        if isinstance(value, str):   # a string default replaces anything but a non-blank string
            if not isinstance(current, str) or not current.strip():
                fields[key] = value
        elif current is None:
            fields[key] = value
    fields.update(fixed)
    try:
        scenario = Scenario.model_validate(fields)
    except ValidationError as exc:
        raise InvalidAnswer(f"the scenario does not validate: {validation_errors(exc)}") from None
    if finish is not None:
        scenario = finish(scenario)
    try:
        found = check_scenarios([scenario])   # config.yaml rules; an unknown domain becomes general
    except ConfigError as exc:
        raise InvalidAnswer(str(exc).replace("scenarios[0].", "", 1)) from None
    if warnings is not None:
        warnings.extend(found)
    return scenario


def _retry_text(error: str, note: str) -> str:
    error = " ".join(error.split())
    if len(error) > _MAX_ERROR_CHARS:
        error = error[: _MAX_ERROR_CHARS - 3] + "..."
    return note.format(error=error)


async def complete_scenario(
    prompt: str,
    parse: Callable[[str], T],
    *,
    model: str,
    options: Optional[Mapping[str, Any]] = None,
    retry_note: str,
    llm: Any = None,
    system: Optional[str] = None,
) -> T:
    """Ask for one scenario and return ``parse(answer)``; one retry with ``retry_note`` appended,
    then ``GenerationError``; a failing call is ``ModelCallError`` (never retried)."""
    if llm is None:
        return await complete_with_retry(prompt, parse, model=model, options=options, retry_note=retry_note)

    from impulse_evals.datasets.llm import LLMCallError

    def messages(user: str) -> list[dict[str, str]]:
        head = [{"role": "system", "content": system}] if system else []
        return head + [{"role": "user", "content": user}]

    try:
        answer = await llm.ask(messages(prompt))
    except LLMCallError as exc:
        raise ModelCallError(exc.error) from exc.error   # type: ignore[arg-type]
    try:
        return parse(answer)
    except InvalidAnswer as exc:
        first_error = str(exc)
    try:
        answer = await llm.ask(messages(prompt + "\n\n" + _retry_text(first_error, retry_note)))
    except LLMCallError as exc:
        raise ModelCallError(exc.error) from exc.error   # type: ignore[arg-type]
    try:
        return parse(answer)
    except InvalidAnswer as exc:
        raise GenerationError(f"the model's answer was still invalid after one retry: {exc}") from None
