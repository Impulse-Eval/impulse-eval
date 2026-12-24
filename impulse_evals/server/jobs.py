# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The run queue of ``impulse serve``.

Every run is ``python -m impulse_evals run <config> --reporter all ...`` started in the server root:
the same code path, run folders (``.impulse/runs/<run_id>/``) and exit codes as ``impulse run``. A
separate process per run keeps runs apart (the CLI keeps per-command state) and frees its memory.

Run statuses (``status_for``):

- ``queued`` / ``running``;
- ``passed`` (exit 0 and a run folder: nothing failed and every scenario has a verdict);
- ``failed`` (exit 1: a judged failure at the ``fail_on`` level);
- ``inconclusive`` (exit 3: no failure, but at least one scenario got no verdict);
- ``config_error`` (exit 2: usage or configuration problem);
- ``validated`` (a dry run that exited 0: the config is valid; nothing was judged);
- ``error`` (anything else: the process crashed, timed out, or left no run folder).

An uncertain run is never ``passed``: ``passed`` needs exit 0 from a real run and its ``run.json``.
Job records are kept in ``.impulse/server/jobs/<id>.json`` so finished runs survive a restart; a run
that was queued or running when the server stopped becomes ``error``.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional

from impulse_evals.server import TOKEN_ENV
from impulse_evals.server.settings import ServerSettings

__all__ = [
    "FINISHED_STATUSES",
    "ExecResult",
    "Job",
    "QueueFull",
    "RunManager",
    "RunRequest",
    "SubprocessRunExecutor",
    "status_for",
]

JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
RUN_ID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
RUN_LINE_RE = re.compile(r"^Run (\S+) \(", re.MULTILINE)
LOG_TAIL_LINES = 40
FINISHED_STATUSES = ("passed", "failed", "inconclusive", "config_error", "validated", "error")
STATUS_BY_EXIT = {0: "passed", 1: "failed", 2: "config_error", 3: "inconclusive"}
STOPPED_MESSAGE = "the server stopped before this run finished"
UNEXPECTED_LINE = "Error: unexpected error:"   # cli._guarded: exit 2 for a crash, not a config problem


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class QueueFull(RuntimeError):
    """Too many runs waiting."""


@dataclass(frozen=True)
class RunRequest:
    config: Path                                 # resolved, inside the server root
    config_label: str                            # the relative path the client sent
    dry_run: bool = False
    fail_on: Optional[str] = None                # critical | high | any (None: the CLI default)
    sample: Optional[int] = None
    repeat: int = 1
    dataset: Optional[str] = None                # an uploaded dataset to add as a datasets: entry
    dataset_mode: str = "resimulate"
    dataset_use: str = "failed_only"


@dataclass
class ExecResult:
    exit_code: Optional[int]                     # None: the process did not finish (timeout, crash)
    run_id: Optional[str] = None
    output: str = ""
    message: str = ""


@dataclass
class Job:
    id: str
    status: str
    config: str
    created_at: str
    dry_run: bool = False
    fail_on: Optional[str] = None
    sample: Optional[int] = None
    repeat: int = 1
    dataset: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    exit_code: Optional[int] = None
    run_id: Optional[str] = None
    summary: Optional[dict[str, Any]] = None
    message: str = ""
    log_tail: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data["finished"] = self.status in FINISHED_STATUSES
        data["report_available"] = self.run_id is not None and self.status in FINISHED_STATUSES
        return data


def status_for(exit_code: Optional[int], *, dry_run: bool, run_found: bool) -> str:
    """The job status for a finished process (see the module docstring)."""
    if exit_code is None:
        return "error"
    if dry_run:   # a dry run judges nothing: it is never passed, failed or inconclusive
        if exit_code == 0:
            return "validated" if run_found else "error"
        return "config_error" if exit_code == 2 else "error"
    status = STATUS_BY_EXIT.get(exit_code, "error")
    if status == "passed" and not run_found:
        return "error"   # a pass without its run.json is not a verdict anyone can check
    if status in ("failed", "inconclusive") and not run_found:
        return "error"
    return status


# ------------------------------------------------------------------------------------------------
# Executor: one subprocess per run
# ------------------------------------------------------------------------------------------------


