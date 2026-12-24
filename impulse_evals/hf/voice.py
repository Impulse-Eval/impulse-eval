# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The ``huggingface`` voice provider: ``voice_config.stt`` / ``voice_config.tts`` with
``provider: huggingface`` (Track B, Step 14).

Routes (``hf.routes.resolve_route``, resolved once per provider before the run starts, in
``check_language``):

- ``providers``: Inference Providers through ``huggingface_hub.InferenceClient(provider=<name>,
  api_key=<token>, timeout=voice_config.timeout_s)``: ``automatic_speech_recognition(audio, model=id)``
  and ``text_to_speech(text, model=id)``. Needs a token (``HF_TOKEN``).
- ``endpoint``: a dedicated Inference Endpoint: ``InferenceClient(model=endpoint_url, ...)``.
- ``local``: the existing ``local_hf`` code: ``LocalHFTTS`` (transformers text-to-speech pipeline),
  ``LocalHFSTT`` (faster-whisper models) or ``LocalHFPipelineSTT`` (any other Hub speech-to-text
  model, transformers pipeline). Before the first download of a model, the download size and the cache
  folder (``HF_HOME``) are printed.

Audio: TTS output (WAV, FLAC, MP3, ...) becomes a mono 16-bit WAV (``audio_utils.ensure_wav``; formats
other than WAV need the ``voice`` extra and ffmpeg); STT input is sent as WAV. Every hosted call's
latency is recorded per provider (``latencies_ms``) and summarised in the run's model notes. Any failure
is a ``VoiceError`` with the token and URL credentials redacted (the runner then keeps the turn for
STT, or records a scenario error for TTS): never a verdict.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from typing import TYPE_CHECKING, Any, Callable, Optional

from impulse_evals.config import ConfigError, is_placeholder, redact, url_credentials
from impulse_evals.hf.config import HFUse, hf_token
from impulse_evals.hf.hub import HubClient, HubError, human_size, size_bytes
from impulse_evals.hf.routes import Route, resolve_route, uses_faster_whisper
from impulse_evals.models import STTResult, WordTiming
from impulse_evals.voice import VoiceError
from impulse_evals.voice.stt import STTProvider
from impulse_evals.voice.tts import TTSProvider

if TYPE_CHECKING:
    from impulse_evals.config import TomlConfig

HUB_MISSING = "the Hugging Face voice provider needs huggingface_hub: pip install huggingface_hub"
TOKEN_MISSING = (
    "HF_TOKEN is not set: hosted Hugging Face routes need a token with the 'Make calls to Inference "
    "Providers' permission (https://huggingface.co/settings/tokens). Set the environment variable HF_TOKEN, "
    "add it to [keys] in .impulse/config.toml, or run hf auth login."
)
_NOTICED: set[str] = set()   # models whose download notice was printed in this process


def _use(block: Any, side: str) -> HFUse:
    provider = (block.hf_provider or "auto").strip()
    model = (block.model or "").strip()
    return HFUse(
        role=side,
        kind=side,
        field=f"voice_config.{side}.model",
        model=model,
        model_id=None if is_placeholder(model) else model,
        route=(block.route or "auto").strip(),
        provider=None if provider in ("", "auto") else provider,
        endpoint_url=(block.endpoint_url or "").strip() or None,
    )


