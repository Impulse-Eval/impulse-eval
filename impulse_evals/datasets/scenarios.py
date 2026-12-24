# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Production calls -> test scenarios (re-simulate and replay).

Two modes:

- **Re-simulate** (default). ``impulse dataset to-scenarios`` asks the primary model, once per call,
  to extract the caller's persona, goal, language and speaking style, the turn where things went
  wrong and the expected correct behaviour, judged against the agent's system prompt
  (``EXTRACTION_PROMPT``). The result is a normal scenario (the same schema as generated ones) with
  ``source: production``, ``call_id`` and ``failure_note``; the simulator then plays this caller live,
  so the test still works after the agent changes. ``build_resimulate_scenario`` is the offline
  variant ``impulse run`` uses for a ``datasets:`` entry without a reviewed scenarios file: no LLM
  call, the persona quotes the recorded caller lines.
- **Replay** (``build_replay_scenario``). The caller's recorded turns are sent verbatim
  (``Scenario.replay``); a reply that makes the next recorded turn no longer fit stops the test as
  "diverged" (``impulse_evals.datasets.replay``), never "failed".

Scenario names are stable (``prod_<dataset>_<call_id>`` and ``..._replay``), so ``impulse compare``
can follow one production call across runs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import yaml

from impulse_evals.datasets.records import CallRecord
from impulse_evals.models import ReplayTurn, Scenario

if TYPE_CHECKING:
    from impulse_evals.config import ProjectConfig
    from impulse_evals.datasets.source import DatasetSource
    from impulse_evals.datasets.store import StoredDataset

__all__ = [
    "EXTRACTION_PROMPT",
    "PRODUCTION_DIR",
    "DatasetExpansion",
    "build_replay_scenario",
    "build_resimulate_scenario",
    "estimate_llm_calls",
    "expand_datasets",
    "extract_resimulate_scenario",
    "production_yaml",
    "scenario_name",
    "select_calls",
]

PRODUCTION_DIR = Path("scenarios") / "production"
MAX_QUOTED_LINES = 8
MAX_LINE_CHARS = 240
NAME_MAX = 80
NO_SYSTEM_PROMPT = "Not provided. Judge against general good practice for this kind of agent, and say so."
# Fields the model never sets for a production scenario: the call's own data or Impulse's.
EXTRACTION_DROPPED = (
    "seed", "inject_events", "language", "accent", "domain", "assertions", "metrics", "source", "dataset",
    "call_id", "failure_note", "cluster", "replay", "noise", "expected_tool_calls", "forbidden_tool_calls",
)

EXTRACTION_SYSTEM = (
    "You turn real production calls into test scenarios for an AI voice agent testing framework. "
    "Personal data in the calls is already replaced by placeholders such as [PHONE_1] or [EMAIL_1]: keep "
    "placeholders exactly as they are and never invent real personal data. Output YAML only."
)
EXTRACTION_PROMPT = """\
Write ONE test scenario, as a YAML mapping, that makes a simulated caller re-enact this production call
so the agent can be tested on it again.

Fields:
persona: who the caller is, what they want, and how they speak (style, pace, language mix), 1-3 sentences, no personal data
opening_user_message: the caller's first line, keeping the original wording
expected_outcome: what the agent must do in this call to be correct, judged ONLY against the agent's system prompt below (name the rule when there is one)
key_terms: words or values the agent must handle correctly (a list)
code_switching: true when the caller mixes languages, else false
max_turns: the number of caller turns the test needs (1 to 15)
direction: inbound or outbound
failure_turn: the turn number (as numbered below) where the agent went wrong, or null when you cannot tell

Outcome recorded for this call: {outcome}
Failure note from the team: {failure_note}

Call transcript (turns numbered):
{transcript}

The agent's system prompt (the rubric) is in the system message.
Output YAML only. No explanation. No preamble."""
# The rubric travels in the system message, which the PII guard leaves as it is.
EXTRACTION_RUBRIC = "\n\nAgent system prompt (the rubric):\n{system_prompt}"
RETRY_NOTE = (
    "Your previous answer could not be used: {error}\n"
    "Fix this and answer again with exactly one scenario as a YAML mapping. Output YAML only. No explanation."
)


# ------------------------------------------------------------------------------------------------
# Names and texts
# ------------------------------------------------------------------------------------------------


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return slug or "call"


