# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``POST /datasets``: an uploaded call file goes through ``impulse dataset import``'s own code.

1. The upload is streamed to ``.impulse/server/uploads/<random>/upload<ext>`` (the client's file
   name is never used as a path; only a known extension is kept, for format detection).
2. ``impulse_evals.datasets.store.import_dataset`` validates it, redacts secrets and PII locally and
   stores the redacted copy in ``.impulse/datasets/<name>/``, exactly as the CLI does.
3. The raw upload is deleted at once. A copy of the *redacted* calls is kept in
   ``.impulse/server/datasets/<name>.jsonl`` and the stored manifest points at it, so ``POST /runs``
   with ``dataset`` can use the stored dataset without re-importing (the redaction report is kept).
"""

from __future__ import annotations

import shutil
import threading
import uuid
from collections.abc import Callable
from typing import Any, BinaryIO

from impulse_evals.server.settings import ServerSettings

__all__ = ["UPLOAD_SUFFIXES", "DatasetExists", "UploadBusy", "UploadError", "import_upload"]

UPLOAD_SUFFIXES = (".jsonl", ".ndjson", ".json", ".csv", ".log", ".txt")
CHUNK = 1024 * 1024
_IMPORT_LOCK = threading.Lock()


class UploadError(ValueError):
    """The upload cannot be imported (the message names the problem, never file content)."""


class DatasetExists(UploadError):
    """A dataset of that name exists and ``overwrite`` was not set."""


class UploadBusy(UploadError):
    """Another import is running, or a run holds the dataset's copy open."""


def _suffix(filename: str) -> str:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    suffix = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    return suffix if suffix in UPLOAD_SUFFIXES else ""


def import_upload(
    settings: ServerSettings,
    stream: BinaryIO,
    filename: str,
    name: str,
    *,
    format: str = "auto",
    secret_redact: Callable[[str], str],
    overwrite: bool = False,
) -> dict[str, Any]:
    """Import one uploaded file as dataset ``name``; returns a summary (counts, redaction report,
    problem lines without values). Raises ``UploadError`` (``DatasetExists`` without ``overwrite``,
    ``UploadBusy`` while another import runs)."""
    from impulse_evals.datasets.formats import FORMATS
    from impulse_evals.datasets.store import DATASETS_DIR, DatasetError, validate_name

    if format not in FORMATS:
        raise UploadError(f"format {format} is not supported; use one of: {', '.join(FORMATS)}")
    try:
        validate_name(name)
    except DatasetError as exc:
        raise UploadError(str(exc)) from None
    # One import at a time: each parses a whole file in memory.
    if not _IMPORT_LOCK.acquire(blocking=False):
        raise UploadBusy("another dataset upload is being imported; try again shortly")
    try:
        if not overwrite and (settings.root / DATASETS_DIR / name / "manifest.json").is_file():
            raise DatasetExists(f"a dataset named {name} exists; send overwrite=true to replace it (its triage and clusters are dropped)")
        return _import_locked(settings, stream, filename, name, format=format, secret_redact=secret_redact)
    finally:
        _IMPORT_LOCK.release()


def _import_locked(
    settings: ServerSettings,
    stream: BinaryIO,
    filename: str,
    name: str,
    *,
    format: str,
    secret_redact: Callable[[str], str],
) -> dict[str, Any]:
    from impulse_evals.datasets.formats import DatasetFileError, source_digest
    from impulse_evals.datasets.store import (
        DATASETS_DIR,
        DatasetError,
        import_dataset,
        source_id,
        write_json_file,
    )
    from impulse_evals.reporter import ensure_impulse_dir, write_bytes_atomic

    ensure_impulse_dir(settings.root / ".impulse")
    folder = settings.uploads_dir / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    target = folder / f"upload{_suffix(filename)}"
    root = settings.root / DATASETS_DIR
    try:
        with target.open("wb") as handle:
            shutil.copyfileobj(stream, handle, CHUNK)
        try:
            summary = import_dataset(target, name, format=format, redact=True, secret_redact=secret_redact, root=root)
        except (DatasetFileError, DatasetError) as exc:
            # The messages name the server's temporary file; show the upload as "upload".
            raise UploadError(secret_redact(str(exc).replace(str(target), "upload"))) from None
    finally:
        shutil.rmtree(folder, ignore_errors=True)   # the raw upload never stays on disk

    # Anchor the stored dataset to its redacted copy (see the module docstring).
    stored = summary.folder / "calls.jsonl"
    settings.dataset_sources_dir.mkdir(parents=True, exist_ok=True)
    source = settings.dataset_sources_dir / f"{name}.jsonl"
    try:
        write_bytes_atomic(source, stored.read_bytes())
    except OSError:   # Windows: a running run has the old copy open
        raise UploadBusy(f"dataset {name} is in use by a running run; upload it again when the run has finished") from None
    manifest = summary.manifest.model_copy(
        update={
            "source_path": f"upload via impulse serve (redacted copy: {source.relative_to(settings.root).as_posix()})",
            "source_id": source_id(source),
            "source_sha256": source_digest(source, "jsonl"),
        }
    )
    write_json_file(summary.folder / "manifest.json", manifest.model_dump(mode="json"))
    return {
        "name": manifest.name,
        "format": manifest.format,
        "calls": manifest.calls,
        "skipped": manifest.skipped,
        "outcomes": manifest.outcomes,
        "languages": manifest.languages,
        "redacted": manifest.redacted,
        "redaction_counts": manifest.redaction_counts,
        "call_ids_rewritten": manifest.call_ids_rewritten,
        "problems": [secret_redact(problem.replace(str(target), "upload")) for problem in manifest.problems[:50]],
        "lines": [secret_redact(line.replace(str(target), "upload")) for line in summary.lines()],
    }
