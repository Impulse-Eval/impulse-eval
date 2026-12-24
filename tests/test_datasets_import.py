# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""impulse dataset import / list / show / remove, the readers, and local redaction (Track A, step 3)."""

import json

import pytest

RAW_PHONE = "415 555 0132"
RAW_EMAIL = "jane.doe@example.com"
RAW_CARD = "4111 1111 1111 1111"


def _call(call_id, outcome="failed", note="agent confirmed refund without calling the tool", language="en-US", **extra):
    data = {
        "call_id": call_id,
        "outcome": outcome,
        "failure_note": note,
        "language": language,
        "turns": [
            {"speaker": "caller", "text": f"I want to change my delivery date, call me on {RAW_PHONE}", "start_ms": 0, "end_ms": 2100},
            {"speaker": "agent", "text": "Sure, done!", "start_ms": 2400, "end_ms": 3200,
             "tool_calls": [{"name": "update_order", "arguments": {"email": RAW_EMAIL}, "result": None, "success": False}]},
            {"speaker": "caller", "text": f"my card is {RAW_CARD} and email {RAW_EMAIL}"},
        ],
    }
    data.update(extra)
    return data


def _write_jsonl(path, records, bad_lines=()):
    lines = [json.dumps(record) for record in records]
    for index, text in bad_lines:
        lines.insert(index, text)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------------------------


def test_jsonl_bad_lines_are_reported_with_line_numbers_and_skipped(tmp_path):
    from impulse_evals.datasets.formats import read_dataset

    path = _write_jsonl(
        tmp_path / "calls.jsonl",
        [_call("c-1"), _call("c-2", outcome="passed"), {"call_id": "c-3", "turns": []}],
        bad_lines=[(1, "{not json"), (3, json.dumps({"turns": [{"speaker": "caller", "text": "secret 4155550132"}]}))],
    )
    parsed = read_dataset(path)
    assert [record.call_id for record in parsed.records] == ["c-1", "c-2"]
    assert parsed.seen == 5 and parsed.skipped == 3
    text = "\n".join(parsed.problems)
    assert "line 2: invalid JSON" in text
    assert "line 4: call_id: field required" in text
    assert "line 5: turns" in text
    assert "4155550132" not in text   # values are never shown


def test_minimal_record_and_speaker_aliases(tmp_path):
    from impulse_evals.datasets.formats import read_dataset

    path = _write_jsonl(tmp_path / "x.jsonl", [{"call_id": 7, "turns": [{"speaker": "user", "text": "hi"}, {"speaker": "assistant", "text": "hello"}]}])
    record = read_dataset(path).records[0]
    assert record.call_id == "7" and record.outcome == "unknown"
    assert [turn.speaker for turn in record.turns] == ["caller", "agent"]


def test_unknown_call_fields_go_to_metadata(tmp_path):
    from impulse_evals.datasets.formats import read_dataset

    path = _write_jsonl(tmp_path / "x.jsonl", [_call("c-1", direction="outbound", agent_version="v3")])
    assert read_dataset(path).records[0].metadata == {"direction": "outbound", "agent_version": "v3"}


def test_csv_rows_are_grouped_and_ordered(tmp_path):
    from impulse_evals.datasets.formats import read_dataset

    path = tmp_path / "calls.csv"
    path.write_text(
        "call_id,turn_index,speaker,text,start_ms,end_ms,outcome,failure_note,language\n"
        "a,1,agent,\"Sure, done!\",2400,3200,,,\n"
        "a,0,caller,I want to change my date,0,2100,failed,claimed without tool,en-GB\n"
        "b,0,caller,hello,,,passed,,en-US\n"
        "c,0,caller,bad row,abc,,,,\n"
        "c,1,agent,ok,,,,,\n",
        encoding="utf-8",
    )
    parsed = read_dataset(path)
    calls = {record.call_id: record for record in parsed.records}
    assert set(calls) == {"a", "b"}
    assert [turn.speaker for turn in calls["a"].turns] == ["caller", "agent"]
    assert calls["a"].outcome == "failed" and calls["a"].language == "en-GB"
    assert calls["a"].failure_note == "claimed without tool"
    assert any("line 5: start_ms: must be a whole number" in problem for problem in parsed.problems)