def _short_hash(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def base_names(dataset: str, call_ids: Iterable[str]) -> dict[str, str]:
    """``prod_<dataset>_<call_id>`` per call ID, unique within the dataset: a name cut to ``NAME_MAX``
    characters, or one two call IDs share once slugged ("A-1" / "a_1"), gets ``_<hash of the call ID>``.
    Compute it over every call of the dataset, so sampling never changes a name."""
    ids = list(dict.fromkeys(call_ids))
    names: dict[str, str] = {}
    for call_id in ids:
        base = f"prod_{_slug(dataset)}_{_slug(call_id)}"
        if len(base) > NAME_MAX:
            base = f"{base[: NAME_MAX - 9]}_{_short_hash(call_id)}"
        names[call_id] = base
    counts: dict[str, int] = {}
    for base in names.values():
        counts[base] = counts.get(base, 0) + 1
    for call_id, base in list(names.items()):
        if counts[base] > 1:
            names[call_id] = f"{base[: NAME_MAX - 9]}_{_short_hash(call_id)}"
    return names


def scenario_name(dataset: str, call_id: str, mode: str = "resimulate", names: Optional[Mapping[str, str]] = None) -> str:
    base = (names or {}).get(call_id) or base_names(dataset, [call_id])[call_id]
    return f"{base}_replay" if mode == "replay" else base


def _line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_LINE_CHARS else text[: MAX_LINE_CHARS - 3] + "..."


def format_call(record: CallRecord) -> str:
    """The call's turns, numbered from 1 (``Caller:`` / ``Agent:``), tool calls on their agent turn."""
    lines = []
    for number, turn in enumerate(record.turns, start=1):
        who = "Caller" if turn.speaker == "caller" else "Agent"
        line = f"[{number}] {who}: {' '.join(turn.text.split()) or '(no speech)'}"
        for call in turn.tool_calls:
            status = {True: "succeeded", False: "failed", None: "result unknown"}[call.success]
            line += f" [tool {call.name}: {status}]"
        lines.append(line)
    return "\n".join(lines)


def _direction(record: CallRecord) -> str:
    value = record.metadata.get("direction") if isinstance(record.metadata, Mapping) else None
    return value if value in ("inbound", "outbound") else "inbound"


def _expected(record: CallRecord) -> str:
    text = "The agent handles this caller correctly, as its system prompt requires."
    if record.failure_note:
        text += f" In the recorded call this went wrong: {_line(record.failure_note)}"
    return text


# ------------------------------------------------------------------------------------------------
# Building scenarios
# ------------------------------------------------------------------------------------------------


@dataclass
class BuildContext:
    dataset: str
    language: Optional[str] = None       # for calls without one
    domain: str = "general"
    assertions: list[str] = field(default_factory=list)
    clusters: dict[str, str] = field(default_factory=dict)   # call_id -> cluster name
    names: dict[str, str] = field(default_factory=dict)      # call_id -> base name (base_names)

    def name(self, call_id: str, mode: str = "resimulate") -> str:
        return scenario_name(self.dataset, call_id, mode, self.names)


class MissingLanguage(ValueError):
    """A call has no language and none was given for the dataset."""


def _language(record: CallRecord, context: BuildContext) -> str:
    language = record.language or context.language
    if not language:
        raise MissingLanguage(
            f"call {record.call_id} has no language; set language in the datasets: entry or pass --language"
        )
    return language


def _common(record: CallRecord, context: BuildContext) -> dict[str, Any]:
    return {
        "language": _language(record, context),
        "domain": context.domain,
        "direction": _direction(record),
        "assertions": list(context.assertions),
        "source": "production",
        "dataset": context.dataset,
        "call_id": record.call_id,
        "failure_note": record.failure_note,
        "cluster": context.clusters.get(record.call_id),
    }


def build_resimulate_scenario(record: CallRecord, context: BuildContext) -> Scenario:
    """A re-simulate scenario without an LLM call: the persona quotes the recorded caller lines."""
    caller = record.caller_turns()
    quoted = "; ".join(f'"{_line(text)}"' for text in caller[:MAX_QUOTED_LINES])
    more = f" (and {len(caller) - MAX_QUOTED_LINES} more)" if len(caller) > MAX_QUOTED_LINES else ""
    persona = (
        f"A caller re-enacting production call {record.call_id}. Pursue the same goal, in the same speaking "
        f"style, as the recorded caller, but react naturally to what the agent says now. The recorded caller "
        f"said, in order: {quoted}{more}."
    )
    return Scenario(
        name=context.name(record.call_id),
        persona=persona,
        opening_user_message=caller[0],
        expected_outcome=_expected(record),
        max_turns=min(15, max(3, len(caller) + 1)),
        **_common(record, context),
    )


def build_replay_scenario(record: CallRecord, context: BuildContext) -> Scenario:
    """A replay scenario: the recorded turns, the caller's sent verbatim."""
    turns = [ReplayTurn(speaker=turn.speaker, text=turn.text) for turn in record.turns if turn.text.strip()]
    caller = record.caller_turns()
    return Scenario(
        name=context.name(record.call_id, "replay"),
        persona=f"Replay of production call {record.call_id}: the recorded caller turns are sent word for word.",
        opening_user_message=caller[0],
        expected_outcome=_expected(record),
        max_turns=len(caller),
        replay=turns,
        **_common(record, context),
    )


def extraction_prompt(record: CallRecord) -> str:
    return EXTRACTION_PROMPT.format(
        outcome=record.outcome,
        failure_note=_line(record.failure_note) if record.failure_note else "none given",
        transcript=format_call(record),
    )


def extraction_system(system_prompt: Optional[str]) -> str:
    rubric = system_prompt if system_prompt and system_prompt.strip() else NO_SYSTEM_PROMPT
    return EXTRACTION_SYSTEM + EXTRACTION_RUBRIC.replace("{system_prompt}", rubric)


async def extract_resimulate_scenario(
    record: CallRecord,
    context: BuildContext,
    *,
    llm: Any,
    system_prompt: Optional[str],
    warnings: Optional[list[str]] = None,
) -> Scenario:
    """One re-simulate scenario from the primary model (one retry on an invalid answer). Raises
    ``generator.GenerationError`` / ``generator.ModelCallError`` like ``impulse generate``."""
    from impulse_evals.datasets.extract import complete_scenario, parse_single_scenario

    fixed = {"name": context.name(record.call_id), **_common(record, context)}
    turn_count = len(record.turns)

    def finish(scenario: Scenario) -> Scenario:
        turn = scenario.failure_turn
        valid = isinstance(turn, int) and 1 <= turn <= turn_count
        return scenario if valid or turn is None else scenario.model_copy(update={"failure_turn": None})

    def parse(answer: str) -> Scenario:
        return parse_single_scenario(
            answer,
            fixed=fixed,
            defaults={"opening_user_message": record.caller_turns()[0], "expected_outcome": _expected(record)},
            dropped=EXTRACTION_DROPPED,
            finish=finish,
            warnings=warnings,
        )

    return await complete_scenario(
        extraction_prompt(record),
        parse,
        model=llm.model,
        retry_note=RETRY_NOTE,
        llm=llm,
        system=extraction_system(system_prompt),
    )


# ------------------------------------------------------------------------------------------------
# Selecting calls
# ------------------------------------------------------------------------------------------------


def select_calls(
    dataset: StoredDataset,
    *,
    only: str = "failed",
    sample: Optional[int] = None,
    per_cluster: Optional[int] = None,
    clusters: Optional[Mapping[str, Sequence[str]]] = None,
) -> list[CallRecord]:
    """The calls to turn into scenarios: failed ones (effective outcome) or all, then ``per_cluster``
    representatives per failure cluster (the first calls of each cluster, in dataset order) instead of
    one per call, then a deterministic ``sample``."""
    from impulse_evals.datasets.store import sample_calls, selected_calls

    records = selected_calls(dataset, "all" if only == "all" else "failed_only")
    if per_cluster is not None and clusters:
        chosen: set[str] = set()
        allowed = {record.call_id for record in records}
        for call_ids in clusters.values():
            picked = [call_id for call_id in call_ids if call_id in allowed][: max(0, per_cluster)]
            chosen.update(picked)
        records = [record for record in records if record.call_id in chosen]
    return sample_calls(records, sample)


# ------------------------------------------------------------------------------------------------
# Output
# ------------------------------------------------------------------------------------------------


def _mapping(scenario: Scenario) -> dict[str, Any]:
    from impulse_evals.generator import scenario_mapping

    data = scenario_mapping(scenario)
    if data.get("replay") is None:
        data.pop("replay", None)
    return data


def production_yaml(scenarios: Sequence[Scenario], *, header: Optional[str] = None,
                    redact: Optional[Callable[[str], str]] = None) -> str:
    """A YAML list of scenarios that can be pasted under ``scenarios:`` (or used as a dataset's
    ``scenarios_file``); every string value passes through ``redact`` first."""
    from impulse_evals.generator import header_comment, redact_values

    body = yaml.safe_dump(
        [redact_values(_mapping(scenario), redact) for scenario in scenarios],
        sort_keys=False, allow_unicode=True, default_flow_style=False,
    )
    return header_comment(header, redact) + body


def load_scenarios_file(path: Path) -> list[Scenario]:
    """Scenarios from a reviewed production scenarios file (a YAML list, or ``scenarios: [...]``)."""
    from impulse_evals.config import ConfigError, yaml_error_text
    from impulse_evals.datasets.extract import validation_errors

    try:
        data = yaml.safe_load(path.read_bytes().decode("utf-8-sig"))
    except OSError as exc:
        raise ConfigError(str(path), f"cannot read file: {exc.strerror or type(exc).__name__}") from None
    except UnicodeDecodeError:
        raise ConfigError(str(path), "file is not valid UTF-8") from None
    except yaml.YAMLError as exc:
        raise ConfigError(str(path), f"invalid YAML: {yaml_error_text(exc)}") from None
    if isinstance(data, Mapping) and isinstance(data.get("scenarios"), list):
        data = data["scenarios"]
    if not isinstance(data, list):
        raise ConfigError(str(path), "must be a YAML list of scenarios")
    from pydantic import ValidationError

    scenarios = []
    for index, item in enumerate(data):
        try:
            scenarios.append(Scenario.model_validate(item))
        except ValidationError as exc:
            raise ConfigError(f"{path}: [{index}]", validation_errors(exc)) from None
    return scenarios


# ------------------------------------------------------------------------------------------------
# impulse run: the datasets: block
# ------------------------------------------------------------------------------------------------


@dataclass
class DatasetExpansion:
    """What ``expand_datasets`` added to a run."""

    scenarios: list[Scenario] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)       # console lines (import summaries, counts)
    warnings: list[str] = field(default_factory=list)    # run warnings (shown in the report too)
    per_dataset: dict[str, dict[str, int]] = field(default_factory=dict)


