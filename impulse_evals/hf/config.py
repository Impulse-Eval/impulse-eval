# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Which roles use a Hugging Face model, and how (no network, no heavy import).

A role uses Hugging Face when:

- LLM roles (``primary``, ``fast``, ``simulator``): the resolved model string starts with
  ``huggingface/`` (LiteLLM's Hugging Face provider: ``huggingface/<provider>/<org>/<model>``, or
  ``huggingface/<org>/<model>`` for automatic provider selection, or ``huggingface/tgi`` with an
  ``api_base`` for a dedicated Inference Endpoint), or the role's ``api_base`` is the Hugging Face
  router (``https://router.huggingface.co/v1``, where the model may end in ``:<provider>``,
  ``:fastest`` or ``:cheapest``).
- Voice roles (``stt``, ``tts``): ``voice_config.<side>.provider`` is ``huggingface``.

The token is ``HF_TOKEN`` (environment, then ``.impulse/config.toml`` ``[keys]``), then the token
``hf auth login`` stored (``huggingface_hub.get_token``), only for the Hugging Face voice provider and
the Hub checks: LLM roles get their key from LiteLLM's table (``HF_TOKEN``) like every other provider.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any, Optional

from impulse_evals.config import (
    ROLES,
    ConfigError,
    ProjectConfig,
    TomlConfig,
    is_placeholder,
    resolve_key,
    resolve_model,
    resolve_model_options,
)
from impulse_evals.hf import HF_PROVIDER_NAME, HF_TOKEN_ENV, ROUTER_HOST

ROLE_FIELDS = {
    "primary": "judge.primary_model",
    "fast": "judge.fast_model",
    "simulator": "simulator.model",
    "stt": "voice_config.stt.model",
    "tts": "voice_config.tts.model",
}
ROLE_NAMES = {
    "primary": "judge (primary)",
    "fast": "judge (fast)",
    "simulator": "simulator",
    "stt": "speech-to-text",
    "tts": "text-to-speech",
}
_POLICY_SUFFIXES = ("fastest", "cheapest", "preferred")


@dataclass(frozen=True)
class HFUse:
    """One role served by a Hugging Face model."""

    role: str                       # primary | fast | simulator | stt | tts
    kind: str                       # llm | stt | tts
    field: str                      # the config path of the model setting
    model: str                      # the model setting as written (LLM: the LiteLLM model string)
    model_id: Optional[str]         # the Hub model id (org/name), None for an endpoint-only LLM
    route: str                      # auto | providers | endpoint | local
    provider: Optional[str] = None  # a pinned Inference Provider (None: automatic selection)
    endpoint_url: Optional[str] = None

    @property
    def label(self) -> str:
        return ROLE_NAMES[self.role]


def parse_llm_model(model: str, options: Optional[dict] = None) -> Optional[tuple[Optional[str], str, Optional[str]]]:
    """``(model_id, route, provider)`` for a LiteLLM model string that uses Hugging Face, else None.

    ``huggingface/<provider>/<org>/<model>`` -> providers, pinned; ``huggingface/<org>/<model>`` ->
    providers, automatic; ``huggingface/<anything>`` with ``api_base`` (or ``huggingface/tgi``) ->
    endpoint. An OpenAI-compatible model string whose ``api_base`` is the Hugging Face router ->
    providers, with a ``:<provider>`` suffix pinning the provider."""
    options = options or {}
    model = (model or "").strip()
    api_base = str(options.get("api_base") or "").strip()
    if ROUTER_HOST in api_base:
        name = model.split("/", 1)[1] if model.startswith(("openai/", "huggingface/")) else model
        name, _, suffix = name.partition(":")
        provider = suffix if suffix and suffix not in _POLICY_SUFFIXES else None
        return (name or None), "providers", provider
    if not model.startswith("huggingface/"):
        return None
    rest = model[len("huggingface/"):]
    parts = [part for part in rest.split("/") if part]
    if api_base or len(parts) < 2:
        model_id = "/".join(parts[-2:]) if len(parts) >= 2 else None
        return model_id, "endpoint", None
    if len(parts) == 2:
        return "/".join(parts), "providers", None
    return "/".join(parts[1:]), "providers", parts[0]