def test_csv_without_required_columns_is_a_file_error(tmp_path):
    from impulse_evals.datasets.formats import DatasetFileError, read_dataset

    path = tmp_path / "calls.csv"
    path.write_text("id,who,what\n1,caller,hi\n", encoding="utf-8")
    with pytest.raises(DatasetFileError, match="missing CSV column"):
        read_dataset(path)


def test_livekit_chat_history_and_session_report(tmp_path):
    from impulse_evals.datasets.formats import detect_format, read_dataset

    history = {
        "items": [
            {"id": "item_1", "type": "message", "role": "system", "content": ["You are a bot"]},
            {"id": "item_2", "type": "message", "role": "user", "content": ["Change my order"], "interrupted": False,
             "metrics": {"started_speaking_at": 100.0, "stopped_speaking_at": 101.5}},
            {"id": "item_3", "type": "function_call", "call_id": "fc1", "name": "update_order", "arguments": "{\"id\": 4}"},
            {"id": "item_4", "type": "function_call_output", "call_id": "fc1", "name": "update_order", "output": "ok", "is_error": False},
            {"id": "item_5", "type": "message", "role": "assistant", "content": ["Done."],
             "metrics": {"started_speaking_at": 102.0, "stopped_speaking_at": 102.8}},
        ]
    }
    (tmp_path / "room-a.json").write_text(json.dumps(history), encoding="utf-8")
    (tmp_path / "report.json").write_text(
        json.dumps({"job_id": "job-9", "room_id": "RM_9", "room": "support", "chat_history": history, "timestamp": 1.0}),
        encoding="utf-8",
    )
    assert detect_format(tmp_path / "room-a.json") == "livekit"
    parsed = read_dataset(tmp_path)
    calls = {record.call_id: record for record in parsed.records}
    assert set(calls) == {"room-a", "RM_9"}
    record = calls["room-a"]
    assert [(turn.speaker, turn.text) for turn in record.turns] == [("caller", "Change my order"), ("agent", "Done.")]
    assert record.turns[0].start_ms == 0 and record.turns[1].start_ms == 2000 and record.turns[1].end_ms == 2800
    call = record.turns[1].tool_calls[0]
    assert call.name == "update_order" and call.arguments == {"id": 4} and call.result == "ok" and call.success is True


def test_pipecat_context_messages_and_transcript_log(tmp_path):
    from impulse_evals.datasets.formats import read_dataset

    messages = [
        {"role": "system", "content": "You are a bot"},
        {"role": "user", "content": "Where is my parcel?", "timestamp": "2026-12-01T10:00:00Z"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "track", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t1", "content": "in transit"},
        {"role": "assistant", "content": [{"type": "text", "text": "It is in transit."}], "timestamp": "2026-12-01T10:00:03Z"},
    ]
    (tmp_path / "call-1.json").write_text(json.dumps({"messages": messages}), encoding="utf-8")
    (tmp_path / "call-2.log").write_text(
        "2026-12-01 10:00:00 | INFO | Transcript: [2026-12-01T10:00:00Z] user: hello there\n"
        "2026-12-01 10:00:01 | DEBUG | something else\n"
        "2026-12-01 10:00:02 | INFO | Transcript: [2026-12-01T10:00:02Z] assistant: hi, how can I help?\n",
        encoding="utf-8",
    )
    parsed = read_dataset(tmp_path, "pipecat")
    calls = {record.call_id: record for record in parsed.records}
    assert set(calls) == {"call-1", "call-2"}
    one = calls["call-1"]
    assert [turn.speaker for turn in one.turns] == ["caller", "agent", "agent"]
    assert one.turns[1].tool_calls[0].name == "track" and one.turns[1].tool_calls[0].result == "in transit"
    assert one.turns[2].text == "It is in transit." and one.turns[2].start_ms == 3000
    assert [turn.text for turn in calls["call-2"].turns] == ["hello there", "hi, how can I help?"]


def test_validate_dataset_file_never_raises(tmp_path):
    from impulse_evals.datasets.formats import validate_dataset_file

    missing = validate_dataset_file(tmp_path / "nope.jsonl")
    assert not missing.ok and "file not found" in missing.error
    path = _write_jsonl(tmp_path / "x.jsonl", [_call("c-1")], bad_lines=[(1, "{")])
    report = validate_dataset_file(path)
    assert report.ok and report.calls == 1 and report.skipped == 1 and report.problems


# ---------------------------------------------------------------------------------------------
# Store and redaction
# ---------------------------------------------------------------------------------------------


def test_import_stores_only_the_redacted_copy(impulse_project):
    from impulse_evals.datasets.store import import_dataset, load_dataset

    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("c-1"), _call("c-2", outcome="unknown")])
    summary = import_dataset(source, "prod")
    stored = (impulse_project.root / ".impulse" / "datasets" / "prod" / "calls.jsonl").read_text(encoding="utf-8")
    manifest = (impulse_project.root / ".impulse" / "datasets" / "prod" / "manifest.json").read_text(encoding="utf-8")
    for raw in (RAW_PHONE, RAW_EMAIL, RAW_CARD, "4155550132"):
        assert raw not in stored and raw not in manifest
    assert "[PHONE_1]" in stored and "[EMAIL_1]" in stored and "[CARD_1]" in stored
    assert summary.manifest.redacted is True
    assert summary.manifest.redaction_counts == {"CARD": 2, "EMAIL": 4, "PHONE": 2}
    assert summary.manifest.outcomes == {"failed": 1, "passed": 0, "unknown": 1}
    dataset = load_dataset("prod")
    # The same email in the tool arguments and in the caller text gets the same placeholder.
    record = dataset.calls[0]
    assert record.turns[1].tool_calls[0].arguments == {"email": "[EMAIL_1]"}
    assert record.turns[2].text == "my card is [CARD_1] and email [EMAIL_1]"