LARGE_RUN_WARNING = (
    "dataset {name}: {count} calls selected (more than {limit}); this run may be slow and costly. "
    "Use --sample N (or sample: in the datasets: entry) to run a subset."
)
OFFLINE_RESIMULATE_NOTE = (
    "dataset {name}: {count} re-simulate scenarios were built without the extraction step; run "
    "impulse dataset to-scenarios {name} for reviewed scenarios with richer personas."
)


def _stored_or_import(source: DatasetSource, secret_redact: Optional[Callable[[str], str]], expansion: DatasetExpansion):
    """The stored dataset of ``source`` when it matches the file, else a fresh import (redacted)."""
    from impulse_evals.config import ConfigError
    from impulse_evals.datasets.formats import DatasetFileError, source_digest
    from impulse_evals.datasets.store import (
        NO_REDACT_WARNING,
        DatasetError,
        import_dataset,
        load_dataset,
        source_id,
    )

    path = Path(source.path)
    if not path.exists():
        raise ConfigError(f"datasets[{source.name}].path", f"file not found: {path}")
    try:
        stored = load_dataset(source.name)
        if (
            stored.manifest.source_id == source_id(path)
            and stored.manifest.source_sha256 == source_digest(path, source.format)
            and stored.manifest.redacted == source.redact
        ):
            if not source.redact:
                expansion.warnings.append(NO_REDACT_WARNING.format(name=source.name))
            return stored
    except DatasetError:
        pass
    try:
        summary = import_dataset(path, source.name, format=source.format, redact=source.redact, secret_redact=secret_redact)
    except (DatasetFileError, DatasetError) as exc:
        raise ConfigError(f"datasets[{source.name}]", str(exc)) from None
    expansion.lines.extend(summary.lines())
    if not source.redact:
        expansion.warnings.append(NO_REDACT_WARNING.format(name=source.name))
    return load_dataset(source.name)


