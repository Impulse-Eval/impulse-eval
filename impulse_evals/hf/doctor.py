# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse doctor`` checks for every configured Hugging Face model (Track B, Steps 13 and 14).

Rows are ``(status, check, detail)`` with status PASS, FAIL or INFO (warnings are INFO rows that start
with "warning:", never failures). Per role that uses Hugging Face:

1. the model id exists on the Hub (a dedicated endpoint with no Hub id is not looked up);
2. its pipeline tag matches the role (a text-to-speech model cannot be the judge);
3. the chosen route can serve it: a live Inference Provider mapping for the task (and the pinned
   provider), ``endpoint_url`` for the endpoint route, the ``[hf-local]`` libraries for the local route;
4. hosted routes: a token is present, valid, and (fine-grained tokens) has the "Make calls to Inference
   Providers" permission (``inference.serverless.write``);
5. gated models: whether the token's account accepted the licence (with the model page to accept it);
6. local route: the approximate weights size against this machine's memory;
7. the languages on the model card against the scenario languages (a warning only);
8. the licence, as information (some voice models are non-commercial).

The token is never shown; only where it came from.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Callable, Optional

from impulse_evals.config import ConfigError, ProjectConfig, TomlConfig, resolve_key
from impulse_evals.hf import PROVIDER_TASKS, ROLE_LABELS, TASK_TAGS
from impulse_evals.hf.config import HFUse, hf_token, hf_uses
from impulse_evals.hf.hub import (
    HubClient,
    HubError,
    first_file,
    gated,
    human_size,
    languages,
    licence,
    model_page,
    serving_providers,
    size_bytes,
)
from impulse_evals.hf.routes import Route, is_importable, resolve_route, uses_faster_whisper

Row = tuple[str, str, str]
INFERENCE_PERMISSION = "inference.serverless.write"


