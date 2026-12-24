# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Built-in scenario packs: ready-made scenarios for problems voice developers report.

Packs (YAML files next to this module):

- ``spoken-numbers``: phone numbers spoken with pauses or in groups, digit by digit with a
  correction, "double" / "triple", spoken order IDs and references.
- ``code-switching``: callers mixing two languages; variant ``spanglish`` (Spanish + English, es-US)
  or ``hinglish`` (Hindi in Latin script + English, hi-Latn-IN). No default variant.
- ``noisy-callers``: busy street, cafe, poor line, with the experimental noise simulation (voice
  mode only; ignored with a warning in text mode).

Barge-in / interruptions are planned, not a pack: Impulse cannot interrupt the agent yet
(``inject_events`` are not executed by any adapter), so asking for ``barge-in`` is a config error
that says so.

Use them in ``config.yaml``::

    scenario_packs:
      - spoken-numbers
      - {name: code-switching, variant: spanglish}
      - {name: noisy-callers, language: en-GB}

Every pack scenario is graded like any other: against the agent's own system prompt (its
``expected_outcome`` says how). Scenario names are ``pack_<pack>_<key>`` (plus ``_<variant>`` and,
when a language is given, ``_<language>``), so the same pack can be listed twice with different
languages.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from typing import Any, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict

from impulse_evals.models import Scenario

__all__ = ["PLANNED_PACKS", "PackError", "PackInfo", "ScenarioPackRef", "expand_pack", "expand_scenario_packs", "pack_names", "packs"]

PACK_FILES = {"spoken-numbers": "spoken_numbers.yaml", "code-switching": "code_switching.yaml", "noisy-callers": "noisy_callers.yaml"}
# For the detectors (docs/detectors.md): a synthetic-voice fraud caller and outbound calls answered by machines.
PACK_FILES.update({"deepfake-caller": "deepfake_caller.yaml", "outbound-answering": "outbound_answering.yaml"})
PLANNED_PACKS = {
    "barge-in": (
        "barge-in (interruptions) is planned, not available: Impulse cannot interrupt the agent yet "
        "(inject_events are not executed by any adapter). See ROADMAP.md."
    ),
}
_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class PackError(ValueError):
    """An unknown pack, variant or language."""


class ScenarioPackRef(BaseModel):
    """One ``scenario_packs:`` entry written as a mapping."""

    model_config = ConfigDict(extra="forbid")

    name: str
    language: Optional[str] = None
    variant: Optional[str] = None


@dataclass(frozen=True)
class PackInfo:
    name: str
    description: str
    default_language: Optional[str]
    variants: tuple[str, ...]
    count: int


def _load(name: str) -> dict[str, Any]:
    if name in PLANNED_PACKS:
        raise PackError(PLANNED_PACKS[name])
    file = PACK_FILES.get(name)
    if file is None:
        raise PackError(f"unknown scenario pack {name}; use one of: {', '.join(PACK_FILES)}")
    text = resources.files(__name__).joinpath(file).read_text(encoding="utf-8")
    return yaml.safe_load(text)


def pack_names() -> list[str]:
    return list(PACK_FILES)


def packs() -> list[PackInfo]:
    infos = []
    for name in PACK_FILES:
        data = _load(name)
        variants = tuple((data.get("variants") or {}).keys())
        count = len(data.get("scenarios") or []) or max((len(v.get("scenarios") or []) for v in (data.get("variants") or {}).values()), default=0)
        infos.append(PackInfo(name, data.get("description", ""), data.get("default_language"), variants, count))
    return infos


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()


def expand_pack(name: str, *, language: Optional[str] = None, variant: Optional[str] = None) -> list[Scenario]:
    """The scenarios of one pack. Raises ``PackError`` with the reason."""
    data = _load(name)
    variants = data.get("variants") or {}
    if variants:
        if variant is None:
            raise PackError(f"scenario pack {name} needs a variant: {', '.join(variants)} (there is no default)")
        if variant not in variants:
            raise PackError(f"unknown variant {variant} of scenario pack {name}; use one of: {', '.join(variants)}")
        chosen = variants[variant]
        items = chosen.get("scenarios") or []
        default_language = chosen.get("language")
    else:
        if variant is not None:
            raise PackError(f"scenario pack {name} has no variants")
        items = data.get("scenarios") or []
        default_language = data.get("default_language")
    if language is not None and not _LANGUAGE_RE.fullmatch(language):
        raise PackError(f"invalid language code {language} (for example en-GB)")
    scenarios = []
    for item in items:
        fields = {key: value for key, value in item.items() if key != "key"}
        parts = ["pack", _slug(name), item["key"]]
        if variant is not None:
            parts.append(_slug(variant))
        if language is not None:
            parts.append(_slug(language))
        fields["name"] = "_".join(parts)
        fields["language"] = language or default_language
        scenarios.append(Scenario.model_validate(fields))
    return scenarios


def expand_scenario_packs(refs: list[Union[str, ScenarioPackRef]]) -> list[Scenario]:
    """Every scenario of a ``scenario_packs:`` list; raises ``config.ConfigError`` at
    ``scenario_packs[i]`` for an unknown pack, variant or language."""
    from impulse_evals.config import ConfigError

    scenarios: list[Scenario] = []
    for index, ref in enumerate(refs):
        entry = ScenarioPackRef(name=ref) if isinstance(ref, str) else ref
        error: Optional[ConfigError] = None
        try:
            scenarios.extend(expand_pack(entry.name, language=entry.language, variant=entry.variant))
        except PackError as exc:
            error = ConfigError(f"scenario_packs[{index}]", str(exc))
        if error is not None:
            raise error
    return scenarios
