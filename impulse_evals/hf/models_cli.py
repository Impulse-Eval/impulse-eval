# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse models hf``: find Hugging Face Hub models for a role (Track B, Step 14).

``impulse models hf --task llm|stt|tts [--provider NAME] [--search TEXT] [--language CODE] [--limit N] [--json]``

Lists matching Hub models (the Hub models API filtered by pipeline tag, and by Inference Provider when
``--provider`` is given) and, for each, the routes that can run it (the hosted providers that serve it
live for the task, ``local`` when it is a ``transformers`` / faster-whisper model), its languages, its
licence and whether it is gated. Works without a token (public information); ``HF_TOKEN`` is sent when
present. Answers are cached for 10 minutes in ``.impulse/cache/hf/``.
"""

from __future__ import annotations

import json
from enum import Enum
from typing import Annotated, Any, Optional

import typer

from impulse_evals.hf import PROVIDER_TASKS, TASK_TAGS
from impulse_evals.hf.config import hf_token
from impulse_evals.hf.hub import HubClient, HubError, gated, languages, licence, serving_providers

LOCAL_LIBRARIES = {"stt": ("transformers", "ctranslate2", "faster-whisper"), "tts": ("transformers",)}
MAX_LANGUAGES_SHOWN = 6


class HFTask(str, Enum):
    llm = "llm"
    stt = "stt"
    tts = "tts"


def model_routes(info: dict, task: str) -> list[str]:
    """The routes that can run ``info`` for ``task``: hosted provider names, then ``local``; or
    ``endpoint only`` when neither applies (any model can be deployed on a dedicated endpoint)."""
    routes = list(dict.fromkeys(serving_providers(info, PROVIDER_TASKS[task])))
    library = str(info.get("library_name") or "").lower()
    tags = [str(tag).lower() for tag in info.get("tags") or []]
    if task in LOCAL_LIBRARIES and (library in LOCAL_LIBRARIES[task] or any(tag in LOCAL_LIBRARIES[task] for tag in tags)):
        routes.append("local")
    return routes or ["endpoint only"]


def summarise(info: dict, task: str) -> dict[str, Any]:
    names = languages(info)
    return {
        "id": info.get("id") or info.get("modelId") or "?",
        "task": info.get("pipeline_tag"),
        "routes": model_routes(info, task),
        "languages": names,
        "licence": licence(info),
        "gated": gated(info),
    }


def search_models(
    task: str,
    *,
    provider: Optional[str] = None,
    search: Optional[str] = None,
    language: Optional[str] = None,
    limit: int = 20,
    client: Optional[HubClient] = None,
) -> list[dict[str, Any]]:
    """Summaries of the matching models, one Hub query per pipeline tag of the task, deduplicated."""
    if client is None:
        from impulse_evals.config import ConfigError, load_project_toml

        try:
            toml = load_project_toml()
        except ConfigError:
            toml = None   # a broken config.toml only loses its [keys]: the listing is public anyway
        client = HubClient(hf_token(toml)[0])
    found: dict[str, dict[str, Any]] = {}
    for tag in TASK_TAGS[task]:
        for info in client.list_models(
            pipeline_tag=tag, inference_provider=provider, search=search, language=language, limit=limit
        ):
            summary = summarise(info, task)
            found.setdefault(summary["id"], summary)
        if len(found) >= limit:
            break
    return list(found.values())[:limit]


def _line(summary: dict[str, Any]) -> str:
    langs = summary["languages"]
    shown = ", ".join(langs[:MAX_LANGUAGES_SHOWN]) + (f" (+{len(langs) - MAX_LANGUAGES_SHOWN})" if len(langs) > MAX_LANGUAGES_SHOWN else "")
    parts = [
        summary["id"],
        f"routes: {', '.join(summary['routes'])}",
        f"languages: {shown or 'not listed'}",
        f"licence: {summary['licence'] or 'not listed'}",
    ]
    if summary["gated"]:
        parts.append("gated (accept the licence on its Hub page)")
    return "  ".join(parts)


def hf_models_command(
    task: Annotated[HFTask, typer.Option("--task", help="The role: llm (judge, simulator), stt (speech-to-text) or tts (text-to-speech).")],
    provider: Annotated[Optional[str], typer.Option("--provider", help="Only models this Inference Provider serves (for example together, fal-ai).")] = None,
    search: Annotated[Optional[str], typer.Option("--search", help="Text the model id must contain.")] = None,
    language: Annotated[Optional[str], typer.Option("--language", help="A language code on the model card (for example en, hi, es).")] = None,
    limit: Annotated[int, typer.Option("--limit", min=1, max=200, help="Models to show.")] = 20,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON instead of one line per model.")] = False,
) -> None:
    """List Hugging Face Hub models for a role, with the routes that can run them."""
    error: Optional[str] = None
    try:
        results = search_models(task.value, provider=provider, search=search, language=language, limit=limit)
    except HubError as exc:
        error = str(exc)
    if error is not None:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(2)
    if as_json:
        typer.echo(json.dumps(results, indent=2))
        return
    if not results:
        typer.echo("No matching models.")
        return
    for summary in results:
        typer.echo(_line(summary))
    typer.echo(
        f"{len(results)} model(s). 'routes' lists the Inference Providers serving each model now, and 'local' "
        "when it runs with the [hf-local] extra; any model can also run on a dedicated Inference Endpoint. "
        "Check each licence: some voice models are non-commercial."
    )
