# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse dataset ...``: production call datasets (docs/production-datasets.md).

Commands: ``import``, ``list``, ``show``, ``to-scenarios``, ``remove``, ``triage``, ``label``,
``cluster``. Registered on the main app by ``impulse_evals.cli`` (``register``). Every command runs
through ``cli._guarded`` (exit 2 and one line for an unexpected error, never a traceback) and prints
through ``cli._echo``. Exit codes: 0 success; 1 when an LLM step fails (the answer is still invalid
after one retry, or the model call fails); 2 for a usage, file or configuration error.

Everything printed from a file or a model passes through the CLI's key redactor; call data shown is
the redacted copy stored under ``.impulse/datasets/<name>/``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Any, Optional

import typer

__all__ = ["dataset_app", "expand_for_run", "print_dry_run_estimate", "register"]

# Defined before ``impulse_evals.cli`` is imported: when this module is imported first, cli.py's last
# lines call ``register`` on this partly loaded module (typer reads the commands later, at call time).
dataset_app = typer.Typer(
    name="dataset",
    help="Import production calls and turn them into tests (import, list, show, to-scenarios, remove, triage, label, cluster).",
    no_args_is_help=True,
    add_completion=False,
)


def register(app: typer.Typer) -> None:
    app.add_typer(dataset_app, name="dataset")


from impulse_evals import cli as _cli  # noqa: E402

MAX_PROBLEMS_SHOWN = 20
COST_QUESTION = "Continue?"


