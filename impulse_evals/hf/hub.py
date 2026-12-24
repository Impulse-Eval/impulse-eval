# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The Hugging Face Hub models API over ``httpx`` (documented REST endpoints; no ``huggingface_hub``
import, so tests mock it with an ``httpx`` transport).

- ``model_info(id)``: ``GET {hub}/api/models/{id}?expand[]=...`` (pipeline tag, gating, the inference
  provider mapping, card data with licence and languages, library, safetensors parameter counts,
  storage size).
- ``list_models(...)``: ``GET {hub}/api/models?pipeline_tag=&inference_provider=&search=&filter=&limit=``.
- ``whoami()``: ``GET {hub}/api/whoami-v2`` (the token's kind and, for fine-grained tokens, its scopes).
- ``file_access(id, filename)``: ``HEAD {hub}/{id}/resolve/main/{filename}``: whether the token may
  download the files of a gated model (the licence was accepted).

The token goes in the ``Authorization`` header only, never in a URL, and every error text is redacted.
``list_models`` and ``model_info`` answers are cached for ``CACHE_TTL_S`` seconds under
``.impulse/cache/hf/`` (the current directory; ``.impulse/`` is git-ignored).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import httpx

from impulse_evals.config import redact
from impulse_evals.hf import DEFAULT_HUB_URL, HUB_URL_ENV

HUB_TIMEOUT_S = 10.0
CACHE_TTL_S = 600
CACHE_DIR = Path(".impulse") / "cache" / "hf"
MODEL_EXPAND = (
    "pipeline_tag",
    "gated",
    "inferenceProviderMapping",
    "cardData",
    "library_name",
    "safetensors",
    "usedStorage",
    "tags",
    "siblings",
)
LIST_EXPAND = ("pipeline_tag", "gated", "inferenceProviderMapping", "cardData", "library_name", "tags")
DEFAULT_TRANSPORT: Optional[httpx.BaseTransport] = None


class HubError(RuntimeError):
    """A Hub API call failed. ``kind``: ``not_found``, ``unauthorized``, ``forbidden``, ``network``,
    ``http``."""

    def __init__(self, kind: str, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status


def hub_url() -> str:
    return (os.environ.get(HUB_URL_ENV) or DEFAULT_HUB_URL).rstrip("/")


def model_page(model_id: str) -> str:
    return f"{hub_url()}/{model_id}"


class HubClient:
    """Small synchronous Hub API client. ``transport`` is for tests (``httpx.MockTransport``)."""

    def __init__(
        self,
        token: Optional[str] = None,
        *,
        transport: Optional[httpx.BaseTransport] = None,
        timeout: float = HUB_TIMEOUT_S,
        use_cache: bool = True,
    ) -> None:
        self._token = token
        # Looked up when the client is built (tests set hub.DEFAULT_TRANSPORT to a mock transport).
        self._transport = transport if transport is not None else DEFAULT_TRANSPORT
        self._timeout = timeout
        self._use_cache = use_cache

    # -- requests ----------------------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": "impulse-evals"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _redact(self, text: str) -> str:
        return redact(text, extra_values=[self._token] if self._token else [])

    def _request(
        self, method: str, path: str, params: Optional[list[tuple[str, str]]] = None, *, follow: bool = False
    ) -> httpx.Response:
        url = f"{hub_url()}{path}"
        error: Optional[HubError] = None
        try:
            # follow: a renamed repository answers with a redirect (httpx drops Authorization across hosts).
            with httpx.Client(timeout=self._timeout, transport=self._transport, follow_redirects=follow) as client:
                response = client.request(method, url, params=params, headers=self._headers())
        except httpx.TimeoutException:
            error = HubError("network", f"the Hugging Face Hub did not answer within {self._timeout:g} s ({hub_url()})")
        except httpx.HTTPError as exc:
            error = HubError("network", self._redact(f"could not reach the Hugging Face Hub at {hub_url()}: {type(exc).__name__}: {exc}"))
        if error is not None:
            raise error
        return response

    def _json(self, path: str, params: list[tuple[str, str]]) -> Any:
        cache_path = self._cache_path(path, params) if self._use_cache else None
        cached = _read_cache(cache_path)
        if cached is not None:
            return cached
        response = self._request("GET", path, params, follow=True)
        if response.status_code == 404 or (response.status_code == 401 and not self._token):
            # Without a token the Hub answers 401 for a private or missing repository.
            raise HubError("not_found", "not found on the Hugging Face Hub (or private: no token was sent)", response.status_code)
        if response.status_code == 401:
            raise HubError("unauthorized", "the Hub refused the token (401): it is invalid or expired", 401)
        if response.status_code == 403:
            raise HubError("forbidden", "the Hub refused access (403)", 403)
        if not 200 <= response.status_code < 300:
            body = " ".join(self._redact(response.text or "").split())[:200]
            raise HubError("http", f"the Hub answered HTTP {response.status_code}: {body}", response.status_code)
        try:
            data = response.json()
        except ValueError:
            raise HubError("http", "the Hub answered with a body that is not JSON") from None
        _write_cache(cache_path, data)
        return data

    def _cache_path(self, path: str, params: list[tuple[str, str]]) -> Path:
        # A token fingerprint (never the token): one token's private results are never served to another.
        fingerprint = hashlib.sha256(self._token.encode("utf-8")).hexdigest()[:16] if self._token else ""
        key = json.dumps([hub_url(), path, params, fingerprint], sort_keys=True)
        return CACHE_DIR / (hashlib.sha256(key.encode("utf-8")).hexdigest()[:32] + ".json")

    # -- API ---------------------------------------------------------------------------------------

    def model_info(self, model_id: str) -> dict:
        params = [("expand[]", name) for name in MODEL_EXPAND]
        data = self._json(f"/api/models/{_quote_id(model_id)}", params)
        if not isinstance(data, dict):
            raise HubError("http", "the Hub answered with an unexpected model description")
        return data

    def list_models(
        self,
        *,
        pipeline_tag: Optional[str] = None,
        inference_provider: Optional[str] = None,
        search: Optional[str] = None,
        language: Optional[str] = None,
        limit: int = 20,
    ) -> list[dict]:
        params: list[tuple[str, str]] = []
        if pipeline_tag:
            params.append(("pipeline_tag", pipeline_tag))
        if inference_provider:
            params.append(("inference_provider", inference_provider))
        if search:
            params.append(("search", search))
        if language:
            params.append(("filter", language))
        params.append(("limit", str(max(1, int(limit)))))
        params.extend(("expand[]", name) for name in LIST_EXPAND)
        data = self._json("/api/models", params)
        if not isinstance(data, list):
            raise HubError("http", "the Hub answered with an unexpected model list")
        return [item for item in data if isinstance(item, dict)]

    def whoami(self) -> dict:
        """The token's account and scopes (never cached)."""
        response = self._request("GET", "/api/whoami-v2")
        if response.status_code == 401:
            raise HubError("unauthorized", "the Hub refused the token (401): it is invalid or expired", 401)
        if not 200 <= response.status_code < 300:
            raise HubError("http", f"the Hub answered HTTP {response.status_code} to whoami", response.status_code)
        try:
            data = response.json()
        except ValueError:
            raise HubError("http", "the Hub answered whoami with a body that is not JSON") from None
        return data if isinstance(data, dict) else {}

    def file_access(self, model_id: str, filename: str) -> Optional[bool]:
        """True when the token may download ``filename`` of ``model_id``, False when the Hub refuses
        (401 / 403: a gated model whose licence was not accepted, or no token), None when unknown."""
        path = f"/{_quote_id(model_id)}/resolve/main/{quote(filename)}"
        try:
            response = self._request("HEAD", path)
        except HubError:
            return None
        if response.status_code in (401, 403):
            return False
        if 200 <= response.status_code < 400:
            return True
        return None


def _quote_id(model_id: str) -> str:
    return "/".join(quote(part, safe="") for part in model_id.strip().split("/"))


def _read_cache(path: Optional[Path]) -> Any:
    if path is None:
        return None
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(entry, dict) or time.time() - float(entry.get("saved_at", 0)) > CACHE_TTL_S:
        return None
    return entry.get("data")


def _write_cache(path: Optional[Path], data: Any) -> None:
    if path is None:
        return
    try:
        from impulse_evals.reporter import ensure_impulse_dir

        ensure_impulse_dir(Path(".impulse"))   # a new .impulse/ also gets its .gitignore
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"saved_at": time.time(), "data": data}), encoding="utf-8")
    except Exception:  # noqa: BLE001, S110 - the cache is an optimisation only
        pass


