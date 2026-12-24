# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track S, Step 7 (easier setup): the setup checks ``impulse doctor`` adds (``impulse_evals/doctor_checks.py``)
and the plain-language fix printed for each row.

* Every FAIL row gets a fix line, printed after the summary line ("How to fix:"), so the table rows stay
  one line each (other doctor tests parse them).
* Keys that are set but cannot work as pasted (quotes, line breaks, placeholders) are FAIL rows that
  never show the value.
* Dataset files go through Track A's ``validate_dataset_file``: FAIL with its error, INFO with the first
  problems (line numbers and field names; never the record's values).
* Audio tools (pydub, ffmpeg) are INFO only; the LiveKit server gets a TCP connect (patched here).
No network: models are ``mock_llm``; the TCP connect is replaced.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from impulse_evals import doctor_checks
from impulse_evals.doctor_checks import fix_for, fix_lines, key_shape_problem

HOSTED_MODEL = "openai/impulse-test-model"
SECRET = "sk-impulse-test-SECRET-setup-7731"


def _judge(primary="ollama/judge-primary", primary_options=None):
    return {
        "primary_model": primary,
        "fast_model": "ollama/judge-fast",
        "primary_options": primary_options or {},
        "fast_options": {},
    }


def _config(project, **kwargs):
    project.write_agent()
    return project.write_config([project.scenario("doctor_probe", metrics=["UNIV-013"])], **kwargs)


def _lines(result):
    return [line.strip() for line in result.output.splitlines() if line.strip()]


def _table_rows(result, status):
    return [line for line in _lines(result) if line.startswith(status)]


def _fixes(result):
    """The lines under "How to fix:" / "Suggestions:" (each starts with "- ")."""
    lines = _lines(result)
    for title in ("How to fix:", "Suggestions:"):
        if title in lines:
            return [line for line in lines[lines.index(title) + 1:] if line.startswith("- ")]
    return []


# ============================================================================================
# Key shapes (offline; the value is never printed)
# ============================================================================================


@pytest.mark.parametrize(
    "value, status",
    [
        ('"sk-abc123def456"', "FAIL"),
        ("'sk-abc123def456'", "FAIL"),
        ("sk-abc123def456\r", "FAIL"),
        ("sk-abc\n123def456", "FAIL"),
        ("YOUR_OPENAI_KEY", "FAIL"),
        ("<your key>", "FAIL"),
        ("sk-abc 123def456", "FAIL"),
        ("sk-abc123def456 ", "INFO"),
    ],
)
def test_key_shape_problem_flags_pasting_mistakes(value, status):
    problem = key_shape_problem(value)
    assert problem is not None and problem[0] == status
    assert value.strip() not in problem[1]


@pytest.mark.parametrize("value", [None, "", "sk-abc123def456", "AIzaSyA-1234_abcd", "hf_AbCdEf123456"])
def test_key_shape_problem_accepts_ordinary_keys(value):
    assert key_shape_problem(value) is None


def _refuse_key(call):
    raise RuntimeError("AuthenticationError: 401 Incorrect API key provided")


def test_doctor_quoted_key_refused_by_the_ping_is_a_fail_row_without_the_value(impulse_project, mock_llm, cli, monkeypatch):
    mock_llm.responder = _refuse_key
    monkeypatch.setenv("OPENAI_API_KEY", f'"{SECRET}"')
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary=HOSTED_MODEL)))
    text = cli.text(result)
    assert result.exit_code == 2, text
    assert [row for row in _table_rows(result, "FAIL") if "key OPENAI_API_KEY" in row and "wrapped in quotes" in row], text
    assert SECRET not in result.output
    assert [fix for fix in _fixes(result) if fix.startswith("- key OPENAI_API_KEY:")], text


def test_doctor_quoted_key_accepted_by_the_ping_is_info_only(impulse_project, mock_llm, cli, monkeypatch):
    # The provider accepted the key: the doctor must not call it broken (no false FAIL).
    mock_llm.set_default("OK")
    monkeypatch.setenv("OPENAI_API_KEY", f'"{SECRET}"')
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary=HOSTED_MODEL)))
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert [row for row in _table_rows(result, "INFO") if "key OPENAI_API_KEY" in row and "it still works here" in row], text
    assert SECRET not in result.output
    assert [fix for fix in _fixes(result) if fix.startswith("- key OPENAI_API_KEY:")], text


