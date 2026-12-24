# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""``impulse scenario-pack list`` / ``show``: the built-in scenario packs (docs/scenario-packs.md).

``show`` prints a pack's scenarios as YAML that can be pasted under ``scenarios:`` (or use the pack
directly with ``scenario_packs:`` in ``config.yaml``). Registered on the main app by
``impulse_evals.cli``. Exit 2 for an unknown pack, variant or language.
"""

from __future__ import annotations

from typing import Annotated, Optional

import typer

__all__ = ["register", "scenario_pack_app"]

# Defined before ``impulse_evals.cli`` is imported (see cli_datasets.py for why).
scenario_pack_app = typer.Typer(
    name="scenario-pack",
    help="Built-in scenario packs: spoken numbers, code-switching, noisy callers (list, show).",
    no_args_is_help=True,
    add_completion=False,
)


def register(app: typer.Typer) -> None:
    app.add_typer(scenario_pack_app, name="scenario-pack")


from impulse_evals import cli as _cli  # noqa: E402


def _list() -> None:
    from impulse_evals.scenario_packs import PLANNED_PACKS, packs

    for info in packs():
        extra = f"variants: {', '.join(info.variants)} (choose one)" if info.variants else f"language: {info.default_language} by default"
        _cli._echo(f"{info.name}  {info.count} scenarios; {extra}")
        _cli._echo(f"    {info.description}")
    for name, why in PLANNED_PACKS.items():
        _cli._echo(f"{name}  planned: {why}")


def _show(
    name: Annotated[str, typer.Argument(help="Pack name (see impulse scenario-pack list).", show_default=False)],
    variant: Annotated[Optional[str], typer.Option("--variant", help="Variant of a pack that has them.")] = None,
    language: Annotated[Optional[str], typer.Option("--language", help="Language code for the scenarios.")] = None,
) -> None:
    """Print a pack's scenarios as YAML you can paste under scenarios:."""
    from impulse_evals.datasets.scenarios import production_yaml
    from impulse_evals.scenario_packs import PackError, expand_pack

    try:
        scenarios = expand_pack(name, language=language, variant=variant)
    except PackError as exc:
        _cli._fail(str(exc))
    header = (
        f"Scenario pack {name}" + (f" ({variant})" if variant else "")
        + ". Pass criteria are judged against your agent's system prompt."
    )
    _cli._echo(production_yaml(scenarios, header=header).rstrip("\n"))


scenario_pack_app.command("list", help="List the built-in scenario packs.")(_cli._guarded(_list))
scenario_pack_app.command("show", help="Print a pack's scenarios as YAML you can paste under scenarios:.")(_cli._guarded(_show))
