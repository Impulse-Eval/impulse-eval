# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track B, Step 13: Hugging Face models as judge and simulator through LiteLLM (bring your own token).

LiteLLM is mocked (``mock_llm``); no Hugging Face call is made. The optional live smoke test at the
end runs only when ``HF_TOKEN`` and ``IMPULSE_HF_LIVE_LLM`` (a model string) are set.
"""

import os

import pytest

HF_SECRET = "hf_TESTtoken0123456789abcdefABCDEF"
HF_JUDGE = "huggingface/together/deepseek-ai/DeepSeek-R1"
HF_FAST = "huggingface/meta-llama/Llama-3.3-70B-Instruct"
HF_SIMULATOR = "huggingface/novita/Qwen/Qwen2.5-72B-Instruct"


def _hf_project(project, **kwargs):
    judge = {"primary_model": HF_JUDGE, "fast_model": HF_FAST, "primary_options": {}, "fast_options": {}}
    simulator = {"model": HF_SIMULATOR, "persona_style": "realistic", "mode": "cascade", "options": {}}
    path = project.write_config(
        [project.scenario("hf_case", metrics=["UNIV-001"])], judge=judge, simulator=simulator, **kwargs
    )
    return path


def test_litellm_hugging_face_models_need_hf_token():
    from impulse_evals.config import key_name_for_model

    for model in (HF_JUDGE, HF_FAST, "huggingface/tgi"):
        assert key_name_for_model(model) == "HF_TOKEN"


def test_role_key_is_hf_token(impulse_project, monkeypatch):
    from impulse_evals.config import api_key_for_role

    monkeypatch.setenv("HF_TOKEN", HF_SECRET)
    cfg = impulse_project.load(_hf_project(impulse_project))
    for role in ("primary", "fast", "simulator"):
        assert api_key_for_role(cfg, role) == HF_SECRET


def test_missing_hf_token_is_a_config_error_naming_it(impulse_project, monkeypatch):
    from impulse_evals.config import ConfigError, api_key_for_role

    monkeypatch.delenv("HF_TOKEN", raising=False)
    cfg = impulse_project.load(_hf_project(impulse_project))
    with pytest.raises(ConfigError) as info:
        api_key_for_role(cfg, "primary")
    assert "HF_TOKEN" in str(info.value)


def test_huggingface_api_key_still_works_when_hf_token_is_unset(impulse_project, monkeypatch):
    from impulse_evals.config import api_key_for_role

    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("HUGGINGFACE_API_KEY", HF_SECRET)
    cfg = impulse_project.load(_hf_project(impulse_project))
    assert api_key_for_role(cfg, "primary") == HF_SECRET
    monkeypatch.setenv("HF_TOKEN", "hf_other_token_value_123456")
    assert api_key_for_role(cfg, "primary") == "hf_other_token_value_123456"   # HF_TOKEN wins


def test_hf_token_from_config_toml(impulse_project, monkeypatch):
    from impulse_evals.config import api_key_for_role, load_project_toml

    monkeypatch.delenv("HF_TOKEN", raising=False)
    impulse_project.write_toml(f'[keys]\nHF_TOKEN = "{HF_SECRET}"\n')
    cfg = impulse_project.load(_hf_project(impulse_project))
    assert api_key_for_role(cfg, "primary", load_project_toml()) == HF_SECRET


def test_api_key_env_overrides_the_variable(impulse_project, monkeypatch):
    from impulse_evals.config import api_key_for_role

    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("HUGGINGFACE_API_KEY", HF_SECRET)
    judge = {"primary_model": HF_JUDGE, "fast_model": HF_JUDGE,
             "primary_options": {"api_key_env": "HUGGINGFACE_API_KEY"}, "fast_options": {}}
    path = impulse_project.write_config([impulse_project.scenario("hf_case")], judge=judge)
    cfg = impulse_project.load(path)
    assert api_key_for_role(cfg, "primary") == HF_SECRET


def test_dedicated_endpoint_with_api_base_needs_no_impulse_key(impulse_project, monkeypatch):
    from impulse_evals.config import api_key_for_role

    monkeypatch.delenv("HF_TOKEN", raising=False)
    judge = {"primary_model": "huggingface/tgi", "fast_model": "huggingface/tgi",
             "primary_options": {"api_base": "https://my-endpoint.endpoints.huggingface.cloud/v1/"},
             "fast_options": {"api_base": "https://my-endpoint.endpoints.huggingface.cloud/v1/"}}
    path = impulse_project.write_config([impulse_project.scenario("hf_case")], judge=judge)
    cfg = impulse_project.load(path)
    assert api_key_for_role(cfg, "primary") is None


def test_run_sends_the_hf_model_and_token_to_litellm(impulse_project, llm_router, monkeypatch, cli):
    monkeypatch.setenv("HF_TOKEN", HF_SECRET)
    path = _hf_project(impulse_project)
    llm_router.script(impulse_project.persona("hf_case"), "<END_CALL>")
    result = cli.invoke("run", path, "--reporter", "json")
    assert result.exit_code == 0, cli.text(result)
    models = {call["model"] for call in llm_router.mock.calls}
    assert HF_JUDGE in models or HF_FAST in models
    assert HF_SIMULATOR in models
    for call in llm_router.mock.calls:
        assert call["kwargs"].get("api_key") == HF_SECRET
    assert HF_SECRET not in result.output
    run = impulse_project.read_run()
    assert run.judge_model == HF_JUDGE
    assert HF_SECRET not in run.model_dump_json()


def test_hf_token_is_redacted_from_errors(impulse_project, llm_router, monkeypatch, cli):
    monkeypatch.setenv("HF_TOKEN", HF_SECRET)
    path = _hf_project(impulse_project)
    llm_router.mock.responder = None
    llm_router.mock.queue_error(RuntimeError(f"401 Unauthorized: invalid token {HF_SECRET}"))
    result = cli.invoke("run", path, "--reporter", "json")
    assert HF_SECRET not in result.output
    for run_dir in impulse_project.run_dirs():
        for path in run_dir.rglob("*.json"):
            assert HF_SECRET not in path.read_text(encoding="utf-8")


def test_dry_run_redacts_hf_token(impulse_project, monkeypatch):
    from impulse_evals.config import static_key_names, static_key_values

    monkeypatch.setenv("HF_TOKEN", HF_SECRET)
    assert "HF_TOKEN" in static_key_names()
    assert HF_SECRET in static_key_values()


def test_small_hf_judge_gets_the_small_judge_warning():
    from impulse_evals.judge.litellm_judge import small_judge_warning

    warning = small_judge_warning("huggingface/together/meta-llama/Llama-3.1-8B-Instruct", True)
    assert warning is not None and "small" in warning


def test_doctor_model_row_names_hf_token_when_missing(impulse_project, monkeypatch, cli, mock_llm):
    import impulse_evals.hf.hub as hub

    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setattr("impulse_evals.hf.config.stored_token", lambda: None)
    monkeypatch.setattr(hub, "DEFAULT_TRANSPORT", _offline_hub())
    path = _hf_project(impulse_project)
    result = cli.invoke("doctor", path)
    text = cli.text(result)
    assert result.exit_code == 2
    assert "HF_TOKEN is not set" in text


def _offline_hub():
    import httpx

    def handler(request):
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


@pytest.mark.skipif(
    not (os.environ.get("HF_TOKEN") and os.environ.get("IMPULSE_HF_LIVE_LLM")),
    reason="live smoke test: set HF_TOKEN and IMPULSE_HF_LIVE_LLM (a huggingface/... model string)",
)
def test_live_hf_llm_smoke(monkeypatch):  # pragma: no cover - never runs in CI
    import litellm

    monkeypatch.undo()   # this opt-in test needs the network the autouse guard blocks

    model = os.environ["IMPULSE_HF_LIVE_LLM"]
    response = litellm.completion(
        model=model, messages=[{"role": "user", "content": "Say OK."}], max_tokens=5, api_key=os.environ["HF_TOKEN"]
    )
    assert response.choices[0].message.content is not None
