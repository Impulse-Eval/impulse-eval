# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track B, Step 11: ``agent.adapter: realtime`` (OpenAI Realtime protocol over WebSocket).

Every test talks to ``tests/realtime_fake.py``: a scripted Realtime-compatible WebSocket server on
127.0.0.1 with a random free port. No test reaches the network.
"""

import math

import pytest
import yaml
from conftest import sine_wav
from realtime_fake import Close, FakeRealtimeServer, Sleep

SECRET = "rt-test-secret-0123456789abcdef"


def _scenario(name="realtime_case", **fields):
    data = {
        "name": name,
        "language": "en-US",
        "domain": "general",
        "direction": "inbound",
        "max_turns": 2,
        "persona": "caller who wants to change a delivery date",
        "opening_user_message": "Hi, I want to change my delivery date.",
        "metrics": ["UNIV-001"],
    }
    data.update(fields)
    return data


def _config(project, realtime, **kwargs):
    agent = {"type": "voice", "adapter": "realtime", "realtime": realtime}
    path = project.write_config([_scenario()], agent=agent, **kwargs)
    return project.load(path)


def _settings(url, **extra):
    data = {"url": url, "realtime_pacing": False, "trailing_silence_ms": 60, "chunk_ms": 20, "handshake_timeout_s": 3}
    data.update(extra)
    return data


def _adapter(cfg, **kwargs):
    from impulse_evals.adapters.realtime_adapter import RealtimeAdapter

    return RealtimeAdapter(cfg, **kwargs)


def _probe():
    from impulse_evals.models import Scenario

    return Scenario(name="probe", language="en-US", persona="probe")


def _speech_wav(seconds=0.3, rate=16000):
    return sine_wav(seconds, rate)


# ============================================================================================
# Config
# ============================================================================================


def test_realtime_block_defaults(impulse_project):
    cfg = _config(impulse_project, {"url": "ws://127.0.0.1:8765/v1/realtime"})
    settings = cfg.agent.realtime
    assert settings.sample_rate == 24000
    assert settings.turn_detection == "server_vad"
    assert settings.turn_timeout_s is None
    assert settings.send_instructions is True
    assert settings.tools == [] and settings.tool_outputs == {}


@pytest.mark.parametrize(
    "realtime, field, text",
    [
        ({}, "agent.realtime.url", "required"),
        ({"url": "http://localhost:8765/v1/realtime"}, "agent.realtime.url", "ws://"),
        ({"url": "ws://x", "turn_timeout_s": 0}, "agent.realtime.turn_timeout_s", "greater than 0"),
        ({"url": "ws://x", "sample_rate": 4000}, "agent.realtime.sample_rate", "outside"),
        ({"url": "ws://x", "turn_detection": "semantic"}, "agent.realtime.turn_detection", "server_vad"),
        ({"url": "ws://x", "chunk_ms": 5}, "agent.realtime.chunk_ms", "outside"),
        ({"url": "ws://x", "max_tool_rounds": 0}, "agent.realtime.max_tool_rounds", "at least 1"),
        ({"url": "ws://x", "tools": [{"description": "no name"}]}, "agent.realtime.tools[0].name", "name"),
    ],
)
def test_realtime_config_rules(impulse_project, realtime, field, text):
    from impulse_evals.config import ConfigError

    with pytest.raises(ConfigError) as info:
        _config(impulse_project, realtime)
    assert info.value.field == field
    assert text in info.value.message


def test_realtime_block_is_dropped_for_other_adapters(impulse_project):
    path = impulse_project.write_config(
        [_scenario()], agent={"adapter": "generic", "realtime": {"url": "not a url"}}
    )
    cfg = impulse_project.load(path)
    assert cfg.agent.realtime is None


def test_examples_realtime_configs_load(impulse_project):
    from conftest import REPO_ROOT
    from impulse_evals.config import load_config

    for name in ("config.yaml", "config.fully-hf.yaml"):
        cfg = load_config(REPO_ROOT / "examples" / "realtime_hf" / name)
        assert cfg.agent.adapter == "realtime"
        assert cfg.agent.realtime.url == "ws://localhost:8765/v1/realtime"


# ============================================================================================
# Handshake
# ============================================================================================


@pytest.mark.asyncio
async def test_handshake_sends_session_update_with_formats_and_instructions(impulse_project):
    async with FakeRealtimeServer() as server:
        cfg = _config(impulse_project, _settings(server.url, voice="alloy-like", model="test-model"))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        await adapter.close()
    conn = server.last
    assert conn.path == "/v1/realtime?model=test-model"
    update = conn.of_type("session.update")[0]["session"]
    assert update["type"] == "realtime"
    assert update["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert update["audio"]["output"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert "turn_detection" not in update["audio"]["input"]   # server VAD: the server's own default
    assert update["audio"]["output"]["voice"] == "alloy-like"
    assert update["instructions"] == impulse_project.system_prompt
    assert adapter.get_metadata()["realtime"]["session_id"] == "sess_fake_1"


@pytest.mark.asyncio
async def test_manual_mode_turns_server_vad_off_and_tools_are_declared(impulse_project):
    tool = {"name": "update_order", "description": "Change an order", "parameters": {"type": "object"}}
    async with FakeRealtimeServer() as server:
        cfg = _config(
            impulse_project,
            _settings(server.url, turn_detection="manual", send_instructions=False, tools=[tool]),
        )
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        await adapter.close()
    update = server.last.of_type("session.update")[0]["session"]
    assert update["audio"]["input"]["turn_detection"] is None
    assert "instructions" not in update
    assert update["tools"] == [dict(tool, type="function")]


@pytest.mark.asyncio
async def test_bearer_key_from_api_key_env_is_sent_and_never_shown(impulse_project, monkeypatch):
    monkeypatch.setenv("RT_TEST_KEY", SECRET)
    async with FakeRealtimeServer() as server:
        server.on_connect = [{"type": "error", "error": {"code": "bad", "message": f"rejected key {SECRET}"}}]
        cfg = _config(impulse_project, _settings(server.url, api_key_env="RT_TEST_KEY"))
        adapter = _adapter(cfg)
        with pytest.raises(Exception) as info:
            await adapter.start(_probe())
    assert server.last.headers.get("Authorization") == f"Bearer {SECRET}"
    assert SECRET not in str(info.value)
    assert "[REDACTED]" in str(info.value)


@pytest.mark.asyncio
async def test_missing_key_is_a_config_error_before_connecting(impulse_project, monkeypatch):
    from impulse_evals.config import ConfigError

    monkeypatch.delenv("RT_MISSING_KEY", raising=False)
    async with FakeRealtimeServer() as server:
        cfg = _config(impulse_project, _settings(server.url, api_key_env="RT_MISSING_KEY"))
        with pytest.raises(ConfigError) as info:
            await _adapter(cfg).start(_probe())
    assert info.value.field == "agent.realtime.api_key_env"
    assert server.connections == []


@pytest.mark.asyncio
async def test_session_limit_error_explains_concurrency(impulse_project):
    from impulse_evals.adapters.realtime_adapter import RealtimeError

    async with FakeRealtimeServer() as server:
        server.on_connect = [
            {"type": "error", "error": {"type": "session_limit_reached", "message": "All pipelines are busy"}}
        ]
        cfg = _config(impulse_project, _settings(server.url))
        with pytest.raises(RealtimeError) as info:
            await _adapter(cfg).start(_probe())
    assert "--concurrency 1" in str(info.value)


@pytest.mark.asyncio
async def test_unreachable_server_is_a_clean_error(impulse_project):
    import socket

    from impulse_evals.adapters.realtime_adapter import RealtimeError

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()   # nothing listens there now
    cfg = _config(impulse_project, _settings(f"ws://user:pw-secret-123@127.0.0.1:{port}/v1/realtime"))
    with pytest.raises(RealtimeError) as info:
        await _adapter(cfg).start(_probe())
    assert "could not connect" in str(info.value)
    assert "pw-secret-123" not in str(info.value)


@pytest.mark.asyncio
async def test_handshake_timeout(impulse_project):
    from impulse_evals.adapters.realtime_adapter import RealtimeError

    async with FakeRealtimeServer() as server:
        server.on_connect = []   # never sends session.created
        cfg = _config(impulse_project, _settings(server.url, handshake_timeout_s=0.3))
        with pytest.raises(RealtimeError) as info:
            await _adapter(cfg).start(_probe())
    assert "session.created" in str(info.value)


@pytest.mark.asyncio
async def test_server_instructions_are_the_fallback_system_prompt(impulse_project):
    async with FakeRealtimeServer(session_instructions="You are the support agent of Acme.") as server:
        agent = {"type": "voice", "adapter": "realtime", "realtime": _settings(server.url)}
        path = impulse_project.write_config([_scenario()], agent=agent, system_prompt=None)
        cfg = impulse_project.load(path)
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        await adapter.close()
    assert adapter.get_system_prompt() == "You are the support agent of Acme."
    assert "instructions" not in server.last.of_type("session.update")[0]["session"]


# ============================================================================================
# Turns
# ============================================================================================


@pytest.mark.asyncio
async def test_text_turn(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Sure, which date works for you?")]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("I want to change my delivery date", None)
        await adapter.close()
    types = server.last.types()
    assert types[-2:] == ["conversation.item.create", "response.create"]
    item = server.last.of_type("conversation.item.create")[0]["item"]
    assert item["content"] == [{"type": "input_text", "text": "I want to change my delivery date"}]
    assert reply.text == "Sure, which date works for you?"
    assert reply.audio_bytes is None
    assert reply.latency_ms >= 0 and not math.isnan(reply.latency_ms)


@pytest.mark.asyncio
async def test_outbound_opener_sends_response_create(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Hello, this is Acme calling about your order.")]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send(None, None)
        await adapter.close()
    assert server.last.types()[-1] == "response.create"
    assert reply.text == "Hello, this is Acme calling about your order."


@pytest.mark.asyncio
async def test_voice_turn_server_vad_streams_audio_then_silence(impulse_project):
    from conftest import read_wav

    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Of course.", pcm=FakeRealtimeServer.tone(0.2))]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("I want to change my delivery date", _speech_wav())
        await adapter.close()
    conn = server.last
    appended = conn.audio_bytes()
    # 0.3 s of speech at 24 kHz plus the trailing silence, PCM16 mono
    assert len(appended) >= int(0.3 * 24000) * 2
    assert "input_audio_buffer.commit" not in conn.types()
    assert "response.create" not in conn.types()      # server VAD starts the response itself
    assert reply.text == "Of course."
    assert reply.heard_text == "caller words as heard"
    channels, width, rate, frames = read_wav(reply.audio_bytes)
    assert (channels, width, rate) == (1, 2, 24000)
    assert len(frames) == len(FakeRealtimeServer.tone(0.2))


@pytest.mark.asyncio
async def test_voice_turn_manual_mode_commits_and_creates_response(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Done.", pcm=FakeRealtimeServer.tone(0.1, rate=16000))]
        cfg = _config(impulse_project, _settings(server.url, turn_detection="manual", sample_rate=16000))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("hello", _speech_wav())
        await adapter.close()
    types = server.last.types()
    assert types[-2:] == ["input_audio_buffer.commit", "response.create"]
    assert reply.text == "Done."
    assert reply.heard_text == "caller words as heard"


@pytest.mark.asyncio
async def test_latency_is_measured_to_first_audio(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Fine.", pcm=FakeRealtimeServer.tone(0.1), gap=0.25)]
        cfg = _config(impulse_project, _settings(server.url, turn_detection="manual"))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("hello", _speech_wav())
        await adapter.close()
    assert reply.latency_ms >= 200.0


@pytest.mark.asyncio
async def test_tool_call_round_trip_is_one_turn(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [
            server.reply("Let me check.", tool_calls=[("update_order", {"order_id": "A1", "date": "2026-12-24"})]),
            server.reply("Your delivery is now on the 24th."),
        ]
        cfg = _config(
            impulse_project,
            _settings(server.url, tool_outputs={"update_order": {"success": True, "new_date": "2026-12-24"}}),
        )
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("Move it to the 24th please", None)
        await adapter.close()
    outputs = [e["item"] for e in server.last.of_type("conversation.item.create") if e["item"]["type"] == "function_call_output"]
    assert len(outputs) == 1
    assert outputs[0]["call_id"].startswith("call_")
    assert '"new_date": "2026-12-24"' in outputs[0]["output"]
    assert server.last.types().count("response.create") == 2
    assert reply.text == "Let me check. Your delivery is now on the 24th."
    assert [call.name for call in reply.tool_calls] == ["update_order"]
    assert reply.tool_calls[0].arguments == {"order_id": "A1", "date": "2026-12-24"}
    assert reply.tool_calls[0].result == {"success": True, "new_date": "2026-12-24"}
    assert adapter.get_metadata()["realtime"]["tool_rounds"] == 1


@pytest.mark.asyncio
async def test_tool_without_configured_output_gets_an_error_output_and_a_warning(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("", tool_calls=[("refund", {"amount": 10})]), server.reply("I could not do that.")]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("Refund me", None)
        await adapter.close()
    call = reply.tool_calls[0]
    assert "error" in call.result
    assert any("tool_outputs" in warning for warning in adapter.get_warnings())
    output = [e["item"] for e in server.last.of_type("conversation.item.create") if e["item"]["type"] == "function_call_output"]
    assert '"error"' in output[0]["output"]


@pytest.mark.asyncio
async def test_max_tool_rounds_ends_the_turn(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("", tool_calls=[("lookup", {})]) for _ in range(3)]
        cfg = _config(impulse_project, _settings(server.url, max_tool_rounds=1, tool_outputs={"lookup": "ok"}))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("check", None)
        await adapter.close()
    assert len(reply.tool_calls) == 2
    assert any("max_tool_rounds" in warning for warning in adapter.get_warnings())


# ============================================================================================
# Timeouts, errors, closes
# ============================================================================================


@pytest.mark.asyncio
async def test_turn_timeout_keeps_the_partial_turn(impulse_project):
    from impulse_evals.adapters.base import AgentTurnError
    from impulse_evals.adapters.realtime_adapter import RealtimeTurnTimeout

    async with FakeRealtimeServer() as server:
        partial = server.reply("I am still looking", pcm=FakeRealtimeServer.tone(0.1))
        server.responses = [partial[:-1] + [Sleep(1.0)]]   # never sends response.done
        cfg = _config(impulse_project, _settings(server.url, turn_timeout_s=0.5))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        with pytest.raises(RealtimeTurnTimeout) as info:
            await adapter.send("hello", _speech_wav())
        await adapter.close()
    assert isinstance(info.value, AgentTurnError)
    assert "0.5 s" in str(info.value)
    reply = info.value.reply
    assert reply is not None
    assert reply.text == "I am still looking"
    assert reply.audio_bytes is not None
    assert not math.isnan(reply.latency_ms)


@pytest.mark.asyncio
async def test_turn_timeout_without_output_has_no_reply(impulse_project):
    from impulse_evals.adapters.realtime_adapter import RealtimeTurnTimeout

    async with FakeRealtimeServer() as server:
        server.responses = [[Sleep(1.0)]]
        cfg = _config(impulse_project, _settings(server.url, turn_timeout_s=0.3))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        with pytest.raises(RealtimeTurnTimeout) as info:
            await adapter.send("hello", None)
        await adapter.close()
    assert info.value.reply is None


@pytest.mark.asyncio
async def test_turn_timeout_falls_back_to_voice_config_timeout(impulse_project):
    cfg = _config(
        impulse_project,
        {"url": "ws://127.0.0.1:1/v1/realtime"},
        voice_config={"tts": {"provider": "openai_compatible", "base_url": "http://127.0.0.1:1"},
                      "stt": {"provider": "openai_compatible", "base_url": "http://127.0.0.1:1"},
                      "timeout_s": 12},
    )
    assert _adapter(cfg)._timeout_s == 12.0


@pytest.mark.asyncio
async def test_error_event_during_a_turn_is_a_turn_error_with_partial_reply(impulse_project, monkeypatch):
    from impulse_evals.adapters.realtime_adapter import RealtimeTurnError

    monkeypatch.setenv("RT_TEST_KEY", SECRET)
    async with FakeRealtimeServer() as server:
        events = server.reply("Partial answer")[:-1]
        events.append({"type": "error", "error": {"type": "server_error", "message": f"boom {SECRET}"}})
        server.responses = [events]
        cfg = _config(impulse_project, _settings(server.url, api_key_env="RT_TEST_KEY"))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        with pytest.raises(RealtimeTurnError) as info:
            await adapter.send("hello", None)
        await adapter.close()
    assert "server_error" in str(info.value)
    assert SECRET not in str(info.value)
    assert info.value.reply.text == "Partial answer"


@pytest.mark.asyncio
async def test_failed_response_is_a_turn_error_never_a_reply(impulse_project):
    from impulse_evals.adapters.realtime_adapter import RealtimeTurnError

    async with FakeRealtimeServer() as server:
        server.responses = [
            server.reply("", status="failed", details={"error": {"message": "provider unavailable"}})
        ]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        with pytest.raises(RealtimeTurnError) as info:
            await adapter.send("hello", None)
        await adapter.close()
    assert "provider unavailable" in str(info.value)
    assert info.value.reply is None


@pytest.mark.asyncio
async def test_incomplete_response_is_kept_with_a_warning(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Cut short", status="incomplete", details={"reason": "max_output_tokens"})]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("hello", None)
        await adapter.close()
    assert reply.text == "Cut short"
    assert any("max_output_tokens" in warning for warning in adapter.get_warnings())
    assert adapter.get_metadata()["realtime"]["incomplete_responses"] == 1


@pytest.mark.asyncio
async def test_cancelled_empty_response_keeps_waiting_for_the_next(impulse_project):
    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("", status="cancelled") + server.reply("Here is the answer.")]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        reply = await adapter.send("hello", None)
        await adapter.close()
    assert reply.text == "Here is the answer."


@pytest.mark.asyncio
async def test_normal_close_during_a_turn_is_agent_closed(impulse_project):
    from impulse_evals.adapters.base import AgentClosed

    async with FakeRealtimeServer() as server:
        server.responses = [server.reply("Goodbye now")[:-1] + [Close(1000, "bye")]]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        with pytest.raises(AgentClosed) as info:
            await adapter.send("bye", None)
        await adapter.close()
    assert info.value.reply is not None
    assert info.value.reply.text == "Goodbye now"


@pytest.mark.asyncio
async def test_abnormal_close_is_a_turn_error(impulse_project):
    from impulse_evals.adapters.realtime_adapter import RealtimeTurnError

    async with FakeRealtimeServer() as server:
        server.responses = [[Close(1011, "internal error")]]
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        with pytest.raises(RealtimeTurnError) as info:
            await adapter.send("hello", None)
        await adapter.close()
    assert "1011" in str(info.value)


@pytest.mark.asyncio
async def test_pre_turn_output_is_added_to_the_next_reply(impulse_project):
    import asyncio

    async with FakeRealtimeServer() as server:
        server.on_connect = server.on_connect + []
        cfg = _config(impulse_project, _settings(server.url))
        adapter = _adapter(cfg)
        await adapter.start(_probe())
        # An unsolicited greeting arrives before the first input is sent.
        greeting = server.reply("Welcome to Acme.")
        server.responses = [server.reply("How can I help?")]
        ws_conn = adapter._conn
        from impulse_evals.adapters.realtime_adapter import ServerEvent

        for event in greeting:
            ws_conn._queue.put_nowait(ServerEvent(data=event, arrival_s=0.0))
        await asyncio.sleep(0)
        reply = await adapter.send("hello", None)
        await adapter.close()
    assert reply.text == "Welcome to Acme. How can I help?"


class _ScriptedConnection:
    """A Connection whose server events are scripted per client event type, with chosen arrival times
    (to place a stale response before the input was sent)."""

    def __init__(self, script):
        import asyncio

        self.script = script
        self.sent = []
        self.queue = asyncio.Queue()
        self.front = []

    async def connect(self, url, headers, open_timeout):
        await self._emit("connect")

    async def send(self, event):
        self.sent.append(event)
        await self._emit(event.get("type"))

    async def _emit(self, kind):
        import time

        from impulse_evals.adapters.realtime_adapter import ServerEvent

        for data, offset in self.script.pop(kind, []):
            self.queue.put_nowait(ServerEvent(data=data, arrival_s=time.perf_counter() + offset))

    async def recv(self):
        return self.front.pop(0) if self.front else await self.queue.get()

    def drain(self):
        events, self.front = list(self.front), []
        while not self.queue.empty():
            events.append(self.queue.get_nowait())
        return events

    def push_back(self, event):
        self.front.insert(0, event)

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_a_response_created_before_the_input_never_ends_the_turn(impulse_project):
    old, new = "resp_old", "resp_new"
    script = {
        "connect": [({"type": "session.created", "session": {"id": "s"}}, 0.0)],
        "session.update": [({"type": "session.updated"}, 0.0)],
        # Arrives with the input, but its response was created BEFORE the input went out (-5 s):
        "response.create": [
            ({"type": "response.created", "response": {"id": old}}, -5.0),
            ({"type": "response.output_audio_transcript.done", "response_id": old, "item_id": "i1",
              "transcript": "Welcome to Acme."}, 0.0),
            ({"type": "response.done", "response": {"id": old, "status": "completed"}}, 0.0),
            ({"type": "response.created", "response": {"id": new}}, 0.01),
            ({"type": "response.output_audio_transcript.done", "response_id": new, "item_id": "i2",
              "transcript": "Your order ships Friday."}, 0.02),
            ({"type": "response.done", "response": {"id": new, "status": "completed"}}, 0.03),
        ],
    }
    conn = _ScriptedConnection(script)
    cfg = _config(impulse_project, _settings("ws://127.0.0.1:1/v1/realtime"))
    adapter = _adapter(cfg, connection_factory=lambda: conn)
    await adapter.start(_probe())
    reply = await adapter.send("Where is my order?", None)
    assert reply.text == "Welcome to Acme. Your order ships Friday."
    assert adapter.get_metadata()["realtime"]["response_statuses"] == ["completed", "completed"]


# ============================================================================================
# Runner and CLI integration
# ============================================================================================


def test_runner_builds_the_realtime_adapter_and_shows_the_url_without_credentials(impulse_project):
    from impulse_evals.adapters.realtime_adapter import RealtimeAdapter
    from impulse_evals.runner import agent_entrypoint, default_adapter_factory

    cfg = _config(impulse_project, {"url": "ws://user:pw-secret-123@127.0.0.1:8765/v1/realtime?token=tk-secret-9"})
    assert isinstance(default_adapter_factory(cfg), RealtimeAdapter)
    shown = agent_entrypoint(cfg)
    assert "pw-secret-123" not in shown and "tk-secret-9" not in shown
    assert shown.startswith("ws://127.0.0.1:8765/v1/realtime")


def test_run_redactor_knows_the_realtime_key(impulse_project, monkeypatch):
    from impulse_evals.runner import config_redactor

    monkeypatch.setenv("RT_TEST_KEY", SECRET)
    cfg = _config(impulse_project, {"url": "ws://127.0.0.1:8765/v1/realtime", "api_key_env": "RT_TEST_KEY"})
    assert SECRET not in config_redactor(cfg, None)(f"echo {SECRET}")


def test_dry_run_validates_without_connecting(impulse_project, cli):
    path = impulse_project.write_config(
        [_scenario()], agent={"type": "voice", "adapter": "realtime", "realtime": {"url": "ws://127.0.0.1:9/v1/realtime"}}
    )
    result = cli.invoke("run", path, "--dry-run")
    assert result.exit_code == 0, cli.text(result)
    assert "validated without connecting" in cli.text(result)


def test_end_to_end_text_run_through_the_runner(impulse_project, llm_router):
    import asyncio

    from impulse_evals.runner import run

    async def scenario():
        async with FakeRealtimeServer() as server:
            server.responses = [server.reply("Sure, which date?"), server.reply("Done, it is moved.")]
            llm_router.script(impulse_project.persona("realtime_case"), "Move it to Friday.", "<END_CALL>")
            agent = {"type": "chat", "adapter": "realtime", "realtime": _settings(server.url)}
            path = impulse_project.write_config(
                [impulse_project.scenario("realtime_case", metrics=["UNIV-001"])], agent=agent
            )
            cfg = impulse_project.load(path)
            return await run(cfg)

    result = asyncio.run(scenario())
    scenario_result = result.scenario_results[0]
    assert scenario_result.error is None
    agent_turns = [turn.text for turn in scenario_result.transcript.turns if turn.speaker == "agent"]
    assert agent_turns[0] == "Sure, which date?"
    assert scenario_result.transcript.metadata["realtime"]["response_statuses"][0] == "completed"


def test_doctor_handshake_rows(impulse_project, cli, llm_router):
    import asyncio
    import threading

    server = FakeRealtimeServer()
    ready = threading.Event()
    stop = {}

    def serve():
        async def main():
            async with server:
                ready.set()
                stop["future"] = asyncio.get_running_loop().create_future()
                stop["loop"] = asyncio.get_running_loop()
                await stop["future"]

        asyncio.run(main())

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert ready.wait(10)
    try:
        agent = {"type": "voice", "adapter": "realtime", "realtime": _settings(server.url)}
        path = impulse_project.write_config([_scenario()], agent=agent)
        result = cli.invoke("doctor", path)
    finally:
        stop["loop"].call_soon_threadsafe(stop["future"].set_result, None)
        thread.join(10)
    text = cli.text(result)
    assert "realtime handshake" in text
    assert "session.created and session.updated received" in text


def test_examples_yaml_has_no_model_names():
    from conftest import REPO_ROOT

    text = (REPO_ROOT / "examples" / "realtime_hf" / "config.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert data["agent"]["adapter"] == "realtime"
    for forbidden in ("claude-", "gemini-", "gpt-"):
        assert forbidden not in text
