# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""impulse dataset triage / label / cluster, and the call-answer classifier hook (Track A, steps 15, 17)."""

import asyncio
import json

import pytest

RAW_PHONE = "415 555 0132"


def _call(call_id, outcome="unknown", note=None, text="Please move my delivery to Friday"):
    return {
        "call_id": call_id,
        "outcome": outcome,
        "failure_note": note,
        "language": "en-US",
        "turns": [
            {"speaker": "caller", "text": f"{text}. My number is {RAW_PHONE}."},
            {"speaker": "agent", "text": "Done, it is moved."},
        ],
    }


@pytest.fixture
def project(impulse_project, monkeypatch):
    from impulse_evals.datasets.store import import_dataset

    monkeypatch.setenv("IMPULSE_MODEL_PRIMARY", "ollama/test-primary")
    records = [
        _call("u-1"), _call("u-2"), _call("u-3"),
        _call("f-1", "failed", "agent claimed the change without calling the tool"),
        _call("f-2", "failed", "agent claimed the refund without calling the tool"),
        _call("f-3", "failed", "agent could not handle a date change request"),
        _call("p-1", "passed"),
    ]
    path = impulse_project.root / "prod.jsonl"
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    import_dataset(path, "prod")
    prompt = impulse_project.root / "agent_prompt.txt"
    prompt.write_text("You move deliveries. Always call update_order before confirming a change.", encoding="utf-8")
    impulse_project.prompt = prompt
    return impulse_project


def _no_raw_pii(mock_llm):
    for index in range(mock_llm.call_count):
        assert RAW_PHONE not in mock_llm.text(index) and "4155550132" not in mock_llm.text(index)


def _triage_file(project):
    return json.loads((project.root / ".impulse" / "datasets" / "prod" / "triage.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------
# interpret_answer: uncertain or malformed -> needs review, never a verdict
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "suggestion"),
    [
        ({"suggestion": "suspected_failure", "confidence": 0.9, "evidence": [{"turn": 2, "rule": "call update_order first"}]}, "suspected_failure"),
        ({"suggestion": "no_failure_found", "confidence": 0.8}, "looks_ok"),
        ({"suggestion": "suspected_failure", "confidence": 0.9, "evidence": []}, "needs_review"),
        ({"suggestion": "suspected_failure", "confidence": 0.9, "evidence": [{"turn": 9, "rule": "x"}]}, "needs_review"),
        ({"suggestion": "suspected_failure", "confidence": 0.4, "evidence": [{"turn": 2, "rule": "x"}]}, "needs_review"),
        ({"suggestion": "unsure", "confidence": 0.9}, "needs_review"),
        ({"suggestion": "fail", "confidence": 0.9}, "needs_review"),
        ({"suggestion": "no_failure_found"}, "needs_review"),
        ({"suggestion": "no_failure_found", "confidence": "high"}, "needs_review"),
        ({"suggestion": "no_failure_found", "confidence": 7}, "needs_review"),
        ("I think it failed", "needs_review"),
        (None, "needs_review"),
        ('{"suggestion": "no_failure_found", "confidence": 0.9} {"suggestion": "suspected_failure", "confidence": 0.9}', "needs_review"),
    ],
)
def test_interpret_answer(answer, suggestion):
    from impulse_evals.datasets.triage import interpret_answer

    text = json.dumps(answer) if isinstance(answer, dict) else answer
    assert interpret_answer("c", text, 2, 0.6).suggestion == suggestion


# ---------------------------------------------------------------------------------------------
# triage CLI
# ---------------------------------------------------------------------------------------------