@pytest.mark.parametrize("ping_ok, status, code", [(True, "INFO", 0), (False, "FAIL", 2)], ids=["ping-passed", "ping-failed"])
def test_doctor_key_with_a_line_break(impulse_project, mock_llm, cli, monkeypatch, ping_ok, status, code):
    if ping_ok:
        mock_llm.set_default("OK")
    else:
        mock_llm.responder = _refuse_key
    monkeypatch.setenv("OPENAI_API_KEY", SECRET + "\r\n")
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary=HOSTED_MODEL)))
    text = cli.text(result)
    assert result.exit_code == code, text
    assert [row for row in _table_rows(result, status) if "key OPENAI_API_KEY" in row and "line break" in row], text
    assert SECRET not in result.output


def test_doctor_http_agent_key_with_a_trailing_line_break_is_info(impulse_project, mock_llm, cli, monkeypatch):
    # The HTTP adapter strips the value before sending it: no false FAIL.
    async def fake_open(host, port):
        return object(), _FakeWriter()

    mock_llm.set_default("OK")
    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    monkeypatch.setenv("IMPULSE_TEST_AGENT_KEY", SECRET + "\n")
    config = impulse_project.write_config(
        [impulse_project.scenario("doctor_probe", metrics=["UNIV-013"])],
        agent={"adapter": "http", "http": {"url": "http://localhost:8080/turn", "api_key_env": "IMPULSE_TEST_AGENT_KEY"}},
    )
    result = cli.invoke("doctor", config)
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert [row for row in _table_rows(result, "INFO") if "key IMPULSE_TEST_AGENT_KEY" in row], text
    assert SECRET not in result.output


def test_doctor_dataset_folder_that_cannot_be_read_is_a_fail_row(impulse_project, mock_llm, cli, monkeypatch):
    from impulse_evals.datasets import formats

    def boom(path, format="auto"):  # noqa: A002
        raise PermissionError(13, "Permission denied")

    mock_llm.set_default("OK")
    monkeypatch.setattr(formats, "validate_dataset_file", boom)
    result = cli.invoke("doctor", _dataset_config(impulse_project, "data"))
    text = cli.text(result)
    assert result.exit_code == 2, text
    assert [row for row in _table_rows(result, "FAIL") if "dataset prod" in row and "Permission denied" in row], text


def test_doctor_quoted_agent_key_is_a_fail_row(impulse_project, mock_llm, cli, monkeypatch):
    async def fake_open(host, port):
        return object(), _FakeWriter()

    mock_llm.set_default("OK")
    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    monkeypatch.setenv("IMPULSE_TEST_AGENT_KEY", f"'{SECRET}'")
    config = impulse_project.write_config(
        [impulse_project.scenario("doctor_probe", metrics=["UNIV-013"])],
        agent={"adapter": "http", "http": {"url": "http://localhost:8080/turn", "api_key_env": "IMPULSE_TEST_AGENT_KEY"}},
    )
    result = cli.invoke("doctor", config)
    text = cli.text(result)
    assert result.exit_code == 2, text
    assert [row for row in _table_rows(result, "FAIL") if "key IMPULSE_TEST_AGENT_KEY" in row and "(used by: agent)" in row], text
    assert SECRET not in result.output


def test_doctor_good_key_adds_no_key_row(impulse_project, mock_llm, cli, monkeypatch):
    mock_llm.set_default("OK")
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary=HOSTED_MODEL)))
    assert result.exit_code == 0, cli.text(result)
    assert "key OPENAI_API_KEY" not in result.output
    assert SECRET not in result.output


# ============================================================================================
# Fix lines for the existing rows
# ============================================================================================


def test_missing_key_fix_names_the_variable_for_both_shells(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary=HOSTED_MODEL)))
    assert result.exit_code == 2
    fixes = [fix for fix in _fixes(result) if fix.startswith("- primary model:")]
    assert fixes, cli.text(result)
    assert '$env:OPENAI_API_KEY = "your-key"' in fixes[0]
    assert 'export OPENAI_API_KEY="your-key"' in fixes[0]
    # The table row itself is unchanged: one line, the fix is not appended to it.
    assert not [row for row in _table_rows(result, "FAIL") if "How to fix" in row or "$env:" in row]


