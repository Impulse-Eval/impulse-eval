# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Setup checks for ``impulse doctor`` (Step 7, easier setup), and a plain-language fix for each row.

The rows are ``(status, check, detail)`` tuples (``cli._Row`` fields), status PASS / FAIL / INFO:

* ``python_rows``: INFO when the interpreter is newer than the versions Impulse is tested on.
* ``key_shape_rows``: keys that are set but cannot work as pasted (wrapped in quotes, a line break
  inside or around them, a placeholder left in). Values are never shown and never sent anywhere; this
  is an offline check next to the 5-token ping, which stays the only network check of a model key.
* ``extra_rows``: optional extras the config uses that no other row checks (``realtime``).
* ``audio_rows``: pydub, ``audioop`` (Python 3.13+) and ffmpeg, needed to convert audio that is not
  WAV (``voice/audio_utils.ensure_wav``). Voice mode only; INFO, never FAIL: most providers send WAV.
* ``livekit_server_rows``: a TCP connect to the LiveKit server in ``agent.livekit.url`` (no room is
  joined, nothing is sent).
* ``dataset_rows``: every ``datasets:`` file through Track A's ``validate_dataset_file`` (local, read
  only): FAIL with its error, INFO with the first problems when lines are skipped. Problem texts carry
  line numbers and field names, never values; they still go through the CLI redactor.

``fix_for(status, check, detail)`` returns the fix line for a row (FAIL rows always get one; some INFO
rows do), and ``fix_lines(rows)`` the "How to fix" lines ``impulse doctor`` prints after its summary.
Nothing here makes a paid call.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import re
import shutil
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from impulse_evals.config import ProjectConfig, TomlConfig

__all__ = [
    "TESTED_PYTHONS",
    "audio_rows",
    "dataset_rows",
    "extra_rows",
    "fix_for",
    "fix_lines",
    "key_shape_problem",
    "key_shape_rows",
    "livekit_server_rows",
    "python_rows",
    "setup_rows",
]

Row = tuple[str, str, str]

TESTED_PYTHONS = ((3, 11), (3, 12), (3, 13), (3, 14))   # the CI matrix (.github/workflows/ci.yml)
NEWEST_TESTED = (3, 14)
REALTIME_MIN_WEBSOCKETS = 13
LIVEKIT_CONNECT_TIMEOUT_S = 5.0
DATASET_PROBLEMS_SHOWN = 3


def _identity(text: str) -> str:
    return text


# ------------------------------------------------------------------------------------------------
# Python
# ------------------------------------------------------------------------------------------------


def python_rows(version: Sequence[int] = tuple(sys.version_info[:3])) -> list[Row]:
    """INFO when Python is newer than the newest tested version (``_python_row`` covers too old)."""
    if tuple(version[:2]) > NEWEST_TESTED:
        shown = ".".join(str(part) for part in version[:2])
        tested = ", ".join(f"{major}.{minor}" for major, minor in TESTED_PYTHONS)
        return [("INFO", "python version", f"Python {shown} is newer than the versions Impulse is tested on ({tested})")]
    return []


# ------------------------------------------------------------------------------------------------
# Keys that are set but cannot work as pasted
# ------------------------------------------------------------------------------------------------

_QUOTES = "\"'“”‘’`"
_PLACEHOLDER_KEY_RE = re.compile(
    r"(?i)^(?:your[_\- ].*|<.*>|\.\.\.|x{3,}|changeme|replace[_\- ]?me|todo|none|null|sk-\.\.\.|sk-x+)$"
)


