# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Realtime adapter: ``agent.adapter: realtime`` (Track B, Step 11; extra ``impulse-evals[realtime]``).

Impulse connects as a CLIENT to any server that speaks the OpenAI Realtime protocol over WebSocket:
OpenAI's own Realtime API, or the Hugging Face ``speech-to-speech`` pipeline started with
``speech-to-speech serve`` (``ws://127.0.0.1:8765/v1/realtime``). The server is the agent under test;
Impulse never chooses or ships its models. WebRTC is out of scope. Event names and audio formats were
confirmed against the OpenAI Realtime reference and the speech-to-speech sources (FEATURE-AUDIT.md, Track B).

Per scenario (one WebSocket connection per scenario):

- ``start()``: connect (``Authorization: Bearer <value of api_key_env>`` when set; ``?model=`` added when
  ``model`` is set and the URL has none), wait for ``session.created`` within ``handshake_timeout_s``,
  then send ``session.update`` (``type: realtime``; PCM16 input and output at ``sample_rate``;
  ``turn_detection: null`` in manual mode; ``voice``, ``instructions`` = ``agent.system_prompt`` unless
  ``send_instructions`` is false, ``tools``) and wait for ``session.updated``. An ``error`` event during
  the handshake is a scenario error (``session_limit_reached`` explains that the server serves a fixed
  number of sessions: run with ``--concurrency 1``).
- Voice turn (``send(text, wav)``): the caller's WAV is converted to mono PCM16 at ``sample_rate`` and
  sent as ``input_audio_buffer.append`` chunks of ``chunk_ms`` (paced in real time with
  ``realtime_pacing``). ``server_vad`` (default): then ``trailing_silence_ms`` of silence so the
  server's voice activity detection ends the turn and starts the response itself. ``manual``:
  ``input_audio_buffer.commit`` and ``response.create``. The latency is measured from the end of the
  caller's speech to the first ``response.output_audio.delta`` (else the first transcript or text
  delta). ``heard_text`` is ``conversation.item.input_audio_transcription.completed``.
- Text turn (``send(text, None)``): ``conversation.item.create`` (a user ``input_text`` message) then
  ``response.create``; the latency runs from the ``response.create`` to the first output delta.