def test_datasets_folder_is_git_ignored(impulse_project):
    from impulse_evals.datasets.store import import_dataset

    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("c-1")])
    import_dataset(source, "prod")
    assert (impulse_project.root / ".impulse" / ".gitignore").read_text(encoding="utf-8") == "*\n"
    assert (impulse_project.root / ".impulse" / "datasets" / ".gitignore").read_text(encoding="utf-8") == "*\n"


def test_call_ids_holding_personal_data_are_replaced(impulse_project):
    from impulse_evals.datasets.store import import_dataset, load_dataset

    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("+1 415 555 0132"), _call("c-2")])
    summary = import_dataset(source, "prod")
    ids = [record.call_id for record in load_dataset("prod").calls]
    assert ids[0].startswith("call-") and ids[1] == "c-2"
    assert summary.manifest.call_ids_rewritten == 1


def test_no_redact_keeps_text_but_never_keys(impulse_project, monkeypatch):
    from impulse_evals.datasets.store import import_dataset, load_dataset

    secret = "sk-test-abcdefghijklmnop"
    record = _call("c-1")
    record["turns"][0]["text"] += f" key {secret}"
    source = _write_jsonl(impulse_project.root / "prod.jsonl", [record])
    summary = import_dataset(source, "prod", redact=False, secret_redact=lambda text: text.replace(secret, "[REDACTED]"))
    stored = load_dataset("prod").calls[0].turns[0].text
    assert RAW_PHONE in stored and secret not in stored and "[REDACTED]" in stored
    assert summary.manifest.redacted is False
    assert any("Redaction is OFF" in line for line in summary.lines())


def test_unicode_line_separators_survive_a_round_trip(impulse_project):
    from impulse_evals.datasets.store import import_dataset, load_dataset

    record = _call("c-1")
    record["turns"][2]["text"] = "line separator and \u0085 next line"
    source = _write_jsonl(impulse_project.root / "prod.jsonl", [record])
    import_dataset(source, "prod")
    assert " " in load_dataset("prod").calls[0].turns[2].text


def test_file_names_with_personal_data_are_redacted_in_the_manifest(impulse_project):
    from impulse_evals.datasets.store import import_dataset

    folder = impulse_project.root / "calls"
    folder.mkdir()
    (folder / "4155550132.json").write_text("{not json", encoding="utf-8")
    _write_jsonl(folder / "good.jsonl", [_call("c-1")])
    summary = import_dataset(folder, "prod")
    text = json.dumps(summary.manifest.model_dump())
    assert "4155550132" not in text and "[PHONE_1]" in text