def key_shape_problem(value: Optional[str]) -> Optional[tuple[str, str]]:
    """``(status, problem)`` for a key value that cannot work as set, else None. The problem text never
    contains the value. FAIL: quotes around it, a line break or tab in it, a placeholder; INFO: spaces
    at either end (some clients strip them, others send them and are refused)."""
    if not isinstance(value, str) or not value:
        return None
    if any(char in value for char in "\r\n\t"):
        return "FAIL", "contains a line break or tab (pasted with the end of the line?)"
    core = value.strip()
    if len(core) >= 2 and core[0] in _QUOTES and core[-1] in _QUOTES:
        return "FAIL", "is wrapped in quotes (the quotes became part of the key)"
    if _PLACEHOLDER_KEY_RE.fullmatch(core):
        return "FAIL", "is still a placeholder, not a real key"
    if " " in core:
        return "FAIL", "contains a space"
    if core != value:
        return "INFO", "has a space at the start or end"
    return None


def _role_key_name(cfg: ProjectConfig, role: str, toml: Optional[TomlConfig]) -> Optional[str]:
    """The variable ``config.api_key_for_role`` reads for ``role`` (None: no Impulse key)."""
    from impulse_evals.config import (
        _MODEL_FIELDS,
        key_name_for_model,
        model_needs_key,
        resolve_key,
        resolve_model,
        resolve_model_options,
        role_custom_llm_provider,
    )

    model = resolve_model(cfg, role, toml)
    options = resolve_model_options(cfg, role, toml)
    env_name = options.get("api_key_env") or None
    if env_name or not model_needs_key(model, options):
        return env_name
    name = key_name_for_model(model, _MODEL_FIELDS[role], role_custom_llm_provider(options))
    if name == "HF_TOKEN" and resolve_key(name, toml) is None and resolve_key("HUGGINGFACE_API_KEY", toml):
        name = "HUGGINGFACE_API_KEY"
    return name


_AGENT = "agent"
_AGENT_STRIPS = "agent "   # shown as "agent"; the adapter strips the value before sending it


def _agent_key_names(cfg: ProjectConfig) -> list[tuple[str, str]]:
    """``(variable, user)`` for the agent's keys. The HTTP and Realtime adapters strip the value first
    (``http_adapter``, ``realtime_adapter``); the LiveKit adapter does not."""
    agent = cfg.agent
    names: list[tuple[Optional[str], str]] = []
    if agent.adapter == "livekit" and agent.livekit is not None:
        names += [(agent.livekit.api_key_env, _AGENT), (agent.livekit.api_secret_env, _AGENT)]
    if agent.adapter == "http" and agent.http is not None:
        names.append((agent.http.api_key_env, _AGENT_STRIPS))
    if agent.adapter == "realtime" and agent.realtime is not None:
        names.append((agent.realtime.api_key_env, _AGENT_STRIPS))
    return [(name.strip(), user) for name, user in names if isinstance(name, str) and name.strip()]


def _key_status(value: str, users: list[str], passed: set[str]) -> Optional[tuple[str, str]]:
    """The row status for one key value and its users, without false FAILs: a model role whose ping
    passed accepted the value as it is, and an agent adapter that strips the value sends it stripped."""
    problem = key_shape_problem(value)
    if problem is None or problem[0] != "FAIL":
        return problem
    strict = [user for user in users if user == _AGENT or (user.endswith(" model") and user not in passed)]
    if strict:
        return problem
    if _AGENT_STRIPS in users:
        stripped = key_shape_problem(value.strip())
        if stripped is not None and stripped[0] == "FAIL":
            return stripped
    return "INFO", problem[1] + "; it still works here (accepted by the provider, or stripped), but fix it before it breaks"