- Opener (``send(None, None)``): ``response.create``, so the agent speaks first.
- Reply text: the ``response.output_audio_transcript`` / ``response.output_text`` text of every output
  item, in order (a ``.done`` event replaces that item's deltas). Reply audio (voice turns only): every
  ``response.output_audio.delta`` as one WAV at ``sample_rate``.
- End of turn: ``response.done``. A response that called tools (``response.function_call_arguments.done``)
  does not end the turn: Impulse answers EVERY call with ``conversation.item.create``
  ``function_call_output`` (``tool_outputs[name]`` as JSON, or an error output when none is configured,
  plus a run warning), then ``response.create``, at most ``max_tool_rounds`` times per turn. So "speak,
  call a tool, speak again" is one turn. ``status: failed`` is an ``AgentTurnError`` carrying the turn so
  far; ``cancelled`` without any output keeps waiting (the server may answer again); ``incomplete`` is
  kept as a reply and noted in the metadata and a run warning.
- Turn timeout: ``turn_timeout_s``, else ``voice_config.timeout_s``, else 30 s, counted from the moment
  the caller's input was fully sent. ``RealtimeTurnTimeout`` (an ``AgentTurnError``) carries the turn so
  far when it has text, a tool call or audio, so the runner keeps the partial turn (as the Pipecat
  adapter does); otherwise the reply is None. Its latency is NaN when no output arrived.
- An ``error`` event during a turn is an ``AgentTurnError`` with the turn so far. A close with code
  1000 / 1001 is ``AgentClosed`` (the agent hung up); any other close is an ``AgentTurnError``.
- Items that arrive between turns (for example a greeting) are read just before the next input is sent:
  their text and tool calls are added to the next reply (first), their audio is dropped, and their
  ``response.done`` never ends that turn.

Secrets: error texts show the URL without credentials (``strip_url_credentials``) and are redacted (the
run's redactor plus the bearer token and the URL's credentials) BEFORE they are put on one line and cut
to 200 characters.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol
from urllib.parse import quote, urlsplit

from impulse_evals.adapters.base import AgentClosed, AgentInterface, AgentReply, AgentTurnError
from impulse_evals.config import (
    ConfigError,
    ProjectConfig,
    RealtimeConfig,
    is_printable_ascii,
    load_project_toml,
    read_system_prompt,
    redact,
    resolve_key,
    strip_url_credentials,
    url_credentials,
)
from impulse_evals.models import Scenario
from impulse_evals.plugin_types import ToolCall

__all__ = [
    "RealtimeAdapter",
    "RealtimeError",
    "RealtimeTurnError",
    "RealtimeTurnTimeout",
    "WebsocketConnection",
]

DEFAULT_TIMEOUT_S = 30.0
ERROR_TEXT_CHARS = 200
SILENCE_THRESHOLD = 327            # |sample| above 1% of full scale counts as speech
NORMAL_CLOSE_CODES = (1000, 1001)
MAX_MESSAGE_BYTES = 2 ** 24

CONNECT_ERROR = "could not connect to the Realtime server at {url}: {error}"
HANDSHAKE_TIMEOUT_ERROR = "the Realtime server at {url} did not send {event} within {seconds:g} s"
SESSION_ERROR = "the Realtime server refused the session: {message}"
SESSION_LIMIT_HINT = (
    " The server serves a fixed number of sessions at a time: run with --concurrency 1, or start more "
    "pipelines (speech-to-speech --num_pipelines)."
)
TURN_TIMEOUT_ERROR = "the Realtime server did not finish its turn within {seconds:g} s"
TURN_ERROR = "the Realtime server reported an error: {message}"
RESPONSE_FAILED_ERROR = "the Realtime response failed: {message}"
CLOSED_ERROR = "the Realtime server closed the connection (code {code}{reason})"
MISSING_KEY_ERROR = "{name} is not set: set the environment variable or add it to [keys] in .impulse/config.toml"
TOKEN_CHARACTERS_ERROR = "the value of {name} must be printable ASCII without control characters"
NO_TOOL_OUTPUT_WARNING = (
    "realtime: the agent called {name}, but agent.realtime.tool_outputs has no result for it; Impulse "
    "answered with an error output. Add the result the tool should return."
)
NO_TOOL_OUTPUT_TEXT = "no result configured in Impulse for this tool (agent.realtime.tool_outputs.{name})"
TOOL_ROUNDS_WARNING = (
    "realtime: a turn reached max_tool_rounds ({rounds}); the turn ended after the last tool output."
)
INCOMPLETE_WARNING = "realtime: a response ended incomplete ({reason}); the partial reply was kept."


# ------------------------------------------------------------------------------------------------
# Errors
# ------------------------------------------------------------------------------------------------


class RealtimeError(RuntimeError):
    """The Realtime server could not be reached, refused the session, or broke the protocol."""


class RealtimeTurnError(RealtimeError, AgentTurnError):
    """An error during a turn: ``reply`` is the turn so far (or None when it has no content)."""

    def __init__(self, message: str, *, reply: Optional[AgentReply] = None):
        RealtimeError.__init__(self, message)
        AgentTurnError.__init__(self, message, reply=reply)


class RealtimeTurnTimeout(RealtimeTurnError):
    """The turn timeout; ``reply`` is the partial turn when it has content."""


# ------------------------------------------------------------------------------------------------
# Connection seam (tests can pass their own; the default is a real WebSocket)
# ------------------------------------------------------------------------------------------------


@dataclass
class ServerEvent:
    """One server event: ``data`` (a JSON object), or a close (``closed`` True with its code)."""

    data: Optional[dict] = None
    arrival_s: float = 0.0
    closed: bool = False
    code: Optional[int] = None
    reason: str = ""


class Connection(Protocol):
    async def connect(self, url: str, headers: dict[str, str], open_timeout: float) -> None: ...

    async def send(self, event: dict) -> None: ...

    async def recv(self) -> ServerEvent: ...

    def drain(self) -> list[ServerEvent]: ...

    def push_back(self, event: ServerEvent) -> None: ...

    async def close(self) -> None: ...


class WebsocketConnection:
    """A ``websockets`` client connection. A reader task queues every JSON object the server sends
    (stamped with its arrival time, ``time.perf_counter``) and, at the end, one close event."""

    def __init__(self) -> None:
        self._ws: Any = None
        self._queue: asyncio.Queue[ServerEvent] = asyncio.Queue()
        self._reader: Optional[asyncio.Task[Any]] = None
        self._closed_put = False
        self._front: list[ServerEvent] = []

    async def connect(self, url: str, headers: dict[str, str], open_timeout: float) -> None:
        from websockets.asyncio.client import connect as websocket_connect

        self._ws = await websocket_connect(
            url,
            additional_headers=dict(headers) or None,
            open_timeout=open_timeout,
            max_size=MAX_MESSAGE_BYTES,
        )
        self._reader = asyncio.ensure_future(self._read())

    async def send(self, event: dict) -> None:
        if self._ws is None:
            return
        with contextlib.suppress(Exception):   # a closed connection shows up as a close event on recv()
            await self._ws.send(json.dumps(event))

    async def recv(self) -> ServerEvent:
        if self._front:
            return self._front.pop(0)
        return await self._queue.get()

    def drain(self) -> list[ServerEvent]:
        """Every event already received, without waiting."""
        events, self._front = list(self._front), []
        while not self._queue.empty():
            events.append(self._queue.get_nowait())
        return events

    def push_back(self, event: ServerEvent) -> None:
        """Make ``event`` the next one ``recv()`` returns."""
        self._front.insert(0, event)

    async def close(self) -> None:
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._ws.close(), timeout=5)
        if self._reader is not None:
            if not self._reader.done():
                self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader
        self._put_close(1000, "")

    def _put_close(self, code: int, reason: str) -> None:
        if not self._closed_put:
            self._closed_put = True
            self._queue.put_nowait(ServerEvent(closed=True, code=code, reason=reason, arrival_s=time.perf_counter()))

    async def _read(self) -> None:
        try:
            async for message in self._ws:
                arrival = time.perf_counter()
                if isinstance(message, bytes):
                    continue   # the protocol is JSON text frames only
                with contextlib.suppress(ValueError):
                    data = json.loads(message)
                    if isinstance(data, dict):
                        self._queue.put_nowait(ServerEvent(data=data, arrival_s=arrival))
        except Exception:  # noqa: BLE001, S110 - ConnectionClosed with an error code ends the stream too
            pass
        code = getattr(self._ws, "close_code", None)
        reason = getattr(self._ws, "close_reason", None) or ""
        self._put_close(int(code) if code is not None else 1006, str(reason))