def _command(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def register(func: Callable[..., Any]) -> Callable[..., Any]:
        dataset_app.command(name)(_cli._guarded(func))
        return func

    return register


def _echo(message: str = "") -> None:
    _cli._echo(_cli._redact(message))


def _store_errors() -> tuple[type[BaseException], ...]:
    from impulse_evals.datasets.formats import DatasetFileError
    from impulse_evals.datasets.store import DatasetError

    return (DatasetFileError, DatasetError)


def _load_or_exit(name: str) -> Any:
    from impulse_evals.datasets.store import load_dataset

    try:
        return load_dataset(name)
    except _store_errors() as exc:
        _cli._fail(_cli._redact(str(exc)))


def _confirm_cost(lines: Sequence[str], yes: bool) -> None:
    """Print the estimate; on a terminal without --yes ask before any paid call (no terminal: go on)."""
    for line in lines:
        _echo(line)
    if not yes and _cli._stdin_is_tty() and not typer.confirm(COST_QUESTION, default=True):
        _cli._fail("stopped before any LLM call.", code=2)


def _print_problems(problems: Sequence[str]) -> None:
    if not problems:
        return
    _echo(f"Skipped records ({len(problems)} problem lines; values are never shown):")
    for problem in problems[:MAX_PROBLEMS_SHOWN]:
        _echo(f"  - {problem}")
    if len(problems) > MAX_PROBLEMS_SHOWN:
        _echo(f"  ... {len(problems) - MAX_PROBLEMS_SHOWN} more: impulse dataset show <name>")


# ------------------------------------------------------------------------------------------------
# Models and the system prompt for the LLM steps
# ------------------------------------------------------------------------------------------------


def _role_model(config_path: Optional[Path], role: str, command: str) -> tuple[str, dict[str, Any]]:
    """A role's model and options: from ``--config`` (as ``impulse run`` resolves them) or, without
    one, from the environment and ``.impulse/config.toml`` (as ``impulse generate``)."""
    toml = _cli._load_toml_or_exit()
    if config_path is None:
        return _cli._standalone_model(toml, role, command)
    from impulse_evals.config import ConfigError, api_key_for_role, resolve_model, resolve_model_options

    cfg = _cli._load_config_or_exit(config_path)
    try:
        model = resolve_model(cfg, role, toml)
        options = resolve_model_options(cfg, role, toml)
        key = api_key_for_role(cfg, role, toml)
    except ConfigError as exc:
        _cli._fail(_cli._config_error_text(exc))
    if key:
        _cli._SECRETS.learn(key)
        options["api_key"] = key
    return model, options


def _system_prompt(path: Optional[Path], config_path: Optional[Path]) -> Optional[str]:
    """``--system-prompt`` wins; else the config's ``agent.system_prompt``; else None."""
    if path is not None:
        return _cli._read_prompt_file(path)
    if config_path is not None:
        from impulse_evals.config import ConfigError, read_system_prompt

        cfg = _cli._load_config_or_exit(config_path)
        try:
            return read_system_prompt(cfg)
        except ConfigError as exc:
            _cli._fail(_cli._config_error_text(exc))
    return None


def _dataset_llm(dataset: Any, config_path: Optional[Path], role: str, command: str) -> Any:
    from impulse_evals.datasets.llm import DatasetLLM

    model, options = _role_model(config_path, role, command)
    return DatasetLLM(model, options, pii_guard=dataset.manifest.redacted)


# ------------------------------------------------------------------------------------------------
# import / list / show / remove
# ------------------------------------------------------------------------------------------------


@_command("import")
def import_command(
    path: Annotated[Path, typer.Argument(help="A dataset file, or a folder of them.", show_default=False)],
    name: Annotated[str, typer.Option("--name", help="Dataset name (letters, digits, '.', '_', '-').", show_default=False)],
    format: Annotated[  # noqa: A002 - the flag's name
        str, typer.Option("--format", help="auto, jsonl, csv, livekit, or pipecat.")
    ] = "auto",
    no_redact: Annotated[
        bool, typer.Option("--no-redact", help="Store raw call text (no PII redaction). Recorded in the manifest and reports.")
    ] = False,
) -> None:
    """Import production calls: validate, redact personal data locally, store .impulse/datasets/<name>/."""
    from impulse_evals.datasets.formats import FORMATS
    from impulse_evals.datasets.store import LARGE_DATASET_CALLS, NO_REDACT_WARNING, import_dataset

    if format not in FORMATS:
        _cli._fail(f"--format {format} is not supported; use one of: {', '.join(FORMATS)}")
    _cli._load_toml_or_exit()   # its [keys] are redacted before anything is stored
    if no_redact:
        _echo("Warning: " + NO_REDACT_WARNING.format(name=name))
    try:
        summary = import_dataset(path, name, format=format, redact=not no_redact, secret_redact=_cli._redact)
    except _store_errors() as exc:
        _cli._fail(_cli._redact(str(exc)))
    for line in summary.lines():
        if not (no_redact and line.startswith("Warning: ")):
            _echo(line)
    _print_problems(summary.manifest.problems)
    if summary.large:
        _echo(
            f"Warning: {summary.manifest.calls} calls is more than {LARGE_DATASET_CALLS}; runs and LLM steps on all of "
            "them can be slow and costly. Use --sample N with to-scenarios, triage and impulse run."
        )
    _echo(f"Stored {summary.folder} (redacted copy only). Next: impulse dataset show {name}")


@_command("list")
def list_command() -> None:
    """List the imported datasets of this folder."""
    from impulse_evals.datasets.store import list_datasets

    manifests = list_datasets()
    if not manifests:
        _echo("No datasets imported here yet. Import one: impulse dataset import <path> --name <name>")
        return
    width = max(len(manifest.name) for manifest in manifests)
    for manifest in manifests:
        outcomes = manifest.outcomes
        redaction = "redacted" if manifest.redacted else "NOT redacted"
        _echo(
            f"{manifest.name.ljust(width)}  {manifest.calls} calls ({outcomes.get('failed', 0)} failed, "
            f"{outcomes.get('passed', 0)} passed, {outcomes.get('unknown', 0)} unknown)  {redaction}  "
            f"imported {manifest.imported_at}"
        )


@_command("show")
def show_command(name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)]) -> None:
    """Summary, counts, redaction report, labels, triage suggestions and failure clusters of a dataset."""
    from collections import Counter

    from impulse_evals.datasets.store import read_json_file

    dataset = _load_or_exit(name)
    manifest = dataset.manifest
    effective = Counter(dataset.outcome(record) for record in dataset.calls)
    _echo(f"Dataset {manifest.name}")
    _echo(f"  source: {manifest.source_path} ({manifest.format}), imported {manifest.imported_at}")
    _echo(
        f"  calls: {manifest.calls} ({effective.get('failed', 0)} failed, {effective.get('passed', 0)} passed, "
        f"{effective.get('unknown', 0)} unknown; labels included), {manifest.skipped} skipped on import"
    )
    _echo("  languages: " + (", ".join(f"{code} {count}" for code, count in manifest.languages.items()) or "none"))
    if manifest.redacted:
        counts = ", ".join(f"{kind} {count}" for kind, count in manifest.redaction_counts.items()) or "nothing found"
        _echo(f"  redaction: on (local, before storing): {counts}")
    else:
        _echo("  redaction: OFF (--no-redact): raw call text is stored and can reach your LLM providers")
    if dataset.labels:
        _echo(f"  labels: {len(dataset.labels)} calls labelled (impulse dataset label)")
    triage = read_json_file(dataset.folder / "triage.json", {})
    if isinstance(triage, dict) and triage.get("results"):
        counts = Counter(item.get("suggestion") for item in triage["results"] if isinstance(item, dict))
        _echo(
            "  triage suggestions (not labels): "
            + ", ".join(f"{key} {value}" for key, value in sorted(counts.items(), key=lambda pair: str(pair[0])))
        )
    clusters = read_json_file(dataset.folder / "clusters.json", {})
    if isinstance(clusters, dict) and clusters.get("clusters"):
        _echo(f"  failure clusters ({clusters.get('method', 'llm')}; suggestions, review them):")
        for cluster in clusters["clusters"]:
            ids = list(cluster.get("call_ids") or [])
            examples = ", ".join(ids[:3]) + (" ..." if len(ids) > 3 else "")
            _echo(f"    - {cluster.get('name')}: {len(ids)} calls (e.g. {examples})")
    _print_problems(manifest.problems)