def test_unresolved_model_fix_points_at_impulse_init(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary="YOUR_PRIMARY_MODEL")))
    assert result.exit_code == 2
    assert [fix for fix in _fixes(result) if fix.startswith("- primary model:") and "impulse init" in fix], cli.text(result)


def test_unreachable_local_model_fix_mentions_ollama(impulse_project, mock_llm, cli):
    def refuse(call):
        raise ConnectionError("Connection refused")

    mock_llm.responder = refuse
    result = cli.invoke("doctor", _config(impulse_project))
    assert result.exit_code == 2
    assert [fix for fix in _fixes(result) if "ollama serve" in fix], cli.text(result)


def test_rejected_key_fix_says_the_provider_refused_it(impulse_project, mock_llm, cli, monkeypatch):
    def unauthorized(call):
        raise RuntimeError(f"AuthenticationError: Incorrect API key provided: {SECRET}")

    mock_llm.responder = unauthorized
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(primary=HOSTED_MODEL)))
    assert result.exit_code == 2
    assert [fix for fix in _fixes(result) if "refused the key" in fix], cli.text(result)
    assert SECRET not in result.output


def test_all_passing_doctor_prints_no_fix_section_for_pass_rows(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    result = cli.invoke("doctor", _config(impulse_project))
    assert result.exit_code == 0, cli.text(result)
    assert "How to fix:" not in result.output
    assert _lines(result)[-1] == "All checks passed." or "Suggestions:" in result.output


EXISTING_FAIL_ROWS = [
    ("python", "Python 3.10.4; Impulse needs Python 3.11 or newer"),
    ("config.toml", ".impulse/config.toml: invalid TOML"),
    ("config", "scenarios[0].metrics[0]: unknown metric UNIV-999"),
    ("primary model", "judge.primary_model: no model configured for the primary role."),
    ("fast model", "openai/x: OPENAI_API_KEY is not set. Set the environment variable ..."),
    ("simulator model", "ollama/x: not reachable: ConnectionError: refused"),
    ("agent entrypoint", "agent.entrypoint: cannot import module foo"),
    ("agent adapter", "agent.entrypoint: not a subclass of AgentInterface"),
    ("agent http", "cannot connect to http://localhost:8080/turn: ConnectionRefusedError"),
    ("HTTP agent key", "AGENT_KEY is not set: set the environment variable or add it to [keys]"),
    ("LiveKit API key", "LIVEKIT_API_KEY is not set: set the environment variable"),
    ("livekit extra", "livekit adapter needs the 'livekit' extra: pip install impulse-evals[livekit]"),
    ("livekit server", "cannot connect to wss://example.invalid: OSError"),
    ("pipecat.evals", "pipecat adapter needs the 'pipecat' extra: pip install impulse-evals[pipecat]"),
    ("pipecat handshake", "Pipecat bot did not send bot-ready within 2 s."),
    ("realtime handshake", "connection refused"),
    ("realtime extra", "websockets 12.0 is older than 13"),
    ("voice TTS", "local_hf needs the 'local' extra: pip install impulse-evals[local]"),
    ("voice STT", "POST http://localhost:8000/v1/audio/transcriptions failed: ConnectError"),
    ("voice languages", "impulse_hosted does not support xx-YY"),
    ("noise file cafe.wav", "cannot read the WAV file (VoiceError)"),
    ("dataset prod", "datasets[0].path data/x.jsonl: data/x.jsonl: file not found"),
    ("hf judge model", "x/y is gated: set HF_TOKEN"),
    ("something new", "an unexpected failure"),
]


@pytest.mark.parametrize("check, detail", EXISTING_FAIL_ROWS, ids=[row[0] for row in EXISTING_FAIL_ROWS])
def test_every_fail_row_gets_a_plain_fix(check, detail):
    fix = fix_for("FAIL", check, detail)
    assert fix and len(fix) > 20
    # Fix lines never contain a status word that a row parser would read as a new row.
    assert not any(word in fix.split() for word in ("PASS", "FAIL", "INFO", "SKIP"))


def test_specific_fixes():
    assert "impulse-evals[local]" in fix_for("FAIL", "voice TTS", "local_hf needs the 'local' extra: pip install x")
    assert "pip install torch" in fix_for("FAIL", "voice TTS", "local_hf TTS needs PyTorch, which ...")
    assert "impulse-evals[voice]" in fix_for("FAIL", "voice TTS", "audio that is not WAV needs the 'voice' extra (pydub ...)")
    assert "winget install ffmpeg" in fix_for("FAIL", "voice TTS", "cannot convert the audio to WAV: CouldntDecodeError")
    assert "datasets[].format" in fix_for("FAIL", "dataset d", "x.json: cannot tell the format of this JSON file")
    assert "relative to the config file" in fix_for("FAIL", "dataset d", "x: file not found")
    assert fix_for("PASS", "python", "Python 3.12.1") is None
    assert fix_for("INFO", "agent connection", "the turn endpoint is not called by impulse doctor") is None


def test_fix_lines_are_redacted_and_deduplicated():
    rows = [("FAIL", "voice TTS", "x"), ("FAIL", "voice TTS", "x"), ("PASS", "python", "ok")]
    lines = fix_lines(rows, redact=lambda text: text.replace("voice_config", "[R]"))
    assert len(lines) == 1 and lines[0].startswith("- voice TTS:") and "[R]" in lines[0]
    # The same fix for several rows is one line naming every row.
    unset = "no model configured for the {} role."
    rows = [("FAIL", f"{role} model", unset.format(role)) for role in ("primary", "fast", "simulator")]
    lines = fix_lines(rows)
    assert len(lines) == 1 and lines[0].startswith("- primary model, fast model, simulator model: choose a model")


# ============================================================================================
# Python newer than tested
# ============================================================================================


def test_python_rows():
    assert doctor_checks.python_rows((3, 12, 4)) == []
    assert doctor_checks.python_rows((3, 14, 0)) == []
    rows = doctor_checks.python_rows((3, 15, 0))
    assert rows and rows[0][0] == "INFO" and "3.15" in rows[0][2]


# ============================================================================================
# Dataset files (Track A's validate_dataset_file)
# ============================================================================================

GOOD_CALL = {
    "call_id": "c-1",
    "outcome": "failed",
    "turns": [{"speaker": "caller", "text": "I want to change my delivery date"}, {"speaker": "agent", "text": "Done!"}],
}
PII_EMAIL = "alice.private@example.com"


def _dataset_config(project, path, fmt="auto"):
    return _config(project, datasets=[{"name": "prod", "path": path, "format": fmt}])


def test_doctor_valid_dataset_passes(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    (impulse_project.root / "data").mkdir()
    (impulse_project.root / "data" / "calls.jsonl").write_text(json.dumps(GOOD_CALL) + "\n", encoding="utf-8")
    result = cli.invoke("doctor", _dataset_config(impulse_project, "data/calls.jsonl"))
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert [row for row in _table_rows(result, "PASS") if "dataset prod" in row and "data/calls.jsonl: 1 valid call" in row], text


def test_doctor_dataset_with_bad_lines_is_info_with_line_numbers_and_no_values(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    bad = {"turns": [{"speaker": "caller", "text": f"mail me at {PII_EMAIL}"}], "note": PII_EMAIL}   # no call_id
    lines = [json.dumps(GOOD_CALL), json.dumps(bad), "{not json"]
    (impulse_project.root / "calls.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = cli.invoke("doctor", _dataset_config(impulse_project, "calls.jsonl"))
    text = cli.text(result)
    assert result.exit_code == 0, text   # skipped lines do not fail the doctor: impulse run leaves them out
    info = [row for row in _table_rows(result, "INFO") if "dataset prod" in row]
    assert info and "2 record(s) skipped" in info[0] and "line 2" in info[0], text
    assert PII_EMAIL not in result.output
    assert [fix for fix in _fixes(result) if fix.startswith("- dataset prod:")], text


def test_doctor_missing_dataset_file_fails_with_a_fix(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    result = cli.invoke("doctor", _dataset_config(impulse_project, "data/missing.jsonl"))
    text = cli.text(result)
    assert result.exit_code == 2, text
    rows = [row for row in _table_rows(result, "FAIL") if "dataset prod" in row]
    assert rows and "datasets[0].path data/missing.jsonl" in rows[0] and "file not found" in rows[0], text
    assert str(impulse_project.root) not in rows[0]   # shown relative to the config folder
    assert [fix for fix in _fixes(result) if "relative to the config file" in fix], text


def test_doctor_dataset_with_no_valid_call_fails(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    (impulse_project.root / "calls.jsonl").write_text(json.dumps({"turns": [], "x": PII_EMAIL}) + "\n", encoding="utf-8")
    result = cli.invoke("doctor", _dataset_config(impulse_project, "calls.jsonl", "jsonl"))
    text = cli.text(result)
    assert result.exit_code == 2, text
    assert [row for row in _table_rows(result, "FAIL") if "dataset prod" in row and "no valid call found" in row], text
    assert PII_EMAIL not in result.output


def test_doctor_without_datasets_adds_no_dataset_rows(impulse_project, mock_llm, cli):
    mock_llm.set_default("OK")
    result = cli.invoke("doctor", _config(impulse_project))
    assert "dataset " not in result.output


# ============================================================================================
# Audio tools (voice mode only; INFO, never FAIL)
# ============================================================================================


def _voice_cfg():
    return SimpleNamespace(voice_config=object())


def test_audio_rows_text_mode_has_none():
    assert doctor_checks.audio_rows(SimpleNamespace(voice_config=None)) == []


def test_audio_rows_missing_tools_is_info(monkeypatch):
    monkeypatch.setattr(doctor_checks, "_module_available", lambda name: False)
    monkeypatch.setattr(doctor_checks.shutil, "which", lambda name: None)
    rows = doctor_checks.audio_rows(_voice_cfg(), (3, 12, 0))
    assert len(rows) == 1 and rows[0][0] == "INFO"
    assert "pydub" in rows[0][2] and "ffmpeg" in rows[0][2]
    assert "winget install ffmpeg" in fix_for(*rows[0])


def test_audio_rows_needs_audioop_on_313(monkeypatch):
    monkeypatch.setattr(doctor_checks, "_module_available", lambda name: name == "pydub")
    monkeypatch.setattr(doctor_checks.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    assert doctor_checks.audio_rows(_voice_cfg(), (3, 12, 0))[0][0] == "PASS"
    rows = doctor_checks.audio_rows(_voice_cfg(), (3, 13, 0))
    assert rows[0][0] == "INFO" and "audioop-lts" in rows[0][2]


def test_doctor_voice_mode_never_fails_on_audio_tools(impulse_project, mock_llm, mock_voice_server, cli, monkeypatch):
    mock_llm.set_default("OK")
    monkeypatch.setattr(doctor_checks.shutil, "which", lambda name: None)
    voice = {
        "tts": {"provider": "openai_compatible", "model": "impulse-test-tts", "base_url": "http://localhost:8000/v1"},
        "stt": {"provider": "openai_compatible", "model": "impulse-test-stt", "base_url": "http://localhost:8000/v1"},
        "save_audio": True,
        "save_recording": False,
        "timeout_s": 30,
    }
    result = cli.invoke("doctor", _config(impulse_project, voice_config=voice))
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert [row for row in _table_rows(result, "INFO") if "audio conversion" in row], text
    assert "Suggestions:" in result.output


# ============================================================================================
# Optional extras (realtime) and the LiveKit server
# ============================================================================================


def test_realtime_extra_rows(monkeypatch):
    cfg = SimpleNamespace(agent=SimpleNamespace(adapter="realtime"))
    monkeypatch.setattr(doctor_checks, "_distribution_version", lambda name: "15.0.1")
    assert doctor_checks.extra_rows(cfg)[0][0] == "PASS"
    monkeypatch.setattr(doctor_checks, "_distribution_version", lambda name: "12.0")
    rows = doctor_checks.extra_rows(cfg)
    assert rows[0][0] == "FAIL" and 'impulse-evals[realtime]' in fix_for(*rows[0])
    assert doctor_checks.extra_rows(SimpleNamespace(agent=SimpleNamespace(adapter="generic"))) == []


class _FakeWriter:
    def close(self):
        return None

    async def wait_closed(self):
        return None


def _livekit_cfg(url):
    return SimpleNamespace(agent=SimpleNamespace(adapter="livekit", livekit=SimpleNamespace(url=url)))


def test_livekit_server_row_connects_to_host_and_default_port(monkeypatch):
    calls = []

    async def fake_open(host, port):
        calls.append((host, port))
        return object(), _FakeWriter()

    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    rows = asyncio.run(doctor_checks.livekit_server_rows(_livekit_cfg("wss://user:TOKEN99@lk.example.test")))
    assert calls == [("lk.example.test", 443)]
    assert rows[0][0] == "PASS" and "TOKEN99" not in rows[0][2]
    asyncio.run(doctor_checks.livekit_server_rows(_livekit_cfg("ws://localhost:7880")))
    assert calls[-1] == ("localhost", 7880)


def test_livekit_server_row_fails_when_unreachable_or_unset(monkeypatch):
    async def refuse(host, port):
        raise ConnectionRefusedError("[WinError 10061] refused")

    monkeypatch.setattr(asyncio, "open_connection", refuse)
    rows = asyncio.run(doctor_checks.livekit_server_rows(_livekit_cfg("ws://localhost:7880")))
    assert rows[0][0] == "FAIL" and "cannot connect to ws://localhost:7880" in rows[0][2]
    assert "start the LiveKit server" in fix_for(*rows[0])
    rows = asyncio.run(doctor_checks.livekit_server_rows(_livekit_cfg(None)))
    assert rows == [("FAIL", "livekit server", "agent.livekit.url is not set")]
    assert asyncio.run(doctor_checks.livekit_server_rows(SimpleNamespace(agent=SimpleNamespace(adapter="http")))) == []


# ============================================================================================
# Final merge: Track D's rows (detectors, impulse serve) with Track S's fix lines
# ============================================================================================


def test_doctor_detector_rows_and_fixes(impulse_project, mock_llm, cli, monkeypatch):
    monkeypatch.delenv("DETECTIF_API_KEY", raising=False)
    detectors = [{"detector": "detectif_deepfake"}]
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(), detectors=detectors))
    text = cli.text(result)
    assert result.exit_code == 2, text
    assert [row for row in _table_rows(result, "PASS") if "detector VOICE-045" in row and "report-only" in row], text
    assert [row for row in _table_rows(result, "FAIL") if "DETECTIF_API_KEY" in row], text
    assert [fix for fix in _fixes(result) if fix.startswith("- DETECTIF_API_KEY:") and "platform.detectif.ai" in fix], text


def test_doctor_detector_key_value_is_never_shown(impulse_project, mock_llm, cli, monkeypatch):
    monkeypatch.setenv("DETECTIF_API_KEY", SECRET)
    detectors = [{"detector": "detectif_deepfake"}]
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge(), detectors=detectors))
    assert [row for row in _table_rows(result, "PASS") if "DETECTIF_API_KEY" in row], cli.text(result)
    assert SECRET not in result.output


def test_doctor_short_server_token_fails_with_a_fix(impulse_project, mock_llm, cli, monkeypatch):
    pytest.importorskip("fastapi")
    monkeypatch.setenv("IMPULSE_SERVER_TOKEN", "short-tok")
    result = cli.invoke("doctor", _config(impulse_project, judge=_judge()))
    text = cli.text(result)
    assert result.exit_code == 2, text
    assert [row for row in _table_rows(result, "FAIL") if "IMPULSE_SERVER_TOKEN" in row], text
    assert [fix for fix in _fixes(result) if fix.startswith("- IMPULSE_SERVER_TOKEN:")], text
    assert "short-tok" not in result.output


def test_fix_for_track_d_rows():
    assert "MY_DETECTOR_API_KEY" in fix_for("FAIL", "detector VOICE-043 (http)", "MY_DETECTOR_API_KEY is not set; every check would be 'detector unavailable'")
    assert "docs/detectors.md" in fix_for("FAIL", "detector VOICE-041 (snr)", "something else")