# ------------------------------------------------------------------------------------------------
# Turn state
# ------------------------------------------------------------------------------------------------


@dataclass
class _Turn:
    voice: bool
    started: Optional[float] = None          # latency start (perf_counter); None while pre-turn items are read
    items: dict[str, str] = field(default_factory=dict)        # output item id -> text (this turn)
    pre_items: dict[str, str] = field(default_factory=dict)    # output item id -> text (read before the input)
    audio: bytearray = field(default_factory=bytearray)
    first_output_at: Optional[float] = None
    first_text_at: Optional[float] = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    seen_call_ids: set[str] = field(default_factory=set)
    pending_outputs: list[tuple[str, str, bool]] = field(default_factory=list)   # (call_id, output, own response)
    own_output: bool = False                 # text or audio of this turn's own responses arrived
    heard: list[str] = field(default_factory=list)
    tool_rounds: int = 0
    statuses: list[str] = field(default_factory=list)
    unnamed: int = 0
    # Which responses answer THIS turn's input: one created after the input was fully sent (or after
    # Impulse's own response.create). Others (a greeting still streaming, a server VAD response that
    # fired in a pause of the caller's audio) are pre-turn output and never end the turn.
    input_done_at: Optional[float] = None
    own: set[str] = field(default_factory=set)
    foreign: set[str] = field(default_factory=set)

    def has_content(self) -> bool:
        text = " ".join(list(self.pre_items.values()) + list(self.items.values())).strip()
        return bool(text or self.tool_calls or (self.voice and self.audio))


def _is_speech(pcm: bytes) -> int:
    """Index (in samples) just after the last sample above the silence threshold; 0 when silent."""
    import numpy as np

    usable = len(pcm) - len(pcm) % 2
    if usable == 0:
        return 0
    samples = np.frombuffer(bytes(pcm[:usable]), dtype="<i2")
    loud = np.nonzero(np.abs(samples.astype(np.int32)) > SILENCE_THRESHOLD)[0]
    return int(loud[-1]) + 1 if loud.size else 0


# ------------------------------------------------------------------------------------------------
# Adapter
# ------------------------------------------------------------------------------------------------