@_command("remove")
def remove_command(
    name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)],
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation.")] = False,
) -> None:
    """Delete the stored copy of a dataset (.impulse/datasets/<name>/). The source file is not touched."""
    from impulse_evals.datasets.store import remove_dataset

    _load_or_exit(name)
    if not yes:
        if not _cli._stdin_is_tty():
            _cli._fail("removing a dataset needs --yes when there is no terminal to confirm on")
        if not typer.confirm(f"Delete .impulse/datasets/{name}/ (labels, triage and clusters included)?", default=False):
            _echo("Nothing removed.")
            return
    try:
        folder = remove_dataset(name)
    except _store_errors() as exc:
        _cli._fail(_cli._redact(str(exc)))
    _echo(f"Removed {folder}. The source file was not touched.")


# ------------------------------------------------------------------------------------------------
# to-scenarios
# ------------------------------------------------------------------------------------------------


def _clusters(dataset: Any) -> dict[str, list[str]]:
    from impulse_evals.datasets.store import read_json_file

    data = read_json_file(dataset.folder / "clusters.json", {})
    result: dict[str, list[str]] = {}
    for cluster in data.get("clusters", []) if isinstance(data, dict) else []:
        if isinstance(cluster, dict) and isinstance(cluster.get("name"), str):
            result[cluster["name"]] = [str(call_id) for call_id in cluster.get("call_ids") or []]
    return result


