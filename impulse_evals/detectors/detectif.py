# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Detectif providers (REST only; formats confirmed from the live docs, see FEATURE-AUDIT.md, Track D).

- ``DeepfakeDetector`` (VOICE-045, Aletheia): ``POST {base_url}/v1/deepfake/detect``, multipart
  ``file``, form ``store_audio=false`` by default. Up to 300 s per upload and at least 2 s of speech:
  Impulse measures the speech locally first and never sends less than ``min_speech_s``. The answer's
  ``result.verdict`` (``real`` / ``fake``) decides; ``result.score`` (0-1) is the value a threshold
  compares (only a ``fake`` verdict can cross it). Any other verdict is "detector unavailable".
- ``CallAnswerDetector`` (VOICE-047, Noesis): ``POST {base_url}/v1/detect/file``, multipart ``file``
  (a WAV made locally: any input is converted to 16-bit PCM WAV), form ``record=false`` and
  ``transcripts=false`` by default, optional ``language`` and ``remote_channel``. The answer streams a
  newline about every 5 s, then one JSON object (``type: result`` or ``type: error``); it takes about
  as long as the recording (at most about a minute is analysed), so the timeout is long and every
  keep-alive newline is reported as progress. The call ID is never sent.
- ``map_call_answer``: Noesis labels to the triage labels of ``impulse_evals.datasets.call_answer``.

