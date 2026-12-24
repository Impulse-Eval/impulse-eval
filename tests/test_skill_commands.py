# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The Claude / Codex skill covers the whole CLI (BUILD-SPEC Step 9).

A coding agent that follows ``skills/impulse-evals/SKILL.md`` must get the same results as a person
running Impulse by hand, so the skill has to mention every top-level command the CLI registers. The
command list is read from the real Typer app, so a new command without skill text fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

import typer.main

from impulse_evals.cli import app

SKILL = Path(__file__).resolve().parent.parent / "skills" / "impulse-evals" / "SKILL.md"


def _top_level_commands() -> list[str]:
    group = typer.main.get_command(app)
    return sorted(name for name, command in group.commands.items() if not getattr(command, "hidden", False))


def test_the_cli_has_the_commands_of_this_release():
    names = _top_level_commands()
    for expected in ("run", "doctor", "dataset", "scenario-pack", "models", "serve"):
        assert expected in names, names


def test_skill_mentions_every_top_level_command():
    text = SKILL.read_text(encoding="utf-8")
    missing = [name for name in _top_level_commands() if not re.search(rf"\bimpulse {re.escape(name)}\b", text)]
    assert not missing, f"SKILL.md does not mention: {', '.join('impulse ' + name for name in missing)}"


def test_skill_frontmatter_names_the_skill():
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\nname: impulse-evals\n"), "the skills CLI and Claude Code read the name from the front matter"
    assert re.search(r"^description: .{40,}", text, re.MULTILINE)
