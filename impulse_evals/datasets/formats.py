# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Reading call datasets: Impulse JSONL (canonical), CSV, LiveKit and Pipecat transcript files.

``read_dataset(path, format="auto")`` returns every valid call plus one problem line per bad record
("line 7: turns[1].speaker: ..."); a bad record is skipped and the import goes on. Problem texts
name fields and line numbers only, never values (values may hold personal data).

``validate_dataset_file(path, format="auto")`` is the same check without storing anything, for
``impulse doctor`` and other tools.

Formats (``--format``):

- ``jsonl``: one JSON object per line (``records.CallRecord``). Blank lines are skipped. A ``.json``
  file holding one call object or a JSON array of call objects is read the same way.
- ``csv``: one row per turn with the header ``call_id, turn_index, speaker, text, start_ms, end_ms,
  outcome, failure_note, language`` (only ``call_id``, ``speaker`` and ``text`` are required; header
  names are case-insensitive). Rows are grouped by ``call_id`` and ordered by ``turn_index`` (file
  order when it is blank). The call-level columns take the first non-blank value of the call.
- ``livekit`` / ``pipecat``: see ``impulse_evals.datasets.platforms``.
- ``auto``: by extension (``.jsonl`` / ``.ndjson`` -> jsonl, ``.csv`` -> csv, ``.json`` -> by its
  content), else by the first character; a folder is read file by file (each file detected).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

from impulse_evals.datasets.records import CallRecord, RecordError, parse_record

__all__ = [
    "FORMATS",
    "DatasetFileError",
    "ParsedDataset",
    "detect_format",
    "read_dataset",
    "source_digest",
    "ValidationReport",
    "validate_dataset_file",
]

FORMATS = ("auto", "jsonl", "csv", "livekit", "pipecat")
CSV_COLUMNS = ("call_id", "turn_index", "speaker", "text", "start_ms", "end_ms", "outcome", "failure_note", "language")
CSV_REQUIRED = ("call_id", "speaker", "text")
DATA_SUFFIXES = (".jsonl", ".ndjson", ".json", ".csv")
LOG_SUFFIXES = (".log", ".txt")   # Pipecat transcript logs (read in a folder only with --format pipecat)
MAX_PROBLEMS_KEPT = 200

PathArg = Union[str, os.PathLike[str]]


class DatasetFileError(ValueError):
    """The dataset file or folder cannot be read at all (missing, not UTF-8, unknown format)."""


@dataclass
class ParsedDataset:
    format: str
    records: list[CallRecord] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    seen: int = 0                                     # records found, valid or not
    files: list[str] = field(default_factory=list)    # file names read (folder imports)

    @property
    def skipped(self) -> int:
        return self.seen - len(self.records)

    def problem(self, text: str) -> None:
        if len(self.problems) < MAX_PROBLEMS_KEPT:
            self.problems.append(text)
        elif len(self.problems) == MAX_PROBLEMS_KEPT:
            self.problems.append("... more problems not shown")


def _read_text(path: Path) -> str:
    error: Optional[str] = None
    try:
        return path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        error = f"{path}: file not found"
    except IsADirectoryError:
        error = f"{path}: is a folder"
    except PermissionError:
        error = f"{path}: permission denied"
    except OSError as exc:
        error = f"{path}: cannot read file: {exc.strerror or type(exc).__name__}"
    except UnicodeDecodeError:
        error = f"{path}: file is not valid UTF-8 (save it as UTF-8 and import again)"
    raise DatasetFileError(error)


def source_digest(path: PathArg, format: str = "auto") -> str:  # noqa: A002
    """SHA-256 of the dataset file, or of every data file of a folder (names and bytes) that
    ``read_dataset`` reads with ``format``."""
    target = Path(path)
    digest = hashlib.sha256()
    files = _folder_files(target, format) if target.is_dir() else [target]
    for file in files:
        digest.update(file.name.encode("utf-8") + b"\0")
        with file.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _folder_files(folder: Path, fmt: str = "auto") -> list[Path]:
    suffixes = DATA_SUFFIXES + (LOG_SUFFIXES if fmt == "pipecat" else ())
    return sorted(
        (path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in suffixes),
        key=lambda path: path.name,
    )


# ------------------------------------------------------------------------------------------------
# Detection
# ------------------------------------------------------------------------------------------------


def _json_shape(value: Any) -> Optional[str]:
    """The format of a decoded ``.json`` file: jsonl (Impulse calls), livekit, pipecat, or None."""
    from impulse_evals.datasets import platforms

    if isinstance(value, Mapping) and "turns" in value and "call_id" in value:
        return "jsonl"
    if isinstance(value, list) and value and all(isinstance(item, Mapping) and "turns" in item for item in value):
        return "jsonl"
    if platforms.looks_like_livekit(value):
        return "livekit"
    if platforms.looks_like_pipecat(value):
        return "pipecat"
    return None


