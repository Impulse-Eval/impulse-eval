# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track B, Step 14: ``impulse doctor`` Hugging Face checks, ``impulse models hf``, the dry-run estimate
of hosted calls, and the run's "Models used" note. The Hub API and ``InferenceClient`` are fakes
(``tests/hf_fake.py``); LiteLLM is ``mock_llm``. No network.
"""

import json

import pytest
from hf_fake import FakeHub, FakeInferenceClient, llm_model, stt_model, tts_model

HF_SECRET = "hf_DOCTORtoken0123456789abcdefXYZ"
HF_JUDGE = "huggingface/together/deepseek-ai/DeepSeek-R1"


@pytest.fixture
def hf_env(impulse_project, monkeypatch):
    import huggingface_hub

    import impulse_evals.hf.hub as hub
    import impulse_evals.hf.voice as voice

    fake = FakeHub()
    monkeypatch.setattr(hub, "DEFAULT_TRANSPORT", fake.transport)
    monkeypatch.setattr("impulse_evals.hf.config.stored_token", lambda: None)
    monkeypatch.setenv("HF_TOKEN", HF_SECRET)
    FakeInferenceClient.reset()
    monkeypatch.setattr(huggingface_hub, "InferenceClient", FakeInferenceClient)
    monkeypatch.setattr(voice, "_NOTICED", set())
    return fake


def _rows(cfg, toml=None):
    from impulse_evals.hf.doctor import hf_doctor_rows

    return hf_doctor_rows(cfg, toml)


def _find(rows, check):
    return [row for row in rows if row[1] == check]


def _voice_config(stt=None, tts=None):
    return {
        "stt": {"provider": "huggingface", "model": "openai/whisper-large-v3", **(stt or {})},
        "tts": {"provider": "huggingface", "model": "hexgrad/Kokoro-82M", **(tts or {})},
    }


def _write(project, *, judge_model=None, voice_config=None, language="en-US"):
    judge = None
    if judge_model:
        judge = {"primary_model": judge_model, "fast_model": judge_model, "primary_options": {}, "fast_options": {}}
    return project.write_config(
        [project.scenario("hf_case", language=language)], agent={"type": "voice"}, judge=judge, voice_config=voice_config
    )


# ============================================================================================
# impulse doctor
# ============================================================================================


def test_no_rows_without_hugging_face(impulse_project, hf_env):
    cfg = impulse_project.load(_write(impulse_project))
    assert _rows(cfg) == []


def test_good_hf_judge_and_voice_models_pass(impulse_project, hf_env):
    llm_model(hf_env)
    stt_model(hf_env)
    tts_model(hf_env, license="cc-by-nc-4.0")
    cfg = impulse_project.load(_write(impulse_project, judge_model=HF_JUDGE, voice_config=_voice_config()))
    rows = _rows(cfg)
    assert not [row for row in rows if row[0] == "FAIL"], rows
    assert _find(rows, "HF judge (primary) route")[0][2].startswith("providers (together)")
    assert _find(rows, "HF speech-to-text route")[0][2].startswith("providers (fal-ai)")
    token = _find(rows, "HF token")
    assert len(token) == 1 and token[0][0] == "PASS"
    assert HF_SECRET not in json.dumps(rows)
    assert any("cc-by-nc-4.0" in row[2] for row in _find(rows, "HF text-to-speech licence"))


def test_wrong_task_model_as_judge_fails(impulse_project, hf_env):
    tts_model(hf_env, model_id="hexgrad/Kokoro-82M")
    cfg = impulse_project.load(_write(impulse_project, judge_model="huggingface/fal-ai/hexgrad/Kokoro-82M"))
    task = _find(_rows(cfg), "HF judge (primary) task")[0]
    assert task[0] == "FAIL"
    assert "text-to-speech model" in task[2]


def test_missing_model_fails(impulse_project, hf_env):
    cfg = impulse_project.load(_write(impulse_project, voice_config=_voice_config(stt={"model": "nobody/missing"})))
    row = _find(_rows(cfg), "HF speech-to-text")[0]
    assert row[0] == "FAIL" and "not found" in row[2]


def test_unserved_llm_fails_with_a_hint(impulse_project, hf_env):
    llm_model(hf_env, providers={})
    cfg = impulse_project.load(_write(impulse_project, judge_model="huggingface/deepseek-ai/DeepSeek-R1"))
    row = _find(_rows(cfg), "HF judge (primary) route")[0]
    assert row[0] == "FAIL" and "impulse models hf --task llm" in row[2]


def test_gated_model_without_access_shows_the_page(impulse_project, hf_env):
    stt_model(hf_env, gated="manual")
    tts_model(hf_env)
    hf_env.access["openai/whisper-large-v3"] = 403
    cfg = impulse_project.load(_write(impulse_project, voice_config=_voice_config()))
    row = _find(_rows(cfg), "HF speech-to-text licence gate")[0]
    assert row[0] == "FAIL"
    assert "https://huggingface.co/openai/whisper-large-v3" in row[2]


def test_fine_grained_token_without_inference_permission(impulse_project, hf_env):
    stt_model(hf_env)
    tts_model(hf_env)
    hf_env.whoami["auth"]["accessToken"]["fineGrained"]["global"] = ["repo.content.read"]
    cfg = impulse_project.load(_write(impulse_project, voice_config=_voice_config()))
    row = _find(_rows(cfg), "HF token")[0]
    assert row[0] == "FAIL" and "Make calls to Inference Providers" in row[2]


def test_invalid_token(impulse_project, hf_env):
    stt_model(hf_env)
    tts_model(hf_env)
    hf_env.whoami = None
    cfg = impulse_project.load(_write(impulse_project, voice_config=_voice_config()))
    row = _find(_rows(cfg), "HF token")[0]
    assert row[0] == "FAIL" and "invalid or expired" in row[2]


def test_local_route_checks_libraries_size_and_languages(impulse_project, hf_env, monkeypatch):
    stt_model(hf_env, providers={}, parameters={"F32": 10_000_000_000}, language=("en", "fr"))
    tts_model(hf_env)
    monkeypatch.setattr("impulse_evals.hf.routes.local_available", lambda kind, model_id=None: True)
    monkeypatch.setattr("impulse_evals.hf.doctor.is_importable", lambda name: name != "transformers")
    monkeypatch.setattr("impulse_evals.hf.doctor.total_memory_bytes", lambda: 8_000_000_000)
    cfg = impulse_project.load(_write(impulse_project, voice_config=_voice_config(), language="hi-IN"))
    rows = _rows(cfg)
    assert _find(rows, "HF speech-to-text route")[0][2].startswith("local")
    assert _find(rows, "HF speech-to-text local")[0][0] == "FAIL"
    size = _find(rows, "HF speech-to-text local size")[0]
    assert size[0] == "INFO" and size[2].startswith("warning:") and "40.0 GB" in size[2]
    languages = _find(rows, "HF speech-to-text languages")[0]
    assert languages[0] == "INFO" and "hi" in languages[2]


def test_doctor_command_shows_hf_rows_and_exits_2_on_failure(impulse_project, hf_env, cli, mock_llm):
    tts_model(hf_env)
    path = _write(impulse_project, voice_config=_voice_config(stt={"model": "nobody/missing"}))
    result = cli.invoke("doctor", path)
    text = cli.text(result)
    assert result.exit_code == 2
    assert "HF speech-to-text" in text and "not found on the Hugging Face Hub" in text
    assert "huggingface: model, route and token are checked in the HF rows" in text
    assert HF_SECRET not in result.output
    assert FakeInferenceClient.instances == []   # the doctor makes no paid call


# ============================================================================================
# impulse models hf
# ============================================================================================


def test_models_hf_lists_routes_languages_licence_and_gating(impulse_project, hf_env, cli):
    stt_model(hf_env)
    stt_model(hf_env, model_id="org/local-only-asr", providers={}, gated="auto", license="cc-by-nc-4.0",
              language=("en", "hi"))
    result = cli.invoke("models", "hf", "--task", "stt")
    assert result.exit_code == 0, cli.text(result)
    text = cli.text(result)
    assert "openai/whisper-large-v3 routes: fal-ai, local" in text
    assert "org/local-only-asr routes: local" in text
    assert "licence: cc-by-nc-4.0" in text and "gated" in text and "languages: en, hi" in text
    request = hf_env.requests[0]
    assert request.url.params.get("pipeline_tag") == "automatic-speech-recognition"
    assert request.headers.get("authorization") == f"Bearer {HF_SECRET}"
    assert HF_SECRET not in str(request.url)


def test_models_hf_filters_and_json(impulse_project, hf_env, cli):
    tts_model(hf_env)
    tts_model(hf_env, model_id="org/other-tts", providers={"replicate": ("live", "text-to-speech")}, language=("es",))
    result = cli.invoke("models", "hf", "--task", "tts", "--provider", "replicate", "--language", "es", "--json")
    assert result.exit_code == 0, cli.text(result)
    data = json.loads(result.output)
    assert [item["id"] for item in data] == ["org/other-tts"]
    assert data[0]["routes"] == ["replicate", "local"]
    params = hf_env.requests[0].url.params
    assert params.get("inference_provider") == "replicate" and params.get("filter") == "es"


def test_models_hf_works_without_a_token_and_caches(impulse_project, hf_env, cli, monkeypatch):
    monkeypatch.delenv("HF_TOKEN")
    llm_model(hf_env)
    first = cli.invoke("models", "hf", "--task", "llm")
    assert first.exit_code == 0, cli.text(first)
    assert "authorization" not in {key.lower() for key in hf_env.requests[0].headers}
    count = len(hf_env.requests)
    second = cli.invoke("models", "hf", "--task", "llm")
    assert second.exit_code == 0
    assert len(hf_env.requests) == count   # served from .impulse/cache/hf/
    assert list((impulse_project.root / ".impulse" / "cache" / "hf").glob("*.json"))


def test_models_hf_hub_error_exits_2(impulse_project, hf_env, cli):
    import httpx

    hf_env.fail_with = httpx.ConnectError
    result = cli.invoke("models", "hf", "--task", "stt")
    assert result.exit_code == 2
    assert "could not reach the Hugging Face Hub" in cli.text(result)


# ============================================================================================
# Dry run estimate and the run's model note
# ============================================================================================


def test_dry_run_estimates_hosted_hf_calls_per_role(impulse_project, hf_env, cli):
    path = _write(impulse_project, judge_model=HF_JUDGE, voice_config=_voice_config())
    result = cli.invoke("run", path, "--dry-run")
    assert result.exit_code == 0, cli.text(result)
    text = cli.text(result)
    assert "Hugging Face hosted calls a real run would make" in text
    assert "judge (primary): deepseek-ai/DeepSeek-R1 (providers (together)): up to" in text
    assert "speech-to-text: openai/whisper-large-v3 (auto: counted as hosted; it may run locally): up to 6 calls" in text
    assert hf_env.requests == []   # a dry run never calls the Hub


def test_dry_run_hf_estimate_counts_repeats(impulse_project, hf_env, cli):
    """Merge 1 (Track B x Track C): the estimate runs inside _finish_run (it needs the run's toml)
    and counts every --repeat copy (6 STT calls for one run -> 18 for three)."""
    path = _write(impulse_project, judge_model=HF_JUDGE, voice_config=_voice_config())
    result = cli.invoke("run", path, "--dry-run", "--repeat", "3")
    assert result.exit_code == 0, cli.text(result)
    assert "speech-to-text: openai/whisper-large-v3 (auto: counted as hosted; it may run locally): up to 18 calls" in (
        cli.text(result)
    )


def test_no_estimate_without_hugging_face(impulse_project, hf_env, cli):
    result = cli.invoke("run", _write(impulse_project), "--dry-run")
    assert "Hugging Face hosted calls" not in cli.text(result)


def test_voice_run_reports_models_and_routes(impulse_project, hf_env, llm_router):
    import asyncio

    from impulse_evals.runner import run

    stt_model(hf_env)
    tts_model(hf_env)
    llm_router.script(impulse_project.persona("hf_case"), "I need an appointment.", "<END_CALL>")
    cfg = impulse_project.load(_write(impulse_project, voice_config=_voice_config()))
    result = asyncio.run(run(cfg))
    assert result.scenario_results[0].error is None, result.scenario_results[0].error
    notes = [warning for warning in result.warnings if warning.startswith("Models used:")]
    assert len(notes) == 1
    note = notes[0]
    assert "judge ollama/judge-primary via LiteLLM" in note
    assert "speech-to-text openai/whisper-large-v3 via providers (fal-ai)" in note
    assert "text-to-speech hexgrad/Kokoro-82M via providers (fal-ai)" in note
    assert "calls, mean" in note
    assert result.stt_provider == "huggingface"


def test_text_run_without_hugging_face_has_no_model_note(impulse_project, llm_router):
    import asyncio

    from impulse_evals.runner import run

    llm_router.script(impulse_project.persona("hf_case"), "<END_CALL>")
    cfg = impulse_project.load(_write(impulse_project))
    result = asyncio.run(run(cfg))
    assert not [warning for warning in result.warnings if warning.startswith("Models used:")]
