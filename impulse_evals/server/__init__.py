# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Self-hosted, single-tenant HTTP API for Impulse (``impulse serve``; docs/api-server.md).

Needs the ``server`` extra (``pip install "impulse-evals[server]"``: FastAPI, uvicorn,
python-multipart). Nothing in this package is imported by the rest of Impulse; ``impulse serve``
imports it only when the command runs.

- ``settings``: server settings, the bind / token policy, safe paths inside the server's root.
- ``jobs``: the run queue: every run is ``python -m impulse_evals run <config>`` in the server's
  root (the same code path, exit codes and run folders as ``impulse run``), at most N at a time.
- ``uploads``: ``POST /datasets`` through the same import and PII redaction as ``impulse dataset
  import`` (``impulse_evals.datasets.store.import_dataset``).
- ``app``: the FastAPI application (OpenAPI at ``/openapi.json`` and ``/docs``).
"""

from __future__ import annotations

TOKEN_ENV = "IMPULSE_SERVER_TOKEN"
SERVER_DIR_PARTS = (".impulse", "server")

__all__ = ["SERVER_DIR_PARTS", "TOKEN_ENV"]