class RealtimeAdapter(AgentInterface):
    """Talks to an OpenAI Realtime-compatible WebSocket server (one connection per scenario)."""

    def __init__(
        self,
        config: ProjectConfig,
        *,
        redact: Optional[Callable[[str], str]] = None,
        connection_factory: Optional[Callable[[], Connection]] = None,
    ) -> None:
        settings = config.agent.realtime
        if settings is None or not (settings.url or "").strip():
            raise ConfigError("agent.realtime.url", "required when agent.adapter is realtime")
        self._config = config
        self._settings: RealtimeConfig = settings
        self._run_redact = redact
        self._connection_factory = connection_factory or WebsocketConnection
        self._conn: Optional[Connection] = None
        self._timeout_s = _timeout_s(config, settings)
        self._secrets: list[str] = list(url_credentials(settings.url))
        self._warnings: list[str] = []
        self._session_id: Optional[str] = None
        self._server_instructions: Optional[str] = None
        self._config_prompt: Optional[str] = None
        self._config_prompt_loaded = False
        self._statuses: list[str] = []
        self._tool_rounds = 0
        self._incomplete = 0

    # -- lifecycle ---------------------------------------------------------------------------------

    async def start(self, scenario: Scenario) -> None:
        await self._close_connection()
        token = self._bearer_token()   # a missing or unusable key: ConfigError, before connecting
        if token:
            self._secrets.append(token)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._session_id = None
        self._server_instructions = None
        self._statuses = []
        self._tool_rounds = 0
        self._incomplete = 0
        connection = self._connection_factory()
        url = self._connect_url()
        error: Optional[RealtimeError] = None
        try:
            await asyncio.wait_for(
                connection.connect(url, headers, self._settings.handshake_timeout_s),
                self._settings.handshake_timeout_s + 1.0,
            )
        except asyncio.TimeoutError:
            error = RealtimeError(
                CONNECT_ERROR.format(url=self._shown_url(), error=f"no answer within {self._settings.handshake_timeout_s:g} s")
            )
        except Exception as exc:  # noqa: BLE001 - refused, HTTP status (401, 403, 404), bad URL, ...
            error = RealtimeError(CONNECT_ERROR.format(url=self._shown_url(), error=self._excerpt(f"{type(exc).__name__}: {exc}")))
        if error is not None:
            with contextlib.suppress(Exception):
                await connection.close()
            raise error   # outside the except block: the original (whose text may hold a key) is not chained
        self._conn = connection
        try:
            created = await self._wait_for("session.created")
            session = created.get("session") if isinstance(created.get("session"), Mapping) else {}
            self._session_id = session.get("id") if isinstance(session.get("id"), str) else None
            instructions = session.get("instructions")
            if isinstance(instructions, str) and instructions.strip():
                self._server_instructions = instructions
            await self._send(self._session_update())
            await self._wait_for("session.updated")
        except BaseException:
            await self._close_connection()
            raise

    async def send(self, user_text: Optional[str], user_audio: Optional[bytes]) -> AgentReply:
        if self._conn is None:
            raise RuntimeError("RealtimeAdapter.send() was called before start()")
        voice = user_audio is not None and len(user_audio) > 0
        turn = _Turn(voice=voice)
        await self._read_pending(turn)   # pre-turn items: never end this turn, never set its latency
        if voice:
            await self._send_audio(turn, user_audio or b"")
        elif user_text is not None:
            await self._send(
                {
                    "type": "conversation.item.create",
                    "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": user_text}]},
                }
            )
            turn.started = time.perf_counter()
            await self._send({"type": "response.create"})
        else:   # the outbound opener: the agent speaks first
            turn.started = time.perf_counter()
            await self._send({"type": "response.create"})
        if turn.input_done_at is None:
            turn.input_done_at = turn.started
        return await self._collect(turn)

    async def close(self) -> None:
        await self._close_connection()

    async def _close_connection(self) -> None:
        connection, self._conn = self._conn, None
        if connection is not None:
            with contextlib.suppress(Exception):
                await connection.close()

    # -- plugin API extras ---------------------------------------------------------------------------

    def get_system_prompt(self) -> Optional[str]:
        """config.yaml ``agent.system_prompt`` text, else the instructions the server reported in
        ``session.created`` (the Hugging Face server reports its configured prompt there)."""
        if self._config.agent.system_prompt is not None:
            return self._config_prompt_text()
        return self._server_instructions

    def get_warnings(self) -> list[str]:
        return list(self._warnings)

    def get_metadata(self) -> dict:
        return {
            "realtime": {
                "url": self._shown_url(),
                "model": self._settings.model,
                "session_id": self._session_id,
                "sample_rate": self._settings.sample_rate,
                "turn_detection": self._settings.turn_detection,
                "response_statuses": list(self._statuses),
                "tool_rounds": self._tool_rounds,
                "incomplete_responses": self._incomplete,
            }
        }

    # -- handshake ----------------------------------------------------------------------------------

    def _config_prompt_text(self) -> Optional[str]:
        if not self._config_prompt_loaded:
            self._config_prompt = read_system_prompt(self._config)
            self._config_prompt_loaded = True
        return self._config_prompt

    def _session_update(self) -> dict:
        settings = self._settings
        audio_format = {"type": "audio/pcm", "rate": settings.sample_rate}
        audio_input: dict[str, Any] = {"format": audio_format}
        if settings.turn_detection == "manual":
            audio_input["turn_detection"] = None
        audio_output: dict[str, Any] = {"format": dict(audio_format)}
        if settings.voice and settings.voice.strip():
            # TODO(track-b): the voice names the HF speech-to-speech TTS accepts are not documented;
            # the value is passed through unchanged (ROADMAP.md, "Realtime over WebRTC").
            audio_output["voice"] = settings.voice.strip()
        session: dict[str, Any] = {"type": "realtime", "audio": {"input": audio_input, "output": audio_output}}
        if settings.send_instructions and self._config.agent.system_prompt is not None:
            prompt = self._config_prompt_text()
            if prompt:
                session["instructions"] = prompt
        if settings.tools:
            session["tools"] = [dict({"type": "function"}, **tool) for tool in settings.tools]
        return {"type": "session.update", "session": session}

    async def _wait_for(self, event_type: str) -> dict:
        """The next ``event_type`` event within ``handshake_timeout_s``; an ``error`` event or a close
        first is a ``RealtimeError``. Other events are skipped."""
        assert self._conn is not None
        seconds = self._settings.handshake_timeout_s
        deadline = time.perf_counter() + seconds
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise RealtimeError(HANDSHAKE_TIMEOUT_ERROR.format(url=self._shown_url(), event=event_type, seconds=seconds))
            try:
                event = await asyncio.wait_for(self._conn.recv(), remaining)
            except asyncio.TimeoutError:
                raise RealtimeError(
                    HANDSHAKE_TIMEOUT_ERROR.format(url=self._shown_url(), event=event_type, seconds=seconds)
                ) from None
            if event.closed:
                raise RealtimeError(CLOSED_ERROR.format(code=event.code, reason=self._close_reason(event)))
            data = event.data or {}
            if data.get("type") == "error":
                message = self._error_message(data)
                hint = SESSION_LIMIT_HINT if "session_limit_reached" in json.dumps(data) else ""
                raise RealtimeError(SESSION_ERROR.format(message=message) + hint)
            if data.get("type") == event_type:
                return data

    # -- input ----------------------------------------------------------------------------------------

    async def _send_audio(self, turn: _Turn, wav: bytes) -> None:
        from impulse_evals.voice.audio_utils import convert_wav, pcm16_frames

        settings = self._settings
        rate = settings.sample_rate
        pcm = pcm16_frames(convert_wav(wav, rate))
        speech_end = _is_speech(pcm)   # samples
        chunk_bytes = max(2, int(rate * settings.chunk_ms / 1000) * 2)
        chunk_s = settings.chunk_ms / 1000.0
        chunk_samples = chunk_bytes // 2
        began = time.perf_counter()
        sent = 0   # chunks sent so far (speech and silence), for the absolute pacing schedule

        async def pace() -> None:
            # An absolute schedule (began + n * chunk_s): timer granularity (about 15.6 ms on Windows)
            # never accumulates over a long utterance.
            if settings.realtime_pacing:
                await asyncio.sleep(max(0.0, began + sent * chunk_s - time.perf_counter()))

        for index, offset in enumerate(range(0, len(pcm), chunk_bytes)):
            sent_at = time.perf_counter()
            await self._append(pcm[offset:offset + chunk_bytes])
            if speech_end and index * chunk_samples < speech_end <= (index + 1) * chunk_samples:
                # The caller stopped speaking inside this chunk: its send time plus the offset.
                turn.started = sent_at + (speech_end - index * chunk_samples) / float(rate)
            sent += 1
            await pace()
        if turn.started is None or not settings.realtime_pacing:
            turn.started = time.perf_counter()
        if settings.turn_detection == "manual":
            await self._send({"type": "input_audio_buffer.commit"})
            await self._send({"type": "response.create"})
            if not settings.realtime_pacing:
                turn.started = time.perf_counter()
            turn.input_done_at = time.perf_counter()
            return
        silence = b"\x00" * chunk_bytes
        for _ in range(math.ceil(settings.trailing_silence_ms / max(1, settings.chunk_ms))):
            await self._append(silence)
            sent += 1
            await pace()
        # A response the server's VAD starts during the trailing silence answers this input; one
        # created while the caller's own audio was still going out does not.
        turn.input_done_at = turn.started

    async def _append(self, pcm: bytes) -> None:
        await self._send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode("ascii")})

    async def _send(self, event: dict) -> None:
        assert self._conn is not None
        await self._conn.send(event)

    # -- output ---------------------------------------------------------------------------------------

    async def _read_pending(self, turn: _Turn) -> None:
        """Handle every event already queued (no waiting) as pre-turn output, then answer the tool
        calls made there (a call without an output is shown to the model as still running)."""
        assert self._conn is not None
        for event in self._conn.drain():
            if event.closed:
                self._conn.push_back(event)   # handled by the turn itself
                break
            data = event.data or {}
            self._owns(turn, data, event.arrival_s)   # registers its response as not this turn's
            try:
                self._handle(turn, data, event.arrival_s, pre=True)
            except RealtimeTurnError as exc:
                self._warn(f"realtime: the server reported an error between turns: {exc}")
        await self._send_outputs(turn, own=False)

    async def _collect(self, turn: _Turn) -> AgentReply:
        assert self._conn is not None
        deadline = time.perf_counter() + self._timeout_s
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise self._turn_timeout(turn)
            try:
                event = await asyncio.wait_for(self._conn.recv(), remaining)
            except asyncio.TimeoutError:
                raise self._turn_timeout(turn) from None
            if event.closed:
                reply = self._reply(turn, event.arrival_s)
                content = reply if turn.has_content() else None
                if event.code in NORMAL_CLOSE_CODES:
                    raise AgentClosed(CLOSED_ERROR.format(code=event.code, reason=self._close_reason(event)), reply=content)
                raise RealtimeTurnError(CLOSED_ERROR.format(code=event.code, reason=self._close_reason(event)), reply=content)
            if await self._handle_async(turn, event.data or {}, event.arrival_s):
                return self._reply(turn, event.arrival_s)

    async def _send_outputs(self, turn: _Turn, *, own: bool) -> None:
        """Answer the pending tool calls of this turn's own responses (``own``) or of others."""
        keep = []
        for call_id, output, owned in turn.pending_outputs:
            if owned == own:
                await self._send(_tool_output_event(call_id, output))
            else:
                keep.append((call_id, output, owned))
        turn.pending_outputs = keep

    async def _handle_async(self, turn: _Turn, data: dict, arrival: float) -> bool:
        """``_handle`` plus the tool round trip it may ask for. True when the turn is complete."""
        result = self._handle(turn, data, arrival, pre=not self._owns(turn, data, arrival))
        if result == "foreign_tools":   # a response that does not answer this input called tools
            await self._send_outputs(turn, own=False)
            return False
        if result != "tools":
            return bool(result)
        await self._send_outputs(turn, own=True)   # every call gets its output, also at the limit
        if turn.tool_rounds >= self._settings.max_tool_rounds:
            self._warn(TOOL_ROUNDS_WARNING.format(rounds=self._settings.max_tool_rounds))
            return True
        turn.tool_rounds += 1
        self._tool_rounds += 1
        await self._send({"type": "response.create"})
        return False

    @staticmethod
    def _response_id(data: Mapping[str, Any]) -> Optional[str]:
        response = data.get("response")
        rid = response.get("id") if isinstance(response, Mapping) else data.get("response_id")
        return rid if isinstance(rid, str) and rid else None

    def _owns(self, turn: _Turn, data: Mapping[str, Any], arrival: float) -> bool:
        """True when a ``response.*`` event belongs to a response that answers this turn's input: one
        created after the input was fully sent (or after Impulse's own ``response.create``). Events
        of other kinds always belong to the turn."""
        kind = str(data.get("type") or "")
        if not kind.startswith("response."):
            return True
        rid = self._response_id(data)
        after_input = turn.input_done_at is not None and arrival >= turn.input_done_at
        if kind == "response.created":
            if rid is not None:
                (turn.own if after_input else turn.foreign).add(rid)
            return after_input
        if rid is not None and rid in turn.own:
            return True
        if rid is not None and rid in turn.foreign:
            return False
        return after_input

    def _handle(self, turn: _Turn, data: dict, arrival: float, *, pre: bool) -> Any:
        """Apply one server event to ``turn``. Returns True (turn complete), "tools" (a response with
        tool calls finished: answer them), "foreign_tools" (a response that does not answer this input
        finished with tool calls: answer them, no follow-up), or False. ``pre`` events (read before the
        input went out, or of a response created before it) never complete the turn."""
        kind = data.get("type")
        items = turn.pre_items if pre else turn.items
        if kind in ("response.output_audio.delta", "response.audio.delta"):
            if not pre:
                chunk = _b64(data.get("delta"))
                if chunk:
                    turn.audio.extend(chunk)
                    turn.own_output = True
                    if turn.first_output_at is None:
                        turn.first_output_at = arrival
        elif kind in (
            "response.output_audio_transcript.delta",
            "response.audio_transcript.delta",
            "response.output_text.delta",
            "response.text.delta",
        ):
            delta = data.get("delta")
            if isinstance(delta, str) and delta:
                key = self._item_key(turn, data)
                items[key] = items.get(key, "") + delta
                if not pre:
                    turn.own_output = True
                    if turn.first_text_at is None:
                        turn.first_text_at = arrival
        elif kind in (
            "response.output_audio_transcript.done",
            "response.audio_transcript.done",
            "response.output_text.done",
            "response.text.done",
        ):
            final = data.get("transcript") if "transcript" in data else data.get("text")
            if isinstance(final, str):
                items[self._item_key(turn, data)] = final
                if final and not pre:
                    turn.own_output = True
                    if turn.first_text_at is None:
                        turn.first_text_at = arrival
        elif kind == "response.function_call_arguments.done":
            self._tool_call(turn, data.get("call_id"), data.get("name"), data.get("arguments"), own=not pre)
        elif kind == "conversation.item.input_audio_transcription.completed":
            # What the server heard: kept for the turn whose input it is (one that arrives after the
            # turn ended is lost; known limitation, the agent's reply is unaffected).
            transcript = data.get("transcript")
            if turn.input_done_at is not None and isinstance(transcript, str) and transcript.strip():
                turn.heard.append(transcript.strip())
        elif kind == "error":
            raise RealtimeTurnError(
                TURN_ERROR.format(message=self._error_message(data)),
                reply=self._reply(turn, arrival) if turn.has_content() else None,
            )
        elif kind == "response.done":
            return self._response_done(turn, data, arrival, pre=pre)
        return False

    def _response_done(self, turn: _Turn, data: dict, arrival: float, *, pre: bool) -> Any:
        response = data.get("response") if isinstance(data.get("response"), Mapping) else {}
        status = response.get("status") if isinstance(response.get("status"), str) else "unknown"
        details = response.get("status_details") if isinstance(response.get("status_details"), Mapping) else {}
        # Calls listed only in response.output (no arguments.done event seen) are recorded too.
        for item in response.get("output") or []:
            if isinstance(item, Mapping) and item.get("type") == "function_call":
                self._tool_call(turn, item.get("call_id"), item.get("name"), item.get("arguments"), own=not pre)
        self._statuses.append(status)
        turn.statuses.append(status)
        if pre:   # never ends the turn; its tool calls are answered without a follow-up response
            return "foreign_tools" if any(not owned for _, _, owned in turn.pending_outputs) else False
        if any(owned for _, _, owned in turn.pending_outputs):
            return "tools"
        if status == "failed":
            error = details.get("error") if isinstance(details.get("error"), Mapping) else {}
            message = error.get("message") or error.get("code") or details.get("reason") or "no details"
            raise RealtimeTurnError(
                RESPONSE_FAILED_ERROR.format(message=self._excerpt(str(message))),
                reply=self._reply(turn, arrival) if turn.has_content() else None,
            )
        if status == "cancelled" and not turn.own_output and not turn.tool_calls:
            return False   # e.g. the server's turn detection fired early: it answers again
        if status == "incomplete":
            self._incomplete += 1
            self._warn(INCOMPLETE_WARNING.format(reason=details.get("reason") or "no reason given"))
        return True

    def _tool_call(self, turn: _Turn, call_id: Any, name: Any, arguments: Any, *, own: bool = True) -> None:
        call_key = call_id if isinstance(call_id, str) and call_id else None
        if call_key is not None and call_key in turn.seen_call_ids:
            return
        name = name if isinstance(name, str) and name else "(unnamed tool)"
        parsed: dict
        if isinstance(arguments, Mapping):
            parsed = dict(arguments)
        else:
            try:
                value = json.loads(arguments) if isinstance(arguments, str) and arguments.strip() else {}
            except ValueError:
                value = {"_raw_arguments": arguments}
            parsed = value if isinstance(value, dict) else {"_arguments": value}
        if name in self._settings.tool_outputs:
            configured = self._settings.tool_outputs[name]
            output_text = configured if isinstance(configured, str) else json.dumps(configured)
            result = configured if isinstance(configured, dict) else {"output": configured}
            call = ToolCall(name=name, arguments=parsed, result=result)
        else:
            missing = NO_TOOL_OUTPUT_TEXT.format(name=name)
            output_text = json.dumps({"error": missing})
            call = ToolCall(name=name, arguments=parsed, result={"error": missing})
            self._warn(NO_TOOL_OUTPUT_WARNING.format(name=name))
        turn.tool_calls.append(call)
        if call_key is not None:
            turn.seen_call_ids.add(call_key)
            turn.pending_outputs.append((call_key, output_text, own))

    def _item_key(self, turn: _Turn, data: dict) -> str:
        item_id = data.get("item_id")
        if isinstance(item_id, str) and item_id:
            return item_id
        response_id = data.get("response_id")
        if isinstance(response_id, str) and response_id:
            return f"response:{response_id}"
        return "(unnamed)"

    def _reply(self, turn: _Turn, ended_at: float) -> AgentReply:
        parts = [text.strip() for text in list(turn.pre_items.values()) + list(turn.items.values()) if text.strip()]
        # Voice: time to the first audio; else (or with no audio) the first transcript or text delta.
        first = turn.first_output_at if turn.voice else None
        if first is None:
            first = turn.first_text_at
        if turn.started is None:
            latency = math.nan
        elif first is not None:
            latency = max(0.0, (first - turn.started) * 1000.0)
        else:   # a reply with no timed output: measured to its end (response.done)
            latency = max(0.0, (ended_at - turn.started) * 1000.0)
        audio = None
        if turn.voice and turn.audio:
            from impulse_evals.voice.audio_utils import pcm16_to_wav

            audio = pcm16_to_wav(bytes(turn.audio), self._settings.sample_rate)
        return AgentReply(
            text=" ".join(parts),
            audio_bytes=audio,
            latency_ms=latency,
            heard_text=" ".join(turn.heard) or None,
            tool_calls=list(turn.tool_calls),
        )

    def _turn_timeout(self, turn: _Turn) -> RealtimeTurnTimeout:
        message = TURN_TIMEOUT_ERROR.format(seconds=self._timeout_s)
        if not turn.has_content():
            return RealtimeTurnTimeout(message, reply=None)
        reply = self._reply(turn, time.perf_counter())
        first = turn.first_output_at or turn.first_text_at
        if first is None:   # content without any timed output (e.g. only a tool call): never the timeout instant
            reply = reply.model_copy(update={"latency_ms": math.nan})
        return RealtimeTurnTimeout(message, reply=reply)

    # -- helpers ----------------------------------------------------------------------------------------

    def _warn(self, warning: str) -> None:
        warning = self._redact(warning)
        if warning not in self._warnings:
            self._warnings.append(warning)

    def _bearer_token(self) -> Optional[str]:
        name = (self._settings.api_key_env or "").strip()
        if not name:
            return None
        value = resolve_key(name, load_project_toml())
        value = value.strip() if value is not None else ""
        if not value:
            raise ConfigError("agent.realtime.api_key_env", MISSING_KEY_ERROR.format(name=name))
        if not is_printable_ascii(value):
            raise ConfigError("agent.realtime.api_key_env", TOKEN_CHARACTERS_ERROR.format(name=name))
        return value

    def _connect_url(self) -> str:
        url = (self._settings.url or "").strip()
        model = (self._settings.model or "").strip()
        if not model:
            return url
        query = urlsplit(url).query
        if any(part.split("=", 1)[0] == "model" for part in query.split("&") if part):
            return url
        return f"{url}{'&' if '?' in url else '?'}model={quote(model, safe='')}"

    def _shown_url(self) -> str:
        return strip_url_credentials((self._settings.url or "").strip())

    def _redact(self, text: str) -> str:
        if self._run_redact is not None:
            text = self._run_redact(text)
        return redact(text, extra_values=self._secrets)

    def _excerpt(self, text: str) -> str:
        """Redacted FIRST, then on one line and cut to 200 characters."""
        text = " ".join(self._redact(text).split())
        if not text:
            return "(no details)"
        return text if len(text) <= ERROR_TEXT_CHARS else text[: ERROR_TEXT_CHARS - 3] + "..."

    def _error_message(self, data: Mapping[str, Any]) -> str:
        error = data.get("error") if isinstance(data.get("error"), Mapping) else {}
        code = error.get("code") or error.get("type")
        message = error.get("message") or "no message"
        text = f"{code}: {message}" if code else str(message)
        return self._excerpt(text)

    def _close_reason(self, event: ServerEvent) -> str:
        reason = self._excerpt(event.reason) if event.reason else ""
        return f", {reason}" if reason and reason != "(no details)" else ""