def llm_uses(cfg: ProjectConfig, toml: Optional[TomlConfig] = None) -> list[HFUse]:
    """The LLM roles whose resolved model uses Hugging Face (a role that cannot be resolved is skipped:
    the model rows of ``impulse doctor`` report it)."""
    uses: list[HFUse] = []
    for role in ROLES:
        try:
            model = resolve_model(cfg, role, toml)
        except ConfigError:
            continue
        options = resolve_model_options(cfg, role, toml)
        parsed = parse_llm_model(model, options)
        if parsed is None:
            continue
        model_id, route, provider = parsed
        uses.append(
            HFUse(
                role=role,
                kind="llm",
                field=ROLE_FIELDS[role],
                model=model,
                model_id=model_id,
                route=route,
                provider=provider,
                endpoint_url=(str(options.get("api_base") or "").strip() or None) if route == "endpoint" else None,
            )
        )
    return uses


def voice_uses(cfg: ProjectConfig) -> list[HFUse]:
    """The voice roles with ``provider: huggingface``."""
    voice = cfg.voice_config
    if voice is None:
        return []
    uses: list[HFUse] = []
    for side in ("stt", "tts"):
        block = getattr(voice, side)
        if block.provider != HF_PROVIDER_NAME:
            continue
        model = (block.model or "").strip()
        provider = (block.hf_provider or "auto").strip()
        uses.append(
            HFUse(
                role=side,
                kind=side,
                field=ROLE_FIELDS[side],
                model=model,
                model_id=None if is_placeholder(model) else model,
                route=(block.route or "auto").strip(),
                provider=None if provider in ("", "auto") else provider,
                endpoint_url=(block.endpoint_url or "").strip() or None,
            )
        )
    return uses


def hf_uses(cfg: ProjectConfig, toml: Optional[TomlConfig] = None) -> list[HFUse]:
    return llm_uses(cfg, toml) + voice_uses(cfg)


def uses_hf(cfg: ProjectConfig, toml: Optional[TomlConfig] = None) -> bool:
    return bool(voice_uses(cfg)) or bool(llm_uses(cfg, toml))


def stored_token() -> Optional[str]:
    """The token ``hf auth login`` stored (``huggingface_hub.get_token``, which also reads
    ``HF_TOKEN``), or None. Never raises."""
    with contextlib.suppress(Exception):
        from huggingface_hub import get_token

        value = get_token()
        return value.strip() if isinstance(value, str) and value.strip() else None
    return None


def hf_token(toml: Optional[TomlConfig] = None, *, allow_stored: bool = True) -> tuple[Optional[str], str]:
    """``(token, where it came from)``: ``HF_TOKEN`` in the environment, then ``[keys]`` in
    ``.impulse/config.toml``, then the stored login (``allow_stored``); ``(None, "")`` when none."""
    import os

    value = (os.environ.get(HF_TOKEN_ENV) or "").strip()
    if value:
        return value, "environment variable HF_TOKEN"
    value = (resolve_key(HF_TOKEN_ENV, toml) or "").strip()
    if value:
        return value, "HF_TOKEN in [keys] of .impulse/config.toml"
    if allow_stored:
        value = stored_token() or ""
        if value:
            return value, "the token stored by hf auth login"
    return None, ""


def hf_redaction_names(cfg: ProjectConfig) -> list[str]:
    """``HF_TOKEN`` whenever a role uses Hugging Face (its name has no ``_API_KEY`` ending, so the
    generic rules would not redact it)."""
    try:
        return [HF_TOKEN_ENV] if uses_hf(cfg) else []
    except Exception:  # noqa: BLE001 - redaction setup never fails a run
        return [HF_TOKEN_ENV]


def hf_redaction_values(cfg: ProjectConfig, toml: Optional[TomlConfig] = None) -> list[str]:
    """The stored login token when a voice role uses Hugging Face (``InferenceClient`` may use it)."""
    try:
        if not voice_uses(cfg):
            return []
    except Exception:  # noqa: BLE001
        return []
    token = stored_token()
    return [token] if token else []


def describe_route(use: HFUse, resolved: Optional[Any] = None) -> str:
    """A short text such as ``providers (together)``, ``endpoint``, ``local``."""
    if resolved is not None:
        route, provider = getattr(resolved, "route", use.route), getattr(resolved, "provider", None)
    else:
        route, provider = use.route, use.provider
    if route == "providers":
        return f"providers ({provider or 'automatic'})"
    return route
