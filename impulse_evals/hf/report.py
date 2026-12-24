# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""What a run tells the user about its Hugging Face models (Track B, Step 14).

- ``dry_run_lines(cfg, toml)``: printed by ``impulse run --dry-run``: an upper estimate of the hosted
  Hugging Face calls a real run makes, per role (nothing is called; no network).
- ``model_note(cfg, toml, judge_model, voice)``: one run warning line naming the model and route of the
  judge, the simulator, speech-to-text and text-to-speech, with each Hugging Face voice route's call
  count and latency, so the report shows which model and route produced every part of the result.
  Only added when at least one role uses Hugging Face (other runs are unchanged).
"""

from __future__ import annotations

from typing import Any, Optional

from impulse_evals.config import ProjectConfig, TomlConfig
from impulse_evals.hf.config import ROLE_NAMES, HFUse, describe_route, hf_uses

JUDGE_RETRY_NOTE = "a judge answer that is not JSON is asked once more, so retries can add calls"


def _judge_calls(cfg: ProjectConfig) -> dict[str, int]:
    """Judge calls per tier for one pass over the scenarios (metrics, then assertions on primary)."""
    from impulse_evals.assertions.base import UnknownAssertionError, get_assertion
    from impulse_evals.metrics.base import JudgeMetric, get_metric, select_metrics
    from impulse_evals.runner import _metric_context

    ctx = _metric_context(cfg, dry_run=False, voice_mode=cfg.voice_config is not None)
    calls = {"primary": 0, "fast": 0}
    for scenario in cfg.scenarios:
        for metric_id in select_metrics(scenario, ctx):
            try:
                metric = get_metric(metric_id)
            except Exception:  # noqa: BLE001 - an unknown id is reported by the run itself
                continue
            if isinstance(metric, JudgeMetric):
                tier = metric.tier if metric.tier in calls else "primary"
                calls[tier] += 1
        for rule_id in scenario.assertions:
            try:
                assertion = get_assertion(rule_id)
            except UnknownAssertionError:
                continue
            tier = getattr(assertion, "tier", None)
            calls[tier if tier in calls else "primary"] += 1
    return calls


def dry_run_lines(cfg: ProjectConfig, toml: Optional[TomlConfig] = None) -> list[str]:
    """Upper estimates of hosted Hugging Face calls per role; ``[]`` when no hosted role uses Hugging Face."""
    uses = [use for use in hf_uses(cfg, toml) if use.route != "local"]
    if not uses:
        return []
    turns = sum(scenario.max_turns for scenario in cfg.scenarios)
    voice = cfg.voice_config is not None
    judge = _judge_calls(cfg)
    counts = {
        "primary": judge["primary"],
        "fast": judge["fast"] + 1,          # + the system prompt summary
        "simulator": turns,
        "tts": turns if voice else 0,       # one caller turn = one synthesis
        "stt": 2 * turns if voice else 0,   # the round-trip check + the agent's audio
    }
    lines = [f"Hugging Face hosted calls a real run would make (upper estimate, {len(cfg.scenarios)} scenarios):"]
    for use in uses:
        count = counts.get(use.role, 0)
        route = describe_route(use)
        if use.route == "auto":
            route = "auto: counted as hosted; it may run locally"
        lines.append(f"  - {ROLE_NAMES[use.role]}: {use.model_id or use.model} ({route}): up to {count} calls")
    if any(use.role in ("primary", "fast") for use in uses):
        lines.append(f"  ({JUDGE_RETRY_NOTE}.) Prices: https://huggingface.co/docs/inference-providers/pricing")
    return lines


def _voice_text(provider: Any, block: Any) -> str:
    describe = getattr(provider, "describe", None)
    if callable(describe):
        return describe()
    model = getattr(block, "model", None)
    name = getattr(block, "provider", "?")
    return f"{name}{f' {model}' if model else ''}"


def model_note(
    cfg: ProjectConfig,
    toml: Optional[TomlConfig],
    judge_model: str,
    voice: Optional[Any] = None,
) -> Optional[str]:
    """``Models used: judge ...; simulator ...; speech-to-text ...; text-to-speech ...`` or None when
    no role uses Hugging Face. ``voice`` is the run's voice providers (``tts``, ``stt``) when voice mode ran."""
    uses = hf_uses(cfg, toml)
    if not uses:
        return None
    by_role: dict[str, HFUse] = {use.role: use for use in uses}

    def llm(role: str, model: Optional[str]) -> str:
        use = by_role.get(role)
        if use is not None:
            return f"{use.model} via {describe_route(use)}"
        return f"{model or '(not set)'} via LiteLLM"

    from impulse_evals.config import ConfigError, resolve_model

    def resolved(role: str) -> Optional[str]:
        try:
            return resolve_model(cfg, role, toml)
        except ConfigError:
            return None

    parts = [
        f"judge {llm('primary', judge_model)}",
        f"judge (fast) {llm('fast', resolved('fast'))}",
        f"simulator {llm('simulator', resolved('simulator'))}",
    ]
    if voice is not None and cfg.voice_config is not None:
        parts.append(f"speech-to-text {_voice_text(voice.stt, cfg.voice_config.stt)}")
        parts.append(f"text-to-speech {_voice_text(voice.tts, cfg.voice_config.tts)}")
    return "Models used: " + "; ".join(parts) + "."
