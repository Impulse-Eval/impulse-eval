# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track S, Step 7: the 5-minute example (``examples/quickstart/``, docs/quickstart-5-minutes.md).

* The agent (``quickstart_agent.py``) is plain rules: unit tests drive it turn by turn, with the
  history the generic adapter passes.
* ``impulse run --dry-run`` passes with no model; ``impulse doctor`` passes with mocked models.
* A full run with the LLM mocked (``llm_router``: the simulated caller is scripted, the judge answers
  "pass") passes, and with ``QUICKSTART_BUG=1`` the booking scenario fails on the expected tool call,
  which is checked in code (UNIV-025), not by the judge.
No real model is called here; docs/quickstart-5-minutes.md says what was verified and how.
"""

import importlib.util
import json
import uuid
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
QUICKSTART = REPO_ROOT / "examples" / "quickstart"
CONFIG = QUICKSTART / "config.yaml"
QUICKSTART_MAX_LLM_CALLS = 15
MODELS = {
    "IMPULSE_MODEL_PRIMARY": "ollama/judge-primary",
    "IMPULSE_MODEL_FAST": "ollama/judge-fast",
    "IMPULSE_MODEL_SIMULATOR": "ollama/simulator",
}


@pytest.fixture
def agent():
    spec = importlib.util.spec_from_file_location(f"quickstart_agent_{uuid.uuid4().hex[:8]}", QUICKSTART / "quickstart_agent.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _talk(agent, *caller_lines):
    """Drive the agent like the generic adapter; returns the replies (text or dict)."""
    history, replies = [], []
    for line in caller_lines:
        reply = agent.respond(line, [dict(turn) for turn in history])
        replies.append(reply)
        history.append({"role": "user", "content": line})
        history.append({"role": "assistant", "content": reply["text"] if isinstance(reply, dict) else reply})
    return replies


def _calls(replies):
    return [call for reply in replies if isinstance(reply, dict) for call in reply.get("tool_calls", [])]


# ============================================================================================
# The agent
# ============================================================================================


def test_greets_on_an_empty_opener(agent):
    assert "Harbor Bistro" in agent.respond("", [])


def test_books_with_everything_in_one_line_then_the_name(agent, monkeypatch):
    monkeypatch.delenv("QUICKSTART_BUG", raising=False)
    replies = _talk(agent, "Hi, I'd like to book a table for four this Friday at 7 pm, please.", "It's Sam Lee.")
    assert replies[0] == agent._QUESTIONS["name"]
    calls = _calls(replies)
    assert len(calls) == 1 and calls[0]["name"] == "book_table" and calls[0]["success"] is True
    assert calls[0]["arguments"] == {"day": "Friday", "time": "7 pm", "party_size": 4, "name": "Sam Lee"}
    assert replies[1]["text"].startswith("Your table is booked")


def test_books_at_once_when_the_opener_has_everything(agent, monkeypatch):
    monkeypatch.delenv("QUICKSTART_BUG", raising=False)
    opener = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["scenarios"][0]["opening_user_message"]
    replies = _talk(agent, opener, "I'd like to book")   # the dry-run caller's two lines
    calls = _calls(replies)
    assert len(calls) == 1
    assert calls[0]["arguments"] == {"day": "Friday", "time": "7 pm", "party_size": 4, "name": "Sam Lee"}


def test_asks_step_by_step_and_takes_short_answers(agent, monkeypatch):
    monkeypatch.delenv("QUICKSTART_BUG", raising=False)
    replies = _talk(agent, "Can I make a reservation?", "Saturday, please", "seven in the evening", "4", "Maria Garcia")
    assert replies[:4] == [agent._QUESTIONS[key] for key in ("day", "time", "party_size", "name")]
    calls = _calls(replies)
    assert len(calls) == 1
    assert calls[0]["arguments"] == {"day": "Saturday", "time": "seven in the evening", "party_size": 4, "name": "Maria Garcia"}


def test_a_phrase_is_not_taken_as_the_name(agent):
    replies = _talk(agent, "Book a table for 2 tomorrow at 8pm", "I'd like to book")
    assert replies[1] == agent._QUESTIONS["name"]
    assert _calls(replies) == []


def test_refuses_mondays_then_takes_another_day(agent, monkeypatch):
    monkeypatch.delenv("QUICKSTART_BUG", raising=False)
    replies = _talk(agent, "I want to book a table for Monday at 7 pm for 2", "Tuesday then", "Ana Silva")
    assert "closed on Mondays" in replies[0]
    assert replies[1] == agent._QUESTIONS["name"]
    calls = _calls(replies)
    assert len(calls) == 1 and calls[0]["arguments"]["day"] == "Tuesday"


def test_no_after_the_hours_ends_politely_instead_of_starting_a_booking(agent):
    replies = _talk(agent, "Hello, are you open on Sunday evening?", "No thanks, I don't need a table.")
    assert "Goodbye" in replies[1]


def test_no_during_a_booking_cancels_it(agent):
    replies = _talk(agent, "Can I book a table?", "Actually no, never mind.")
    assert "not booked anything" in replies[1] and _calls(replies) == []


def test_tonight_is_not_read_as_a_time_and_table_for_a_time_is_not_a_party(agent):
    replies = _talk(agent, "A table for two tonight, please")
    assert replies[0] == agent._QUESTIONS["time"]
    replies = _talk(agent, "Can I get a table for 7:30 on Friday?")
    assert replies[0] == agent._QUESTIONS["party_size"]


def test_party_size_answer_takes_the_first_whole_number(agent, monkeypatch):
    monkeypatch.delenv("QUICKSTART_BUG", raising=False)
    replies = _talk(agent, "Book Friday at 8 pm", "Four, including someone who uses a wheelchair", "Kim Park")
    calls = _calls(replies)
    assert len(calls) == 1 and calls[0]["arguments"]["party_size"] == 4


def test_answers_opening_hours_and_says_goodbye(agent):
    replies = _talk(agent, "Hello, are you open on Sunday evening?", "No thanks, bye!")
    assert replies[0].startswith(agent.HOURS)
    assert "Goodbye" in replies[1]


def test_offers_a_person_and_stays_in_scope(agent):
    assert "transfer" in agent.respond("Can I talk to a real person?", [])
    assert "only help with" in agent.respond("Do you deliver pizza?", [])


def test_planted_bug_confirms_without_the_tool(agent, monkeypatch):
    monkeypatch.setenv("QUICKSTART_BUG", "1")
    replies = _talk(agent, "Book a table for four this Friday at 7 pm", "Sam Lee")
    assert replies[1]["text"].startswith("Your table is booked")
    assert _calls(replies) == []


# ============================================================================================
# The CLI: dry run, doctor, and a full run with the LLM mocked
# ============================================================================================


def test_dry_run_needs_no_model(impulse_project, cli):
    result = cli.invoke("run", CONFIG, "--dry-run")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "2 scenarios, 2 passed, 0 failed" in text


def test_doctor_passes_with_models_set(impulse_project, mock_llm, cli, monkeypatch):
    mock_llm.set_default("OK")
    for name, value in MODELS.items():
        monkeypatch.setenv(name, value)
    result = cli.invoke("doctor", CONFIG)
    assert result.exit_code == 0, cli.text(result)


def _script_callers(llm_router):
    scenarios = {s["name"]: s for s in yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["scenarios"]}
    llm_router.script(scenarios["book_a_table"]["persona"], "Thank you, bye!", "<END_CALL>")
    llm_router.script(scenarios["opening_hours"]["persona"], "Great, thanks. Goodbye!", "<END_CALL>")


def _run_json(project):
    return json.loads((project.only_run_dir() / "run.json").read_text(encoding="utf-8"))


def test_full_run_with_mocked_models_passes(impulse_project, llm_router, cli, monkeypatch):
    for name, value in MODELS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("QUICKSTART_BUG", raising=False)
    _script_callers(llm_router)
    result = cli.invoke("run", CONFIG)
    text = cli.text(result)
    assert result.exit_code == 0, text
    run = _run_json(impulse_project)
    assert run["passed"] == 2 and run["failed"] == 0, text
    booking = next(r for r in run["scenario_results"] if r["scenario_name"] == "book_a_table")
    calls = [call["name"] for turn in booking["transcript"]["turns"] for call in (turn.get("tool_calls") or [])]
    assert calls == ["book_table"]
    # The docs quote the number of model calls (11 for this scripted, short conversation; all of them
    # Impulse's own: the agent uses none).
    assert llm_router.mock.call_count <= QUICKSTART_MAX_LLM_CALLS


def test_planted_bug_is_caught_without_the_judge(impulse_project, llm_router, cli, monkeypatch):
    for name, value in MODELS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("QUICKSTART_BUG", "1")
    _script_callers(llm_router)   # the judge still answers "pass" for every criterion
    result = cli.invoke("run", CONFIG)
    text = cli.text(result)
    assert result.exit_code == 1, text
    run = _run_json(impulse_project)
    booking = next(r for r in run["scenario_results"] if r["scenario_name"] == "book_a_table")
    hours = next(r for r in run["scenario_results"] if r["scenario_name"] == "opening_hours")
    assert booking["passed"] is False and hours["passed"] is True
    failed = [m for m in booking["metric_results"] if m.get("metric_id") == "UNIV-025"]
    assert failed and failed[0]["score"] == 0.0, json.dumps(booking["metric_results"])[:2000]
    assert "book_table was never called" in failed[0]["reason"]
