# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Imported datasets under ``.impulse/datasets/<name>/`` (relative to the current directory).

Only the redacted, normalised copy is stored (``calls.jsonl``), plus ``manifest.json`` (source,
counts, redaction report). Later steps add ``labels.json`` (user labels), ``triage.json`` (triage
suggestions) and ``clusters.json`` (failure clusters). ``.impulse/`` carries a ``.gitignore`` of
``*``, so nothing here is ever committed.

Redaction happens in ``import_dataset`` before anything is written: secrets first (the caller's key
redactor, ``config.redact``), then PII (``impulse_evals.pii``), one ``PiiRedactor`` per call so the
placeholders stay consistent within the call. A call ID that holds personal data (some platforms use
the caller's number) is replaced by ``call-<hash>``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel

from impulse_evals.datasets.formats import (
    DatasetFileError,
    ParsedDataset,
    read_dataset,
    source_digest,
)
from impulse_evals.datasets.records import CallRecord
from impulse_evals.pii import PiiRedactor

__all__ = [
    "DATASETS_DIR",
    "LARGE_DATASET_CALLS",
    "DatasetError",
    "DatasetManifest",
    "ImportSummary",
    "StoredDataset",
    "dataset_dir",
    "effective_outcome",
    "import_dataset",
    "list_datasets",
    "load_dataset",
    "remove_dataset",
    "validate_name",
]

DATASETS_DIR = Path(".impulse") / "datasets"
LARGE_DATASET_CALLS = 500
# No trailing "." (Windows drops it, so "prod." and "prod" would share a folder).
NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?$")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
NO_REDACT_WARNING = (
    "Redaction is OFF for dataset {name} (--no-redact): raw call text, which may hold personal data, is "
    "stored in .impulse/datasets/{name}/ and can be sent to your LLM providers."
)
PathArg = Union[str, os.PathLike[str]]


class DatasetError(ValueError):
    """A dataset command cannot go on (unknown name, invalid name, unreadable store)."""


class DatasetManifest(BaseModel):
    name: str
    source_path: str
    source_id: str = ""                   # hash of the resolved source path (the path itself may be redacted)
    source_sha256: str
    format: str
    imported_at: str
    redacted: bool = True
    redaction_counts: dict[str, int] = {}
    calls: int = 0
    skipped: int = 0
    outcomes: dict[str, int] = {}
    languages: dict[str, int] = {}
    problems: list[str] = []
    call_ids_rewritten: int = 0
    impulse_version: str = ""


@dataclass
class ImportSummary:
    manifest: DatasetManifest
    folder: Path
    large: bool = False

    def lines(self) -> list[str]:
        manifest = self.manifest
        outcomes = ", ".join(f"{manifest.outcomes.get(key, 0)} {key}" for key in ("failed", "passed", "unknown"))
        languages = ", ".join(f"{code} {count}" for code, count in manifest.languages.items()) or "none given"
        lines = [
            f"Imported dataset {manifest.name}: {manifest.calls} calls ({outcomes}), {manifest.skipped} skipped.",
            f"Languages: {languages}.",
        ]
        if manifest.redacted:
            counts = ", ".join(f"{kind} {count}" for kind, count in sorted(manifest.redaction_counts.items()))
            lines.append(f"Redaction (local, before storing): {counts or 'nothing found'}.")
            if manifest.call_ids_rewritten:
                lines.append(f"{manifest.call_ids_rewritten} call IDs held personal data and were replaced by call-<hash>.")
        else:
            lines.append("Warning: " + NO_REDACT_WARNING.format(name=manifest.name))
        return lines


@dataclass
class StoredDataset:
    manifest: DatasetManifest
    calls: list[CallRecord]
    folder: Path
    labels: dict[str, dict[str, Any]] = field(default_factory=dict)

    def outcome(self, record: CallRecord) -> str:
        return effective_outcome(record, self.labels)

    def by_id(self) -> dict[str, CallRecord]:
        return {record.call_id: record for record in self.calls}


def validate_name(name: str) -> str:
    """A dataset name safe as a folder name on every platform; raises ``DatasetError``."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or name.split(".")[0].lower() in _WINDOWS_RESERVED:
        raise DatasetError(
            f"invalid dataset name {name!r}: use 1-64 letters, digits, '.', '_' or '-', starting with a letter or digit"
        )
    return name


def dataset_dir(name: str, root: PathArg = DATASETS_DIR) -> Path:
    return Path(root) / validate_name(name)


def source_id(path: PathArg) -> str:
    import hashlib

    return hashlib.sha256(str(Path(path).resolve()).encode("utf-8")).hexdigest()


def effective_outcome(record: CallRecord, labels: Mapping[str, Mapping[str, Any]]) -> str:
    """A user label (``impulse dataset label``) wins over the imported outcome."""
    label = labels.get(record.call_id)
    if isinstance(label, Mapping) and label.get("label") in ("failed", "passed"):
        return str(label["label"])
    return record.outcome


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("impulse-evals")
    except PackageNotFoundError:
        return ""


def _write_text_atomic(path: Path, text: str) -> None:
    from impulse_evals.reporter import write_bytes_atomic

    write_bytes_atomic(path, text.encode("utf-8"))


def write_json_file(path: Path, value: Any) -> None:
    _write_text_atomic(path, json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n")


def read_json_file(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_bytes().decode("utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise DatasetError(f"{path}: cannot read ({type(exc).__name__})") from None


PSEUDONYM_KEY_FILE = ".pseudonym-key"


def pseudonym_key(root: PathArg = DATASETS_DIR) -> bytes:
    """The random key of this folder's call-ID pseudonyms (``<root>/.pseudonym-key``, git-ignored,
    never in a report): a keyed hash cannot be reversed by trying every phone number."""
    path = Path(root) / PSEUDONYM_KEY_FILE
    try:
        value = path.read_text(encoding="ascii").strip()
        if len(value) >= 32:
            return value.encode("ascii")
    except (OSError, UnicodeDecodeError):
        pass
    import secrets

    value = secrets.token_hex(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="ascii")
    return value.encode("ascii")


def _redact_record(
    record: CallRecord, secret_redact: Optional[Callable[[str], str]], key: bytes = b""
) -> tuple[CallRecord, Counter[str], bool]:
    """The redacted copy of one call (one ``PiiRedactor`` per call), its counts, and whether the call ID
    was rewritten (``call-<keyed hash>``)."""
    redactor = PiiRedactor(secret_redact=secret_redact)
    data = record.model_dump(mode="json")
    call_id = record.call_id
    probe = PiiRedactor(secret_redact=secret_redact).redact(call_id)
    rewritten = probe != call_id
    if rewritten:
        import hashlib
        import hmac

        call_id = "call-" + hmac.new(key, record.call_id.encode("utf-8"), hashlib.sha256).hexdigest()[:12]
    data["call_id"] = call_id
    for key in ("failure_note", "started_at"):
        if isinstance(data.get(key), str):
            data[key] = redactor.redact(data[key])
    data["metadata"] = redactor.redact_value(data.get("metadata") or {})
    for turn in data["turns"]:
        turn["text"] = redactor.redact(turn.get("text") or "")
        for call in turn.get("tool_calls") or []:
            call["name"] = redactor.redact(call.get("name") or "")
            for key in ("arguments", "result", "error"):
                call[key] = redactor.redact_value(call.get(key))
    if isinstance(data.get("audio_path"), str):
        data["audio_path"] = redactor.redact(data["audio_path"])
    return CallRecord.model_validate(data), redactor.counts, rewritten


def _secret_only(record: CallRecord, secret_redact: Optional[Callable[[str], str]]) -> CallRecord:
    """``--no-redact`` still never stores a known API key: only the key redaction runs."""
    if secret_redact is None:
        return record

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            return secret_redact(value)
        if isinstance(value, Mapping):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return CallRecord.model_validate(walk(record.model_dump(mode="json")))


def redact_records(
    parsed: ParsedDataset, *, redact: bool, secret_redact: Optional[Callable[[str], str]], key: bytes = b""
) -> tuple[list[CallRecord], Counter[str], int]:
    """Redacted copies of every parsed call, the total counts, and how many call IDs were rewritten."""
    counts: Counter[str] = Counter()
    rewritten = 0
    records: list[CallRecord] = []
    used: set[str] = set()
    for record in parsed.records:
        if redact:
            clean, call_counts, changed = _redact_record(record, secret_redact, key)
            counts.update(call_counts)
            rewritten += int(changed)
        else:
            clean = _secret_only(record, secret_redact)
        if clean.call_id in used:   # two rewritten IDs cannot collide in practice; kept safe anyway
            clean = clean.model_copy(update={"call_id": f"{clean.call_id}-{len(used)}"})
        used.add(clean.call_id)
        records.append(clean)
    return records, counts, rewritten


def build_manifest(
    name: str, source: Path, parsed: ParsedDataset, records: list[CallRecord], counts: Counter[str], rewritten: int,
    redact: bool, format: str = "auto",  # noqa: A002
) -> DatasetManifest:
    outcomes = Counter(record.outcome for record in records)
    languages = Counter(record.language or "unknown" for record in records)
    # File names can hold personal data (a file per caller number): redacted like the calls.
    shown = (lambda text: PiiRedactor().redact(text)) if redact else (lambda text: text)
    return DatasetManifest(
        name=name,
        source_path=shown(str(source.resolve())),
        source_id=source_id(source),
        source_sha256=source_digest(source, format),
        format=parsed.format,
        imported_at=_now(),
        redacted=redact,
        redaction_counts=dict(sorted(counts.items())),
        calls=len(records),
        skipped=parsed.skipped,
        outcomes={key: outcomes.get(key, 0) for key in ("failed", "passed", "unknown")},
        languages=dict(languages.most_common()),
        problems=[shown(problem) for problem in parsed.problems],
        call_ids_rewritten=rewritten,
        impulse_version=_version(),
    )


def import_dataset(
    path: PathArg,
    name: str,
    *,
    format: str = "auto",  # noqa: A002 - the CLI flag's name
    redact: bool = True,
    secret_redact: Optional[Callable[[str], str]] = None,
    root: PathArg = DATASETS_DIR,
) -> ImportSummary:
    """Read, validate and redact ``path``, then store ``.impulse/datasets/<name>/`` (replacing an older
    import of the same name). Raises ``DatasetFileError`` when nothing can be read, ``DatasetError``
    for an invalid name or when no call is valid (nothing is written then)."""
    folder = dataset_dir(name, root)
    source = Path(path)
    parsed = read_dataset(source, format)
    if not parsed.records:
        details = f"; first problem: {parsed.problems[0]}" if parsed.problems else ""
        message = f"no valid call in {source}{details}"
        raise DatasetError(PiiRedactor().redact(message) if redact else message)

    from impulse_evals.reporter import ensure_impulse_dir

    # .impulse/ (with its .gitignore) first, before anything is written inside it.
    ensure_impulse_dir(Path(root).parent if Path(root).name == "datasets" else Path(root))
    Path(root).mkdir(parents=True, exist_ok=True)
    # Belt and braces: the datasets folder ignores itself even when .impulse/ has no .gitignore
    # (a folder created by hand or by an older version).
    ignore = Path(root) / ".gitignore"
    if not ignore.is_file():
        ignore.write_text("*\n", encoding="utf-8")
    key = pseudonym_key(root) if redact else b""
    records, counts, rewritten = redact_records(parsed, redact=redact, secret_redact=secret_redact, key=key)
    manifest = build_manifest(name, source, parsed, records, counts, rewritten, redact, format)
    folder.mkdir(parents=True, exist_ok=True)
    lines = "".join(json.dumps(record.model_dump(mode="json"), ensure_ascii=False) + "\n" for record in records)
    _write_text_atomic(folder / "calls.jsonl", lines)
    write_json_file(folder / "manifest.json", manifest.model_dump(mode="json"))
    # A re-import invalidates the suggestions made for the old copy; user labels are kept.
    for stale in ("triage.json", "clusters.json"):
        (folder / stale).unlink(missing_ok=True)
    return ImportSummary(manifest=manifest, folder=folder, large=manifest.calls > LARGE_DATASET_CALLS)


def load_dataset(name: str, root: PathArg = DATASETS_DIR) -> StoredDataset:
    """The stored dataset ``name``; raises ``DatasetError`` when it was never imported."""
    folder = dataset_dir(name, root)
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        raise DatasetError(f"no dataset named {name}; import it first: impulse dataset import <path> --name {name}")
    manifest = DatasetManifest.model_validate(read_json_file(manifest_path, {}))
    calls: list[CallRecord] = []
    try:
        text = (folder / "calls.jsonl").read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise DatasetError(f"{folder / 'calls.jsonl'}: cannot read ({type(exc).__name__})") from None
    # split("\n"), not splitlines(): JSON written with ensure_ascii=False keeps U+2028 / U+0085 raw.
    for line in text.split("\n"):
        if line.strip():
            calls.append(CallRecord.model_validate_json(line))
    labels = read_json_file(folder / "labels.json", {})
    return StoredDataset(manifest=manifest, calls=calls, folder=folder, labels=labels if isinstance(labels, dict) else {})


def list_datasets(root: PathArg = DATASETS_DIR) -> list[DatasetManifest]:
    folder = Path(root)
    if not folder.is_dir():
        return []
    manifests = []
    for child in sorted(folder.iterdir(), key=lambda path: path.name):
        manifest_path = child / "manifest.json"
        if child.is_dir() and manifest_path.is_file():
            try:
                manifests.append(DatasetManifest.model_validate(read_json_file(manifest_path, {})))
            except Exception:  # noqa: BLE001 - a broken folder is skipped in the listing
                continue
    return manifests


def remove_dataset(name: str, root: PathArg = DATASETS_DIR) -> Path:
    folder = dataset_dir(name, root)
    if not (folder / "manifest.json").is_file():
        raise DatasetError(f"no dataset named {name}")
    shutil.rmtree(folder)
    return folder


def save_labels(dataset: StoredDataset) -> None:
    write_json_file(dataset.folder / "labels.json", dataset.labels)


def set_label(dataset: StoredDataset, call_id: str, label: Literal["failed", "passed"], source: str = "user") -> None:
    if call_id not in dataset.by_id():
        raise DatasetError(f"no call {call_id} in dataset {dataset.manifest.name}")
    dataset.labels[call_id] = {"label": label, "labelled_at": _now(), "source": source}


def selected_calls(dataset: StoredDataset, use: str) -> list[CallRecord]:
    """``failed_only``: calls whose effective outcome is failed; ``all``: every call."""
    if use == "all":
        return list(dataset.calls)
    return [record for record in dataset.calls if dataset.outcome(record) == "failed"]


def sample_calls(records: list[CallRecord], sample: Optional[int]) -> list[CallRecord]:
    """A deterministic sample of at most ``sample`` calls (the same calls every time: ordered by a
    hash of the call ID), kept in dataset order."""
    if sample is None or sample >= len(records):
        return list(records)
    import hashlib

    ranked = sorted(records, key=lambda record: hashlib.sha256(record.call_id.encode("utf-8")).hexdigest())
    chosen = {record.call_id for record in ranked[: max(0, sample)]}
    return [record for record in records if record.call_id in chosen]


def is_dataset_file_error(exc: BaseException) -> bool:
    return isinstance(exc, (DatasetFileError, DatasetError))


def calls_text(records: Iterable[CallRecord]) -> str:
    """Every text of ``records`` joined (for tests and guards)."""
    parts: list[str] = []
    for record in records:
        parts.extend(turn.text for turn in record.turns)
        if record.failure_note:
            parts.append(record.failure_note)
    return "\n".join(parts)