def key_shape_rows(
    cfg: ProjectConfig, toml: Optional[TomlConfig], passed_checks: Iterable[str] = ()
) -> list[Row]:
    """One row per key variable (model roles and the agent's keys) whose value cannot work as set.
    A role whose model or key does not resolve is skipped: its model row already fails. FAIL only when
    some user really sends the value as it is and is not known to accept it (``_key_status``): a model
    role whose 5-token ping passed (``passed_checks`` holds "primary model", ...) or an adapter that
    strips the value makes it INFO, so the doctor never calls a working key broken."""
    passed = set(passed_checks)
    from impulse_evals.config import ROLES, ConfigError, resolve_key

    users: dict[str, list[str]] = {}
    for role in ROLES:
        try:
            name = _role_key_name(cfg, role, toml)
        except ConfigError:
            continue
        except Exception:  # noqa: BLE001 - an unknown provider: the model row reports it
            continue
        if name:
            users.setdefault(name, []).append(f"{role} model")
    for name, user in _agent_key_names(cfg):
        users.setdefault(name, []).append(user)
    rows: list[Row] = []
    for name, used_by in users.items():
        value = resolve_key(name, toml)
        problem = _key_status(value, used_by, passed) if value else None
        if problem is not None:
            status, text = problem
            shown = ", ".join(dict.fromkeys(user.strip() for user in used_by))
            rows.append((status, f"key {name}", f"the value of {name} (used by: {shown}) {text}"))
    return rows


# ------------------------------------------------------------------------------------------------
# Optional extras and audio dependencies
# ------------------------------------------------------------------------------------------------


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _distribution_version(name: str) -> Optional[str]:
    from importlib import metadata

    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _major(version: str) -> int:
    match = re.match(r"\s*(\d+)", version)
    return int(match.group(1)) if match else 0


def extra_rows(cfg: ProjectConfig) -> list[Row]:
    """Extras the config uses that no other doctor row checks: ``realtime`` (websockets >= 13)."""
    if cfg.agent.adapter != "realtime":
        return []
    version = _distribution_version("websockets")
    if version is None:
        return [("FAIL", "realtime extra", "websockets is not installed: the realtime adapter needs it")]
    if _major(version) < REALTIME_MIN_WEBSOCKETS:
        return [
            (
                "FAIL",
                "realtime extra",
                f"websockets {version} is older than {REALTIME_MIN_WEBSOCKETS}, which the realtime adapter needs",
            )
        ]
    return [("PASS", "realtime extra", f"websockets {version} installed")]


def _missing_audio_tools(version: Sequence[int]) -> list[str]:
    missing = []
    if not _module_available("pydub"):
        missing.append("pydub (the 'voice' extra)")
    elif tuple(version[:2]) >= (3, 13) and not _module_available("audioop"):
        missing.append("audioop-lts (the 'voice' extra on Python 3.13+)")
    if shutil.which("ffmpeg") is None and shutil.which("avconv") is None:
        missing.append("ffmpeg (not on PATH)")
    return missing


def audio_rows(cfg: ProjectConfig, version: Sequence[int] = tuple(sys.version_info[:3])) -> list[Row]:
    """Voice mode only. PASS when audio in other formats can be converted to WAV, else INFO (WAV
    needs none of it, and most providers send WAV; a provider that sends MP3 fails its own voice row)."""
    if cfg.voice_config is None:
        return []
    missing = _missing_audio_tools(version)
    if not missing:
        return [("PASS", "audio conversion", "pydub and ffmpeg found: MP3, OGG and FLAC audio can be converted to WAV")]
    return [
        (
            "INFO",
            "audio conversion",
            f"missing {', '.join(missing)}: WAV audio works without them, but MP3, OGG or FLAC audio "
            "(from a TTS provider, the agent, or a noise file) cannot be converted",
        )
    ]


# ------------------------------------------------------------------------------------------------
# LiveKit server reachability
# ------------------------------------------------------------------------------------------------


