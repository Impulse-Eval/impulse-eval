# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Hugging Face connections for every model role (Track B, Steps 13 and 14).

- ``hf.config``: which roles use a Hugging Face model, the model id and route of each, and the token
  (``HF_TOKEN``: environment, then ``.impulse/config.toml`` ``[keys]``, then the token ``hf auth login``
  stored). No network, no heavy import.
- ``hf.hub``: the Hub models API over ``httpx`` (model info with the inference provider mapping,
  model search, token check), with a short on-disk cache under ``.impulse/cache/hf/``.
- ``hf.routes``: ``route: auto | providers | endpoint | local`` resolution for speech-to-text and
  text-to-speech models.
- ``hf.voice``: the ``huggingface`` voice provider (``voice_config.stt`` / ``voice_config.tts``):
  Inference Providers and Inference Endpoints through ``huggingface_hub.InferenceClient``, and the
  local route through the existing ``local_hf`` provider.
- ``hf.doctor``, ``hf.models_cli``, ``hf.estimate``: the ``impulse doctor`` rows, ``impulse models hf``
  and the ``impulse run --dry-run`` estimate of hosted calls.

Every heavy library (``huggingface_hub``, ``transformers``, ``torch``) is imported inside the function
that needs it, so importing this package needs no extra.
"""

from __future__ import annotations

HF_TOKEN_ENV = "HF_TOKEN"
HF_PROVIDER_NAME = "huggingface"          # voice_config.{stt,tts}.provider
HF_ROUTES = ("auto", "providers", "endpoint", "local")
HUB_URL_ENV = "HF_ENDPOINT"               # huggingface_hub's own variable for another Hub URL
DEFAULT_HUB_URL = "https://huggingface.co"
ROUTER_HOST = "router.huggingface.co"

# Hub pipeline tags per Impulse role (the Hub's task names).
TASK_TAGS = {
    "llm": ("text-generation", "image-text-to-text"),
    "stt": ("automatic-speech-recognition",),
    "tts": ("text-to-speech", "text-to-audio"),
}
# Inference provider mapping task names per role (inferenceProviderMapping[provider].task).
PROVIDER_TASKS = {
    "llm": ("conversational", "text-generation"),
    "stt": ("automatic-speech-recognition",),
    "tts": ("text-to-speech", "text-to-audio"),
}
ROLE_LABELS = {"llm": "LLM", "stt": "speech-to-text", "tts": "text-to-speech"}