def test_triage_suggests_and_never_labels(project, cli, mock_llm):
    mock_llm.queue(
        {"suggestion": "suspected_failure", "confidence": 0.92, "evidence": [{"turn": 2, "rule": "call update_order before confirming", "detail": "confirmed without a tool"}], "summary": "s"},
        {"suggestion": "no_failure_found", "confidence": 0.85, "summary": "ok"},
        "garbage",
    )
    result = cli.invoke("dataset", "triage", "prod", "--system-prompt", project.prompt, "--yes")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "Triage: 3 calls, 3 judge calls to ollama/test-primary" in text
    assert "1 suspected failures, 1 look fine, 1 need review" in text
    assert "SUSPECTED u-1 confidence 0.92 turn 2: call update_order before confirming" in text
    assert mock_llm.call_count == 3
    assert "Always call update_order before confirming" in mock_llm.text(0)   # the system prompt is the rubric
    _no_raw_pii(mock_llm)
    suggestions = {item["call_id"]: item["suggestion"] for item in _triage_file(project)["results"]}
    assert suggestions == {"u-1": "suspected_failure", "u-2": "looks_ok", "u-3": "needs_review"}
    assert not (project.root / ".impulse" / "datasets" / "prod" / "labels.json").exists()

    accepted = cli.invoke("dataset", "label", "prod", "--accept-above", "0.9")
    assert accepted.exit_code == 0 and "Accepted 1 suspected failures as failed" in cli.text(accepted)
    labels = json.loads((project.root / ".impulse" / "datasets" / "prod" / "labels.json").read_text(encoding="utf-8"))
    assert labels["u-1"]["label"] == "failed" and labels["u-1"]["source"] == "triage-accepted"
    assert "u-2" not in labels and "u-3" not in labels

    manual = cli.invoke("dataset", "label", "prod", "u-3", "passed")
    assert manual.exit_code == 0
    shown = cli.text(cli.invoke("dataset", "show", "prod"))
    assert "4 failed, 2 passed, 1 unknown" in shown and "triage suggestions (not labels)" in shown


def test_triage_requires_a_system_prompt_and_asks_nothing_without_unknown_calls(project, cli, mock_llm):
    result = cli.invoke("dataset", "triage", "prod", "--yes")
    assert result.exit_code == 2 and "system prompt" in cli.text(result)
    assert mock_llm.call_count == 0


def test_triage_sample_and_failed_call_gives_needs_review(project, cli, mock_llm):
    mock_llm.queue_error(RuntimeError("rate limited"))
    result = cli.invoke("dataset", "triage", "prod", "--system-prompt", project.prompt, "--sample", "1", "--yes")
    assert result.exit_code == 0
    results = _triage_file(project)["results"]
    assert len(results) == 1 and results[0]["suggestion"] == "needs_review" and "failed" in results[0]["review_reason"]


def test_label_errors(project, cli):
    assert cli.invoke("dataset", "label", "prod", "nope", "failed").exit_code == 2
    assert cli.invoke("dataset", "label", "prod", "u-1", "maybe").exit_code == 2
    assert cli.invoke("dataset", "label", "prod", "--accept-above", "0.5").exit_code == 2   # no triage yet


# ---------------------------------------------------------------------------------------------
# Call-answer classifier hook
# ---------------------------------------------------------------------------------------------


class _FakeClassifier:
    name = "fake-detector"

    def __init__(self, answers):
        self.answers = answers

    async def classify(self, call):
        from impulse_evals.datasets.call_answer import CallAnswer

        value = self.answers.get(call.call_id)
        if isinstance(value, Exception):
            raise value
        return value or CallAnswer("human", 0.99)


def test_classifier_excludes_non_human_calls_from_agent_failures(project, mock_llm):
    from impulse_evals.datasets.call_answer import CallAnswer, CallAnswerClassifier
    from impulse_evals.datasets.llm import DatasetLLM
    from impulse_evals.datasets.store import load_dataset
    from impulse_evals.datasets.triage import triage_calls, unlabelled_calls

    classifier = _FakeClassifier({
        "u-1": CallAnswer("voicemail", 0.95, "greeting detected"),
        "u-2": CallAnswer("ivr", 0.5),                    # below the threshold: judged as usual
        "u-3": RuntimeError("detector down"),             # unavailable: judged as usual, never excluded
    })
    assert isinstance(classifier, CallAnswerClassifier)
    mock_llm.queue({"suggestion": "no_failure_found", "confidence": 0.9}, {"suggestion": "no_failure_found", "confidence": 0.9})
    records = unlabelled_calls(load_dataset("prod"))
    results = asyncio.run(triage_calls(records, llm=DatasetLLM("ollama/x"), system_prompt="P", classifier=classifier))
    assert [result.suggestion for result in results] == ["not_agent_failure", "looks_ok", "looks_ok"]
    assert mock_llm.call_count == 2
    assert results[2].call_answer["detail"].startswith("detector unavailable")