async def livekit_server_rows(cfg: ProjectConfig, timeout_s: float = LIVEKIT_CONNECT_TIMEOUT_S) -> list[Row]:
    """A plain TCP connect to the LiveKit server's host and port (``ws``/``http`` 80, ``wss``/``https``
    443 by default). No room is created or joined and nothing is sent."""
    from urllib.parse import urlsplit

    from impulse_evals.config import strip_url_credentials

    if cfg.agent.adapter != "livekit":
        return []
    livekit = cfg.agent.livekit
    url = (livekit.url or "").strip() if livekit is not None else ""
    if not url:
        return [("FAIL", "livekit server", "agent.livekit.url is not set")]
    shown = strip_url_credentials(url)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port or (443 if parts.scheme in ("wss", "https") else 80)
        if not host:
            raise ValueError("no host in the URL")
        # Looked up when the check runs (tests replace asyncio.open_connection, as for the HTTP row).
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout_s)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
    except Exception as exc:  # noqa: BLE001 - refused, unknown host, timeout, invalid port, ...
        why = " ".join(str(exc).split()) or type(exc).__name__
        return [("FAIL", "livekit server", f"cannot connect to {shown}: {type(exc).__name__}: {why}"[:300])]
    return [("PASS", "livekit server", f"reachable: {shown} (TCP connect only; no room is joined)")]


# ------------------------------------------------------------------------------------------------
# Dataset files
# ------------------------------------------------------------------------------------------------


def _shown_path(path: str, config_dir: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(config_dir).resolve()).as_posix()
    except (ValueError, OSError):
        return path


def dataset_rows(cfg: ProjectConfig, redact: Callable[[str], str] = _identity) -> list[Row]:
    """One row per ``datasets:`` entry: PASS with the call count, FAIL with the validator's error, and an
    INFO row with the first problems when lines were skipped. Reads the files; stores and sends nothing."""
    from impulse_evals.datasets.formats import validate_dataset_file

    rows: list[Row] = []
    for index, source in enumerate(cfg.datasets):
        check = f"dataset {source.name}"
        shown = _shown_path(source.path, cfg.config_dir)
        try:
            report = validate_dataset_file(source.path, source.format)
        except Exception as exc:  # noqa: BLE001 - e.g. a folder that cannot be listed: a row, not a crash
            why = (getattr(exc, "strerror", None) or "").strip() or type(exc).__name__
            rows.append(("FAIL", check, redact(f"datasets[{index}].path {shown}: cannot read it ({why})")))
            continue
        problems = [str(problem).replace(source.path, shown) for problem in report.problems]
        if not report.ok:
            error = (report.error or "no valid call found").replace(source.path, shown)
            rows.append(("FAIL", check, redact(f"datasets[{index}].path {shown}: {error}")))
            if problems:
                rows.append(("INFO", check, redact(_problems_text(problems))))
            continue
        plural = "" if report.calls == 1 else "s"
        rows.append(("PASS", check, f"{shown}: {report.calls} valid call{plural} ({report.format})"))
        if report.skipped:
            rows.append(
                (
                    "INFO",
                    check,
                    redact(f"{report.skipped} record(s) skipped (impulse run leaves them out): {_problems_text(problems)}"),
                )
            )
    return rows


def _problems_text(problems: Sequence[str]) -> str:
    shown = [" ".join(str(problem).split()) for problem in problems[:DATASET_PROBLEMS_SHOWN]]
    more = len(problems) - len(shown)
    return "; ".join(shown) + (f"; and {more} more" if more > 0 else "")


# ------------------------------------------------------------------------------------------------
# All setup rows (cli.doctor_command calls this once, after the existing rows)
# ------------------------------------------------------------------------------------------------


async def setup_rows(
    cfg: ProjectConfig,
    toml: Optional[TomlConfig],
    redact: Callable[[str], str] = _identity,
    passed_checks: Iterable[str] = (),
) -> list[Row]:
    """Every setup row; ``passed_checks`` are the check names of the PASS rows printed before them."""
    rows: list[Row] = []
    rows += await livekit_server_rows(cfg)
    rows += extra_rows(cfg)
    rows += key_shape_rows(cfg, toml, passed_checks)
    rows += audio_rows(cfg)
    rows += dataset_rows(cfg, redact)
    return [(status, check, redact(detail)) for status, check, detail in rows]