def detect_format(path: PathArg, text: Optional[str] = None) -> str:
    """The format of one file (not a folder). Raises ``DatasetFileError`` when it cannot be told."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix in (".jsonl", ".ndjson"):
        return "jsonl"
    if suffix == ".csv":
        return "csv"
    if text is None:
        text = _read_text(target)
    if suffix in LOG_SUFFIXES:
        from impulse_evals.datasets.platforms import _PIPECAT_LINE_RE

        if any(_PIPECAT_LINE_RE.search(line) for line in text.splitlines()):
            return "pipecat"
    stripped = text.lstrip()
    if suffix == ".json" or stripped.startswith("["):
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        shape = _json_shape(value) if value is not None else None
        if shape is not None:
            return shape
        if suffix == ".json":
            raise DatasetFileError(
                f"{target.name}: cannot tell the format of this JSON file; pass --format jsonl, livekit or pipecat"
            )
    if stripped.startswith("{"):
        return "jsonl"
    first_line = stripped.splitlines()[0].lower() if stripped else ""
    if "call_id" in first_line and "," in first_line:
        return "csv"
    raise DatasetFileError(f"{target.name}: cannot tell the format; pass --format jsonl or csv")


# ------------------------------------------------------------------------------------------------
# Readers
# ------------------------------------------------------------------------------------------------


def _json_error(exc: json.JSONDecodeError) -> str:
    return f"invalid JSON ({exc.msg} at column {exc.colno})"


def _read_jsonl(text: str, prefix: str, parsed: ParsedDataset) -> Iterator[tuple[str, CallRecord]]:
    stripped = text.lstrip()
    if stripped.startswith("["):   # a JSON array of call objects (a .json file)
        try:
            items = json.loads(text)
        except json.JSONDecodeError as exc:
            parsed.seen += 1
            parsed.problem(f"{prefix}line {exc.lineno}: {_json_error(exc)}")
            return
        for index, item in enumerate(items if isinstance(items, list) else [items], start=1):
            parsed.seen += 1
            try:
                yield f"{prefix}item {index}", parse_record(item)
            except RecordError as exc:
                parsed.problem(f"{prefix}item {index}: {exc}")
        return
    if stripped.startswith("{") and "\n" in stripped.strip():
        # A pretty-printed single object (.json) is one record, not one per line.
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, Mapping):
            parsed.seen += 1
            try:
                yield f"{prefix}item 1", parse_record(value)
            except RecordError as exc:
                parsed.problem(f"{prefix}item 1: {exc}")
            return
    # Line ends are "\n" / "\r\n" only: str.splitlines() would also split on U+2028 inside JSON strings.
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        parsed.seen += 1
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            parsed.problem(f"{prefix}line {number}: {_json_error(exc)}")
            continue
        try:
            yield f"{prefix}line {number}", parse_record(value)
        except RecordError as exc:
            parsed.problem(f"{prefix}line {number}: {exc}")


def _int_or_none(value: str, column: str) -> Optional[int]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        number = int(float(value)) if "." in value or "e" in value.lower() else int(value)
    except (ValueError, OverflowError):   # also inf / nan / 1e400
        raise RecordError(f"{column}: must be a whole number") from None
    return number


def _read_csv(text: str, prefix: str, parsed: ParsedDataset) -> Iterator[tuple[str, CallRecord]]:
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader)
    except StopIteration:
        return
    except csv.Error as exc:
        parsed.problem(f"{prefix}line 1: invalid CSV ({exc})")
        return
    columns = [name.strip().lower() for name in header]
    missing = [name for name in CSV_REQUIRED if name not in columns]
    if missing:
        raise DatasetFileError(f"{prefix}missing CSV column(s): {', '.join(missing)} (header line 1)")
    index_of = {name: columns.index(name) for name in CSV_COLUMNS if name in columns}

    calls: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    bad: dict[str, str] = {}
    while True:
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            parsed.problem(f"{prefix}line {reader.line_num}: invalid CSV ({exc})")
            continue
        line = reader.line_num
        if not any(cell.strip() for cell in row):
            continue

        def cell(name: str, row: list[str] = row) -> str:
            position = index_of.get(name)
            return row[position] if position is not None and position < len(row) else ""

        call_id = cell("call_id").strip()
        if not call_id:
            parsed.problem(f"{prefix}line {line}: call_id: must not be blank (row skipped)")
            continue
        if call_id not in calls:
            calls[call_id] = {"first_line": line, "turns": [], "fields": {}}
            order.append(call_id)
        entry = calls[call_id]
        try:
            turn_index = _int_or_none(cell("turn_index"), "turn_index")
            turn = {
                "speaker": cell("speaker").strip(),
                "text": cell("text"),
                "start_ms": _int_or_none(cell("start_ms"), "start_ms"),
                "end_ms": _int_or_none(cell("end_ms"), "end_ms"),
            }
        except RecordError as exc:
            bad.setdefault(call_id, f"line {line}: {exc}")
            continue
        entry["turns"].append((turn_index if turn_index is not None else len(entry["turns"]), len(entry["turns"]), line, turn))
        for name in ("outcome", "failure_note", "language"):
            value = cell(name).strip()
            if value and name not in entry["fields"]:
                entry["fields"][name] = value

    for call_id in order:
        entry = calls[call_id]
        parsed.seen += 1
        where = f"{prefix}line {entry['first_line']}"
        if call_id in bad:
            parsed.problem(f"{prefix}{bad[call_id]} (whole call skipped)")
            continue
        turns = [turn for _index, _position, _line, turn in sorted(entry["turns"], key=lambda item: (item[0], item[1]))]
        data = {"call_id": call_id, "turns": turns, **entry["fields"]}
        try:
            yield where, parse_record(data)
        except RecordError as exc:
            parsed.problem(f"{where}: {exc} (call starting on this line skipped)")


def _read_one_file(path: Path, fmt: str, parsed: ParsedDataset, prefix: str) -> Iterator[tuple[str, CallRecord]]:
    from impulse_evals.datasets import platforms

    text = _read_text(path)
    if fmt == "auto":
        fmt = detect_format(path, text)
    if fmt == "jsonl":
        yield from _read_jsonl(text, prefix, parsed)
    elif fmt == "csv":
        yield from _read_csv(text, prefix, parsed)
    elif fmt in ("livekit", "pipecat"):
        yield from platforms.read_platform_file(path, text, fmt, prefix, parsed)
    else:
        raise DatasetFileError(f"unknown format {fmt}; use one of: {', '.join(FORMATS)}")


def _records(path: Path, fmt: str, parsed: ParsedDataset) -> Iterable[tuple[str, CallRecord]]:
    if path.is_dir():
        files = _folder_files(path, fmt)
        if not files:
            raise DatasetFileError(f"{path}: the folder holds no .jsonl, .json or .csv files")
        for file in files:
            parsed.files.append(file.name)
            try:
                yield from _read_one_file(file, fmt, parsed, prefix=f"{file.name}: ")
            except DatasetFileError as exc:   # one unreadable file in a folder skips that file only
                parsed.seen += 1
                parsed.problem(f"{file.name}: skipped: {exc}")
    else:
        parsed.files.append(path.name)
        yield from _read_one_file(path, fmt, parsed, prefix="")


def read_dataset(path: PathArg, format: str = "auto") -> ParsedDataset:  # noqa: A002 - the CLI flag's name
    """Every valid call of ``path`` (a file or a folder), with one problem per skipped record.

    Raises ``DatasetFileError`` when nothing can be read (missing file, not UTF-8, unknown format,
    a CSV without the required columns). Duplicate ``call_id`` values: the first call is kept."""
    if format not in FORMATS:
        raise DatasetFileError(f"unknown format {format}; use one of: {', '.join(FORMATS)}")
    target = Path(path)
    if not target.exists():
        raise DatasetFileError(f"{target}: file not found")
    parsed = ParsedDataset(format=format)
    seen_ids: set[str] = set()
    formats: list[str] = []
    for where, record in _records(target, format, parsed):
        if record.call_id in seen_ids:
            parsed.problem(f"{where}: call_id: duplicate of an earlier call (skipped)")
            continue
        seen_ids.add(record.call_id)
        parsed.records.append(record)
    if format == "auto":
        for name in parsed.files:
            candidate = target / name if target.is_dir() else target
            try:
                formats.append(detect_format(candidate))
            except DatasetFileError:
                continue
        parsed.format = ",".join(dict.fromkeys(formats)) or "auto"
    return parsed


@dataclass
class ValidationReport:
    """Result of ``validate_dataset_file``: ``ok`` is False when nothing could be read or no call is valid."""

    path: str
    format: str
    calls: int
    skipped: int
    problems: list[str]
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.calls > 0


def validate_dataset_file(path: PathArg, format: str = "auto") -> ValidationReport:  # noqa: A002
    """Check a dataset file without storing or redacting anything (reusable by ``impulse doctor``).
    Never raises for a bad file: the problem is in ``error`` / ``problems``."""
    try:
        parsed = read_dataset(path, format)
    except DatasetFileError as exc:
        return ValidationReport(str(path), format, 0, 0, [], error=str(exc))
    error = None if parsed.records else "no valid call found"
    return ValidationReport(str(path), parsed.format, len(parsed.records), parsed.skipped, list(parsed.problems), error)
