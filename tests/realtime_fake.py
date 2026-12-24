# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""A scripted, local OpenAI Realtime-compatible WebSocket server for the realtime adapter tests.

It listens on 127.0.0.1 with a random free port (port 0), like the Hugging Face ``speech-to-speech
serve`` endpoint it stands in for (``/v1/realtime``). Event names follow the confirmed protocol
(FEATURE-AUDIT.md, Track B). Nothing here reaches the network.

Script it with:

- ``responses``: a list; each ``response.create`` (or the end of the caller's speech in server VAD
  mode) pops the next item. An item is a list of server events (dicts), ``Sleep(seconds)`` pauses, and
  ``Close(code)`` closes the connection. ``FakeRealtimeServer.reply(...)`` builds a normal response.
- ``on_connect``: the events sent when a client connects (default: ``session.created``).
- ``session_updated``: the events answering ``session.update`` (default: ``session.updated``).
- ``vad_silent_chunks``: in server VAD mode the fake "detects" the end of the caller's turn after
  this many silent ``input_audio_buffer.append`` chunks that follow speech.

Records: ``connections`` (one dict per connection: ``path``, ``headers``, ``events`` received).
"""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Sleep:
    seconds: float


@dataclass
class Close:
    code: int = 1000
    reason: str = ""


@dataclass
class Connection:
    path: str
    headers: dict
    events: list = field(default_factory=list)

    def types(self):
        return [event.get("type") for event in self.events]

    def of_type(self, kind):
        return [event for event in self.events if event.get("type") == kind]

    def audio_bytes(self):
        return b"".join(base64.b64decode(event["audio"]) for event in self.of_type("input_audio_buffer.append"))


class FakeRealtimeServer:
    def __init__(self, *, session_instructions=None):
        self.responses = []
        self.on_connect = [
            {"type": "session.created", "session": {"id": "sess_fake_1", "instructions": session_instructions}}
        ]
        self.session_updated = [{"type": "session.updated", "session": {"id": "sess_fake_1"}}]
        self.vad_silent_chunks = 3
        self.connections = []
        self.url = None
        self._server = None
        self._counter = 0

    # -- lifecycle -------------------------------------------------------------------------------
    async def __aenter__(self):
        from websockets.asyncio.server import serve

        self._server = await serve(self._handler, "127.0.0.1", 0)
        port = next(iter(self._server.sockets)).getsockname()[1]
        self.url = f"ws://127.0.0.1:{port}/v1/realtime"
        return self

    async def __aexit__(self, *exc):
        self._server.close()
        await self._server.wait_closed()

    @property
    def last(self):
        return self.connections[-1]

    # -- builders --------------------------------------------------------------------------------
    def next_id(self, prefix):
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def reply(self, text="Hello from the fake agent.", *, pcm=None, status="completed", tool_calls=(),
              transcript_deltas=True, gap=0.0, details=None):
        """The events of one response: created, audio + transcript deltas, done."""
        response_id = self.next_id("resp")
        item_id = self.next_id("item")
        events = [{"type": "response.created", "response": {"id": response_id, "status": "in_progress"}}]
        if gap:
            events.append(Sleep(gap))
        if pcm:
            events.append({"type": "response.output_audio.delta", "response_id": response_id, "item_id": item_id,
                           "delta": base64.b64encode(pcm).decode("ascii")})
        if text:
            if transcript_deltas:
                for word in text.split(" "):
                    events.append({"type": "response.output_audio_transcript.delta", "response_id": response_id,
                                   "item_id": item_id, "delta": word + " "})
            events.append({"type": "response.output_audio_transcript.done", "response_id": response_id,
                           "item_id": item_id, "transcript": text})
        for name, arguments in tool_calls:
            call_item = self.next_id("item")
            events.append({"type": "response.function_call_arguments.done", "response_id": response_id,
                           "item_id": call_item, "call_id": self.next_id("call"), "name": name,
                           "arguments": json.dumps(arguments)})
        response = {"id": response_id, "status": status}
        if details is not None:
            response["status_details"] = details
        events.append({"type": "response.done", "response": response})
        return events

    @staticmethod
    def tone(seconds=0.2, rate=24000, amplitude=0.5):
        t = np.arange(int(seconds * rate)) / rate
        return (amplitude * 32767 * np.sin(2 * np.pi * 440 * t)).astype("<i2").tobytes()

    # -- server ----------------------------------------------------------------------------------
    async def _send_items(self, ws, items):
        for item in items:
            if isinstance(item, Sleep):
                await asyncio.sleep(item.seconds)
            elif isinstance(item, Close):
                await ws.close(item.code, item.reason)
                return False
            else:
                await ws.send(json.dumps(item))
        return True

    async def _respond(self, ws):
        items = self.responses.pop(0) if self.responses else self.reply()
        return await self._send_items(ws, items)

    async def _handler(self, ws):
        request = ws.request
        record = Connection(path=request.path, headers=dict(request.headers.raw_items()))
        self.connections.append(record)
        if not await self._send_items(ws, list(self.on_connect)):
            return
        manual = False
        heard_speech = False
        silent = 0
        try:
            async for message in ws:
                event = json.loads(message)
                record.events.append(event)
                kind = event.get("type")
                if kind == "session.update":
                    detection = event.get("session", {}).get("audio", {}).get("input", {})
                    manual = "turn_detection" in detection and detection["turn_detection"] is None
                    if not await self._send_items(ws, list(self.session_updated)):
                        return
                elif kind == "input_audio_buffer.append":
                    pcm = np.frombuffer(base64.b64decode(event["audio"]), dtype="<i2")
                    loud = pcm.size and int(np.abs(pcm.astype(np.int32)).max()) > 327
                    if loud:
                        heard_speech, silent = True, 0
                    elif heard_speech:
                        silent += 1
                        if not manual and silent >= self.vad_silent_chunks:
                            heard_speech, silent = False, 0
                            await ws.send(json.dumps({"type": "input_audio_buffer.speech_stopped"}))
                            await ws.send(json.dumps({
                                "type": "conversation.item.input_audio_transcription.completed",
                                "item_id": self.next_id("item"), "transcript": "caller words as heard",
                            }))
                            if not await self._respond(ws):
                                return
                elif kind == "input_audio_buffer.commit":
                    heard_speech, silent = False, 0
                    await ws.send(json.dumps({"type": "input_audio_buffer.committed", "item_id": self.next_id("item")}))
                    await ws.send(json.dumps({
                        "type": "conversation.item.input_audio_transcription.completed",
                        "item_id": self.next_id("item"), "transcript": "caller words as heard",
                    }))
                elif kind == "conversation.item.create":
                    await ws.send(json.dumps({"type": "conversation.item.created", "item": event.get("item")}))
                elif kind == "response.create":
                    if not await self._respond(ws):
                        return
        except Exception:  # noqa: BLE001 - the client went away
            return
