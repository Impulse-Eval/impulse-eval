# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Dataset calls -> scenarios, replay with the "diverged" outcome, and impulse run integration
(Track A, step 3). The PII tests use a fake LLM that records every request."""

import asyncio
import json

import pytest
import yaml

RAW_PHONE = "415 555 0132"
RAW_EMAIL = "jane.doe@example.com"


def _call(call_id, outcome="failed", language="en-US", note=None):
    return {
        "call_id": call_id,
        "outcome": outcome,
        "failure_note": note or f"agent claimed the change without the tool; caller {RAW_PHONE}",
        "language": language,
        "turns": [
            {"speaker": "caller", "text": f"Hi, I need to move my delivery. My number is {RAW_PHONE}."},
            {"speaker": "agent", "text": "Sure, what date would you like?"},
            {"speaker": "caller", "text": f"Friday please, and email me at {RAW_EMAIL}"},
            {"speaker": "agent", "text": "Done, it is moved to Friday."},
            {"speaker": "caller", "text": "Great, thanks."},
        ],
    }


@pytest.fixture
def dataset(impulse_project):
    from impulse_evals.datasets.store import import_dataset

    path = impulse_project.root / "prod.jsonl"
    path.write_text(
        "\n".join(json.dumps(record) for record in [_call("c-1"), _call("c-2"), _call("c-3", outcome="passed")]) + "\n",
        encoding="utf-8",
    )
    import_dataset(path, "prod")
    return path


def _no_raw_pii(mock_llm):
    for index in range(mock_llm.call_count):
        text = mock_llm.text(index)
        for raw in (RAW_PHONE, RAW_EMAIL, "4155550132"):
            assert raw not in text, f"raw PII reached LLM call {index}"


# ---------------------------------------------------------------------------------------------
# Building scenarios
# ---------------------------------------------------------------------------------------------


def test_offline_resimulate_and_replay_scenarios(dataset):
    from impulse_evals.config import check_scenarios
    from impulse_evals.datasets.scenarios import BuildContext, build_replay_scenario, build_resimulate_scenario
    from impulse_evals.datasets.store import load_dataset

    record = load_dataset("prod").calls[0]
    context = BuildContext(dataset="prod")
    resim = build_resimulate_scenario(record, context)
    replay = build_replay_scenario(record, context)
    assert resim.name == "prod_prod_c_1" and replay.name == "prod_prod_c_1_replay"
    assert resim.source == "production" and resim.call_id == "c-1" and resim.replay is None
    assert resim.opening_user_message.endswith("My number is [PHONE_1].")
    assert "Friday please" in resim.persona
    assert replay.max_turns == 3 and [turn.speaker for turn in replay.replay] == ["caller", "agent", "caller", "agent", "caller"]
    assert resim.origin().mode == "resimulate" and replay.origin().mode == "replay"
    check_scenarios([resim, replay])


def test_missing_language_is_an_error(impulse_project):
    from impulse_evals.datasets.records import parse_record
    from impulse_evals.datasets.scenarios import BuildContext, MissingLanguage, build_resimulate_scenario

    record = parse_record({"call_id": "x", "turns": [{"speaker": "caller", "text": "hi"}]})
    with pytest.raises(MissingLanguage):
        build_resimulate_scenario(record, BuildContext(dataset="d"))
    assert build_resimulate_scenario(record, BuildContext(dataset="d", language="fr-FR")).language == "fr-FR"


def test_to_scenarios_offline_and_replay_files_load_under_scenarios(dataset, impulse_project, cli):
    result = cli.invoke("dataset", "to-scenarios", "prod", "--mode", "both", "--offline")
    assert result.exit_code == 0, cli.text(result)
    resim = impulse_project.root / "scenarios" / "production" / "prod.resimulate.yaml"
    replay = impulse_project.root / "scenarios" / "production" / "prod.replay.yaml"
    for path in (resim, replay):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert [item["call_id"] for item in data] == ["c-1", "c-2"]   # failed calls only
        assert all(item["source"] == "production" for item in data)
        assert RAW_PHONE not in path.read_text(encoding="utf-8")
    impulse_project.write_config(yaml.safe_load(resim.read_text(encoding="utf-8")) + yaml.safe_load(replay.read_text(encoding="utf-8")))
    cfg = impulse_project.load()
    assert len(cfg.scenarios) == 4


def test_to_scenarios_extraction_sends_no_raw_pii_and_grades_against_the_system_prompt(dataset, impulse_project, cli, mock_llm, monkeypatch):
    monkeypatch.setenv("IMPULSE_MODEL_PRIMARY", "ollama/test-primary")
    prompt_file = impulse_project.root / "agent_prompt.txt"
    prompt_file.write_text("You move deliveries. Always call update_order before confirming a change.", encoding="utf-8")
    answer = (
        "persona: An impatient caller who wants a delivery moved.\n"
        "opening_user_message: Hi, I need to move my delivery. My number is [PHONE_1].\n"
        "expected_outcome: The agent calls update_order before confirming (system prompt rule).\n"
        "key_terms: [Friday]\nmax_turns: 4\nfailure_turn: 4\nlanguage: de-DE\nassertions: [dpdp.x]\n"
    )
    mock_llm.queue(answer, "not: [valid", answer.replace("failure_turn: 4", "failure_turn: 99"))
    result = cli.invoke("dataset", "to-scenarios", "prod", "--system-prompt", prompt_file, "--yes")
    assert result.exit_code == 0, cli.text(result)
    _no_raw_pii(mock_llm)
    assert mock_llm.call_count == 3   # c-1, c-2 (invalid, then retried)
    first = mock_llm.messages(0)
    assert first[0]["role"] == "system"
    assert "Always call update_order before confirming" in mock_llm.text(0)
    assert mock_llm.calls[0]["kwargs"].get("temperature") == 0
    data = yaml.safe_load((impulse_project.root / "scenarios" / "production" / "prod.resimulate.yaml").read_text(encoding="utf-8"))
    assert data[0]["language"] == "en-US" and data[0]["assertions"] == []   # never taken from the model
    assert data[0]["failure_turn"] == 4 and data[0]["name"] == "prod_prod_c_1"
    assert "failure_turn" not in data[1]   # out of range -> dropped


def test_to_scenarios_model_failure_exits_1(dataset, impulse_project, cli, mock_llm, monkeypatch):
    monkeypatch.setenv("IMPULSE_MODEL_PRIMARY", "ollama/test-primary")
    mock_llm.queue_error(RuntimeError("connection refused"))
    result = cli.invoke("dataset", "to-scenarios", "prod", "--yes")
    assert result.exit_code == 1
    assert "extraction stopped" in cli.text(result)


def test_per_cluster_needs_clusters(dataset, cli):
    result = cli.invoke("dataset", "to-scenarios", "prod", "--per-cluster", "1", "--offline")
    assert result.exit_code == 2 and "impulse dataset cluster" in cli.text(result)


def test_generate_gets_dataset_tests_as_context(dataset, impulse_project, cli, mock_llm, monkeypatch):
    monkeypatch.setenv("IMPULSE_MODEL_PRIMARY", "ollama/test-primary")
    prompt_file = impulse_project.root / "agent_prompt.txt"
    prompt_file.write_text("You move deliveries.", encoding="utf-8")
    mock_llm.queue("- name: new_one\n  persona: a caller\n  opening_user_message: hi\n")
    result = cli.invoke(
        "generate", "--prompt", prompt_file, "--domain", "general", "--language", "en-US", "--count", "1",
        "--dataset", "prod", "--yes",
    )
    assert result.exit_code == 0, cli.text(result)
    text = mock_llm.text(0)
    assert "These tests already exist" in text and "production call c-1" in text and "production call c-3" not in text
    _no_raw_pii(mock_llm)


def test_generation_prompt_is_unchanged_without_datasets():
    from impulse_evals.generator import GENERATION_PROMPT_TEMPLATE, build_generation_prompt

    prompt = build_generation_prompt("P", domain="general", language="en", count=11, voice_mode=False)
    assert prompt.endswith("Output YAML only. No explanation. No preamble.")
    assert "already exist" not in prompt and GENERATION_PROMPT_TEMPLATE.splitlines()[0] in prompt


# ---------------------------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------------------------


class _Checker:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    async def check(self, history, new_reply, original_reply, next_caller):
        self.calls.append((new_reply, original_reply, next_caller))
        return self.answers.pop(0)


def _turns(*pairs):
    from impulse_evals.models import Turn

    return [Turn(speaker=speaker, text=text, timestamp_ms=0) for speaker, text in pairs]


def _replay_scenario():
    from impulse_evals.models import ReplayTurn, Scenario

    return Scenario(
        name="r", language="en", persona="p",
        replay=[
            ReplayTurn(speaker="caller", text="move my delivery"),
            ReplayTurn(speaker="agent", text="Sure, what date would you like?"),
            ReplayTurn(speaker="caller", text="Friday"),
        ],
    )


def test_replay_continues_without_llm_when_the_reply_matches():
    from impulse_evals.datasets.replay import ReplaySimulator

    scenario = _replay_scenario()
    checker = _Checker([])
    sim = ReplaySimulator(scenario, checker)
    assert asyncio.run(sim.user_turn(scenario, "", [])) == "move my delivery"
    turns = _turns(("user", "move my delivery"), ("agent", "Sure, what date would you like?"))
    assert asyncio.run(sim.user_turn(scenario, "", turns)) == "Friday"
    assert checker.calls == [] and sim.diverged is None
    assert asyncio.run(sim.user_turn(scenario, "", turns + _turns(("user", "Friday"), ("agent", "ok")))) is None


@pytest.mark.parametrize("answer", [(False, "fit check: no"), (False, "fit check: unsure"), (False, "fit check answer was not valid JSON")])
def test_replay_diverges_on_anything_but_yes(answer):
    from impulse_evals.datasets.replay import ReplaySimulator

    scenario = _replay_scenario()
    sim = ReplaySimulator(scenario, _Checker([answer]))
    turns = _turns(("user", "move my delivery"), ("agent", "I can only help with billing, sorry."))
    assert asyncio.run(sim.user_turn(scenario, "", turns)) is None
    assert sim.diverged.startswith("diverged before recorded caller turn 2 of 2")


def test_fit_checker_parses_strictly(mock_llm):
    from impulse_evals.datasets.llm import DatasetLLM
    from impulse_evals.datasets.replay import FitChecker

    checker = FitChecker(DatasetLLM("ollama/fast"))
    mock_llm.queue({"fits": "yes", "reason": "fine"}, {"fits": "maybe"}, "no json here", {"fits": "no", "reason": "off topic"})
    mock_llm.queue_error(RuntimeError("down"))
    results = [asyncio.run(checker.check([], "a", "b", f"caller {RAW_PHONE}")) for _ in range(5)]
    assert [fits for fits, _ in results] == [True, False, False, False, False]
    assert "unavailable" in results[4][1]
    _no_raw_pii(mock_llm)


# ---------------------------------------------------------------------------------------------
# impulse run with a datasets: entry
# ---------------------------------------------------------------------------------------------


def _dataset_config(impulse_project, mode="both", **extra):
    entry = {"name": "prod", "path": "prod.jsonl", "mode": mode, **extra}
    return impulse_project.write_config([impulse_project.scenario("generated_one")], datasets=[entry])


def test_dry_run_counts_dataset_scenarios_and_estimates_llm_calls(dataset, impulse_project, cli):
    config = _dataset_config(impulse_project)
    result = cli.invoke("run", config, "--dry-run")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "Dataset scenarios: 4 (prod: 2 re-simulate, 2 replay)." in text
    assert "A real run makes up to about" in text
    run = impulse_project.read_run()
    names = [result.scenario_name for result in run.scenario_results]
    assert names == ["generated_one", "prod_prod_c_1", "prod_prod_c_2", "prod_prod_c_1_replay", "prod_prod_c_2_replay"]
    origins = [result.origin for result in run.scenario_results]
    assert origins[0] is None and origins[1].call_id == "c-1" and origins[3].mode == "replay"
    report = (impulse_project.only_run_dir() / "report.html").read_text(encoding="utf-8")
    assert "Production-derived tests" in report and "production (replay)" in report


def test_dry_run_estimate_counts_repeats(dataset, impulse_project, cli):
    """Merge 1 (Track A x Track C): --repeat N multiplies the dataset LLM-call estimate."""
    import re

    config = _dataset_config(impulse_project)
    once = cli.text(cli.invoke("run", config, "--dry-run"))
    thrice = cli.text(cli.invoke("run", config, "--dry-run", "--repeat", "3"))
    estimate = re.compile(r"up to about (\d+) LLM calls")
    assert int(estimate.search(thrice).group(1)) == 3 * int(estimate.search(once).group(1))
    assert "each run 3 times (--repeat)" in thrice


def test_sample_limits_dataset_calls(dataset, impulse_project, cli):
    config = _dataset_config(impulse_project, mode="replay")
    result = cli.invoke("run", config, "--dry-run", "--sample", "1")
    assert "Dataset scenarios: 1 (prod: 0 re-simulate, 1 replay)." in cli.text(result)


def test_missing_dataset_file_is_a_config_error(impulse_project, cli):
    config = _dataset_config(impulse_project)
    result = cli.invoke("run", config, "--dry-run")
    assert result.exit_code == 2 and "file not found" in cli.text(result)


def test_reviewed_scenarios_file_wins(dataset, impulse_project, cli):
    assert cli.invoke("dataset", "to-scenarios", "prod", "--offline").exit_code == 0
    path = impulse_project.root / "scenarios" / "production" / "prod.resimulate.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data[0]["persona"] = "Edited by a reviewer"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    config = _dataset_config(impulse_project, mode="resimulate")
    from impulse_evals.config import load_config
    from impulse_evals.datasets.scenarios import expand_datasets

    expansion = expand_datasets(load_config(config))
    assert expansion.scenarios[0].persona == "Edited by a reviewer"
    assert not any("without the extraction step" in warning for warning in expansion.warnings)


def test_no_redact_dataset_is_flagged_in_the_report(dataset, impulse_project, cli):
    config = _dataset_config(impulse_project, mode="replay", redact=False)
    result = cli.invoke("run", config, "--dry-run")
    assert result.exit_code == 0
    assert any("Redaction is OFF for dataset prod" in warning for warning in impulse_project.read_run().warnings)


def _fit_responder(router, fits):
    def respond(call):
        texts = router.contents(call)
        if any("recorded caller line still fits" in text for text in texts):
            return json.dumps({"fits": fits, "reason": "test"})
        return router._respond(call)

    return respond


def test_diverged_replay_is_never_a_failure(dataset, impulse_project, llm_router, fake_adapter, run_builder):
    from impulse_evals import runner
    from impulse_evals.cli import fail_on_reasons
    from impulse_evals.compare import compare_runs
    from impulse_evals.config import load_config
    from impulse_evals.datasets.scenarios import expand_datasets
    from impulse_evals.reporter import render_html
    from impulse_evals.testing import assert_no_critical

    config = load_config(_dataset_config(impulse_project, mode="replay"))
    config.scenarios = expand_datasets(config).scenarios
    llm_router.mock.responder = _fit_responder(llm_router, "no")
    run = asyncio.run(runner.run(config, adapter_factory=fake_adapter))
    _no_raw_pii(llm_router.mock)
    assert run.total_scenarios == 2 and run.diverged == 2 and run.passed == 0 and run.failed == 0
    assert run.overall_pass_rate == 0.0 and run.cohorts == []
    for result in run.scenario_results:
        assert result.diverged.startswith("diverged before recorded caller turn 2 of 3")
        assert result.assertion_results == [] and result.metric_results == [] and result.error is None
    # Only the first recorded caller line was sent before the replay stopped.
    assert [text for text, _audio in fake_adapter.sends("prod_prod_c_1_replay")] == [
        "Hi, I need to move my delivery. My number is [PHONE_1]."
    ]
    for level in ("critical", "high", "any"):
        assert fail_on_reasons(run, level) == []
    assert_no_critical(run)
    html = render_html(run)
    assert "DIVERGED" in html and "never counted as a failure" in html

    passing = run_builder.run([run_builder.scenario_result(result.scenario_name) for result in run.scenario_results])
    compare = compare_runs(passing, run)
    assert compare.regressions == [] and compare.critical_regressions == [] and compare.high_regressions == []
    assert compare.diverged_scenarios == ["prod_prod_c_1_replay", "prod_prod_c_2_replay"]


def test_replay_that_fits_is_evaluated_normally(dataset, impulse_project, llm_router, fake_adapter):
    from impulse_evals import runner
    from impulse_evals.config import load_config
    from impulse_evals.datasets.scenarios import expand_datasets

    config = load_config(_dataset_config(impulse_project, mode="replay"))
    config.scenarios = expand_datasets(config).scenarios
    llm_router.mock.responder = _fit_responder(llm_router, "yes")
    run = asyncio.run(runner.run(config, adapter_factory=fake_adapter))
    assert run.diverged == 0 and run.passed + run.failed == 2
    assert len(fake_adapter.sends("prod_prod_c_1_replay")) == 3
    assert all(result.metric_results for result in run.scenario_results)
    _no_raw_pii(llm_router.mock)