def _clusters_by_call(dataset: StoredDataset) -> dict[str, str]:
    from impulse_evals.datasets.store import read_json_file

    data = read_json_file(dataset.folder / "clusters.json", {})
    mapping: dict[str, str] = {}
    for cluster in data.get("clusters", []) if isinstance(data, Mapping) else []:
        if isinstance(cluster, Mapping) and isinstance(cluster.get("name"), str):
            for call_id in cluster.get("call_ids") or []:
                mapping.setdefault(str(call_id), cluster["name"])
    return mapping


def expand_datasets(
    config: ProjectConfig,
    *,
    sample: Optional[int] = None,
    secret_redact: Optional[Callable[[str], str]] = None,
) -> DatasetExpansion:
    """The scenarios of every ``datasets:`` entry of ``config`` (not added to it: the caller appends
    them). Raises ``config.ConfigError`` for a missing or unreadable file, a call without language,
    or a name that clashes with another scenario."""
    from impulse_evals.config import ConfigError
    from impulse_evals.datasets.store import LARGE_DATASET_CALLS

    expansion = DatasetExpansion()
    used = {scenario.name for scenario in config.scenarios}
    for source in config.datasets:
        dataset = _stored_or_import(source, secret_redact, expansion)
        clusters = _clusters_by_call(dataset)
        records = select_calls(dataset, only="all" if source.use == "all" else "failed", sample=sample or source.sample)
        if len(records) > LARGE_DATASET_CALLS:
            expansion.warnings.append(LARGE_RUN_WARNING.format(name=source.name, count=len(records), limit=LARGE_DATASET_CALLS))
        context = BuildContext(
            dataset=source.name, language=source.language, domain=source.domain,
            assertions=list(source.assertions), clusters=clusters,
            names=base_names(source.name, (record.call_id for record in dataset.calls)),
        )
        built: list[Scenario] = []
        counts = {"resimulate": 0, "replay": 0}
        if source.mode in ("resimulate", "both"):
            reviewed = Path(source.scenarios_file) if source.scenarios_file else config.config_dir / PRODUCTION_DIR / f"{source.name}.resimulate.yaml"
            if reviewed.is_file():
                wanted = {context.name(record.call_id) for record in records}
                from_file = [scenario for scenario in load_scenarios_file(reviewed) if scenario.replay is None]
                # A reviewed file wins; only the selected calls run (a file made for other calls still loads).
                chosen = [scenario for scenario in from_file if scenario.name in wanted or scenario.call_id is None]
                built.extend(chosen)
                counts["resimulate"] += len(chosen)
            else:
                offline = []
                for record in records:
                    try:
                        offline.append(build_resimulate_scenario(record, context))
                    except Exception as exc:  # noqa: BLE001 - MissingLanguage
                        raise ConfigError(f"datasets[{source.name}]", str(exc)) from None
                built.extend(offline)
                counts["resimulate"] += len(offline)
                if offline:
                    expansion.warnings.append(OFFLINE_RESIMULATE_NOTE.format(name=source.name, count=len(offline)))
        if source.mode in ("replay", "both"):
            for record in records:
                try:
                    built.append(build_replay_scenario(record, context))
                except Exception as exc:  # noqa: BLE001 - MissingLanguage
                    raise ConfigError(f"datasets[{source.name}]", str(exc)) from None
                counts["replay"] += 1
        for scenario in built:
            if scenario.name in used:
                raise ConfigError(
                    f"datasets[{source.name}]",
                    f"scenario name {scenario.name} is already used by another scenario; rename one of them",
                )
            used.add(scenario.name)
        expansion.scenarios.extend(built)
        expansion.per_dataset[source.name] = counts
    return expansion


def estimate_llm_calls(scenarios: Iterable[Scenario], *, voice_mode: bool = False) -> dict[str, int]:
    """An upper estimate of the LLM calls a real run of ``scenarios`` makes: simulator turns
    (re-simulate: ``max_turns``; replay: none), replay fit checks (at most one per later caller turn),
    and judge calls (one per judge metric and per assertion)."""
    from impulse_evals.metrics.base import MetricContext, get_metric, select_metrics

    ctx = MetricContext(voice_mode=voice_mode)
    totals = {"simulator": 0, "fit_checks": 0, "judge": 0}
    for scenario in scenarios:
        if scenario.replay is None:
            totals["simulator"] += scenario.max_turns
        else:
            totals["fit_checks"] += max(0, scenario.max_turns - 1)
        judged = 0
        for metric_id in select_metrics(scenario, ctx):
            try:
                if get_metric(metric_id).tier is not None:
                    judged += 1
            except Exception:  # noqa: BLE001 - an unavailable metric makes no call
                continue
        totals["judge"] += judged + len(scenario.assertions)
    totals["total"] = sum(totals.values())
    return totals