def test_configured_classifier_is_used_by_the_cli_and_cluster_skips_excluded_calls(project, cli, mock_llm):
    from impulse_evals.datasets.call_answer import CallAnswer, configure_call_answer_classifier

    configure_call_answer_classifier(_FakeClassifier({"u-1": CallAnswer("no_answer", 1.0)}))
    try:
        mock_llm.set_default({"suggestion": "suspected_failure", "confidence": 0.9, "evidence": [{"turn": 2, "rule": "r"}]})
        result = cli.invoke("dataset", "triage", "prod", "--system-prompt", project.prompt, "--yes")
    finally:
        configure_call_answer_classifier(None)
    assert "1 did not reach a person" in cli.text(result)
    assert cli.invoke("dataset", "label", "prod", "u-1", "failed").exit_code == 0   # even a user label is overridden for clustering
    from impulse_evals.datasets.cluster import clusterable_calls
    from impulse_evals.datasets.store import load_dataset, read_json_file

    dataset = load_dataset("prod")
    ids = [record.call_id for record in clusterable_calls(dataset, read_json_file(dataset.folder / "triage.json", {}))]
    assert "u-1" not in ids and ids == ["f-1", "f-2", "f-3"]


# ---------------------------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------------------------


def test_cluster_with_llm_and_per_cluster_scenarios(project, cli, mock_llm):
    mock_llm.queue(
        "not json",
        {"clusters": [
            {"name": "Claims actions without calling the tool", "description": "d", "call_ids": ["f-1", "f-2", "zzz"]},
            {"name": "Duplicate", "call_ids": ["f-1"]},
        ]},
    )
    result = cli.invoke("dataset", "cluster", "prod", "--yes")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "2 failure clusters for 3 failed calls" in text
    assert "2 Claims actions without calling the tool (e.g. f-1, f-2)" in text
    assert "1 Unclustered (e.g. f-3)" in text
    assert mock_llm.call_count == 2
    _no_raw_pii(mock_llm)
    shown = cli.text(cli.invoke("dataset", "show", "prod"))
    assert "Claims actions without calling the tool: 2 calls" in shown

    made = cli.invoke("dataset", "to-scenarios", "prod", "--per-cluster", "1", "--offline")
    assert made.exit_code == 0, cli.text(made)
    import yaml

    data = yaml.safe_load((project.root / "scenarios" / "production" / "prod.resimulate.yaml").read_text(encoding="utf-8"))
    assert [(item["call_id"], item["cluster"]) for item in data] == [
        ("f-1", "Claims actions without calling the tool"),
        ("f-3", "Unclustered"),
    ]


def test_cluster_invalid_twice_exits_1_and_writes_nothing(project, cli, mock_llm):
    mock_llm.queue("no", '{"clusters": "nope"}')
    result = cli.invoke("dataset", "cluster", "prod", "--yes")
    assert result.exit_code == 1 and "nothing written" in cli.text(result)
    assert not (project.root / ".impulse" / "datasets" / "prod" / "clusters.json").exists()


def test_cluster_by_keywords_offline(project, cli, mock_llm):
    result = cli.invoke("dataset", "cluster", "prod", "--method", "keywords")
    assert result.exit_code == 0 and mock_llm.call_count == 0
    data = json.loads((project.root / ".impulse" / "datasets" / "prod" / "clusters.json").read_text(encoding="utf-8"))
    groups = sorted(sorted(cluster["call_ids"]) for cluster in data["clusters"])
    assert groups == [["f-1", "f-2"], ["f-3"]]


def test_clusters_show_in_the_run_report(project, cli, mock_llm):
    assert cli.invoke("dataset", "cluster", "prod", "--method", "keywords").exit_code == 0
    config = project.write_config([project.scenario("generated_one")], datasets=[{"name": "prod", "path": "prod.jsonl", "mode": "replay"}])
    result = cli.invoke("run", config, "--dry-run")
    assert result.exit_code == 0, cli.text(result)
    report = (project.only_run_dir() / "report.html").read_text(encoding="utf-8")
    assert "Failure clusters" in report and "failure cluster" in report