# ------------------------------------------------------------------------------------------------
# Plain-language fixes
# ------------------------------------------------------------------------------------------------

_KEY_NOT_SET_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*) is not set\b")
_EXTRA_RE = re.compile(r"needs the '([a-z][a-z0-9-]*)' extra")
_AUTH_RE = re.compile(
    r"(?i)\b(401|403|authenticat\w*|unauthori[sz]ed|invalid[ _-]?api[ _-]?key|incorrect api key|api key not valid|"
    r"permission[ _-]?denied|forbidden|invalid x-api-key)\b"
)
_CONNECT_RE = re.compile(
    r"(?i)(connection ?refused|connecterror|apiconnectionerror|cannot connect|failed to establish|"
    r"name or service not known|getaddrinfo|nodename nor servname|no such host|timed? ?out|timeout|unreachable|"
    r"winerror 10061|errno 111)"
)
_NOT_FOUND_RE = re.compile(r"(?i)\b(404|notfounderror|model[^;]{0,40}not found|does not exist|no such model|unknown model)\b")
_RATE_RE = re.compile(r"(?i)\b(429|rate ?limit\w*|quota|insufficient[_ ]quota|billing|credit)")

_SET_KEY = (
    "set it for this terminal (PowerShell: $env:{name} = \"your-key\"; bash: export {name}=\"your-key\"), "
    "or run impulse init to save it in .impulse/config.toml [keys]. Never put keys in config.yaml"
)
_INSTALL_EXTRA = (
    "install the '{extra}' extra in the same environment: pip install \"impulse-evals[{extra}]\" "
    "(from a clone: pip install -e \".[{extra}]\")"
)
_FFMPEG = (
    "pip install \"impulse-evals[voice]\" and install ffmpeg (Windows: winget install ffmpeg; "
    "macOS: brew install ffmpeg; Debian/Ubuntu: sudo apt install ffmpeg), then open a new terminal"
)
_FALLBACK = "read the message on this row; docs/troubleshooting.md lists the common causes and fixes"


def _model_fix(detail: str) -> str:
    match = _KEY_NOT_SET_RE.search(detail)
    if "no model configured" in detail:
        return (
            "choose a model: run impulse init, or set IMPULSE_MODEL_PRIMARY, IMPULSE_MODEL_FAST and "
            "IMPULSE_MODEL_SIMULATOR (for a free local model: ollama/<tag> with Ollama running), "
            "or write the model into config.yaml"
        )
    if match:
        return f"the model needs the key {match.group(1)}: " + _SET_KEY.format(name=match.group(1))
    if "does not recognise this model string" in detail:
        return (
            "write the model as provider/model, as LiteLLM names it (for example openai/<model>, "
            "anthropic/<model>, gemini/<model>, ollama/<tag>)"
        )
    if _AUTH_RE.search(detail):
        return (
            "the provider refused the key: copy a fresh key from the provider's dashboard, check that it is "
            "for this provider and has no quotes or spaces, set it again, and open a new terminal"
        )
    if _RATE_RE.search(detail):
        return "the provider refused for rate limit, quota or billing: wait a minute, or check credits on the provider's dashboard"
    if _NOT_FOUND_RE.search(detail):
        return (
            "the provider does not know this model name: check its spelling and that your account can use it "
            "(Ollama: ollama pull <model>)"
        )
    if _CONNECT_RE.search(detail) or "ollama" in detail.lower():
        return (
            "nothing answered at the model server: for Ollama, start it (ollama serve) and pull the model "
            "(ollama pull <model>); for a hosted provider, check the internet connection, proxy and api_base"
        )
    return "check the model string, its key and api_base; the message on this row comes from the provider"


