# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The ``datasets:`` block of ``config.yaml``: production datasets that feed ``impulse run``.

```yaml
datasets:
  - name: prod-dec
    path: data/prod_calls.jsonl   # relative to the config file's folder
    format: auto                  # auto | jsonl | csv | livekit | pipecat
    use: failed_only              # failed_only | all
    mode: resimulate              # resimulate | replay | both
    redact: true                  # false needs care: see docs/production-datasets.md
```

Optional keys: ``language`` (for calls that carry none), ``domain`` and ``assertions`` (given to every
scenario made from the dataset), ``sample`` (at most this many calls; ``impulse run --sample N``
overrides it) and ``scenarios_file`` (reviewed re-simulate scenarios; default
``scenarios/production/<name>.resimulate.yaml`` when that file exists).

``load_config`` checks the block's shape only; the file is read when a run expands the block
(``impulse_evals.datasets.scenarios.expand_datasets``).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

__all__ = ["DatasetSource", "check_dataset_sources"]


class DatasetSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    path: str
    format: Literal["auto", "jsonl", "csv", "livekit", "pipecat"] = "auto"
    use: Literal["failed_only", "all"] = "failed_only"
    mode: Literal["resimulate", "replay", "both"] = "resimulate"
    redact: bool = True
    language: Optional[str] = None
    domain: str = "general"
    assertions: list[str] = []
    sample: Optional[int] = None
    scenarios_file: Optional[str] = None


def check_dataset_sources(sources: list[DatasetSource], config_dir: Path) -> None:
    """The ``datasets:`` rules; raises ``config.ConfigError`` at ``datasets[i].<field>``. Paths are
    stored resolved against ``config_dir`` (existence is checked when a run reads them)."""
    from impulse_evals.assertions.base import KNOWN_ASSERTION_IDS
    from impulse_evals.config import LANGUAGE_PATTERN, ConfigError
    from impulse_evals.datasets.store import NAME_RE, DatasetError, validate_name

    seen: set[str] = set()
    for index, source in enumerate(sources):
        prefix = f"datasets[{index}]"
        try:
            validate_name(source.name)
        except DatasetError:
            raise ConfigError(
                f"{prefix}.name", f"invalid dataset name; it must match {NAME_RE.pattern}"
            ) from None
        if source.name.lower() in seen:   # case-insensitive: one folder on Windows and macOS
            raise ConfigError(f"{prefix}.name", f"duplicate dataset name {source.name}")
        seen.add(source.name.lower())
        if not source.path.strip():
            raise ConfigError(f"{prefix}.path", "required")
        if source.language is not None and not re.fullmatch(LANGUAGE_PATTERN, source.language):
            raise ConfigError(f"{prefix}.language", f"invalid language code {source.language}; it must match {LANGUAGE_PATTERN}")
        for j, rule_id in enumerate(source.assertions):
            if rule_id not in KNOWN_ASSERTION_IDS:
                raise ConfigError(f"{prefix}.assertions[{j}]", f"unknown assertion {rule_id}")
        if source.sample is not None and source.sample < 1:
            raise ConfigError(f"{prefix}.sample", "sample must be at least 1")
        source.path = str((config_dir / Path(source.path.strip()).expanduser()).resolve())
        if source.scenarios_file is not None and source.scenarios_file.strip():
            source.scenarios_file = str((config_dir / Path(source.scenarios_file.strip()).expanduser()).resolve())