@_command("to-scenarios")
def to_scenarios_command(
    name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)],
    mode: Annotated[str, typer.Option("--mode", help="resimulate, replay, or both.")] = "resimulate",
    only: Annotated[str, typer.Option("--only", help="failed (default) or all calls.")] = "failed",
    out: Annotated[
        Optional[Path],
        typer.Option("--out", help="Output folder (default: scenarios/production/ next to --config, else in the current folder)."),
    ] = None,
    per_cluster: Annotated[
        Optional[int], typer.Option("--per-cluster", min=1, help="N representative calls per failure cluster (impulse dataset cluster) instead of one per call.")
    ] = None,
    sample: Annotated[Optional[int], typer.Option("--sample", min=1, help="At most N calls (the same ones every time).")] = None,
    system_prompt: Annotated[
        Optional[Path], typer.Option("--system-prompt", help="The agent's system prompt file (the rubric for the expected behaviour).")
    ] = None,
    config: Annotated[
        Optional[Path], typer.Option("--config", help="A config.yaml: models and agent.system_prompt are taken from it.")
    ] = None,
    language: Annotated[Optional[str], typer.Option("--language", help="Language for calls that carry none.")] = None,
    offline: Annotated[
        bool, typer.Option("--offline", help="Re-simulate scenarios without the LLM extraction step (persona quotes the caller).")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before LLM calls.")] = False,
) -> None:
    """Turn calls into scenarios (scenarios/production/<name>.<mode>.yaml) you can review, edit and run."""
    from impulse_evals import generator
    from impulse_evals.datasets.scenarios import (
        BuildContext,
        MissingLanguage,
        base_names,
        build_replay_scenario,
        build_resimulate_scenario,
        extract_resimulate_scenario,
        production_yaml,
        select_calls,
    )
    from impulse_evals.reporter import write_bytes_atomic

    if mode not in ("resimulate", "replay", "both"):
        _cli._fail(f"--mode {mode} is not supported; use resimulate, replay, or both")
    if only not in ("failed", "all"):
        _cli._fail(f"--only {only} is not supported; use failed or all")
    if language is not None and not _cli._valid_language(language.strip()):
        _cli._fail(f"--language {language} is not a valid language code (for example en-US)")
    if out is None:   # where impulse run looks for reviewed files: next to the config file
        out = (config.resolve().parent if config is not None else Path(".")) / "scenarios" / "production"
    dataset = _load_or_exit(name)
    clusters = _clusters(dataset)
    if per_cluster is not None and not clusters:
        _cli._fail(f"--per-cluster needs failure clusters; run impulse dataset cluster {name} first")
    records = select_calls(dataset, only=only, sample=sample, per_cluster=per_cluster, clusters=clusters)
    if not records:
        _cli._fail(f"dataset {name} has no {'failed ' if only == 'failed' else ''}calls to convert (label calls with impulse dataset label, or use --only all)")
    by_call = {call_id: cluster for cluster, ids in clusters.items() for call_id in ids}
    context = BuildContext(
        dataset=name, language=language.strip() if language else None, clusters=by_call,
        names=base_names(name, (record.call_id for record in dataset.calls)),
    )

    written: list[str] = []
    header_base = f"Written by impulse dataset to-scenarios from dataset {name}"
    if mode in ("resimulate", "both"):
        scenarios = []
        failures: list[str] = []
        warnings: list[str] = []
        if offline:
            for record in records:
                try:
                    scenarios.append(build_resimulate_scenario(record, context))
                except MissingLanguage as exc:
                    failures.append(str(exc))
        else:
            prompt = _system_prompt(system_prompt, config)
            if prompt is None:
                _echo("Warning: no system prompt (--system-prompt or --config): expected behaviour is judged against general good practice, not your agent's rules.")
            llm = _dataset_llm(dataset, config, "primary", "impulse dataset to-scenarios")
            _confirm_cost(
                [f"Re-simulate extraction: {len(records)} calls, about {len(records)} primary-model calls "
                 f"(up to {2 * len(records)} with one retry each) to {llm.model}."],
                yes,
            )

            async def extract_all() -> None:
                for record in records:
                    try:
                        scenarios.append(
                            await extract_resimulate_scenario(record, context, llm=llm, system_prompt=prompt, warnings=warnings)
                        )
                    except MissingLanguage as exc:
                        failures.append(str(exc))
                    except generator.GenerationError as exc:
                        failures.append(f"call {record.call_id}: {_cli._short_text(str(exc))}")
                    except generator.ModelCallError as exc:
                        _cli._fail(f"extraction stopped; the primary model call raised {_cli._exception_text(exc.error)}", code=1)

            asyncio.run(extract_all())
        for failure in failures:
            _echo(f"Skipped: {failure}")
        for warning in dict.fromkeys(warnings):
            _echo(f"Warning: {warning}")
        if scenarios:
            target = out / f"{name}.resimulate.yaml"
            header = f"{header_base} (re-simulate, {'offline' if offline else 'extracted'}).\nReview and edit them; impulse run uses this file for a datasets: entry named {name}."
            text = production_yaml(scenarios, header=header, redact=_cli._redact)
            _cli._write_or_exit(lambda: write_bytes_atomic(target, text.encode("utf-8")), target)
            written.append(f"Wrote {target}: {len(scenarios)} re-simulate scenarios.")
        elif failures:
            _cli._fail("no re-simulate scenario could be made; nothing written", code=1)
    if mode in ("replay", "both"):
        replays = []
        for record in records:
            try:
                replays.append(build_replay_scenario(record, context))
            except MissingLanguage as exc:
                _echo(f"Skipped: {exc}")
        if replays:
            target = out / f"{name}.replay.yaml"
            header = f"{header_base} (replay: the recorded caller turns are sent verbatim; a reply that no longer fits ends the test as diverged, never failed)."
            text = production_yaml(replays, header=header, redact=_cli._redact)
            _cli._write_or_exit(lambda: write_bytes_atomic(target, text.encode("utf-8")), target)
            written.append(f"Wrote {target}: {len(replays)} replay scenarios.")
    for line in written:
        _echo(line)
    if written:
        _echo("Paste them under scenarios: in a config.yaml, or add a datasets: entry for this dataset.")