def _voice_fix(detail: str) -> str:
    extra = _EXTRA_RE.search(detail)
    if extra:
        return _INSTALL_EXTRA.format(extra=extra.group(1))
    lowered = detail.lower()
    if "pytorch" in lowered:
        return "install PyTorch in the same environment (pip install torch; see https://pytorch.org/get-started/locally/)"
    if "pydub" in lowered or "ffmpeg" in lowered or "convert the audio" in lowered or "not wav" in lowered:
        return _FFMPEG
    match = _KEY_NOT_SET_RE.search(detail)
    if match:
        return f"the voice provider needs the key {match.group(1)}: " + _SET_KEY.format(name=match.group(1))
    if "your_tts_model" in lowered or "your_stt_model" in lowered or "placeholder" in lowered:
        return "set voice_config.tts.model and voice_config.stt.model to real model ids, or remove voice_config for a text-mode run"
    if _AUTH_RE.search(detail):
        return "the speech provider refused the key: set a valid key in the variable named by voice_config api_key_env"
    if _CONNECT_RE.search(detail):
        return "start your speech server, or check voice_config base_url (host and port)"
    return "check voice_config (provider, model, base_url, api_key_env) in config.yaml; see docs/voice-testing.md"


def fix_for(status: str, check: str, detail: str) -> Optional[str]:
    """The plain-language fix for one doctor row, or None (PASS rows, and INFO rows that need none)."""
    if status == "PASS":
        return None
    detail = detail or ""
    if status == "INFO":
        return _info_fix(check, detail)
    if check == "python":
        return "install Python 3.11 or newer (3.12 recommended), create a new virtual environment with it, and install Impulse again"
    if check == "config.toml":
        return "fix the line named above in .impulse/config.toml, or delete the file and run impulse init to write it again"
    if check == "config":
        if "not found" in detail or "No such file" in detail or "does not exist" in detail:
            return "check the path: run impulse doctor from the folder that holds config.yaml, or pass its path"
        return "open the config file and fix the field named in the message (docs/configuration.md lists every key)"
    if check.endswith(" model") and check.split(" ")[0] in ("primary", "fast", "simulator"):
        return _model_fix(detail)
    if check.startswith("key "):
        name = check[len("key "):]
        return f"set {name} again with only the key itself: " + _SET_KEY.format(name=name)
    if check in ("LiveKit API key", "LiveKit API secret", "HTTP agent key", "Realtime server key"):
        match = _KEY_NOT_SET_RE.search(detail)
        name = match.group(1) if match else "the variable"
        return _SET_KEY.format(name=name)
    if check == "agent entrypoint":
        return (
            "agent.entrypoint must be module:function; put the module in the config file's folder or on PYTHONPATH "
            "(PowerShell: $env:PYTHONPATH = \"path\"; bash: export PYTHONPATH=path), and install what the module imports"
        )
    if check == "agent adapter":
        return "agent.entrypoint must name a class that subclasses AgentInterface (docs/adapters.md, custom adapters)"
    if check == "agent http":
        return "start your agent's HTTP server first, then check agent.http.url (scheme, host and port)"
    if check in ("livekit extra",):
        return _INSTALL_EXTRA.format(extra="livekit")
    if check == "livekit server":
        if "not set" in detail:
            return "set agent.livekit.url to your LiveKit server, for example ws://localhost:7880 (livekit-server --dev) or wss://<project>.livekit.cloud"
        return "start the LiveKit server (or check the project URL), then check agent.livekit.url (scheme, host and port)"
    if check == "pipecat.evals":
        extra = _EXTRA_RE.search(detail)
        if extra:
            return _INSTALL_EXTRA.format(extra=extra.group(1))
        return "install the pipecat-ai release the extra pins (pip install \"impulse-evals[pipecat]\"), or set agent.pipecat.mode: websocket"
    if check == "pipecat handshake":
        extra = _EXTRA_RE.search(detail)
        if extra:
            return _INSTALL_EXTRA.format(extra=extra.group(1))
        return "start your Pipecat bot first, then check agent.pipecat.url and mode (docs/adapters.md, Pipecat)"
    if check == "realtime handshake":
        if "websockets" in detail or "No module named" in detail:
            return _INSTALL_EXTRA.format(extra="realtime")
        return (
            "start the Realtime server first (Hugging Face: speech-to-speech serve), then check agent.realtime.url; "
            "for a hosted server set the key named in agent.realtime.api_key_env (docs/realtime-adapter.md)"
        )
    if check == "realtime extra":
        return _INSTALL_EXTRA.format(extra="realtime")
    if check in ("voice TTS", "voice STT"):
        return _voice_fix(detail)
    if check == "voice languages":
        return "pick a voice provider or model that speaks these languages, or set voice_config.tts.voice / models_by_language"
    if check.startswith("noise file"):
        return "export the noise recording as WAV at 16000 Hz or more (for example: ffmpeg -i noise.mp3 -ar 16000 noise.wav) and check its path"
    if check.startswith("dataset "):
        if "file not found" in detail:
            return "check datasets[].path: it is relative to the config file's folder"
        if "cannot tell the format" in detail:
            return "set datasets[].format to jsonl, csv, livekit or pipecat in config.yaml"
        if "UTF-8" in detail:
            return "save the file as UTF-8 (most editors: Save As, encoding UTF-8) and run impulse doctor again"
        return "fix the file so at least one call is valid (format: docs/production-datasets.md), or check datasets[].format"
    if check.startswith("hf ") or check.startswith("HF ") or "hugging" in check.lower():
        return "follow the hint on this row; docs/hugging-face.md explains each Hugging Face check"
    # Final merge: the rows of Track D (impulse serve, detectors; docs/api-server.md, docs/detectors.md).
    if check == "DETECTIF_API_KEY":
        return "create a key at platform.detectif.ai (API keys), then " + _SET_KEY.format(name="DETECTIF_API_KEY")
    if check.startswith("detector "):
        match = _KEY_NOT_SET_RE.search(detail)
        if match:
            return _SET_KEY.format(name=match.group(1))
        return "fix the detectors: entry named on this row (docs/detectors.md lists every key)"
    if check == "IMPULSE_SERVER_TOKEN":
        return (
            "set IMPULSE_SERVER_TOKEN to a long random value (PowerShell: "
            "$env:IMPULSE_SERVER_TOKEN = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'); "
            "bash: export IMPULSE_SERVER_TOKEN=\"$(openssl rand -hex 32)\")"
        )
    return _FALLBACK


