# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""HTTP plumbing for detectors, and VOICE-043, the vendor-neutral HTTP detector template.

``RateLimiter``: at most ``max_concurrent`` requests at once and ``max_per_minute`` started in any
60 s window, per limiter key and event loop (one per service, shared by every detector of that
service in a run). ``post_with_retries``: one upload with an ``Idempotency-Key`` (the same key on
every retry, so a retried upload is never billed twice), retrying HTTP 429 / 503 (honouring
``Retry-After``, at most 60 s), 502 / 504 and network errors, with exponential backoff.

Keys come from environment variables and travel only in headers; error texts carry the HTTP status
and the service's ``error.code`` at most, never a response body, a header or a key.
"""

from __future__ import annotations

import asyncio
import math
import os
import time
import uuid
import weakref
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Literal, Optional

from impulse_evals.detectors.base import AudioInput, Detection, DetectorUnavailable

__all__ = [
    "RETRY_STATUSES",
    "HTTPDetector",
    "RateLimiter",
    "dotted",
    "error_code",
    "limiter",
    "post_with_retries",
]

RETRY_STATUSES = (429, 502, 503, 504)
MAX_RETRY_AFTER_S = 60.0
BACKOFF_BASE_S = 1.0

Sleep = Callable[[float], Awaitable[None]]


class RateLimiter:
    """``max_concurrent`` at once and ``max_per_minute`` per rolling minute."""

    def __init__(self, max_per_minute: int, max_concurrent: int, clock: Callable[[], float] = time.monotonic, sleep: Sleep = asyncio.sleep) -> None:
        self.max_per_minute = max(1, int(max_per_minute))
        self._semaphore = asyncio.Semaphore(max(1, int(max_concurrent)))
        self._starts: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._clock = clock
        self._sleep = sleep

    async def __aenter__(self) -> RateLimiter:
        await self._semaphore.acquire()
        try:
            await self._wait_for_slot()
        except BaseException:
            self._semaphore.release()
            raise
        return self

    async def __aexit__(self, *exc: Any) -> None:
        self._semaphore.release()

    async def _wait_for_slot(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._starts and now - self._starts[0] >= 60.0:
                    self._starts.popleft()
                if len(self._starts) < self.max_per_minute:
                    self._starts.append(now)
                    return
                await self._sleep(max(0.05, 60.0 - (now - self._starts[0])))


# Per event loop (weakly held: a finished asyncio.run's limiters go with its loop).
_LIMITERS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, RateLimiter]] = weakref.WeakKeyDictionary()


def limiter(key: str, max_per_minute: int, max_concurrent: int) -> RateLimiter:
    """The shared limiter of ``key`` in the running event loop (the first caller's limits apply)."""
    per_loop = _LIMITERS.setdefault(asyncio.get_running_loop(), {})
    found = per_loop.get(key)
    if found is None:
        found = per_loop[key] = RateLimiter(max_per_minute, max_concurrent)
    return found


def error_code(response: Any) -> str:
    """``HTTP <status>`` plus the service's ``error.code`` when its JSON body has one."""
    text = f"HTTP {response.status_code}"
    try:
        body = response.json()
    except Exception:
        return text
    code = None
    if isinstance(body, Mapping):
        error = body.get("error")
        code = error.get("code") if isinstance(error, Mapping) else body.get("code")
    if isinstance(code, str) and code.replace("_", "").isalnum() and len(code) <= 64:
        text += f" {code}"
    return text


def _retry_after(response: Any, attempt: int) -> float:
    value = response.headers.get("retry-after") if response is not None else None
    try:
        seconds = float(value) if value is not None else math.nan
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds < 0:
        seconds = BACKOFF_BASE_S * (2 ** attempt)
    return min(seconds, MAX_RETRY_AFTER_S)


async def post_with_retries(
    client: Any,
    url: str,
    *,
    headers: Mapping[str, str],
    files: Mapping[str, Any],
    data: Mapping[str, str],
    max_retries: int,
    idempotency_key: Optional[str] = None,
    sleep: Sleep = asyncio.sleep,
    on_retry: Optional[Callable[[str], None]] = None,
    retry_statuses: tuple[int, ...] = RETRY_STATUSES,
) -> Any:
    """The final response of one upload (retried as the module docstring says). Raises
    ``DetectorUnavailable`` when every attempt failed with a retryable error or a network error."""
    import httpx

    send_headers = dict(headers)
    if idempotency_key:
        send_headers["Idempotency-Key"] = idempotency_key
    last = "no attempt"
    for attempt in range(max_retries + 1):
        response = None
        try:
            response = await client.post(url, headers=send_headers, files=files, data=data)
        except httpx.TimeoutException:
            last = "timed out"
        except httpx.TransportError as exc:
            last = f"network error ({type(exc).__name__})"
        else:
            if response.status_code not in retry_statuses:
                return response
            last = error_code(response)
        if attempt < max_retries:
            wait = _retry_after(response, attempt)
            if on_retry is not None:
                on_retry(f"{last}; retrying in {wait:.0f} s")
            await sleep(wait)
    raise DetectorUnavailable(f"{last} after {max_retries + 1} attempts")


def dotted(data: Any, path: str) -> Any:
    """``data["a"]["b"]`` for ``"a.b"`` (None when a part is missing)."""
    current = data
    for part in path.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


class HTTPDetector:
    """VOICE-043: POST the audio to ``url`` (multipart ``file_field``), read ``score_field`` (a finite
    number) from the JSON answer. Anything else is "detector unavailable"."""

    metric_id = "VOICE-043"
    metric_name = "HTTP detector"
    value_unit = ""

    def __init__(self, config: Any, transport: Any = None, sleep: Sleep = asyncio.sleep) -> None:
        self.config = config
        self.name = config.name or "http"
        self.metric_name = f"HTTP detector ({config.name})" if config.name else "HTTP detector"
        self.fail_when: Literal["above", "below"] = config.fail_when
        self.transport = transport
        self.sleep = sleep

    def _headers(self) -> dict[str, str]:
        config = self.config
        if not config.api_key_env:
            return {}
        key = os.environ.get(config.api_key_env, "").strip()
        if not key:
            raise DetectorUnavailable(f"{config.api_key_env} is not set")
        if config.auth_header.strip().lower() == "authorization":
            return {"Authorization": f"Bearer {key}"}
        return {config.auth_header.strip(): key}

    async def detect(self, audio: AudioInput) -> Detection:
        import httpx

        config = self.config
        headers = self._headers()
        payload = audio.read_bytes()
        files = {config.file_field: ("audio.wav", payload, "audio/wav")}
        idempotency = uuid.uuid4().hex if config.idempotency_key else None
        async with limiter(f"http:{config.url}", 600, config.max_concurrent):
            async with httpx.AsyncClient(timeout=config.timeout_s, transport=self.transport, follow_redirects=False) as client:
                response = await post_with_retries(
                    client, config.url, headers=headers, files=files, data=dict(config.form),
                    max_retries=config.max_retries, idempotency_key=idempotency, sleep=self.sleep,
                )
        if response.status_code >= 400:
            raise DetectorUnavailable(error_code(response))
        try:
            body = response.json()
        except Exception:
            raise DetectorUnavailable("the answer is not JSON") from None
        value = dotted(body, config.score_field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise DetectorUnavailable(f"the answer has no number at {config.score_field}")
        label = dotted(body, config.label_field) if config.label_field else None
        label = label if isinstance(label, str) and len(label) <= 64 else None
        flagged = label is not None and label.lower() in {item.lower() for item in config.flag_labels}
        shown = f", label {label}" if label else ""
        return Detection(
            value=float(value), label=label, flagged=flagged,
            summary=f"{self.name}: {config.score_field} = {float(value):g}{shown} ({audio.kind} audio)",
        )
