# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Route resolution for the Hugging Face voice provider (``voice_config.{stt,tts}.route``).

``auto`` picks, in order: an Inference Provider that serves this model for this task (read at run time
from the Hub's inference provider mapping, never from a hard-coded list), then ``endpoint_url`` when
set, then the local route when the ``[hf-local]`` extra is installed; otherwise a ``ConfigError``
saying which route to set up. An explicit route is checked the same way: ``providers`` needs a live
mapping for the task (and for ``hf_provider`` when one is named), ``local`` needs the extra.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from typing import Callable, Optional

from impulse_evals.config import ConfigError
from impulse_evals.hf import PROVIDER_TASKS, ROLE_LABELS, TASK_TAGS
from impulse_evals.hf.config import HFUse
from impulse_evals.hf.hub import HubClient, HubError, model_page, serving_providers

HF_LOCAL_MISSING = (
    "the local route needs the 'hf-local' extra: pip install \"impulse-evals[hf-local]\" "
    "(text-to-speech also needs PyTorch: pip install torch)"
)
FASTER_WHISPER_SIZES = frozenset({
    "tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en",
    "large", "large-v1", "large-v2", "large-v3", "large-v3-turbo", "turbo",
    "distil-small.en", "distil-medium.en", "distil-large-v2", "distil-large-v3",
})


@dataclass(frozen=True)
class Route:
    route: str                      # providers | endpoint | local
    provider: Optional[str] = None  # the Inference Provider (providers route)
    note: str = ""                  # why this route was chosen (auto)

    def describe(self) -> str:
        if self.route == "providers":
            return f"providers ({self.provider or 'automatic'})"
        return self.route


def is_importable(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def uses_faster_whisper(model_id: str) -> bool:
    """True for a faster-whisper (CTranslate2) model: a faster-whisper size name or a repository whose
    name says so. Those run through the existing ``local_hf`` faster-whisper code; any other Hub
    speech-to-text model runs through a transformers pipeline."""
    lowered = model_id.strip().lower()
    return lowered in FASTER_WHISPER_SIZES or "faster-whisper" in lowered or "ctranslate2" in lowered


def local_available(kind: str, model_id: Optional[str] = None) -> bool:
    """The local route's libraries can be found (nothing is imported)."""
    if kind == "stt" and model_id and uses_faster_whisper(model_id):
        return is_importable("faster_whisper")
    return is_importable("transformers")


def resolve_route(
    use: HFUse,
    *,
    hub_factory: Optional[Callable[[], HubClient]] = None,
) -> Route:
    """The route ``use`` will run on, or a ``ConfigError`` at ``voice_config.<side>.route`` /
    ``.hf_provider`` / ``.model`` that says what to set up. Calls the Hub (model info) for ``auto`` and
    ``providers``."""
    field = f"voice_config.{use.role}"
    task = ROLE_LABELS[use.kind]
    if use.route == "endpoint":
        return Route("endpoint")
    if use.route == "local":
        if not local_available(use.kind, use.model_id):
            raise ConfigError(f"{field}.route", HF_LOCAL_MISSING)
        return Route("local")

    hub_error: Optional[HubError] = None
    served: list[str] = []
    info: Optional[dict] = None
    if use.model_id:
        try:
            info = (hub_factory or HubClient)().model_info(use.model_id)
        except HubError as exc:
            hub_error = exc
        if hub_error is not None and hub_error.kind == "not_found":
            raise ConfigError(
                f"{field}.model",
                f"{use.model_id} was not found on the Hugging Face Hub (check the id, or set HF_TOKEN for a private model)",
            )
        if info is not None:
            tag = info.get("pipeline_tag")
            if tag and tag not in TASK_TAGS[use.kind]:
                raise ConfigError(
                    f"{field}.model",
                    f"{use.model_id} is a {tag} model, not a {task} model ({model_page(use.model_id)})",
                )
            served = serving_providers(info, PROVIDER_TASKS[use.kind])

    if use.route == "providers":
        if hub_error is not None:   # the Hub cannot be checked: keep the configured provider
            return Route("providers", use.provider, note=f"provider mapping not checked: {hub_error}")
        if use.provider is not None:
            if use.provider not in served:
                raise ConfigError(
                    f"{field}.hf_provider",
                    f"Inference Provider {use.provider} does not serve {use.model_id} for {task} "
                    f"(serving: {', '.join(served) or 'none'})",
                )
            return Route("providers", use.provider)
        if not served:
            raise ConfigError(
                f"{field}.route",
                f"no Inference Provider serves {use.model_id} for {task}; use route: endpoint or route: local",
            )
        return Route("providers", served[0])

    # auto
    if use.provider is not None and use.provider in served:
        return Route("providers", use.provider, note="auto: the named provider serves the model")
    if use.provider is None and served:
        return Route("providers", served[0], note="auto: an Inference Provider serves the model")
    if use.endpoint_url:
        return Route("endpoint", note="auto: no Inference Provider found; endpoint_url is set")
    if hub_error is not None:
        # Never fall back to a (possibly multi-GB) local download because the Hub could not be read.
        raise ConfigError(
            f"{field}.route",
            f"route auto could not check which Inference Providers serve {use.model_id} ({hub_error}). "
            "Fix the connection or token, or set route: providers, endpoint or local explicitly.",
        )
    if use.provider is not None:
        raise ConfigError(
            f"{field}.hf_provider",
            f"Inference Provider {use.provider} does not serve {use.model_id} for {task} "
            f"(serving: {', '.join(served) or 'none'})",
        )
    if local_available(use.kind, use.model_id):
        return Route("local", note="auto: no Inference Provider serves it and no endpoint_url is set; running locally")
    raise ConfigError(
        f"{field}.route",
        f"no route can run {use.model_id} for {task}: no Inference Provider serves it, no endpoint_url is set, "
        f"and {HF_LOCAL_MISSING}. Set route: endpoint with endpoint_url, or install the local route.",
    )
