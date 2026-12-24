# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Settings of ``impulse serve``, its bind / token policy, and safe paths inside the server root.

Only the standard library is imported here, so the CLI and ``impulse doctor`` checks can use this
module without the ``server`` extra.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Optional

from impulse_evals.server import SERVER_DIR_PARTS, TOKEN_ENV

__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_MAX_JSON_BYTES",
    "DEFAULT_MAX_UPLOAD_MB",
    "DEFAULT_PORT",
    "MIN_TOKEN_LENGTH",
    "PUBLIC_NO_TOKEN_REFUSAL",
    "PathError",
    "ServerSettings",
    "bind_problems",
    "is_loopback",
    "safe_relative_file",
    "token_from_env",
]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
DEFAULT_MAX_CONCURRENT_RUNS = 1
DEFAULT_MAX_UPLOAD_MB = 50
DEFAULT_MAX_JSON_BYTES = 64 * 1024
DEFAULT_RUN_TIMEOUT_S = 3600.0
MIN_TOKEN_LENGTH = 16
CONFIG_SUFFIXES = (".yaml", ".yml")

PUBLIC_NO_TOKEN_REFUSAL = (
    "refusing to listen on {host} without a token: anyone who can reach this address could start runs "
    "(which call your agent and your paid model providers) and read every report. Set "
    f"{TOKEN_ENV} to a long random value, bind to 127.0.0.1, or pass --allow-no-token if this "
    "network is truly private."
)
PUBLIC_NO_TOKEN_WARNING = (
    "WARNING: listening on {host} WITHOUT A TOKEN (--allow-no-token). Anyone who can reach this "
    "address can start runs and read every report."
)
LOOPBACK_NO_TOKEN_NOTE = (
    f"Note: {TOKEN_ENV} is not set; only this machine can reach the server ({{host}}), but any local "
    "program can call it. Set a token to require one."
)
SHORT_TOKEN_WARNING = f"Warning: {TOKEN_ENV} is shorter than {MIN_TOKEN_LENGTH} characters; use a long random value."


class PathError(ValueError):
    """A path from a request that is not a plain relative file path inside the server root."""


@dataclass
class ServerSettings:
    root: Path                                   # project folder: configs, .impulse/ (runs, datasets)
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    token: Optional[str] = field(default=None, repr=False)
    max_concurrent_runs: int = DEFAULT_MAX_CONCURRENT_RUNS
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_MB * 1024 * 1024
    max_json_bytes: int = DEFAULT_MAX_JSON_BYTES
    run_timeout_s: float = DEFAULT_RUN_TIMEOUT_S
    max_queued_runs: int = 100

    def __post_init__(self) -> None:
        self.root = Path(self.root).resolve()

    @property
    def server_dir(self) -> Path:
        return self.root.joinpath(*SERVER_DIR_PARTS)

    @property
    def jobs_dir(self) -> Path:
        return self.server_dir / "jobs"

    @property
    def uploads_dir(self) -> Path:
        return self.server_dir / "uploads"

    @property
    def dataset_sources_dir(self) -> Path:
        return self.server_dir / "datasets"

    @property
    def runs_dir(self) -> Path:
        return self.root / ".impulse" / "runs"


def token_from_env(environ: Optional[dict[str, str]] = None) -> Optional[str]:
    """The bearer token from ``IMPULSE_SERVER_TOKEN`` (surrounding whitespace removed), or None."""
    value = (environ if environ is not None else os.environ).get(TOKEN_ENV, "")
    value = value.strip()
    return value or None


def is_loopback(host: str) -> bool:
    """True for ``localhost`` and loopback addresses (127.0.0.0/8, ::1)."""
    name = host.strip().strip("[]").lower()
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def bind_problems(host: str, token: Optional[str], allow_no_token: bool) -> tuple[Optional[str], list[str]]:
    """``(refusal, notes)`` for a bind address and token: a refusal (the server must not start) when a
    non-loopback address has no token and ``--allow-no-token`` is not given; notes to print otherwise."""
    notes: list[str] = []
    if token is None:
        if is_loopback(host):
            notes.append(LOOPBACK_NO_TOKEN_NOTE.format(host=host))
        elif not allow_no_token:
            return PUBLIC_NO_TOKEN_REFUSAL.format(host=host), notes
        else:
            notes.append(PUBLIC_NO_TOKEN_WARNING.format(host=host))
    elif len(token) < MIN_TOKEN_LENGTH:
        notes.append(SHORT_TOKEN_WARNING)
    if not is_loopback(host):
        notes.append(
            f"Listening on {host}: the API is plain HTTP. Put it behind HTTPS (a reverse proxy) before "
            "exposing it beyond a trusted network."
        )
    return None, notes


_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def safe_relative_file(root: Path, value: str, *, suffixes: tuple[str, ...] = CONFIG_SUFFIXES) -> Path:
    """The existing file ``value`` names inside ``root``; raises ``PathError`` otherwise.

    ``value`` must be a relative path with ``/`` or ``\\`` separators: no drive, no leading slash, no
    ``..``, no ``:`` (Windows alternate data streams), no NUL, and after resolving links it must still
    be inside ``root`` and end in one of ``suffixes``."""
    if not isinstance(value, str) or not value.strip():
        raise PathError("a relative file path is required")
    text = value.strip()
    if "\x00" in text or ":" in text or _DRIVE_RE.match(text):
        raise PathError("the path must be relative to the server folder")
    for flavour in (PurePosixPath(text), PureWindowsPath(text)):
        if flavour.is_absolute() or flavour.anchor:
            raise PathError("the path must be relative to the server folder")
        if any(part == ".." for part in flavour.parts):
            raise PathError("the path must not contain '..'")
    parts = [part for part in re.split(r"[\\/]+", text) if part not in ("", ".")]
    if not parts:
        raise PathError("a relative file path is required")
    if any(part.startswith(".impulse") for part in parts[:1]):
        raise PathError("files under .impulse/ cannot be used")
    root = Path(root).resolve()
    candidate = root.joinpath(*parts)
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        raise PathError("file not found in the server folder") from None
    if not resolved.is_relative_to(root):
        raise PathError("the path leaves the server folder")
    if not resolved.is_file():
        raise PathError("not a file")
    if suffixes and resolved.suffix.lower() not in suffixes:
        raise PathError(f"the file must end in {' or '.join(suffixes)}")
    return resolved