def test_call_id_pseudonyms_are_keyed(impulse_project):
    import hashlib

    from impulse_evals.datasets.store import import_dataset, load_dataset

    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("4155550132")])
    import_dataset(source, "prod")
    call_id = load_dataset("prod").calls[0].call_id
    assert call_id != "call-" + hashlib.sha256(b"4155550132").hexdigest()[:12]
    assert (impulse_project.root / ".impulse" / "datasets" / ".pseudonym-key").is_file()
    import_dataset(source, "prod")
    assert load_dataset("prod").calls[0].call_id == call_id   # stable across imports


def test_bad_numbers_in_csv_and_platform_files_skip_the_record(tmp_path):
    from impulse_evals.datasets.formats import read_dataset

    path = tmp_path / "calls.csv"
    path.write_text("call_id,speaker,text,start_ms\na,caller,hi,1e400\nb,caller,hi,inf\nc,caller,hi,5\n", encoding="utf-8")
    assert [record.call_id for record in read_dataset(path).records] == ["c"]
    lk = tmp_path / "lk.json"
    lk.write_text('{"items": [{"type": "message", "role": "user", "content": ["hi"], "metrics": {"started_speaking_at": NaN}}]}', encoding="utf-8")
    assert read_dataset(lk).records[0].turns[0].start_ms is None


def test_importing_the_dataset_cli_module_first_works():
    import subprocess
    import sys

    code = "import impulse_evals.cli_datasets, impulse_evals.cli_scenario_packs; from impulse_evals.cli import app"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0


def test_invalid_names_are_refused(impulse_project):
    from impulse_evals.datasets.store import DatasetError, validate_name

    for name in ("../x", "con", "a b", "", "-x", "prod."):
        with pytest.raises(DatasetError):
            validate_name(name)
    assert validate_name("prod-dec.v2_1") == "prod-dec.v2_1"


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------


def test_cli_import_list_show_remove(impulse_project, cli):
    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("c-1"), _call("c-2", outcome="passed", language="es-MX")], bad_lines=[(2, "oops")])
    result = cli.invoke("dataset", "import", source, "--name", "prod")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "Imported dataset prod: 2 calls (1 failed, 1 passed, 0 unknown), 1 skipped." in text
    assert "Languages: en-US 1, es-MX 1." in text
    assert "Redaction (local, before storing): CARD 2, EMAIL 4, PHONE 2." in text
    assert "line 3: invalid JSON" in text
    assert RAW_PHONE not in text

    listed = cli.text(cli.invoke("dataset", "list"))
    assert "prod" in listed and "2 calls (1 failed, 1 passed, 0 unknown)" in listed and "redacted" in listed

    shown = cli.invoke("dataset", "show", "prod")
    assert shown.exit_code == 0
    assert "redaction: on" in cli.text(shown)

    removed = cli.invoke("dataset", "remove", "prod", "--yes")
    assert removed.exit_code == 0
    assert not (impulse_project.root / ".impulse" / "datasets" / "prod").exists()
    assert source.is_file()


def test_cli_no_redact_prints_a_warning(impulse_project, cli):
    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("c-1")])
    result = cli.invoke("dataset", "import", source, "--name", "raw", "--no-redact")
    assert result.exit_code == 0
    assert "Warning: Redaction is OFF for dataset raw" in cli.text(result)
    assert "redaction: OFF" in cli.text(cli.invoke("dataset", "show", "raw"))


def test_cli_errors_exit_2(impulse_project, cli):
    assert cli.invoke("dataset", "import", "missing.jsonl", "--name", "x").exit_code == 2
    assert cli.invoke("dataset", "show", "nothing").exit_code == 2
    assert cli.invoke("dataset", "import", "missing.jsonl", "--name", "x", "--format", "xml").exit_code == 2
    empty = _write_jsonl(impulse_project.root / "bad.jsonl", [{"call_id": "a", "turns": []}])
    result = cli.invoke("dataset", "import", empty, "--name", "bad")
    assert result.exit_code == 2 and "no valid call" in cli.text(result)


def test_cli_remove_without_yes_and_without_terminal_refuses(impulse_project, cli):
    source = _write_jsonl(impulse_project.root / "prod.jsonl", [_call("c-1")])
    cli.invoke("dataset", "import", source, "--name", "prod")
    result = cli.invoke("dataset", "remove", "prod")
    assert result.exit_code == 2
    assert (impulse_project.root / ".impulse" / "datasets" / "prod").is_dir()
