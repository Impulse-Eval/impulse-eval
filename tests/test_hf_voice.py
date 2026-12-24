# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track B, Step 14: the ``huggingface`` voice provider (speech-to-text and text-to-speech) on its three
routes (Inference Providers, Inference Endpoints, local), route resolution, and its errors.

The Hub API is a ``httpx.MockTransport`` (``tests/hf_fake.py``), ``InferenceClient`` is a fake class,
transformers is a fake module. No real Hugging Face call is made; the live smoke tests at the end run
only when ``HF_TOKEN`` and ``IMPULSE_HF_LIVE_STT`` / ``IMPULSE_HF_LIVE_TTS`` are set.
"""

import asyncio
import os
import types

import numpy as np
import pytest
from hf_fake import FakeHTTPError, FakeHub, FakeInferenceClient, InferenceTimeoutError, stt_model, tts_model, wav

HF_SECRET = "hf_VOICEtoken0123456789abcdefXYZ"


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


def _voice_config(stt=None, tts=None, **extra):
    data = {
        "stt": {"provider": "huggingface", "model": "openai/whisper-large-v3", **(stt or {})},
        "tts": {"provider": "huggingface", "model": "hexgrad/Kokoro-82M", **(tts or {})},
        "timeout_s": 7,
    }
    data.update(extra)
    return data


def _load(project, voice_config):
    path = project.write_config(
        [project.scenario("hf_voice", language="en-US")], agent={"type": "voice"}, voice_config=voice_config
    )
    return project.load(path)


def _stt(cfg):
    from impulse_evals.voice.stt import get_stt_provider

    return get_stt_provider(cfg.voice_config)


def _tts(cfg):
    from impulse_evals.voice.tts import get_tts_provider

    return get_tts_provider(cfg.voice_config)


# ============================================================================================
# Config
# ============================================================================================


def test_huggingface_voice_block_defaults(impulse_project):
    cfg = _load(impulse_project, _voice_config())
    stt = cfg.voice_config.stt
    assert stt.provider == "huggingface"
    assert (stt.route, stt.hf_provider, stt.endpoint_url) == ("auto", "auto", None)


@pytest.mark.parametrize(
    "stt, field, text",
    [
        ({"route": "cloud"}, "voice_config.stt.route", "unknown route"),
        ({"route": "endpoint"}, "voice_config.stt.endpoint_url", "required when route is endpoint"),
        ({"endpoint_url": "ftp://x"}, "voice_config.stt.endpoint_url", "http://"),
        ({"model": None}, "voice_config.stt.model", "Hugging Face model id"),
    ],
)
def test_huggingface_voice_config_rules(impulse_project, stt, field, text):
    from impulse_evals.config import ConfigError

    with pytest.raises(ConfigError) as info:
        _load(impulse_project, _voice_config(stt=stt))
    assert info.value.field == field
    assert text in info.value.message


def test_endpoint_route_needs_no_model_id(impulse_project):
    cfg = _load(impulse_project, _voice_config(stt={"model": None, "route": "endpoint",
                                                     "endpoint_url": "https://x.endpoints.huggingface.cloud"}))
    assert cfg.voice_config.stt.route == "endpoint"


# ============================================================================================
# Route resolution
# ============================================================================================


def test_auto_picks_a_live_provider_for_the_task(hf_env, impulse_project):
    stt_model(hf_env, providers={
        "replicate": ("staging", "automatic-speech-recognition"),
        "together": ("live", "conversational"),
        "fal-ai": ("live", "automatic-speech-recognition"),
    })
    stt = _stt(_load(impulse_project, _voice_config()))
    stt.check_language("en-US")
    assert stt.route().route == "providers"
    assert stt.route().provider == "fal-ai"


def test_auto_falls_back_to_the_endpoint_then_local(hf_env, impulse_project, monkeypatch):
    stt_model(hf_env, providers={})
    cfg = _load(impulse_project, _voice_config(stt={"endpoint_url": "https://x.endpoints.huggingface.cloud"}))
    assert _stt(cfg).route().route == "endpoint"
    monkeypatch.setattr("impulse_evals.hf.routes.local_available", lambda kind, model_id=None: True)
    assert _stt(_load(impulse_project, _voice_config())).route().route == "local"


def test_auto_with_no_route_explains_what_to_set_up(hf_env, impulse_project, monkeypatch):
    from impulse_evals.config import ConfigError

    stt_model(hf_env, providers={})
    monkeypatch.setattr("impulse_evals.hf.routes.local_available", lambda kind, model_id=None: False)
    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config())).check_language("en-US")
    assert info.value.field == "voice_config.stt.route"
    for text in ("no Inference Provider serves it", "endpoint_url", "hf-local"):
        assert text in info.value.message


def test_missing_model_is_a_config_error(hf_env, impulse_project):
    from impulse_evals.config import ConfigError

    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config(stt={"model": "nobody/no-such-model"}))).check_language("en-US")
    assert info.value.field == "voice_config.stt.model"
    assert "not found" in info.value.message


def test_wrong_task_model_is_a_config_error(hf_env, impulse_project):
    from impulse_evals.config import ConfigError

    tts_model(hf_env, model_id="hexgrad/Kokoro-82M")
    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config(stt={"model": "hexgrad/Kokoro-82M"}))).check_language("en-US")
    assert "text-to-speech model, not a speech-to-text model" in info.value.message


def test_pinned_provider_that_does_not_serve_the_model(hf_env, impulse_project):
    from impulse_evals.config import ConfigError

    stt_model(hf_env)
    cfg = _load(impulse_project, _voice_config(stt={"route": "providers", "hf_provider": "replicate"}))
    with pytest.raises(ConfigError) as info:
        _stt(cfg).check_language("en-US")
    assert info.value.field == "voice_config.stt.hf_provider"
    assert "serving: fal-ai" in info.value.message


def test_hub_unreachable_keeps_the_configured_provider_route(hf_env, impulse_project):
    import httpx

    hf_env.fail_with = httpx.ConnectError
    cfg = _load(impulse_project, _voice_config(stt={"route": "providers", "hf_provider": "fal-ai"}))
    route = _stt(cfg).route()
    assert (route.route, route.provider) == ("providers", "fal-ai")
    assert "not checked" in route.note


def test_auto_never_falls_back_to_local_when_the_hub_cannot_be_read(hf_env, impulse_project, monkeypatch):
    import httpx

    from impulse_evals.config import ConfigError

    hf_env.fail_with = httpx.ConnectError
    monkeypatch.setattr("impulse_evals.hf.routes.local_available", lambda kind, model_id=None: True)
    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config())).check_language("en-US")
    assert "could not check" in info.value.message


def test_auto_with_a_pinned_provider_that_does_not_serve_fails(hf_env, impulse_project, monkeypatch):
    from impulse_evals.config import ConfigError

    stt_model(hf_env)
    monkeypatch.setattr("impulse_evals.hf.routes.local_available", lambda kind, model_id=None: True)
    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config(stt={"hf_provider": "replicate"}))).check_language("en-US")
    assert info.value.field == "voice_config.stt.hf_provider"


def test_private_model_without_token_reads_as_not_found(hf_env, impulse_project, monkeypatch):
    import httpx

    from impulse_evals.hf.hub import HubClient, HubError

    client = HubClient(None, transport=httpx.MockTransport(lambda request: httpx.Response(401)), use_cache=False)
    with pytest.raises(HubError) as info:
        client.model_info("org/private")
    assert info.value.kind == "not_found"


def test_public_endpoint_works_without_a_token(hf_env, impulse_project, monkeypatch):
    monkeypatch.delenv("HF_TOKEN")
    url = "https://public.endpoints.huggingface.cloud"
    stt = _stt(_load(impulse_project, _voice_config(stt={"route": "endpoint", "endpoint_url": url})))
    stt.check_language("en-US")
    asyncio.run(stt.transcribe(wav(), "en-US"))
    assert FakeInferenceClient.instances[-1].kwargs["token"] is None


def test_malformed_local_pipeline_output_is_a_voice_error():
    from impulse_evals.voice import VoiceError
    from impulse_evals.voice.local_hf import pipeline_result

    for output in ({"chunks": []}, {"text": None}, "text", []):
        with pytest.raises(VoiceError):
            pipeline_result(output)


def test_explicit_local_route_without_the_extra(hf_env, impulse_project, monkeypatch):
    from impulse_evals.config import ConfigError

    monkeypatch.setattr("impulse_evals.hf.routes.local_available", lambda kind, model_id=None: False)
    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config(stt={"route": "local"}))).check_language("en-US")
    assert "hf-local" in info.value.message


# ============================================================================================
# Inference Providers and Inference Endpoints (InferenceClient)
# ============================================================================================


def test_stt_on_inference_providers(hf_env, impulse_project):
    stt_model(hf_env)
    FakeInferenceClient.asr_chunks = [
        {"text": "hello", "timestamp": [0.0, 0.4]},
        {"text": "there", "timestamp": [0.5, 0.9]},
    ]
    stt = _stt(_load(impulse_project, _voice_config()))
    stt.check_language("en-US")
    result = asyncio.run(stt.transcribe(wav(), "en-US"))
    client = FakeInferenceClient.instances[-1]
    assert client.kwargs == {"model": None, "provider": "fal-ai", "token": HF_SECRET, "timeout": 7.0}
    assert client.calls[0] == ("asr", {"model": "openai/whisper-large-v3", "bytes": len(wav())})
    assert result.text == "hello from the fake transcription"
    assert [word.word for word in result.words] == ["hello", "there"]
    assert result.words[1].start_ms == 500
    assert len(stt.latencies_ms) == 1
    assert "openai/whisper-large-v3 via providers (fal-ai), 1 calls" in stt.describe()


def test_stt_on_a_dedicated_endpoint(hf_env, impulse_project):
    url = "https://abc.endpoints.huggingface.cloud"
    cfg = _load(impulse_project, _voice_config(stt={"route": "endpoint", "endpoint_url": url}))
    stt = _stt(cfg)
    asyncio.run(stt.transcribe(wav(), "en-US"))
    client = FakeInferenceClient.instances[-1]
    assert client.kwargs["model"] == url
    assert client.kwargs["provider"] is None
    assert client.calls[0][1]["model"] is None
    assert "/api/models/" not in " ".join(hf_env.paths())   # an endpoint needs no Hub lookup


def test_tts_on_inference_providers_returns_wav_and_passes_the_voice(hf_env, impulse_project):
    from conftest import read_wav

    tts_model(hf_env)
    FakeInferenceClient.tts_audio = wav(0.3, 24000)
    tts = _tts(_load(impulse_project, _voice_config(tts={"voice": "af_heart"})))
    tts.check_language("en-US")
    audio = asyncio.run(tts.synthesize("Hello there", "en-US", None))
    assert read_wav(audio)[:3] == (1, 2, 24000)
    call = FakeInferenceClient.instances[-1].calls[0]
    assert call == ("tts", {"model": "hexgrad/Kokoro-82M", "text": "Hello there", "extra_body": {"voice": "af_heart"}})


def test_tts_audio_impulse_cannot_read_is_a_voice_error(hf_env, impulse_project, extra_imports):
    from impulse_evals.voice import VoiceError

    tts_model(hf_env)
    extra_imports.missing("pydub")
    FakeInferenceClient.tts_audio = b"ID3\x04fake-mp3-bytes"
    tts = _tts(_load(impulse_project, _voice_config()))
    with pytest.raises(VoiceError):
        asyncio.run(tts.synthesize("Hi", "en-US", None))


def test_provider_error_is_a_voice_error_with_the_token_redacted(hf_env, impulse_project):
    from impulse_evals.voice import VoiceError

    stt_model(hf_env)
    FakeInferenceClient.error = FakeHTTPError(f"503 Service Unavailable for token {HF_SECRET}", 503)
    stt = _stt(_load(impulse_project, _voice_config()))
    with pytest.raises(VoiceError) as info:
        asyncio.run(stt.transcribe(wav(), "en-US"))
    text = str(info.value)
    assert HF_SECRET not in text
    assert "HTTP 503" in text
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert stt.failures == 1


def test_provider_timeout_is_a_voice_error(hf_env, impulse_project):
    from impulse_evals.voice import VoiceError

    tts_model(hf_env)
    FakeInferenceClient.error = InferenceTimeoutError("timed out")
    tts = _tts(_load(impulse_project, _voice_config()))
    with pytest.raises(VoiceError) as info:
        asyncio.run(tts.synthesize("Hi", "en-US", None))
    assert "timed out after 7 s" in str(info.value)


def test_hosted_route_without_a_token_fails_before_the_run(hf_env, impulse_project, monkeypatch):
    from impulse_evals.config import ConfigError

    stt_model(hf_env)
    monkeypatch.delenv("HF_TOKEN")
    with pytest.raises(ConfigError) as info:
        _stt(_load(impulse_project, _voice_config())).check_language("en-US")
    assert "HF_TOKEN is not set" in info.value.message


def test_token_from_config_toml_is_used(hf_env, impulse_project, monkeypatch):
    from impulse_evals.config import load_project_toml
    from impulse_evals.voice.stt import get_stt_provider

    stt_model(hf_env)
    monkeypatch.delenv("HF_TOKEN")
    impulse_project.write_toml(f'[keys]\nHF_TOKEN = "{HF_SECRET}"\n')
    cfg = _load(impulse_project, _voice_config())
    stt = get_stt_provider(cfg.voice_config, toml=load_project_toml())
    asyncio.run(stt.transcribe(wav(), "en-US"))
    assert FakeInferenceClient.instances[-1].kwargs["token"] == HF_SECRET


# ============================================================================================
# Local route (extends local_hf)
# ============================================================================================


def _fake_transformers(extra_imports, outputs):
    module = types.ModuleType("transformers")
    module.__spec__ = __import__("importlib.machinery").machinery.ModuleSpec("transformers", None)
    module.created = []

    def pipeline(task, model=None, device=None):
        module.created.append((task, model, device))

        def run(inputs, **kwargs):
            return outputs[task](inputs, kwargs)

        return run

    module.pipeline = pipeline
    return extra_imports.module("transformers", module)


def test_local_stt_runs_a_transformers_pipeline_and_prints_the_download_notice(
    hf_env, impulse_project, extra_imports, monkeypatch, capsys, tmp_path
):
    import huggingface_hub.constants as constants

    stt_model(hf_env, providers={}, parameters={"F32": 1_000_000})
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path / "hub-cache"))
    fake = _fake_transformers(extra_imports, {
        "automatic-speech-recognition": lambda inputs, kwargs: {
            "text": " local words ", "chunks": [{"text": "local", "timestamp": (0.0, 0.3)}],
        },
    })
    cfg = _load(impulse_project, _voice_config(stt={"route": "local", "device": "cpu"}))
    stt = _stt(cfg)
    stt.check_language("en-US")
    result = asyncio.run(stt.transcribe(wav(), "en-US"))
    assert fake.created == [("automatic-speech-recognition", "openai/whisper-large-v3", "cpu")]
    assert result.text == "local words"
    assert [word.word for word in result.words] == ["local"]
    printed = capsys.readouterr().out
    assert "not in the local cache yet" in printed
    assert "4.0 MB" in printed and "hub-cache" in printed
    asyncio.run(stt.transcribe(wav(), "en-US"))
    assert capsys.readouterr().out.count("not in the local cache") == 0   # once per model


def test_local_stt_uses_faster_whisper_for_a_faster_whisper_model(hf_env, impulse_project, extra_imports):
    from impulse_evals.voice.local_hf import LocalHFSTT

    extra_imports.package("faster_whisper")
    cfg = _load(impulse_project, _voice_config(stt={"route": "local", "model": "Systran/faster-whisper-small"}))
    stt = _stt(cfg)
    assert isinstance(stt._local_provider(), LocalHFSTT)


def test_local_tts_reuses_local_hf_tts(hf_env, impulse_project, extra_imports, monkeypatch):
    from conftest import read_wav

    monkeypatch.setattr("impulse_evals.voice.local_hf.check_torch", lambda: None)
    tts_model(hf_env, providers={})
    _fake_transformers(extra_imports, {
        "text-to-speech": lambda inputs, kwargs: {"audio": np.zeros(1600, dtype=np.float32) + 0.1, "sampling_rate": 16000},
    })
    cfg = _load(impulse_project, _voice_config(tts={"route": "local", "device": "cpu"}))
    tts = _tts(cfg)
    audio = asyncio.run(tts.synthesize("Hello", "en-US", None))
    assert read_wav(audio)[2] == 16000
    assert tts.route().route == "local"


# ============================================================================================
# Redaction
# ============================================================================================


def test_run_redactor_knows_hf_token_for_hf_voice(hf_env, impulse_project):
    from impulse_evals.runner import config_redactor

    cfg = _load(impulse_project, _voice_config())
    assert HF_SECRET not in config_redactor(cfg, None)(f"echo {HF_SECRET}")


# ============================================================================================
# Live smoke tests (never in CI)
# ============================================================================================


@pytest.mark.skipif(
    not (os.environ.get("HF_TOKEN") and os.environ.get("IMPULSE_HF_LIVE_STT")),
    reason="live smoke test: set HF_TOKEN and IMPULSE_HF_LIVE_STT (a Hub speech-to-text model id)",
)
def test_live_hf_stt_smoke(impulse_project, monkeypatch):  # pragma: no cover
    model = os.environ["IMPULSE_HF_LIVE_STT"]
    monkeypatch.undo()   # this opt-in test needs the network the autouse guard blocks
    monkeypatch.chdir(impulse_project.root)
    stt = _stt(_load(impulse_project, _voice_config(stt={"model": model})))
    stt.check_language("en-US")
    assert isinstance(asyncio.run(stt.transcribe(wav(1.0), "en-US")).text, str)


@pytest.mark.skipif(
    not (os.environ.get("HF_TOKEN") and os.environ.get("IMPULSE_HF_LIVE_TTS")),
    reason="live smoke test: set HF_TOKEN and IMPULSE_HF_LIVE_TTS (a Hub text-to-speech model id)",
)
def test_live_hf_tts_smoke(impulse_project, monkeypatch):  # pragma: no cover
    model = os.environ["IMPULSE_HF_LIVE_TTS"]
    monkeypatch.undo()
    monkeypatch.chdir(impulse_project.root)
    tts = _tts(_load(impulse_project, _voice_config(tts={"model": model})))
    tts.check_language("en-US")
    assert asyncio.run(tts.synthesize("Hello from Impulse.", "en-US", None))[:4] == b"RIFF"