# ------------------------------------------------------------------------------------------------
# Reading a model description
# ------------------------------------------------------------------------------------------------


def provider_mapping(info: Mapping[str, Any]) -> list[dict]:
    """The inference provider mapping as a list of ``{provider, status, task, providerId}`` (the Hub
    sends an object keyed by provider; ``huggingface_hub`` a list)."""
    raw = info.get("inferenceProviderMapping")
    entries: list[dict] = []
    if isinstance(raw, Mapping):
        for provider, value in raw.items():
            if isinstance(value, Mapping):
                entries.append({"provider": str(provider), **dict(value)})
    elif isinstance(raw, list):
        entries = [dict(value) for value in raw if isinstance(value, Mapping) and value.get("provider")]
    return entries


def serving_providers(info: Mapping[str, Any], tasks: Iterable[str], *, include_staging: bool = False) -> list[str]:
    """Providers whose mapping is ``live`` (and ``staging`` with ``include_staging``) for one of
    ``tasks``, in the Hub's order (the user's provider order when a token was sent)."""
    wanted = set(tasks)
    statuses = {"live", "staging"} if include_staging else {"live"}
    return [
        entry["provider"]
        for entry in provider_mapping(info)
        if entry.get("status") in statuses and entry.get("task") in wanted
    ]