def total_memory_bytes() -> Optional[int]:
    """Physical memory of this machine, or None when it cannot be read (no extra dependency)."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return int(status.ullTotalPhys)
            return None
        pages, page_size = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
        return int(pages) * int(page_size) if pages > 0 and page_size > 0 else None
    except Exception:  # noqa: BLE001 - unknown platform or sysconf name
        return None


def _scenario_languages(cfg: ProjectConfig) -> list[str]:
    return list(dict.fromkeys(scenario.language.split("-", 1)[0].lower() for scenario in cfg.scenarios))


class _Checker:
    def __init__(self, cfg: ProjectConfig, toml: Optional[TomlConfig], hub_factory: Optional[Callable[[], HubClient]]):
        self.cfg = cfg
        self.toml = toml
        self.token, self.token_source = hf_token(toml)
        self._hub = hub_factory() if hub_factory is not None else HubClient(self.token)
        self._infos: dict[str, Any] = {}
        self._token_row: Optional[Row] = None

    def info(self, model_id: str) -> dict:
        if model_id not in self._infos:
            try:
                self._infos[model_id] = self._hub.model_info(model_id)
            except HubError as exc:
                self._infos[model_id] = exc
        value = self._infos[model_id]
        if isinstance(value, HubError):
            raise value
        return value

    def token_row(self) -> Row:
        """The token check (once per doctor run)."""
        if self._token_row is not None:
            return self._token_row
        check = "HF token"
        if not self.token:
            self._token_row = (
                "FAIL",
                check,
                "not set: hosted Hugging Face routes need HF_TOKEN (environment, [keys] in .impulse/config.toml, "
                "or hf auth login) with the 'Make calls to Inference Providers' permission",
            )
            return self._token_row
        try:
            who = self._hub.whoami()
        except HubError as exc:
            status = "FAIL" if exc.kind == "unauthorized" else "INFO"
            self._token_row = (status, check, f"from {self.token_source}: {exc}")
            return self._token_row
        access = ((who.get("auth") or {}).get("accessToken") or {}) if isinstance(who.get("auth"), dict) else {}
        role = access.get("role")
        if role == "fineGrained":
            fine = access.get("fineGrained") or {}
            granted = set(fine.get("global") or [])
            for scoped in fine.get("scoped") or []:
                if isinstance(scoped, dict):
                    granted |= set(scoped.get("permissions") or [])
            if INFERENCE_PERMISSION not in granted:
                self._token_row = (
                    "FAIL",
                    check,
                    f"from {self.token_source}: this fine-grained token lacks the 'Make calls to Inference Providers' "
                    "permission; edit it at https://huggingface.co/settings/tokens",
                )
                return self._token_row
        account = who.get("name") if isinstance(who.get("name"), str) else "an account"
        self._token_row = ("PASS", check, f"from {self.token_source}: valid ({role or 'token'}, {account})")
        return self._token_row

    # -- one role -----------------------------------------------------------------------------------

    def rows_for(self, use: HFUse) -> list[Row]:
        check = f"HF {use.label}"
        if use.model_id is None:
            if use.route == "endpoint":
                rows: list[Row] = [("INFO", check, f"dedicated endpoint {_shown(use.endpoint_url)}: the Hub is not checked")]
                rows.append(self.token_row())
                return rows
            return [("FAIL", check, f"{use.field}: set a Hugging Face model id")]
        try:
            info = self.info(use.model_id)
        except HubError as exc:
            if exc.kind == "not_found":
                return [(
                    "FAIL",
                    check,
                    f"{use.model_id} was not found on the Hugging Face Hub (check the id; a private model needs HF_TOKEN)",
                )]
            return [("FAIL", check, f"{use.model_id}: {exc}")]
        rows = [("PASS", check, f"{use.model_id} exists on the Hub ({model_page(use.model_id)})")]
        rows.append(self._task_row(use, info))
        route_rows, route = self._route_rows(use, info)
        rows.extend(route_rows)
        if route is not None and route.route in ("providers", "endpoint"):
            rows.append(self.token_row())
            if (
                use.kind == "llm"
                and not hf_token(self.toml, allow_stored=False)[0]
                and not resolve_key("HUGGINGFACE_API_KEY", self.toml)
            ):
                # LiteLLM calls get HF_TOKEN (or HUGGINGFACE_API_KEY) from the environment or [keys] only.
                rows.append((
                    "FAIL",
                    f"HF {use.label} token",
                    "judge and simulator calls need HF_TOKEN in the environment or in [keys] of "
                    ".impulse/config.toml (the token stored by hf auth login is not used for them)",
                ))
        if gated(info):
            rows.append(self._gated_row(use, info))
        if route is not None and route.route == "local":
            rows.extend(self._local_rows(use, info))
        rows.extend(self._language_rows(use, info))
        name = licence(info)
        if name:
            rows.append(("INFO", f"{check} licence", f"{name}: check that it allows your use (some voice models are non-commercial)"))
        return rows

    def _task_row(self, use: HFUse, info: dict) -> Row:
        check = f"HF {use.label} task"
        tag = info.get("pipeline_tag")
        expected = TASK_TAGS[use.kind]
        if not tag:
            return ("INFO", check, f"{use.model_id} has no pipeline tag on the Hub; the task was not checked")
        if tag in expected:
            return ("PASS", check, f"{tag} fits the {use.label} role")
        return (
            "FAIL",
            check,
            f"{use.model_id} is a {tag} model; the {use.label} role needs {' or '.join(expected)} "
            f"({ROLE_LABELS[use.kind]})",
        )

    def _route_rows(self, use: HFUse, info: dict) -> tuple[list[Row], Optional[Route]]:
        check = f"HF {use.label} route"
        if use.kind == "llm":
            if use.route == "endpoint":
                return [("PASS", check, f"dedicated endpoint {_shown(use.endpoint_url)}")], Route("endpoint")
            served = serving_providers(info, PROVIDER_TASKS["llm"])
            if use.provider is not None and use.provider not in served:
                return [(
                    "FAIL",
                    check,
                    f"Inference Provider {use.provider} does not serve {use.model_id} (serving: {', '.join(served) or 'none'})",
                )], None
            if not served:
                return [(
                    "FAIL",
                    check,
                    f"no Inference Provider serves {use.model_id}; deploy it on an Inference Endpoint (api_base) or pick a served model (impulse models hf --task llm)",
                )], None
            chosen = use.provider or "automatic"
            return [("PASS", check, f"providers ({chosen}); serving now: {', '.join(served)}")], Route("providers", use.provider)
        try:
            route = resolve_route(use, hub_factory=lambda: _FixedInfo(info))
        except ConfigError as exc:
            return [("FAIL", check, str(exc))], None
        detail = route.describe()
        if route.note:
            detail += f" ({route.note})"
        return [("PASS", check, detail)], route

    def _gated_row(self, use: HFUse, info: dict) -> Row:
        check = f"HF {use.label} licence gate"
        page = model_page(use.model_id or "")
        if not self.token:
            return ("FAIL", check, f"{use.model_id} is gated: set HF_TOKEN and accept its licence at {page}")
        access = self._hub.file_access(use.model_id or "", first_file(info) or "config.json")
        if access is True:
            return ("PASS", check, f"{use.model_id} is gated and this token's account has access")
        if access is False:
            return ("FAIL", check, f"{use.model_id} is gated and its licence is not accepted for this token's account: accept it at {page}")
        return ("INFO", check, f"{use.model_id} is gated; access could not be checked (accept the licence at {page})")

    def _local_rows(self, use: HFUse, info: dict) -> list[Row]:
        check = f"HF {use.label} local"
        rows: list[Row] = []
        needed = ["faster_whisper"] if (use.kind == "stt" and uses_faster_whisper(use.model_id or "")) else ["transformers"]
        if use.kind == "tts":
            needed.append("torch")
        missing = [name for name in needed if not is_importable(name)]
        if missing:
            rows.append(("FAIL", check, f"missing {', '.join(missing)}: pip install \"impulse-evals[hf-local]\" (and torch for text-to-speech)"))
        else:
            rows.append(("PASS", check, f"{', '.join(needed)} installed; runs on CPU unless a GPU is available"))
        size, memory = size_bytes(info), total_memory_bytes()
        if size is None or memory is None:
            rows.append(("INFO", f"{check} size", f"weights {human_size(size)}; memory {human_size(memory)}"))
        elif size * 1.5 > memory:
            rows.append((
                "INFO",
                f"{check} size",
                f"warning: about {human_size(size)} of weights against {human_size(memory)} of memory; it may not fit or may be very slow",
            ))
        else:
            rows.append(("PASS", f"{check} size", f"about {human_size(size)} of weights; {human_size(memory)} of memory"))
        return rows

    def _language_rows(self, use: HFUse, info: dict) -> list[Row]:
        listed = [code.lower() for code in languages(info)]
        wanted = _scenario_languages(self.cfg)
        if not listed or not wanted or "multilingual" in listed:
            return []
        missing = [code for code in wanted if code not in listed]
        if not missing:
            return []
        return [(
            "INFO",
            f"HF {use.label} languages",
            f"warning: the model card lists {', '.join(listed[:12])}{'...' if len(listed) > 12 else ''}; "
            f"the scenarios also use {', '.join(missing)}",
        )]


class _FixedInfo:
    """A Hub client stand-in that answers ``model_info`` with one description already fetched."""

    def __init__(self, info: dict) -> None:
        self._info = info

    def model_info(self, model_id: str) -> dict:
        return self._info


def _shown(url: Optional[str]) -> str:
    from impulse_evals.config import strip_url_credentials

    return strip_url_credentials(url or "") or "(no URL)"


def hf_doctor_rows(
    cfg: ProjectConfig,
    toml: Optional[TomlConfig] = None,
    *,
    hub_factory: Optional[Callable[[], HubClient]] = None,
) -> list[Row]:
    """Every Hugging Face row for ``cfg``; ``[]`` when no role uses Hugging Face."""
    uses = hf_uses(cfg, toml)
    if not uses:
        return []
    checker = _Checker(cfg, toml, hub_factory)
    rows: list[Row] = []
    for use in uses:
        rows.extend(checker.rows_for(use))
    return list(dict.fromkeys(rows))   # the token row once