# ------------------------------------------------------------------------------------------------
# triage / label (step 15)
# ------------------------------------------------------------------------------------------------


@_command("triage")
def triage_command(
    name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)],
    system_prompt: Annotated[
        Optional[Path], typer.Option("--system-prompt", help="The agent's system prompt file (the rubric).")
    ] = None,
    config: Annotated[
        Optional[Path], typer.Option("--config", help="A config.yaml: the judge model and agent.system_prompt are taken from it.")
    ] = None,
    sample: Annotated[Optional[int], typer.Option("--sample", min=1, help="Triage at most N calls (the same ones every time).")] = None,
    min_confidence: Annotated[
        float, typer.Option("--min-confidence", min=0.0, max=1.0, help="Below this the suggestion is 'needs review'.")
    ] = 0.6,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before LLM calls.")] = False,
) -> None:
    """Flag suspected failures among calls with outcome unknown (suggestions, never labels)."""
    from collections import Counter

    from impulse_evals.datasets.call_answer import configured_call_answer_classifier
    from impulse_evals.datasets.store import read_json_file, sample_calls, write_json_file
    from impulse_evals.datasets.store import _now as now
    from impulse_evals.datasets.triage import estimate_triage, system_prompt_hash, triage_calls, unlabelled_calls

    dataset = _load_or_exit(name)
    prompt = _system_prompt(system_prompt, config)
    if prompt is None:
        _cli._fail("triage needs the agent's system prompt (the rubric): pass --system-prompt <file> or --config config.yaml")
    records = sample_calls(unlabelled_calls(dataset), sample)
    if not records:
        _echo(f"Dataset {name} has no calls with outcome unknown; nothing to triage.")
        return
    llm = _dataset_llm(dataset, config, "primary", "impulse dataset triage")
    estimate = estimate_triage(records, prompt)
    # Track D: the Detectif call-answer detector, when --config enables it (docs/detectors.md).
    if config is not None:
        from impulse_evals.detectors.datasets import configure_triage_classifier

        configure_triage_classifier(_cli._load_config_or_exit(config), dataset, records, _echo)
    _confirm_cost(
        [f"Triage: {estimate['calls']} calls, {estimate['llm_calls']} judge calls to {llm.model}, "
         f"about {estimate['approx_input_tokens']} input tokens in total."],
        yes,
    )
    classifier = configured_call_answer_classifier()
    results = asyncio.run(triage_calls(records, llm=llm, system_prompt=prompt, min_confidence=min_confidence, classifier=classifier))
    previous = read_json_file(dataset.folder / "triage.json", {})
    kept = {
        item["call_id"]: item
        for item in (previous.get("results", []) if isinstance(previous, dict) else [])
        if isinstance(item, dict) and "call_id" in item
    }
    kept.update({result.call_id: result.as_dict() for result in results})
    write_json_file(
        dataset.folder / "triage.json",
        {
            "model": llm.model,
            "created_at": now(),
            "min_confidence": min_confidence,
            "system_prompt_sha256": system_prompt_hash(prompt),
            "call_answer_classifier": getattr(classifier, "name", None) if classifier is not None else None,
            "results": list(kept.values()),
        },
    )
    counts = Counter(result.suggestion for result in results)
    _echo(
        f"Triage of {len(results)} calls (suggestions, not labels): {counts.get('suspected_failure', 0)} suspected failures, "
        f"{counts.get('looks_ok', 0)} look fine, {counts.get('needs_review', 0)} need review"
        + (f", {counts.get('not_agent_failure', 0)} did not reach a person" if counts.get("not_agent_failure") else "")
        + "."
    )
    for result in results:
        if result.suggestion == "suspected_failure":
            evidence = "; ".join(f"turn {item['turn']}: {item['rule']}" for item in result.evidence[:3])
            _echo(f"  SUSPECTED  {result.call_id}  confidence {result.confidence:.2f}  {evidence}")
        elif result.suggestion == "needs_review":
            _echo(f"  REVIEW     {result.call_id}  {result.review_reason}")
    _echo(
        f"Confirm with impulse dataset label {name} <call_id> failed|passed, or accept with "
        f"impulse dataset label {name} --accept-above 0.8"
    )


