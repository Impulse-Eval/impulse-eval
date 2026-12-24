# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The FastAPI application of ``impulse serve`` (docs/api-server.md).

Endpoints: ``GET /health`` (no token needed), ``POST /runs``, ``GET /runs``, ``GET /runs/{id}``,
``GET /runs/{id}/report?format=json|html``, ``POST /datasets``. OpenAPI: ``/openapi.json``, ``/docs``.

Security: a bearer token (``IMPULSE_SERVER_TOKEN``) on every endpoint but ``/health`` and the API docs
when one is set, compared in constant time; request bodies are size-limited (``BodyLimit``); request
paths never reach the file system (run and job IDs are checked against fixed patterns; configs must
be files inside the server root, ``settings.safe_relative_file``); every text that leaves the server
from a run's output is redacted with Impulse's key redaction plus the server token; validation errors
never echo the request body.
"""

from __future__ import annotations

import contextlib
import hmac
from collections.abc import AsyncIterator, Callable
from typing import Any, Literal, Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from impulse_evals.server.jobs import Executor, QueueFull, RunManager, RunRequest
from impulse_evals.server.settings import (
    PathError,
    ServerSettings,
    is_loopback,
    safe_relative_file,
)

__all__ = ["BodyLimit", "RunBody", "create_app", "server_redactor"]

REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; media-src data:; sandbox"
UPLOAD_PATHS = ("/datasets",)


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("impulse-evals")
    except PackageNotFoundError:
        return "unknown"


def server_redactor(settings: ServerSettings) -> Callable[[str], str]:
    """Impulse's key redaction (``config.redact``: config.toml keys, standard and ``*_API_KEY``
    variables, ``DETECTIF_API_KEY``, ...) plus the server token."""
    from impulse_evals.config import load_project_toml, redact

    try:
        toml = load_project_toml(settings.root)
    except Exception:
        toml = None
    extra = [settings.token] if settings.token else []

    def apply(text: str) -> str:
        return redact(str(text), toml, extra_values=extra)

    return apply


# ------------------------------------------------------------------------------------------------
# Body size limit (pure ASGI, so it also covers streamed multipart uploads)
# ------------------------------------------------------------------------------------------------


class _TooLarge(Exception):
    pass


class BodyLimit:
    """413 for a request body over the limit: ``max_upload_bytes`` on upload paths, else
    ``max_json_bytes``. Checks ``Content-Length`` first, then counts the bytes as they arrive."""

    def __init__(self, app: ASGIApp, settings: ServerSettings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.settings.max_upload_bytes if scope.get("path") in UPLOAD_PATHS else self.settings.max_json_bytes
        for name, value in scope.get("headers") or []:
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = limit + 1
                if declared > limit:
                    await self._reject(send, limit)
                    return
        problem = self._origin_problem(scope)
        if problem is not None:
            response = JSONResponse({"detail": problem}, status_code=403)
            await response({"type": "http"}, _no_receive, send)
            return
        received = 0
        exceeded = False
        replaced = False

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _TooLarge()
            return message

        async def guarded_send(message: Message) -> None:
            # A body parser turns the _TooLarge error into its own 400: answer 413 instead.
            nonlocal replaced
            if exceeded:
                if message["type"] == "http.response.start" and not replaced:
                    replaced = True
                    await self._reject(send, limit)
                return
            await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except _TooLarge:
            if not replaced:
                await self._reject(send, limit)

    def _origin_problem(self, scope: Scope) -> Optional[str]:
        """Browsers: on a loopback server only a loopback ``Host`` is answered (DNS rebinding), and
        without a token a request from a web page of another origin is refused (cross-site requests)."""
        headers = {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in scope.get("headers") or []}
        if is_loopback(self.settings.host) and not is_loopback(_host_name(headers.get("host", ""))):
            return "this server answers only on 127.0.0.1 / localhost"
        origin = headers.get("origin")
        if self.settings.token is None and origin and origin != "null":
            from urllib.parse import urlsplit

            if not is_loopback(urlsplit(origin).hostname or ""):
                return "cross-site requests are refused (set IMPULSE_SERVER_TOKEN to use the API from other origins)"
        elif self.settings.token is None and origin == "null":
            return "cross-site requests are refused"
        return None

    @staticmethod
    async def _reject(send: Send, limit: int) -> None:
        response = JSONResponse({"detail": f"request body too large (limit {limit} bytes)"}, status_code=413)
        await response({"type": "http"}, _no_receive, send)


def _host_name(value: str) -> str:
    """The host part of a ``Host`` header (``[::1]:8787`` -> ``[::1]``, ``localhost:8787`` -> ``localhost``)."""
    value = value.strip()
    if value.startswith("["):
        return value[: value.find("]") + 1] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


async def _no_receive() -> Message:
    return {"type": "http.disconnect"}


# ------------------------------------------------------------------------------------------------
# Request / response models
# ------------------------------------------------------------------------------------------------


class RunBody(BaseModel):
    """``POST /runs``. ``config`` is a config file inside the server folder (relative path)."""

    model_config = ConfigDict(extra="forbid")

    config: str = Field(description="Config file, relative to the server folder, e.g. config.yaml.", examples=["config.yaml"])
    dry_run: bool = Field(False, description="Validate only (impulse run --dry-run): status 'validated', never 'passed'.")
    fail_on: Optional[Literal["critical", "high", "any"]] = Field(None, description="impulse run --fail-on (default: high).")
    sample: Optional[int] = Field(None, ge=1, description="impulse run --sample N (datasets: entries).")
    repeat: int = Field(1, ge=1, le=20, description="impulse run --repeat N.")
    dataset: Optional[str] = Field(None, description="An uploaded dataset (POST /datasets) to run as well.")
    dataset_mode: Literal["resimulate", "replay", "both"] = "resimulate"
    dataset_use: Literal["failed_only", "all"] = "failed_only"


# ------------------------------------------------------------------------------------------------
# App
# ------------------------------------------------------------------------------------------------


def create_app(
    settings: ServerSettings,
    *,
    executor: Optional[Executor] = None,
    manager: Optional[RunManager] = None,
) -> FastAPI:
    """The application. ``executor`` replaces the subprocess runner (tests)."""
    redact = server_redactor(settings)
    runs = manager or RunManager(settings, executor=executor, redact=redact)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        runs.shutdown(wait=False)

    app = FastAPI(
        lifespan=lifespan,
        title="Impulse API",
        version=_version(),
        description=(
            "Self-hosted, single-tenant API for Impulse: start runs, read their status and reports, "
            "upload production call datasets (redacted locally, like impulse dataset import). "
            "Send `Authorization: Bearer <IMPULSE_SERVER_TOKEN>` on every call but /health."
        ),
    )
    app.state.settings = settings
    app.state.runs = runs
    app.add_middleware(BodyLimit, settings=settings)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo the request input back (it can hold paths or data the caller sent).
        errors = [
            {"loc": [str(part) for part in error.get("loc", ())], "msg": str(error.get("msg", "invalid"))}
            for error in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    def require_token(request: Request) -> None:
        if settings.token is None:
            return
        header = request.headers.get("authorization", "")
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(value.strip().encode("utf-8"), settings.token.encode("utf-8")):
            raise HTTPException(status_code=401, detail="missing or invalid bearer token", headers={"WWW-Authenticate": "Bearer"})

    auth = [Depends(require_token)]

    @app.get("/health", tags=["server"])
    def health() -> dict[str, Any]:
        """Liveness: no token needed, no project details."""
        return {"status": "ok", "version": _version(), "active_runs": runs.active()}

    @app.post("/runs", status_code=202, dependencies=auth, tags=["runs"])
    def start_run(body: RunBody) -> dict[str, Any]:
        """Queue a run of a config file in the server folder (the same code path as impulse run)."""
        try:
            config = safe_relative_file(settings.root, body.config)
        except PathError as exc:
            raise HTTPException(status_code=400, detail=f"config: {exc}") from None
        if body.dataset is not None:
            from impulse_evals.datasets.store import DatasetError, validate_name

            try:
                validate_name(body.dataset)
            except DatasetError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            if not (settings.dataset_sources_dir / f"{body.dataset}.jsonl").is_file():
                raise HTTPException(status_code=404, detail=f"no uploaded dataset named {body.dataset}; upload it with POST /datasets")
        request = RunRequest(
            config=config, config_label=body.config.strip().replace("\\", "/"), dry_run=body.dry_run,
            fail_on=body.fail_on, sample=body.sample, repeat=body.repeat, dataset=body.dataset,
            dataset_mode=body.dataset_mode, dataset_use=body.dataset_use,
        )
        try:
            job = runs.submit(request)
        except QueueFull as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from None
        return job.public()

    @app.get("/runs", dependencies=auth, tags=["runs"])
    def list_runs(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
        """The most recent runs first."""
        return {"runs": [job.public() for job in runs.jobs()[:limit]]}

    def _job(run_id: str) -> Any:
        job = runs.get(run_id)
        if job is None:
            raise HTTPException(status_code=404, detail="no such run")
        return job

    @app.get("/runs/{run_id}", dependencies=auth, tags=["runs"])
    def get_run(run_id: str) -> dict[str, Any]:
        """Status: queued, running, passed, failed, inconclusive, config_error, validated or error."""
        return _job(run_id).public()

    @app.get("/runs/{run_id}/report", dependencies=auth, tags=["runs"], response_model=None)
    def get_report(run_id: str, format: Literal["json", "html"] = Query("json")) -> FileResponse:
        """The run's run.json (format=json) or report.html (format=html), as impulse run wrote them."""
        job = _job(run_id)
        folder = runs.run_dir(job)
        if job.status in ("queued", "running"):
            raise HTTPException(status_code=409, detail=f"the run is {job.status}; try again when it has finished")
        if folder is None:
            raise HTTPException(status_code=404, detail="this run has no report (see its status and log_tail)")
        if format == "html":
            path = folder / "report.html"
            if not path.is_file():
                raise HTTPException(status_code=404, detail="this run has no report.html")
            return FileResponse(
                path, media_type="text/html; charset=utf-8",
                headers={"Content-Security-Policy": REPORT_CSP, "X-Content-Type-Options": "nosniff"},
            )
        path = folder / "run.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="this run has no run.json")
        return FileResponse(path, media_type="application/json", headers={"X-Content-Type-Options": "nosniff"})

    @app.post("/datasets", status_code=201, dependencies=auth, tags=["datasets"])
    def upload_dataset(
        file: UploadFile = File(..., description="Calls: Impulse JSONL, CSV, LiveKit or Pipecat JSON (see docs/production-datasets.md)."),
        name: str = Form(..., description="Dataset name (letters, digits, '.', '_', '-')."),
        format: str = Form("auto", description="auto, jsonl, csv, livekit or pipecat."),
        overwrite: bool = Form(False, description="Replace an existing dataset of that name (its triage and clusters are dropped)."),
    ) -> dict[str, Any]:
        """Import calls exactly like impulse dataset import: validated, PII redacted locally, only the
        redacted copy is kept (always redacted through the API). One import at a time."""
        from impulse_evals.server.uploads import (
            DatasetExists,
            UploadBusy,
            UploadError,
            import_upload,
        )

        try:
            return import_upload(
                settings, file.file, file.filename or "", name, format=format, secret_redact=redact, overwrite=overwrite
            )
        except DatasetExists as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except UploadBusy as exc:
            raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "5"}) from None
        except UploadError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    return app