def _derived_config(request: RunRequest, settings: ServerSettings, job_id: str) -> Optional[Path]:
    """With ``dataset``: a temporary copy of the config next to it with one more ``datasets:`` entry
    (the uploaded dataset's redacted source), so relative paths keep working. None without one."""
    if request.dataset is None:
        return None
    import yaml

    data = yaml.safe_load(request.config.read_text(encoding="utf-8-sig")) or {}
    if not isinstance(data, dict):
        raise ValueError("the config's top level must be a mapping")
    entries = list(data.get("datasets") or [])
    if any(isinstance(entry, dict) and str(entry.get("name", "")).lower() == request.dataset.lower() for entry in entries):
        raise ValueError(f"the config already has a datasets: entry named {request.dataset}")
    source = settings.dataset_sources_dir / f"{request.dataset}.jsonl"
    entries.append(
        {"name": request.dataset, "path": str(source), "format": "jsonl", "mode": request.dataset_mode, "use": request.dataset_use}
    )
    data["datasets"] = entries
    target = request.config.parent / f".impulse-serve-{job_id}.yaml"
    target.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return target


class SubprocessRunExecutor:
    """Runs ``python -m impulse_evals run`` in the server root and returns its exit code and run ID."""

    def __init__(self, settings: ServerSettings) -> None:
        self.settings = settings
        self._processes: set[subprocess.Popen[bytes]] = set()
        self._lock = threading.Lock()

    def stop_all(self) -> None:
        """Stop every running run (server shutdown). Only the direct child is stopped; processes an
        agent started itself may keep running."""
        with self._lock:
            processes = list(self._processes)
        for process in processes:
            with contextlib.suppress(OSError):
                process.kill()

    def command(self, request: RunRequest, config: Path) -> list[str]:
        args = [sys.executable, "-m", "impulse_evals", "run", str(config), "--reporter", "all"]
        if request.dry_run:
            args.append("--dry-run")
        if request.fail_on:
            args += ["--fail-on", request.fail_on]
        if request.sample is not None:
            args += ["--sample", str(request.sample)]
        if request.repeat > 1:
            args += ["--repeat", str(request.repeat)]
        return args

    def __call__(self, request: RunRequest, job_id: str) -> ExecResult:
        derived: Optional[Path] = None
        try:
            try:
                derived = _derived_config(request, self.settings, job_id)
            except (OSError, ValueError) as exc:
                return ExecResult(2, message=f"cannot add the dataset to the config: {exc}")
            environment = {key: value for key, value in os.environ.items() if key != TOKEN_ENV}
            environment["PYTHONIOENCODING"] = "utf-8"
            environment.setdefault("NO_COLOR", "1")
            process = subprocess.Popen(
                self.command(request, derived or request.config),
                cwd=self.settings.root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            with self._lock:
                self._processes.add(process)
            try:
                try:
                    stdout, _ = process.communicate(timeout=self.settings.run_timeout_s)
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout, _ = process.communicate()
                    output = stdout.decode("utf-8", "replace") if stdout else ""
                    return ExecResult(None, _run_id(output), output, f"the run took longer than {self.settings.run_timeout_s:g} s and was stopped")
            finally:
                with self._lock:
                    self._processes.discard(process)
            output = stdout.decode("utf-8", "replace") if stdout else ""
            code = process.returncode
            if code == 2 and UNEXPECTED_LINE in output:
                return ExecResult(None, _run_id(output), output, "impulse run stopped on an unexpected error; see log_tail")
            return ExecResult(code if code is not None and code >= 0 else None, _run_id(output), output)
        finally:
            if derived is not None:
                derived.unlink(missing_ok=True)


def _run_id(output: str) -> Optional[str]:
    """The run ID of impulse run's summary line, which is printed last: the last match counts (an
    agent's own output earlier on the same stdout cannot point the job at another run)."""
    found = None
    for match in RUN_LINE_RE.finditer(output or ""):
        if RUN_ID_RE.fullmatch(match.group(1)):
            found = match.group(1)
    return found


def _run_json_matches(run_dir: Path, run_id: str, started_at: Optional[str]) -> bool:
    """run.json exists, names ``run_id``, and was written by a run that started with this job."""
    try:
        data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        return False
    timestamp = data.get("timestamp")
    return not (started_at and isinstance(timestamp, str) and timestamp < started_at)


Executor = Callable[[RunRequest, str], ExecResult]


# ------------------------------------------------------------------------------------------------
# Manager
# ------------------------------------------------------------------------------------------------


class RunManager:
    """Queued runs, at most ``max_concurrent_runs`` at a time (a thread per slot, each waiting on
    its subprocess)."""

    def __init__(self, settings: ServerSettings, executor: Optional[Executor] = None, redact: Optional[Callable[[str], str]] = None) -> None:
        self.settings = settings
        self.executor: Executor = executor or SubprocessRunExecutor(settings)
        self.redact = redact or (lambda text: text)
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max(1, settings.max_concurrent_runs), thread_name_prefix="impulse-run")
        self._load()

    # -- persistence ----------------------------------------------------------------------------
    def _path(self, job_id: str) -> Path:
        return self.settings.jobs_dir / f"{job_id}.json"

    def _save(self, job: Job) -> None:
        from impulse_evals.reporter import ensure_impulse_dir, write_bytes_atomic

        try:
            ensure_impulse_dir(self.settings.root / ".impulse")
            self.settings.jobs_dir.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(self._path(job.id), (json.dumps(asdict(job), indent=2) + "\n").encode("utf-8"))
        except OSError:
            pass   # the job stays in memory; only a restart would lose it

    def _load(self) -> None:
        folder = self.settings.jobs_dir
        if not folder.is_dir():
            return
        for path in folder.glob("*.json"):
            if not JOB_ID_RE.fullmatch(path.stem):
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                job = Job(**{key: value for key, value in data.items() if key in Job.__dataclass_fields__})
            except (OSError, ValueError, TypeError):
                continue
            if job.status not in FINISHED_STATUSES:
                job.status, job.message, job.finished_at = "error", STOPPED_MESSAGE, job.finished_at or _now()
                self._save(job)
            self._jobs[job.id] = job

    # -- queue ------------------------------------------------------------------------------------
    def submit(self, request: RunRequest) -> Job:
        with self._lock:
            waiting = sum(1 for job in self._jobs.values() if job.status == "queued")
            if waiting >= self.settings.max_queued_runs:
                raise QueueFull(f"{waiting} runs are already waiting; try again later")
            job = Job(
                id=uuid.uuid4().hex, status="queued", config=request.config_label, created_at=_now(),
                dry_run=request.dry_run, fail_on=request.fail_on, sample=request.sample, repeat=request.repeat,
                dataset=request.dataset,
            )
            self._jobs[job.id] = job
        self._save(job)
        self._pool.submit(self._execute, job.id, request)
        return job

    def get(self, job_id: str) -> Optional[Job]:
        if not JOB_ID_RE.fullmatch(job_id or ""):
            return None
        with self._lock:
            return self._jobs.get(job_id)

    def jobs(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda job: job.created_at, reverse=True)

    def active(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status in ("queued", "running"))

    def run_dir(self, job: Job) -> Optional[Path]:
        if job.run_id is None or not RUN_ID_RE.fullmatch(job.run_id):
            return None
        folder = self.settings.runs_dir / job.run_id
        return folder if folder.is_dir() else None

    def _execute(self, job_id: str, request: RunRequest) -> None:
        job = self._jobs[job_id]
        with self._lock:
            job.status, job.started_at = "running", _now()
        self._save(job)
        try:
            result = self.executor(request, job_id)
        except Exception as exc:
            result = ExecResult(None, message=f"the run could not start ({type(exc).__name__})")
        lines = [self.redact(line) for line in (result.output or "").splitlines() if line.strip()]
        with self._lock:
            job.exit_code = result.exit_code
            job.run_id = result.run_id if result.run_id and RUN_ID_RE.fullmatch(result.run_id) else None
            run_dir = self.run_dir(job)
            run_found = run_dir is not None and job.run_id is not None and _run_json_matches(run_dir, job.run_id, job.started_at)
            if not run_found:
                job.run_id = None   # never serve another run's report
            job.status = status_for(result.exit_code, dry_run=request.dry_run, run_found=run_found)
            job.summary = _summary(run_dir) if run_found and run_dir is not None else None
            job.message = self.redact(result.message) if result.message else _message(job.status, result.exit_code)
            job.log_tail = lines[-LOG_TAIL_LINES:]
            job.finished_at = _now()
        self._save(job)

    def shutdown(self, wait: bool = False) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
        stop = getattr(self.executor, "stop_all", None)
        if not wait and callable(stop):
            stop()   # Ctrl+C: do not wait for running runs (they end as "error" on the next start)
        if wait:
            self._pool.shutdown(wait=True)


def _summary(run_dir: Path) -> Optional[dict[str, Any]]:
    try:
        data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    keys = ("total_scenarios", "passed", "failed", "diverged", "overall_pass_rate", "voice_mode", "judge_model")
    return {key: data.get(key) for key in keys if key in data}


def _message(status: str, exit_code: Optional[int]) -> str:
    return {
        "passed": "every scenario passed at the fail_on level (exit 0)",
        "failed": "a scenario failed at the fail_on level (exit 1)",
        "inconclusive": "nothing failed, but at least one scenario got no verdict (exit 3); this is not a pass",
        "config_error": "usage or configuration error (exit 2); see log_tail",
        "validated": "dry run: the config is valid; nothing was judged",
        "error": f"the run did not finish normally (exit {exit_code}); see log_tail",
    }.get(status, "")
