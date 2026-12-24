# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Offline fakes for the Hugging Face tests (Track B, Step 14): the Hub models API (an
``httpx.MockTransport``) and ``huggingface_hub.InferenceClient``. Nothing reaches the network.

Hub responses follow the documented shapes (https://huggingface.co/docs/inference-providers/hub-api):
``inferenceProviderMapping`` is an object keyed by provider, each value ``{status, providerId, task}``.
"""

from __future__ import annotations

import io
import json
import math
import struct
import wave
from urllib.parse import unquote

import httpx


def wav(seconds=0.2, rate=16000):
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)
    return buffer.getvalue()


class FakeHub:
    def __init__(self):
        self.models = {}
        self.whoami = {"name": "tester", "auth": {"accessToken": {"role": "fineGrained",
                       "fineGrained": {"global": ["inference.serverless.write"], "scoped": []}}}}
        self.access = {}          # model id -> HTTP status for the gated file check
        self.requests = []
        self.fail_with = None     # an exception class raised for every request (network down)
        self.transport = httpx.MockTransport(self._handle)

    def add(self, model_id, *, pipeline_tag, providers=None, gated=False, license="apache-2.0",
            language=("en",), library="transformers", parameters=None, tags=()):
        info = {
            "id": model_id,
            "pipeline_tag": pipeline_tag,
            "gated": gated,
            "inferenceProviderMapping": {
                name: {"status": status, "providerId": model_id, "task": task}
                for name, (status, task) in (providers or {}).items()
            },
            "cardData": {"license": license, "language": list(language)},
            "library_name": library,
            "tags": list(tags),
            "siblings": [{"rfilename": "config.json"}, {"rfilename": "model.safetensors"}],
        }
        if parameters:
            info["safetensors"] = {"parameters": parameters}
        self.models[model_id] = info
        return info

    def _handle(self, request):
        self.requests.append(request)
        if self.fail_with is not None:
            raise self.fail_with("fake network failure", request=request)
        path = unquote(request.url.path)
        if path == "/api/whoami-v2":
            if self.whoami is None:
                return httpx.Response(401, json={"error": "Invalid credentials"})
            return httpx.Response(200, json=self.whoami)
        if path == "/api/models":
            params = request.url.params
            tag = params.get("pipeline_tag")
            provider = params.get("inference_provider")
            search = params.get("search")
            language = params.get("filter")
            found = []
            for info in self.models.values():
                if tag and info["pipeline_tag"] != tag:
                    continue
                if provider and provider not in info["inferenceProviderMapping"]:
                    continue
                if search and search.lower() not in info["id"].lower():
                    continue
                if language and language not in info["cardData"]["language"]:
                    continue
                found.append(info)
            return httpx.Response(200, json=found[: int(params.get("limit", "20"))])
        if path.startswith("/api/models/"):
            model_id = path[len("/api/models/"):]
            if model_id in self.models:
                return httpx.Response(200, json=self.models[model_id])
            return httpx.Response(404, json={"error": "Repository not found"})
        if "/resolve/main/" in path:
            model_id = path.lstrip("/").split("/resolve/main/")[0]
            return httpx.Response(self.access.get(model_id, 200))
        return httpx.Response(404, json={"error": f"no route {path}"})

    def paths(self):
        return [unquote(request.url.path) for request in self.requests]


class InferenceTimeoutError(Exception):
    """Same class name as huggingface_hub's, which the provider recognises by name."""


class FakeHTTPError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.response = type("Response", (), {"status_code": status})()


class FakeInferenceClient:
    """Stands in for ``huggingface_hub.InferenceClient``; class-level records and scripts."""

    instances = []
    asr_text = "hello from the fake transcription"
    asr_chunks = None
    tts_audio = None
    error = None

    def __init__(self, model=None, *, provider=None, token=None, api_key=None, timeout=None, **kwargs):
        self.kwargs = {"model": model, "provider": provider, "token": token or api_key, "timeout": timeout}
        self.calls = []
        FakeInferenceClient.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []
        cls.asr_text = "hello from the fake transcription"
        cls.asr_chunks = None
        cls.tts_audio = None
        cls.error = None

    def automatic_speech_recognition(self, audio, *, model=None, extra_body=None):
        self.calls.append(("asr", {"model": model, "bytes": len(audio)}))
        if FakeInferenceClient.error is not None:
            raise FakeInferenceClient.error
        return {"text": FakeInferenceClient.asr_text, "chunks": FakeInferenceClient.asr_chunks}

    def text_to_speech(self, text, *, model=None, extra_body=None):
        self.calls.append(("tts", {"model": model, "text": text, "extra_body": extra_body}))
        if FakeInferenceClient.error is not None:
            raise FakeInferenceClient.error
        return FakeInferenceClient.tts_audio if FakeInferenceClient.tts_audio is not None else wav()


def stt_model(hub, model_id="openai/whisper-large-v3", **kwargs):
    kwargs.setdefault("providers", {"fal-ai": ("live", "automatic-speech-recognition")})
    return hub.add(model_id, pipeline_tag="automatic-speech-recognition", **kwargs)


def tts_model(hub, model_id="hexgrad/Kokoro-82M", **kwargs):
    kwargs.setdefault("providers", {"fal-ai": ("live", "text-to-speech")})
    return hub.add(model_id, pipeline_tag="text-to-speech", **kwargs)


def llm_model(hub, model_id="deepseek-ai/DeepSeek-R1", **kwargs):
    kwargs.setdefault("providers", {"together": ("live", "conversational")})
    return hub.add(model_id, pipeline_tag="text-generation", **kwargs)


def dumps(value):
    return json.dumps(value)