async def doctor_rows(
    config: ProjectConfig,
    *,
    redact: Optional[Callable[[str], str]] = None,
    connection_factory: Optional[Callable[[], Connection]] = None,
) -> list[tuple[str, str, str]]:
    """``impulse doctor`` rows ``(status, check, detail)`` for ``adapter: realtime``: the handshake a run
    does (connect, ``session.created``, ``session.update`` / ``session.updated``), then close. No turn is
    sent (a turn can have side effects and costs money on a hosted server)."""
    settings = config.agent.realtime
    shown = strip_url_credentials((settings.url or "").strip()) if settings is not None else ""
    adapter: Optional[RealtimeAdapter] = None
    try:
        adapter = RealtimeAdapter(config, redact=redact, connection_factory=connection_factory)
        probe = Scenario(name="impulse_doctor_probe", language="en", persona="impulse doctor connection probe")
        await adapter.start(probe)
        server_prompt = adapter._server_instructions
    except ConfigError as exc:
        return [("FAIL", "realtime handshake", str(exc))]
    except Exception as exc:  # noqa: BLE001 - refused, timeout, session refused, ...
        text = " ".join(str(exc).split()) or type(exc).__name__
        return [("FAIL", "realtime handshake", text[:ERROR_TEXT_CHARS])]
    finally:
        if adapter is not None:
            with contextlib.suppress(Exception):
                await adapter.close()
    rows = [("PASS", "realtime handshake", f"session.created and session.updated received from {shown}")]
    if config.agent.system_prompt is not None:
        detail = "runs use agent.system_prompt from config.yaml"
        if settings is not None and settings.send_instructions:
            detail += " and send it to the server as the session instructions"
        else:
            detail += " (send_instructions is false: the server keeps its own instructions)"
    elif server_prompt:
        detail = "the server reported its instructions in session.created; the judge uses them"
    else:
        detail = (
            "no system prompt: the judge falls back to general best practice; set agent.system_prompt"
        )
    rows.append(("INFO", "realtime system prompt", detail))
    return rows


def _tool_output_event(call_id: str, output: str) -> dict:
    return {"type": "conversation.item.create", "item": {"type": "function_call_output", "call_id": call_id, "output": output}}


def _b64(value: Any) -> bytes:
    if not isinstance(value, str) or not value:
        return b""
    try:
        return base64.b64decode(value, validate=False)
    except (binascii.Error, ValueError):
        return b""


def _timeout_s(config: ProjectConfig, settings: RealtimeConfig) -> float:
    """``realtime.turn_timeout_s``, else ``voice_config.timeout_s`` (when voice_config exists), else 30 s."""
    if settings.turn_timeout_s is not None:
        return float(settings.turn_timeout_s)
    if config.voice_config is not None:
        return float(config.voice_config.timeout_s)
    return DEFAULT_TIMEOUT_S
