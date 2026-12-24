# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse serve``: the self-hosted API (docs/api-server.md). Track D, Step 27.

Registered on the main app by ``impulse_evals.cli`` (``register``). FastAPI and uvicorn come from the
``server`` extra and are imported only when the command runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

__all__ = ["register", "serve_command"]

MISSING_EXTRA = 'impulse serve needs the server extra: pip install "impulse-evals[server]"'


def serve_command(
    host: Annotated[str, typer.Option("--host", help="Address to listen on. Default 127.0.0.1 (this machine only).")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", min=0, max=65535, help="Port (0: any free port).")] = 8787,
    root: Annotated[
        Path, typer.Option("--root", help="Project folder: configs are read from it; runs and datasets go to its .impulse/.")
    ] = Path("."),
    max_concurrent_runs: Annotated[int, typer.Option("--max-concurrent-runs", min=1, max=32, help="Runs at the same time.")] = 1,
    max_upload_mb: Annotated[int, typer.Option("--max-upload-mb", min=1, max=1024, help="Largest dataset upload.")] = 50,
    run_timeout: Annotated[float, typer.Option("--run-timeout", min=1.0, help="Seconds before a run is stopped.")] = 3600.0,
    allow_no_token: Annotated[
        bool, typer.Option("--allow-no-token", help="Listen on a non-loopback address without IMPULSE_SERVER_TOKEN (unsafe).")
    ] = False,
) -> None:
    """Serve the Impulse API (runs, reports, dataset uploads) for one team. Token: IMPULSE_SERVER_TOKEN."""
    from impulse_evals import cli as _cli
    from impulse_evals.server.checks import _missing_modules
    from impulse_evals.server.settings import (
        ServerSettings,
        bind_problems,
        token_from_env,
    )

    if _missing_modules():
        _cli._fail(MISSING_EXTRA)
    if not root.is_dir():
        _cli._fail(f"--root {root} is not a folder")
    token = token_from_env()
    if token is not None:
        _cli._SECRETS.learn(token)
    refusal, notes = bind_problems(host, token, allow_no_token)
    if refusal is not None:
        _cli._fail(refusal)
    for note in notes:
        _cli._echo(note, err=True)
    settings = ServerSettings(
        root=root, host=host, port=port, token=token, max_concurrent_runs=max_concurrent_runs,
        max_upload_bytes=max_upload_mb * 1024 * 1024, run_timeout_s=run_timeout,
    )
    import uvicorn

    from impulse_evals.server.app import create_app

    app = create_app(settings)
    _cli._echo(
        f"Impulse API on http://{host}:{port} (folder {settings.root}); OpenAPI docs at /docs. "
        f"Runs at the same time: {max_concurrent_runs}. Ctrl+C to stop."
    )
    uvicorn.run(app, host=host, port=port, log_level="info", proxy_headers=False, server_header=False)


def register(app: typer.Typer) -> None:
    from impulse_evals import cli as _cli

    app.command("serve")(_cli._guarded(serve_command))
