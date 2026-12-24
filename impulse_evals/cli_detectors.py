# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse dataset detect``: the enabled detectors on the recordings of imported calls (Track D,
docs/detectors.md). Registered on ``impulse dataset`` by ``impulse_evals.cli`` (``register``).

Results go to ``.impulse/datasets/<name>/detectors.json``: findings to read, never labels. Exit codes:
0 when the checks ran (an unavailable detector is listed as such, never as a result); 2 for a usage or
configuration error (no detectors enabled, no call with a recording).
"""

from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path
from typing import Annotated, Optional

import typer

__all__ = ["detect_command", "register"]


def detect_command(
    name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)],
    config: Annotated[Path, typer.Option("--config", help="A config.yaml whose detectors: block says what to run.", show_default=False)],
    sample: Annotated[Optional[int], typer.Option("--sample", min=1, help="At most N calls (the same ones every time).")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before sending audio.")] = False,
) -> None:
    """Run the config's detectors on the calls' recordings (audio_path): deepfake, who answered, SNR, HTTP."""
    from impulse_evals import cli as _cli
    from impulse_evals import cli_datasets
    from impulse_evals.datasets.store import _now as now
    from impulse_evals.datasets.store import sample_calls, write_json_file
    from impulse_evals.detectors.datasets import _bases, detect_calls, resolve_audio
    from impulse_evals.detectors.detectif import KEY_ENV
    from impulse_evals.detectors.hook import detector_metric_name
    from impulse_evals.detectors.notice import detectif_entries, notice_lines

    echo = cli_datasets._echo
    dataset = cli_datasets._load_or_exit(name)
    _cli._load_toml_or_exit()
    cfg = _cli._load_config_or_exit(config)
    _cli._SECRETS.redactors.append(_cli_runner_redactor(cfg))
    entries = [entry for entry in cfg.detectors if entry.enabled]
    if not entries:
        _cli._fail(f"{config} enables no detectors: add a detectors: block (docs/detectors.md)")
    records = sample_calls(list(dataset.calls), sample)
    bases = _bases(cfg, dataset)
    with_audio = [record for record in records if resolve_audio(record, bases) is not None]
    if not with_audio:
        _cli._fail(f"no call of dataset {name} has a recording that can be found (audio_path, relative to this folder, the config or the dataset file)")
    import os

    detectif = detectif_entries(cfg)
    for line in notice_lines(detectif):
        echo(line)
    if detectif and not os.environ.get(KEY_ENV, "").strip():
        echo(f"Warning: {KEY_ENV} is not set; every Detectif check will be 'detector unavailable'.")
    lines = [f"Detect: {len(with_audio)} of {len(records)} calls have a recording."]
    for entry in entries:
        metric_id, label = detector_metric_name(entry)
        cost = {
            "snr": "local",
            "http": "posted to your HTTP detector",
            "detectif_deepfake": "sent to Detectif: up to 5 audio minutes each (the caller's speech only)",
            "detectif_call_answer": "sent to Detectif: the first minute of each is analysed and billed",
        }[entry.detector]
        lines.append(f"  {metric_id} {label}: {len(with_audio)} checks ({cost}).")
    cli_datasets._confirm_cost(lines, yes)

    results = asyncio.run(detect_calls(cfg, dataset, with_audio, progress=echo, redact=_cli._redact))
    target = dataset.folder / "detectors.json"
    _cli._write_or_exit(lambda: write_json_file(target, {"created_at": now(), "config": str(config), "results": results}), target)
    for item in results:
        if item["status"] == "ok":
            flag = "FLAGGED " if item.get("flagged") else ""
            echo(f"  {item['call_id']}  {item['metric_id']}  {flag}{item.get('summary', '')}")
        else:
            echo(f"  {item['call_id']}  {item['metric_id']}  {item.get('reason', '')}")
    counts = Counter(item["status"] for item in results)
    flagged = sum(1 for item in results if item.get("flagged"))
    echo(
        f"{counts.get('ok', 0)} results ({flagged} flagged), {counts.get('unavailable', 0)} detector unavailable. "
        f"Findings, not labels: review them, then use impulse dataset label. Wrote {target}"
    )


def _cli_runner_redactor(cfg):
    """A redactor for the key variables the detectors name (DETECTIF_API_KEY is always known)."""
    from impulse_evals.config import redact

    names = [entry.api_key_env for entry in cfg.detectors if getattr(entry, "api_key_env", None)]
    return lambda text: redact(text, None, extra_names=names)


def register(app: typer.Typer) -> None:
    from impulse_evals import cli as _cli
    from impulse_evals.cli_datasets import dataset_app

    dataset_app.command("detect")(_cli._guarded(detect_command))