def card(info: Mapping[str, Any]) -> dict:
    data = info.get("cardData")
    return dict(data) if isinstance(data, Mapping) else {}


def languages(info: Mapping[str, Any]) -> list[str]:
    value = card(info).get("language")
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str)]
    return []


def licence(info: Mapping[str, Any]) -> Optional[str]:
    value = card(info).get("license")
    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)
    return str(value) if value else None


def gated(info: Mapping[str, Any]) -> bool:
    value = info.get("gated")
    return value not in (None, False, "false", "False", "")


def size_bytes(info: Mapping[str, Any]) -> Optional[int]:
    """An estimate of the weights' size: the safetensors parameter counts (bytes per dtype), else the
    sum of the listed file sizes, else ``usedStorage``; None when the Hub says nothing."""
    widths = {"F64": 8, "F32": 4, "BF16": 2, "F16": 2, "I64": 8, "I32": 4, "I16": 2, "I8": 1, "U8": 1, "F8_E4M3": 1, "F8_E5M2": 1}
    safetensors = info.get("safetensors")
    if isinstance(safetensors, Mapping) and isinstance(safetensors.get("parameters"), Mapping):
        total = 0
        for dtype, count in safetensors["parameters"].items():
            if isinstance(count, (int, float)):
                total += int(count) * widths.get(str(dtype).upper(), 2)
        if total:
            return total
    siblings = info.get("siblings")
    if isinstance(siblings, list):
        sizes = [item.get("size") for item in siblings if isinstance(item, Mapping)]
        total = sum(int(size) for size in sizes if isinstance(size, (int, float)))
        if total:
            return total
    used = info.get("usedStorage")
    return int(used) if isinstance(used, (int, float)) and used > 0 else None


def first_file(info: Mapping[str, Any]) -> Optional[str]:
    """A weights or config file of the model, for the gated access check."""
    siblings = info.get("siblings")
    names = [item.get("rfilename") for item in siblings if isinstance(item, Mapping)] if isinstance(siblings, list) else []
    names = [name for name in names if isinstance(name, str)]
    for preferred in ("config.json", "preprocessor_config.json", "model_index.json"):
        if preferred in names:
            return preferred
    for name in names:
        if not name.startswith(".") and name.lower() not in ("readme.md",):
            return name
    return "config.json"


def human_size(value: Optional[int]) -> str:
    if value is None:
        return "unknown size"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1000.0
    return f"{size:.1f} TB"
