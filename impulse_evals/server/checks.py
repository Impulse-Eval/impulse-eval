# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Checks for ``impulse doctor`` about ``impulse serve`` (wired in by the doctor's owner).

Each function returns ``(status, label, detail)`` rows with status ``PASS``, ``FAIL``, ``INFO`` or
``SKIP``, like the doctor's own rows. Nothing here imports FastAPI or prints a token.
"""

from __future__ import annotations

import importlib.util
from typing import Optional

from impulse_evals.server import TOKEN_ENV
from impulse_evals.server.settings import MIN_TOKEN_LENGTH, token_from_env

__all__ = ["SERVER_MODULES", "server_doctor_rows"]

SERVER_MODULES = ("fastapi", "uvicorn", "multipart")
INSTALL_HINT = 'pip install "impulse-evals[server]"'


def _missing_modules() -> list[str]:
    missing = []
    for name in SERVER_MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append("python-multipart" if name == "multipart" else name)
    return missing


def server_doctor_rows(environ: Optional[dict[str, str]] = None) -> list[tuple[str, str, str]]:
    """The ``server`` extra and the ``IMPULSE_SERVER_TOKEN`` variable (never its value)."""
    rows: list[tuple[str, str, str]] = []
    missing = _missing_modules()
    if missing:
        rows.append(("INFO", "API server (impulse serve)", f"not installed ({', '.join(missing)} missing); to use it: {INSTALL_HINT}"))
        return rows
    rows.append(("PASS", "API server (impulse serve)", "the server extra is installed"))
    token = token_from_env(environ)
    if token is None:
        rows.append(
            ("INFO", f"{TOKEN_ENV}", "not set: impulse serve accepts calls without a token on 127.0.0.1 only and refuses to listen publicly")
        )
    elif len(token) < MIN_TOKEN_LENGTH:
        rows.append(("FAIL", f"{TOKEN_ENV}", f"set but shorter than {MIN_TOKEN_LENGTH} characters; use a long random value"))
    else:
        rows.append(("PASS", f"{TOKEN_ENV}", "set (value not shown)"))
    return rows