@_command("label")
def label_command(
    name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)],
    call_id: Annotated[Optional[str], typer.Argument(help="The call to label.", show_default=False)] = None,
    label: Annotated[Optional[str], typer.Argument(help="failed or passed.", show_default=False)] = None,
    accept_above: Annotated[
        Optional[float],
        typer.Option("--accept-above", min=0.0, max=1.0, help="Label every suspected failure at or above this confidence as failed."),
    ] = None,
    include_passed: Annotated[
        bool, typer.Option("--include-passed", help="With --accept-above: also label 'looks fine' suggestions as passed.")
    ] = False,
) -> None:
    """Label calls failed or passed (your label wins over the imported outcome)."""
    from impulse_evals.datasets.store import read_json_file, save_labels, set_label

    dataset = _load_or_exit(name)
    if accept_above is None:
        if call_id is None or label not in ("failed", "passed"):
            _cli._fail("give a call ID and failed or passed, or use --accept-above <confidence>")
        try:
            set_label(dataset, call_id, label)   # type: ignore[arg-type]
        except _store_errors() as exc:
            _cli._fail(_cli._redact(str(exc)))
        save_labels(dataset)
        _echo(f"Labelled {call_id} as {label} in dataset {name}.")
        return
    if call_id is not None or label is not None:
        _cli._fail("--accept-above labels many calls; do not give a call ID or label with it")
    triage = read_json_file(dataset.folder / "triage.json", {})
    results = triage.get("results", []) if isinstance(triage, dict) else []
    if not results:
        _cli._fail(f"dataset {name} has no triage suggestions; run impulse dataset triage {name} first")
    accepted = {"failed": 0, "passed": 0}
    known = dataset.by_id()
    for item in results:
        if not isinstance(item, dict) or item.get("call_id") not in known or item.get("call_id") in dataset.labels:
            continue
        confidence = item.get("confidence")
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) or confidence < accept_above:
            continue
        if item.get("suggestion") == "suspected_failure":
            set_label(dataset, item["call_id"], "failed", source="triage-accepted")
            accepted["failed"] += 1
        elif item.get("suggestion") == "looks_ok" and include_passed:
            set_label(dataset, item["call_id"], "passed", source="triage-accepted")
            accepted["passed"] += 1
    save_labels(dataset)
    _echo(
        f"Accepted {accepted['failed']} suspected failures as failed"
        + (f" and {accepted['passed']} calls as passed" if include_passed else "")
        + f" (confidence >= {accept_above:.2f}); needs-review suggestions are never accepted."
    )


# ------------------------------------------------------------------------------------------------
# cluster (step 17)
# ------------------------------------------------------------------------------------------------