class _HFVoice:
    """Shared route resolution, client creation, latency records and error texts."""

    side = ""

    def __init__(
        self,
        block: Any,
        *,
        timeout_s: float,
        toml: Optional[TomlConfig] = None,
        hub_factory: Optional[Callable[[], HubClient]] = None,
        client_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.block = block
        self.use = _use(block, self.side)
        self._timeout_s = timeout_s
        self._toml = toml
        self._hub_factory = hub_factory
        self._client_factory = client_factory
        self._route: Optional[Route] = None
        self._client: Any = None
        self._local: Any = None
        self._lock = threading.Lock()
        self.latencies_ms: list[float] = []
        self.failures = 0

    # -- route --------------------------------------------------------------------------------------

    def route(self) -> Route:
        if self._route is None:
            token, _ = hf_token(self._toml)
            factory = self._hub_factory or (lambda: HubClient(token))
            self._route = resolve_route(self.use, hub_factory=factory)
        return self._route

    def describe(self) -> str:
        """``<model> via <route>`` for the run's model notes."""
        model = self.use.model_id or "(endpoint)"
        route = self._route.describe() if self._route is not None else f"{self.use.route} (not resolved)"
        text = f"{model} via {route}"
        if self.latencies_ms:
            mean = sum(self.latencies_ms) / len(self.latencies_ms)
            text += f", {len(self.latencies_ms)} calls, mean {mean:.0f} ms, max {max(self.latencies_ms):.0f} ms"
        if self.failures:
            text += f", {self.failures} failed"
        return text

    # -- hosted client ----------------------------------------------------------------------------------

    def _token(self) -> str:
        token, _ = hf_token(self._toml)
        if not token:
            raise ConfigError(f"voice_config.{self.side}.route", TOKEN_MISSING)
        return token

    def _hosted_client(self) -> Any:
        if self._client is not None:
            return self._client
        route = self.route()
        # Inference Providers need a token; a dedicated endpoint may be public, so its token is optional.
        token = self._token() if route.route == "providers" else hf_token(self._toml)[0]
        factory = self._client_factory
        if factory is None:
            try:
                from huggingface_hub import InferenceClient
            except ImportError:
                raise ConfigError(f"voice_config.{self.side}.provider", HUB_MISSING) from None
            factory = InferenceClient
        if route.route == "endpoint":
            self._client = factory(model=self.use.endpoint_url, api_key=token, timeout=self._timeout_s)
        else:
            self._client = factory(provider=route.provider or "auto", api_key=token, timeout=self._timeout_s)
        return self._client

    def _secrets(self) -> list[str]:
        token, _ = hf_token(self._toml)
        values = [token] if token else []
        return values + url_credentials(self.use.endpoint_url)

    def _error(self, action: str, exc: BaseException) -> VoiceError:
        kind = type(exc).__name__
        if kind == "InferenceTimeoutError" or isinstance(exc, TimeoutError):
            text = f"Hugging Face {action} timed out after {self._timeout_s:g} s ({self.describe()})"
        else:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            where = f" (HTTP {status})" if status else ""
            detail = " ".join(str(exc).split())[:300]
            text = f"Hugging Face {action} failed{where} with {self.describe()}: {kind}: {detail}"
        return VoiceError(redact(text, extra_values=self._secrets()))

    def _timed(self, call: Callable[[], Any], action: str) -> Any:
        started = time.perf_counter()
        error: Optional[VoiceError] = None
        try:
            result = call()
        except VoiceError:
            self.failures += 1
            raise
        except ConfigError:
            raise
        except Exception as exc:  # noqa: BLE001 - provider errors, HTTP errors, timeouts
            self.failures += 1
            error = self._error(action, exc)
        if error is not None:
            raise error   # outside the except block: the original (whose text may hold a key) is not chained
        self.latencies_ms.append((time.perf_counter() - started) * 1000.0)
        return result

    # -- local ------------------------------------------------------------------------------------------

    def _download_notice(self) -> None:
        """Print the download size and the cache folder once, before a model's first download."""
        model = self.use.model_id
        if not model or model in _NOTICED or (self.side == "stt" and uses_faster_whisper(model) and "/" not in model):
            return
        _NOTICED.add(model)
        try:
            from huggingface_hub import constants

            cache = str(constants.HF_HUB_CACHE)
        except Exception:  # noqa: BLE001
            return
        from pathlib import Path

        folder = Path(cache) / ("models--" + model.replace("/", "--"))
        if folder.is_dir():
            return
        size = None
        token, _ = hf_token(self._toml)
        try:
            size = size_bytes((self._hub_factory or (lambda: HubClient(token)))().model_info(model))
        except HubError:
            size = None
        _print(
            f"Hugging Face: {model} is not in the local cache yet; the first use downloads about "
            f"{human_size(size)} to {cache} (set HF_HOME to change the cache folder)."
        )


def _print(message: str) -> None:
    stream = sys.stdout
    if stream is None:
        return
    try:
        print(message, file=stream, flush=True)
    except UnicodeEncodeError:
        print(message.encode("ascii", "backslashreplace").decode("ascii"), file=stream, flush=True)


class HuggingFaceSTT(_HFVoice, STTProvider):
    name = "huggingface"
    side = "stt"

    def check_language(self, language: str) -> None:
        route = self.route()   # ConfigError before the run when no route can serve the model
        if route.route == "local":
            self._local_provider().check_language(language)
            self._download_notice()   # before the run, never inside a turn
        elif route.route == "providers":
            self._token()

    def _local_provider(self) -> STTProvider:
        if self._local is None:
            from impulse_evals.voice.local_hf import LocalHFPipelineSTT, LocalHFSTT

            model = self.use.model_id or ""
            self._local = LocalHFSTT(self.block) if uses_faster_whisper(model) else LocalHFPipelineSTT(self.block)
        return self._local

    async def transcribe(self, audio: bytes, language: str) -> STTResult:
        route = self.route()
        if route.route == "local":
            started = time.perf_counter()
            result = await self._local_provider().transcribe(audio, language)
            self.latencies_ms.append((time.perf_counter() - started) * 1000.0)
            return result
        client = self._hosted_client()
        model = None if route.route == "endpoint" else self.use.model_id
        output = await asyncio.to_thread(
            self._timed, lambda: client.automatic_speech_recognition(audio, model=model), "speech-to-text"
        )
        return asr_result(output)


class HuggingFaceTTS(_HFVoice, TTSProvider):
    name = "huggingface"
    side = "tts"

    def check_language(self, language: str) -> None:
        route = self.route()
        if route.route == "local":
            self._local_provider().check_language(language)
            self._download_notice()   # before the run, never inside a turn
        elif route.route == "providers":
            self._token()

    def _local_provider(self) -> TTSProvider:
        if self._local is None:
            from impulse_evals.voice.local_hf import LocalHFTTS

            self._local = LocalHFTTS(self.block)
        return self._local

    async def synthesize(self, text: str, language: str, voice: Optional[str]) -> bytes:
        route = self.route()
        if route.route == "local":
            started = time.perf_counter()
            audio = await self._local_provider().synthesize(text, language, voice)
            self.latencies_ms.append((time.perf_counter() - started) * 1000.0)
            return audio
        client = self._hosted_client()
        model = None if route.route == "endpoint" else self.use.model_id
        chosen = voice or self.block.voice
        extra = {"voice": chosen} if chosen else None

        def call() -> Any:
            if extra:
                return client.text_to_speech(text, model=model, extra_body=extra)
            return client.text_to_speech(text, model=model)

        data = await asyncio.to_thread(self._timed, call, "text-to-speech")
        return tts_wav(data)


def asr_result(output: Any) -> STTResult:
    """``STTResult`` from ``InferenceClient.automatic_speech_recognition`` output (an object or a dict
    with ``text`` and optional ``chunks`` of ``{text, timestamp: [start_s, end_s]}``)."""
    text = getattr(output, "text", None)
    chunks = getattr(output, "chunks", None)
    if isinstance(output, dict):
        text, chunks = output.get("text"), output.get("chunks")
    if not isinstance(text, str):
        raise VoiceError("Hugging Face speech-to-text returned no text")
    words: list[WordTiming] = []
    for chunk in chunks or []:
        word = getattr(chunk, "text", None) if not isinstance(chunk, dict) else chunk.get("text")
        stamp = getattr(chunk, "timestamp", None) if not isinstance(chunk, dict) else chunk.get("timestamp")
        if not isinstance(word, str) or not word.strip() or " " in word.strip():
            continue
        if not isinstance(stamp, (list, tuple)) or len(stamp) < 2:
            continue
        try:
            start, end = float(stamp[0]), float(stamp[1])
        except (TypeError, ValueError):
            continue
        words.append(WordTiming(word=word.strip(), start_ms=round(start * 1000), end_ms=round(end * 1000), confidence=0.0))
    return STTResult(text=text.strip(), confidence=None, words=words)


def tts_wav(data: Any) -> bytes:
    """``text_to_speech`` output as mono 16-bit WAV bytes (any container the voice pipeline reads)."""
    from impulse_evals.voice.audio_utils import ensure_wav

    if not isinstance(data, (bytes, bytearray)) or not data:
        raise VoiceError("Hugging Face text-to-speech returned no audio")
    try:
        return ensure_wav(bytes(data))
    except VoiceError:
        raise
    except Exception as exc:  # noqa: BLE001 - e.g. MP3 without pydub / ffmpeg
        raise VoiceError(
            "Hugging Face text-to-speech returned audio Impulse cannot convert to WAV "
            f"({type(exc).__name__}); install the voice extra and ffmpeg: pip install \"impulse-evals[voice]\""
        ) from None