def _info_fix(check: str, detail: str) -> Optional[str]:
    if check == "audio conversion":
        return "only if a provider sends MP3, OGG or FLAC: " + _FFMPEG
    if check.startswith("dataset ") and "skipped" in detail:
        return "fix the lines named above if you want those calls tested; impulse dataset import <file> --name <name> lists every problem"
    if check.startswith("key "):
        name = check[len("key "):]
        return f"set {name} again with only the key itself (no quotes, spaces or line breaks)"
    if check == "python version":
        return "if something fails, use Python 3.12 (tested) in a new virtual environment"
    if check == "system prompt" and detail.startswith("none"):
        return "set agent.system_prompt to your agent's prompt file, so the judge grades against your own rules"
    return None


def fix_lines(rows: Iterable[tuple[str, str, str]], redact: Callable[[str], str] = _identity) -> list[str]:
    """``"- <check>[, <check>...]: <fix>"`` for every row that has a fix; rows with the same fix share one
    line (for example the three model roles when no model is configured)."""
    by_fix: dict[str, list[str]] = {}
    for status, check, detail in rows:
        fix = fix_for(status, check, detail)
        if fix is None:
            continue
        checks = by_fix.setdefault(fix, [])
        if check not in checks:
            checks.append(check)
    return [redact(f"- {', '.join(checks)}: {fix}") for fix, checks in by_fix.items()]