Both send ``Authorization: Bearer $DETECTIF_API_KEY`` (never in a URL), an ``Idempotency-Key`` that
stays the same across retries, share one rate limiter (Detectif's limits are per account), and retry
HTTP 429 / 502 / 503 / 504 with ``Retry-After``. Errors carry the HTTP status and Detectif's
``error.code`` only.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import uuid
from collections.abc import Callable, Mapping
from typing import Any, Literal, Optional

from impulse_evals.detectors.audio import (
    cut_segments,
    load_mono,
    speech_seconds,
    to_wav,
)
from impulse_evals.detectors.base import AudioInput, Detection, DetectorUnavailable
from impulse_evals.detectors.http import (
    RETRY_STATUSES,
    Sleep,
    _retry_after,
    error_code,
    limiter,
    post_with_retries,
)

__all__ = [
    "KEY_ENV",
    "CallAnswerDetector",
    "DeepfakeDetector",
    "map_call_answer",
    "parse_noesis_body",
]

KEY_ENV = "DETECTIF_API_KEY"
LIMITER_KEY = "detectif"
DEEPFAKE_MAX_S = 300.0
NOESIS_MIN_S = 1.0
NOESIS_SEND_S = 90.0                     # only the first minute is analysed; a little more is sent
NOESIS_RATE = 16000
# 409: a request with the same Idempotency-Key is still running (a retry after a dropped stream):
# wait and send the same request again to get its result.
DETECTIF_RETRY_STATUSES = (*RETRY_STATUSES, 409)
SYNTHETIC_NOTE =" (synthetic audio: Impulse's or the agent's text-to-speech; a 'fake' verdict is expected)"

# Noesis label -> triage label (datasets.call_answer). Labels not listed (call_screener, ai_agent, the
# spec's generic "machine", unknown) stay "unknown": they are not clearly "voicemail, IVR or nobody".
CALL_ANSWER_MAP = {
    "human": "human",
    "voicemail": "voicemail",
    "ivr": "ivr",
    "hold": "ivr",
    "announcement": "no_answer",
    "unavailable": "no_answer",
}


def _key() -> str:
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise DetectorUnavailable(f"{KEY_ENV} is not set")
    return key


def _finite01(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and 0.0 <= number <= 1.0 else None


# ------------------------------------------------------------------------------------------------
# Deepfake (Aletheia)
# ------------------------------------------------------------------------------------------------


class DeepfakeDetector:
    metric_id = "VOICE-045"
    metric_name = "AI-generated speech (Detectif)"
    fail_when: Literal["above", "below"] = "above"
    value_unit = ""

    def __init__(self, config: Any, transport: Any = None, sleep: Sleep = asyncio.sleep, progress: Optional[Callable[[str], None]] = None) -> None:
        self.config = config
        self.name = config.name or "detectif_deepfake"
        self.transport = transport
        self.sleep = sleep
        self.progress = progress

    def prepare(self, audio: AudioInput) -> tuple[bytes, float, float]:
        """``(wav, seconds, speech seconds)`` of what would be sent; raises ``DetectorUnavailable``
        when it is too short (nothing is sent then)."""
        from impulse_evals.detectors.audio import load_stereo

        remote = getattr(self.config, "remote_channel", None)
        limit = DEEPFAKE_MAX_S
        if audio.kind == "dataset" and remote is None and audio.caller_segments_ms:
            limit = max(DEEPFAKE_MAX_S, max(end for _start, end in audio.caller_segments_ms) / 1000 + 1)
        data = audio.read_bytes(max_seconds=limit)   # a long recording is never decoded whole
        stereo = load_stereo(data) if audio.kind == "dataset" and remote is not None else None
        if stereo is not None:   # a real call's stereo recording: only the other party's channel
            samples, rate = stereo[0][:, remote].astype("float32"), stereo[1]
        else:
            samples, rate = load_mono(data)
            if audio.kind == "dataset":   # a mono recording holds the agent too: only the caller's turns
                if not audio.caller_segments_ms:
                    raise DetectorUnavailable(
                        "the recording has no caller turn timestamps (start_ms / end_ms) and is not a stereo "
                        "recording with remote_channel set: the agent's synthetic voice would decide the "
                        "verdict, so nothing was sent"
                    )
                samples = cut_segments(samples, rate, audio.caller_segments_ms, DEEPFAKE_MAX_S)
        samples = samples[: int(DEEPFAKE_MAX_S * rate)]
        speech = speech_seconds(samples, rate)
        if speech < self.config.min_speech_s:
            raise DetectorUnavailable(
                f"only about {speech:.1f} s of speech; Detectif needs at least {self.config.min_speech_s:g} s (nothing was sent)"
            )
        return to_wav(samples, rate), len(samples) / rate, speech

    async def detect(self, audio: AudioInput) -> Detection:
        import httpx

        key = _key()
        wav, seconds, speech = self.prepare(audio)
        url = self.config.base_url.rstrip("/") + "/v1/deepfake/detect"
        async with limiter(LIMITER_KEY, self.config.max_per_minute, self.config.max_concurrent):
            async with httpx.AsyncClient(timeout=self.config.timeout_s, transport=self.transport, follow_redirects=False) as client:
                response = await post_with_retries(
                    client, url, headers={"Authorization": f"Bearer {key}"},
                    files={"file": ("audio.wav", wav, "audio/wav")},
                    data={"store_audio": "true" if self.config.store_audio else "false"},
                    max_retries=self.config.max_retries, idempotency_key=str(uuid.uuid4()), sleep=self.sleep,
                    on_retry=self.progress, retry_statuses=DETECTIF_RETRY_STATUSES,
                )
        if response.status_code >= 400:
            raise DetectorUnavailable(error_code(response))
        try:
            body = response.json()
        except Exception:
            raise DetectorUnavailable("the answer is not JSON") from None
        result = body.get("result") if isinstance(body, Mapping) else None
        if not isinstance(result, Mapping):
            raise DetectorUnavailable("the answer has no result")
        verdict = result.get("verdict")
        score = _finite01(result.get("score"))
        if verdict not in ("real", "fake") or score is None:
            raise DetectorUnavailable("the answer has no real / fake verdict with a score")
        scored = result.get("scored_seconds") if isinstance(result.get("scored_seconds"), (int, float)) else None
        note = SYNTHETIC_NOTE if audio.synthetic else ""
        reliability = " (under 10 s of speech: less reliable)" if speech < 10 else ""
        return Detection(
            value=score, label=verdict, flagged=verdict == "fake", can_fail=verdict == "fake",
            summary=(
                f"Detectif: {verdict} (score {score:.2f}) on {scored if scored is not None else round(seconds, 1)} s of "
                f"{audio.kind} audio, about {speech:.0f} s of speech{reliability}{note}"
            ),
            details={
                "operation_id": body.get("operation_id") if isinstance(body.get("operation_id"), str) else None,
                "model_version": (body.get("model") or {}).get("version") if isinstance(body.get("model"), Mapping) else None,
            },
        )


# ------------------------------------------------------------------------------------------------
# Call answer (Noesis)
# ------------------------------------------------------------------------------------------------


def parse_noesis_body(raw: bytes) -> dict[str, Any]:
    """The final JSON object of a Noesis file response (keep-alive newlines skipped); raises
    ``DetectorUnavailable`` for an error object or anything malformed."""
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        raise DetectorUnavailable("the answer was empty (the connection ended before the result)")
    try:
        data = json.loads(text)
    except ValueError:
        lines = [line for line in text.splitlines() if line.strip()]
        try:
            data = json.loads(lines[-1]) if lines else None
        except ValueError:
            data = None
    if not isinstance(data, Mapping):
        raise DetectorUnavailable("the answer is not a JSON object")
    if data.get("type") == "error":
        code = data.get("code")
        code = code if isinstance(code, str) and code.replace("_", "").isalnum() and len(code) <= 64 else "error"
        raise DetectorUnavailable(f"Noesis analysis failed ({code})")
    if data.get("type") != "result" or not isinstance(data.get("timeline"), list):
        raise DetectorUnavailable("the answer is not a Noesis result")
    return dict(data)


def map_call_answer(result: Mapping[str, Any]) -> tuple[str, float, str]:
    """``(triage label, confidence, detail)`` from a Noesis result's ``final`` answer."""
    final = result.get("final")
    if final is None:
        return "unknown", 0.0, "detectif_call_answer: no speech heard"
    if not isinstance(final, Mapping) or not isinstance(final.get("label"), str):
        return "unknown", 0.0, "detector unavailable (malformed final answer)"
    raw = final["label"].strip().lower()
    confidence = _finite01(final.get("confidence"))
    label = CALL_ANSWER_MAP.get(raw, "unknown")
    if confidence is None:
        return "unknown", 0.0, f"detectif_call_answer: {raw} without a valid confidence"
    return label, confidence, f"detectif_call_answer: {raw} ({final.get('category', '?')}, confidence {confidence:.2f})"


def _timeline_text(result: Mapping[str, Any]) -> str:
    steps = []
    for item in result.get("timeline") or []:
        if isinstance(item, Mapping) and isinstance(item.get("label"), str) and isinstance(item.get("t"), (int, float)):
            steps.append(f"{item['label']}@{float(item['t']):.1f}s")
    return " -> ".join(steps[:8]) or "no answer events"


class CallAnswerDetector:
    metric_id = "VOICE-047"
    metric_name = "Who answered (Detectif)"
    fail_when: Literal["above", "below"] = "above"
    value_unit = ""

    def __init__(self, config: Any, transport: Any = None, sleep: Sleep = asyncio.sleep, progress: Optional[Callable[[str], None]] = None) -> None:
        self.config = config
        self.name = config.name or "detectif_call_answer"
        self.transport = transport
        self.sleep = sleep
        self.progress = progress

    def prepare(self, audio: AudioInput) -> tuple[bytes, float, Optional[int]]:
        """``(wav, seconds, remote_channel)``: a 16-bit PCM WAV at 16 kHz (mono, or stereo when a
        ``remote_channel`` is configured and the recording is stereo), at most 90 s."""
        from impulse_evals.detectors.audio import load_stereo

        data = audio.read_bytes(max_seconds=NOESIS_SEND_S)
        remote = getattr(self.config, "remote_channel", None)
        stereo = load_stereo(data) if remote is not None else None
        if stereo is not None:
            samples, rate = stereo
            channel = remote
        else:
            samples, rate = load_mono(data)
            channel = None
        from impulse_evals.voice.audio_utils import encode_wav, resample

        samples = samples[: int(NOESIS_SEND_S * rate)]
        if rate != NOESIS_RATE:
            samples = resample(samples, rate, NOESIS_RATE) if samples.ndim == 1 else _resample_columns(samples, rate)
        seconds = len(samples) / NOESIS_RATE
        if seconds < NOESIS_MIN_S:
            raise DetectorUnavailable(f"the recording is shorter than {NOESIS_MIN_S:g} s (nothing was sent)")
        return encode_wav(samples, NOESIS_RATE), seconds, channel

    async def _request(self, client: Any, url: str, headers: dict[str, str], wav: bytes, data: dict[str, str]) -> bytes:
        """The response body of one upload, streamed (keep-alive newlines reported as progress),
        retried on 429 / 502 / 503 / 504 and network errors with the same Idempotency-Key."""
        import httpx

        headers = {**headers, "Idempotency-Key": str(uuid.uuid4())}
        last = "no attempt"
        for attempt in range(self.config.max_retries + 1):
            response = None
            try:
                async with client.stream("POST", url, headers=headers, files={"file": ("call.wav", wav, "audio/wav")}, data=data) as response:
                    if response.status_code in DETECTIF_RETRY_STATUSES:
                        await response.aread()
                        last = error_code(response)
                    elif response.status_code >= 400:
                        await response.aread()
                        raise DetectorUnavailable(error_code(response))
                    else:
                        chunks: list[bytes] = []
                        waited = 0
                        async for chunk in response.aiter_bytes():
                            chunks.append(chunk)
                            if chunk.strip() == b"" and self.progress is not None:
                                waited += 5
                                self.progress(f"Detectif call answer: still analysing (about {waited} s)")
                        return b"".join(chunks)
            except httpx.TimeoutException:
                last = "timed out"
            except httpx.TransportError as exc:
                last = f"network error ({type(exc).__name__})"
            if attempt < self.config.max_retries:
                wait = _retry_after(response, attempt)
                if self.progress is not None:
                    self.progress(f"Detectif call answer: {last}; retrying in {wait:.0f} s")
                await self.sleep(wait)
        raise DetectorUnavailable(f"{last} after {self.config.max_retries + 1} attempts")

    async def analyse(self, audio: AudioInput) -> dict[str, Any]:
        """The Noesis result object for ``audio``; raises ``DetectorUnavailable``."""
        import httpx

        key = _key()
        wav, _seconds, channel = self.prepare(audio)
        data = {"record": "true" if self.config.record else "false", "transcripts": "false"}
        if self.config.language:
            data["language"] = self.config.language
        if channel is not None:
            data["remote_channel"] = str(channel)
        url = self.config.base_url.rstrip("/") + "/v1/detect/file"
        # Long total time (the answer takes as long as the call); 30 s between bytes (a newline comes every 5 s).
        timeout = httpx.Timeout(30.0, connect=15.0, write=60.0)
        async with limiter(LIMITER_KEY, self.config.max_per_minute, self.config.max_concurrent):
            async with httpx.AsyncClient(timeout=timeout, transport=self.transport, follow_redirects=False) as client:
                try:
                    raw = await asyncio.wait_for(
                        self._request(client, url, {"Authorization": f"Bearer {key}"}, wav, data), self.config.timeout_s
                    )
                except asyncio.TimeoutError:
                    raise DetectorUnavailable(f"no answer within {self.config.timeout_s:g} s") from None
        return parse_noesis_body(raw)

    async def detect(self, audio: AudioInput) -> Detection:
        result = await self.analyse(audio)
        label, confidence, detail = map_call_answer(result)
        final = result.get("final")
        note = SYNTHETIC_NOTE.replace("; a 'fake' verdict is expected", "") if audio.synthetic else ""
        if final is None:
            return Detection(value=None, label="no speech heard", summary=f"Detectif: no speech heard{note}",
                             details={"triage_label": label, "detail": detail})
        if not isinstance(final, Mapping) or not isinstance(final.get("label"), str) or _finite01(final.get("confidence")) is None:
            raise DetectorUnavailable("the answer has no valid final label and confidence")
        raw = final["label"]
        category = final.get("category") if isinstance(final.get("category"), str) else "unknown"
        return Detection(
            value=confidence, label=raw, confidence=confidence, flagged=category == "machine",
            summary=f"Detectif: {raw} ({category}, confidence {confidence:.2f}); timeline {_timeline_text(result)}{note}",
            details={"triage_label": label, "detail": detail},
        )


def _resample_columns(samples: Any, rate: int) -> Any:
    import numpy as np

    from impulse_evals.voice.audio_utils import resample

    return np.stack([resample(samples[:, index], rate, NOESIS_RATE) for index in range(samples.shape[1])], axis=1)
