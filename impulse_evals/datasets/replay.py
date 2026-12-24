# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Replay mode: send a recorded caller's turns verbatim, and stop as "diverged" when they no longer fit.

``ReplaySimulator`` stands in for the simulated caller of a scenario with ``replay`` turns. Its first
turn is the first recorded caller turn. Before each later turn it checks that the recorded caller
line still fits what the agent just said:

1. The agent's reply is compared with what the agent said at that point of the original call
   (word-level similarity). At or above ``SIMILARITY_FIT`` (0.6) it fits, with no LLM call. A
   recorded call with no agent text at that point always fits.
2. Otherwise the fast model is asked whether the recorded caller line still makes sense
   (``FIT_PROMPT``). Only an explicit ``"fits": "yes"`` continues. "no", "unsure", a malformed answer
   or a failed call stop the replay as **diverged**: the reason is kept and the scenario is neither
   passed nor failed (``models.is_diverged``). Divergence never counts as a failure.

Without a checker (``impulse run --dry-run``) every turn fits. The call ends normally after the last
recorded caller turn.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from impulse_evals.datasets.llm import DatasetLLM, LLMCallError, parse_json_object
from impulse_evals.models import ReplayTurn, Scenario, Turn

__all__ = ["FIT_PROMPT", "SIMILARITY_FIT", "FitChecker", "ReplaySimulator", "replay_plan", "similarity"]

SIMILARITY_FIT = 0.6
_WORD_RE = re.compile(r"[\w\[\]]+", re.UNICODE)

FIT_PROMPT = (
    "You check whether a recorded caller line still fits a phone conversation with an AI agent. "
    "The caller's lines come from a real call and are replayed word for word; the agent may now "
    "answer differently than it did in that call. Decide only whether the caller's next recorded line "
    "is still a sensible next thing for the caller to say after the agent's new reply. Do not judge "
    "the agent's quality. Answer with one JSON object only: "
    '{"fits": "yes" | "no" | "unsure", "reason": "<one sentence>"}'
)


@dataclass
class _Step:
    caller: str
    original_reply: str   # what the agent said after this caller turn in the recorded call ("" = nothing)


def replay_plan(turns: Sequence[ReplayTurn]) -> list[_Step]:
    """The caller turns in order, each with the agent text that followed it in the recording."""
    steps: list[_Step] = []
    for turn in turns:
        if turn.speaker == "caller":
            if turn.text.strip():
                steps.append(_Step(turn.text, ""))
        elif steps:
            joined = f"{steps[-1].original_reply} {turn.text}".strip()
            steps[-1].original_reply = joined
    return steps


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def similarity(a: str, b: str) -> float:
    """Word-level similarity of two texts (0..1, ``difflib`` ratio)."""
    words_a, words_b = _words(a), _words(b)
    if not words_a and not words_b:
        return 1.0
    return difflib.SequenceMatcher(a=words_a, b=words_b, autojunk=False).ratio()


def _format(turns: Sequence[Turn], limit: int = 12) -> str:
    lines = []
    for turn in list(turns)[-limit:]:
        who = "Caller" if turn.speaker == "user" else "Agent"
        lines.append(f"{who}: {' '.join((turn.text or '').split()) or '(no speech)'}")
    return "\n".join(lines)


class FitChecker:
    """The LLM part of the fit check (the run's fast model)."""

    def __init__(self, llm: DatasetLLM) -> None:
        self.llm = llm

    async def check(self, history: Sequence[Turn], new_reply: str, original_reply: str, next_caller: str) -> tuple[bool, str]:
        messages = [
            {"role": "system", "content": FIT_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Conversation so far (latest last):\n{_format(history)}\n\n"
                    f"In the recorded call the agent said instead: {original_reply or '(nothing)'}\n\n"
                    f"The caller's next recorded line: {next_caller}"
                ),
            },
        ]
        try:
            answer = await self.llm.ask(messages)
        except LLMCallError as exc:
            return False, f"fit check unavailable ({type(exc.error).__name__})"
        data = parse_json_object(answer, "fits")
        if data is None:
            return False, "fit check answer was not valid JSON"
        verdict = str(data.get("fits", "")).strip().lower()
        reason = " ".join(str(data.get("reason") or "").split())[:300]
        if verdict == "yes":
            return True, reason
        if verdict in ("no", "unsure"):
            return False, f"fit check: {verdict}" + (f" ({reason})" if reason else "")
        return False, "fit check answer had no yes / no / unsure"


class ReplaySimulator:
    """The caller of a replay scenario (see the module docstring). ``diverged`` holds the reason once
    the replay stopped early."""

    def __init__(self, scenario: Scenario, checker: Optional[FitChecker] = None) -> None:
        self.steps = replay_plan(scenario.replay or [])
        self.checker = checker
        self.diverged: Optional[str] = None
        self.fit_checks = 0

    async def user_turn(self, scenario: Scenario, summary: str, turns: Sequence[Turn]) -> Optional[str]:
        sent = sum(1 for turn in turns if turn.speaker == "user")
        if sent >= len(self.steps) or self.diverged is not None:
            return None
        step = self.steps[sent]
        if sent == 0 or self.checker is None:
            return step.caller
        previous = self.steps[sent - 1]
        last_user = max(index for index, turn in enumerate(turns) if turn.speaker == "user")
        new_reply = " ".join(turn.text or "" for turn in turns[last_user + 1:] if turn.speaker == "agent").strip()
        if not previous.original_reply.strip():
            return step.caller
        score = similarity(new_reply, previous.original_reply)
        if score >= SIMILARITY_FIT:
            return step.caller
        self.fit_checks += 1
        fits, reason = await self.checker.check(turns, new_reply, previous.original_reply, step.caller)
        if fits:
            return step.caller
        self.diverged = (
            f"diverged before recorded caller turn {sent + 1} of {len(self.steps)}: the agent's reply no longer "
            f"matches the recorded call (similarity {score:.2f}); {reason}"
        )
        return None