@_command("cluster")
def cluster_command(
    name: Annotated[str, typer.Argument(help="Dataset name.", show_default=False)],
    method: Annotated[str, typer.Option("--method", help="llm (the primary model names the clusters) or keywords (offline).")] = "llm",
    config: Annotated[
        Optional[Path], typer.Option("--config", help="A config.yaml: the primary model is taken from it.")
    ] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before LLM calls.")] = False,
) -> None:
    """Group failed calls into named failure modes (suggestions to review), shown by dataset show."""
    from impulse_evals.datasets.cluster import (
        BATCH_SIZE,
        ClusterError,
        cluster_by_keywords,
        cluster_with_llm,
        clusterable_calls,
    )
    from impulse_evals.datasets.store import _now as now
    from impulse_evals.datasets.store import read_json_file, write_json_file

    if method not in ("llm", "keywords"):
        _cli._fail(f"--method {method} is not supported; use llm or keywords")
    dataset = _load_or_exit(name)
    records = clusterable_calls(dataset, read_json_file(dataset.folder / "triage.json", {}))
    if not records:
        _cli._fail(f"dataset {name} has no failed calls to cluster (label calls, or run impulse dataset triage {name})")
    model = None
    if method == "keywords":
        clusters = cluster_by_keywords(records)
    else:
        llm = _dataset_llm(dataset, config, "primary", "impulse dataset cluster")
        model = llm.model
        batches = -(-len(records) // BATCH_SIZE)
        _confirm_cost([f"Clustering: {len(records)} failed calls, {batches} primary-model calls (up to {2 * batches} with retries) to {llm.model}."], yes)
        try:
            clusters = asyncio.run(cluster_with_llm(records, llm=llm))
        except ClusterError as exc:
            _cli._fail(f"clustering failed; nothing written: {_cli._short_text(str(exc))}", code=1)
    write_json_file(
        dataset.folder / "clusters.json",
        {"method": method, "model": model, "created_at": now(), "clusters": [cluster.as_dict() for cluster in clusters]},
    )
    _echo(f"{len(clusters)} failure clusters for {len(records)} failed calls (suggestions; review the names):")
    for cluster in clusters:
        examples = ", ".join(cluster.call_ids[:3]) + (" ..." if len(cluster.call_ids) > 3 else "")
        _echo(f"  {len(cluster.call_ids):>4}  {cluster.name}  (e.g. {examples})")
    _echo(f"Next: impulse dataset to-scenarios {name} --per-cluster 1")


# ------------------------------------------------------------------------------------------------
# impulse run integration
# ------------------------------------------------------------------------------------------------


def expand_for_run(cfg: Any, *, sample: Optional[int], dry_run: bool) -> Any:
    """Add the ``datasets:`` scenarios to ``cfg`` before a run (``impulse run``); prints the import
    summaries. Returns the expansion (None when the config has no datasets)."""
    from impulse_evals.config import ConfigError, check_scenarios
    from impulse_evals.datasets.scenarios import expand_datasets

    if not cfg.datasets:
        if sample is not None:
            _echo("Note: --sample applies to datasets: entries; this config has none.")
        return None
    try:
        expansion = expand_datasets(cfg, sample=sample, secret_redact=_cli._redact)
        domain_warnings = check_scenarios(expansion.scenarios)
    except ConfigError as exc:
        _cli._fail(_cli._config_error_text(exc))
    for line in expansion.lines:
        _echo(line)
    cfg.scenarios.extend(expansion.scenarios)
    cfg.warnings = list(dict.fromkeys([*cfg.warnings, *domain_warnings, *expansion.warnings]))
    return expansion


def print_dry_run_estimate(expansion: Any, *, voice_mode: bool, repeat: int = 1) -> None:
    """``impulse run --dry-run``: how many dataset scenarios a real run would run and its LLM calls
    (times ``--repeat``: every scenario runs that many times)."""
    from impulse_evals.datasets.scenarios import estimate_llm_calls

    if expansion is None:
        return
    parts = [
        f"{name}: {counts['resimulate']} re-simulate, {counts['replay']} replay"
        for name, counts in expansion.per_dataset.items()
    ]
    estimate = {key: value * repeat for key, value in
                estimate_llm_calls(expansion.scenarios, voice_mode=voice_mode).items()}
    repeats = f", each run {repeat} times (--repeat)" if repeat > 1 else ""
    _echo(f"Dataset scenarios: {len(expansion.scenarios)} ({'; '.join(parts)}){repeats}.")
    _echo(
        f"A real run makes up to about {estimate['total']} LLM calls for them "
        f"(simulator {estimate['simulator']}, judge {estimate['judge']}, replay fit checks {estimate['fit_checks']}), "
        "plus one system-prompt summary."
    )


def existing_dataset_tests(names: Sequence[str]) -> list[str]:
    """``impulse generate --dataset``: one line per failed call of each dataset (the redacted copy),
    so the generator does not duplicate production tests."""
    from impulse_evals.datasets.store import selected_calls

    lines: list[str] = []
    for name in names:
        dataset = _load_or_exit(name)
        if not dataset.manifest.redacted:
            _echo(f"Warning: dataset {name} was imported with --no-redact; its raw caller lines go to the primary model.")
        for record in selected_calls(dataset, "failed_only"):
            first = " ".join(record.caller_turns()[0].split())[:160]
            note = f" (went wrong: {' '.join(record.failure_note.split())[:160]})" if record.failure_note else ""
            lines.append(f'production call {record.call_id}: caller opens with "{first}"{note}')
    return lines


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
