# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track D, Step 29b: the Detectif providers (deepfake / Aletheia, call answer / Noesis), mocked with
httpx.MockTransport (no real Detectif call): streamed Noesis answers, 429s, timeouts, malformed JSON;
the call-answer classifier in impulse dataset triage; impulse dataset detect; the new packs."""

import asyncio
import json

import httpx
import numpy as np
import pytest
from conftest import multipart_fields

KEY = "dtf_live_test_key_0123456789"


# ---------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------


def _speech(seconds, rate=16000, stereo_silent_right=False):
    """Speech-like audio: a tone that is on for 0.3 s and off for 0.1 s."""
    from impulse_evals.voice.audio_utils import encode_wav

    t = np.arange(int(seconds * rate)) / rate
    signal = (0.3 * np.sin(2 * np.pi * 220 * t) * ((t % 0.4) < 0.3)).astype(np.float32)
    if stereo_silent_right:
        signal = np.stack([signal, np.zeros_like(signal)], axis=1)
    return encode_wav(signal, rate)


def _deepfake_config(**fields):
    from impulse_evals.detectors.config import DetectifDeepfakeConfig

    return DetectifDeepfakeConfig(detector="detectif_deepfake", **fields)


def _noesis_config(**fields):
    from impulse_evals.detectors.config import DetectifCallAnswerConfig

    return DetectifCallAnswerConfig(detector="detectif_call_answer", **fields)


class Recorder:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append({"url": str(request.url), "headers": dict(request.headers), "content": request.read()})
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return response(request) if callable(response) else response

    def fields(self, index=0):
        return multipart_fields(self.requests[index])


async def _sleep(seconds):
    _sleep.calls.append(seconds)


_sleep.calls = []


def _deepfake(config, recorder, audio, monkeypatch, key=KEY):
    from impulse_evals.detectors.detectif import DeepfakeDetector

    if key:
        monkeypatch.setenv("DETECTIF_API_KEY", key)
    else:
        monkeypatch.delenv("DETECTIF_API_KEY", raising=False)
    _sleep.calls = []
    detector = DeepfakeDetector(config, transport=httpx.MockTransport(recorder), sleep=_sleep)
    return asyncio.run(detector.detect(audio))


def _audio(wav, kind="dataset", segments=()):
    from impulse_evals.detectors.base import AudioInput

    return AudioInput(kind=kind, wav=wav, caller_segments_ms=list(segments))


def _ok(verdict="real", score=0.07):
    return httpx.Response(200, json={
        "request_id": "req_1", "operation_id": "op_1", "object": "deepfake.detection", "idempotent_replay": False,
        "result": {"verdict": verdict, "label": "genuine", "is_synthetic": verdict == "fake", "score": score,
                   "duration_seconds": 12.0, "scored_seconds": 12.0},
        "model": {"name": "aletheia", "version": "2026.10"}, "credits": {"charged": 1, "balance": 9},
    })


# ---------------------------------------------------------------------------------------------
# Deepfake (Aletheia)
# ---------------------------------------------------------------------------------------------


def test_deepfake_request_shape_and_real_verdict(monkeypatch):
    recorder = Recorder(_ok())
    detection = _deepfake(_deepfake_config(), recorder, _audio(_speech(12), segments=[(0, 12000)]), monkeypatch)
    assert detection.label == "real" and detection.value == 0.07 and detection.can_fail is False and not detection.flagged
    request = recorder.requests[0]
    assert request["url"] == "https://platform.detectif.ai/v1/deepfake/detect"
    assert request["headers"]["authorization"] == f"Bearer {KEY}"
    assert KEY not in request["url"] and request["headers"]["idempotency-key"]
    fields = recorder.fields()
    assert fields["store_audio"][0]["value"] == b"false"
    assert fields["file"][0]["filename"] == "audio.wav"


def test_deepfake_fake_verdict_and_threshold(monkeypatch):
    from impulse_evals.detectors.base import to_metric
    from impulse_evals.detectors.detectif import DeepfakeDetector

    detection = _deepfake(_deepfake_config(threshold=0.5), Recorder(_ok("fake", 0.93)), _audio(_speech(12), segments=[(0, 12000)]), monkeypatch)
    detector = DeepfakeDetector(_deepfake_config(threshold=0.5))
    assert to_metric(detector, detection, 0.5).label == "poor"
    assert to_metric(detector, detection, None).label == "warning"      # report-only: never poor
    real_high = _deepfake(_deepfake_config(), Recorder(_ok("real", 0.6)), _audio(_speech(12), segments=[(0, 12000)]), monkeypatch)
    assert to_metric(detector, real_high, 0.5).label == "good"          # the verdict decides, not the score


def test_deepfake_never_sends_too_little_speech(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    recorder = Recorder(_ok())
    with pytest.raises(DetectorUnavailable, match="nothing was sent"):
        _deepfake(_deepfake_config(), recorder, _audio(_speech(1.5), segments=[(0, 1500)]), monkeypatch)
    with pytest.raises(DetectorUnavailable, match="nothing was sent"):
        _deepfake(_deepfake_config(min_speech_s=10), recorder, _audio(_speech(6), segments=[(0, 6000)]), monkeypatch)
    assert recorder.requests == []


def test_deepfake_dataset_audio_is_cut_to_the_callers_turns(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    recorder = Recorder(_ok())
    with pytest.raises(DetectorUnavailable, match="no caller turn timestamps"):
        _deepfake(_deepfake_config(), recorder, _audio(_speech(20)), monkeypatch)
    assert recorder.requests == []
    _deepfake(_deepfake_config(), recorder, _audio(_speech(20), segments=[(0, 3000), (8000, 11000)]), monkeypatch)
    from conftest import read_wav

    channels, width, rate, frames = read_wav(recorder.fields()["file"][0]["value"])
    assert channels == 1 and abs(len(frames) / (width * rate) - 6.0) < 0.05


def test_deepfake_stereo_recording_uses_the_remote_channel(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    stereo = _speech(12, stereo_silent_right=True)
    recorder = Recorder(_ok())
    _deepfake(_deepfake_config(remote_channel=0), recorder, _audio(stereo), monkeypatch)
    assert len(recorder.requests) == 1
    with pytest.raises(DetectorUnavailable, match="speech"):      # channel 1 is silent: nothing sent
        _deepfake(_deepfake_config(remote_channel=1), Recorder(_ok()), _audio(stereo), monkeypatch)


def test_deepfake_429_backoff_keeps_the_idempotency_key(monkeypatch):
    limited = httpx.Response(429, headers={"Retry-After": "3"}, json={"error": {"code": "rate_limited", "message": "x"}})
    recorder = Recorder(limited, limited, _ok())
    detection = _deepfake(_deepfake_config(), recorder, _audio(_speech(12), segments=[(0, 12000)]), monkeypatch)
    assert detection.label == "real"
    assert len({request["headers"]["idempotency-key"] for request in recorder.requests}) == 1
    assert _sleep.calls == [3.0, 3.0]


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(422, json={"error": {"code": "insufficient_speech", "message": "m"}}), "HTTP 422 insufficient_speech"),
        (httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": f"bad {KEY}"}}), "HTTP 401 invalid_api_key"),
        (httpx.Response(429, json={"error": {"code": "concurrency_limited"}}), "concurrency_limited after 4 attempts"),
        (httpx.Response(200, content=b"<html>oops"), "not JSON"),
        (httpx.Response(200, json={"result": {"verdict": "not_sure", "score": 0.5}}), "verdict"),
        (httpx.Response(200, json={"result": {"verdict": "fake", "score": 7}}), "verdict"),
        (httpx.Response(200, json={"nothing": True}), "no result"),
    ],
)
def test_deepfake_problems_are_unavailable(monkeypatch, response, message):
    from impulse_evals.detectors.base import DetectorUnavailable

    with pytest.raises(DetectorUnavailable) as caught:
        _deepfake(_deepfake_config(), Recorder(response), _audio(_speech(12), segments=[(0, 12000)]), monkeypatch)
    assert message in str(caught.value) and KEY not in str(caught.value)


def test_deepfake_needs_the_key(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    with pytest.raises(DetectorUnavailable, match="DETECTIF_API_KEY is not set"):
        _deepfake(_deepfake_config(), Recorder(_ok()), _audio(_speech(12), segments=[(0, 12000)]), monkeypatch, key=None)


# ---------------------------------------------------------------------------------------------
# Call answer (Noesis)
# ---------------------------------------------------------------------------------------------

RESULT = {
    "type": "result", "session_id": "9f2c4e7a1b3d4c5e8f602a7b9c1d3e4f", "call_id": None,
    "file": {"name": "call.wav", "duration_s": 26.6, "format": "pcm_s16le", "sample_rate": 16000, "channels": 1},
    "first": {"label": "voicemail", "category": "machine", "confidence": 0.88, "t": 3.1},
    "final": {"label": "voicemail", "category": "machine", "confidence": 0.95},
    "timeline": [{"seq": 1, "t": 3.1, "label": "voicemail", "category": "machine", "confidence": 0.88, "change": "initial"}],
    "operation_id": "op_1", "billed_seconds": 26.6, "idempotent_replay": False,
}


def _streamed(body, keepalives=3):
    async def chunks():
        for _ in range(keepalives):
            yield b"\n"
        yield json.dumps(body).encode("utf-8") if isinstance(body, dict) else body

    return lambda request: httpx.Response(200, content=chunks(), headers={"content-type": "application/json"})


def _noesis(config, recorder, wav, monkeypatch, progress=None):
    from impulse_evals.detectors.base import AudioInput
    from impulse_evals.detectors.detectif import CallAnswerDetector

    monkeypatch.setenv("DETECTIF_API_KEY", KEY)
    _sleep.calls = []
    detector = CallAnswerDetector(config, transport=httpx.MockTransport(recorder), sleep=_sleep, progress=progress)
    return asyncio.run(detector.detect(AudioInput(kind="dataset", wav=wav)))


def test_noesis_streamed_result_request_shape_and_progress(monkeypatch):
    recorder = Recorder(_streamed(RESULT, keepalives=4))
    progress = []
    detection = _noesis(_noesis_config(language="hi"), recorder, _speech(20, rate=8000), monkeypatch, progress=progress.append)
    assert detection.label == "voicemail" and detection.confidence == 0.95 and detection.flagged
    assert detection.details["triage_label"] == "voicemail"
    assert len(progress) == 4 and "still analysing" in progress[0]
    request = recorder.requests[0]
    assert request["url"] == "https://api.noesis.detectif.ai/v1/detect/file"
    assert request["headers"]["authorization"] == f"Bearer {KEY}" and request["headers"]["idempotency-key"]
    fields = recorder.fields()
    assert fields["record"][0]["value"] == b"false" and fields["transcripts"][0]["value"] == b"false"
    assert fields["language"][0]["value"] == b"hi"
    assert "call_id" not in fields
    from conftest import read_wav

    channels, width, rate, _frames = read_wav(fields["file"][0]["value"])
    assert (channels, width, rate) == (1, 2, 16000)   # converted locally: 16-bit PCM WAV


def test_noesis_stereo_with_remote_channel(monkeypatch):
    recorder = Recorder(_streamed(RESULT))
    _noesis(_noesis_config(remote_channel=1), recorder, _speech(5, stereo_silent_right=True), monkeypatch)
    fields = recorder.fields()
    assert fields["remote_channel"][0]["value"] == b"1"
    from conftest import read_wav

    assert read_wav(fields["file"][0]["value"])[0] == 2


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (_streamed({"type": "error", "code": "audio_too_short", "error": "x", "status": 422}), "Noesis analysis failed (audio_too_short)"),
        (_streamed(b"{not json"), "not a JSON object"),
        (_streamed(b""), "the answer was empty"),
        (_streamed({"type": "result"}), "not a Noesis result"),
        (lambda r: httpx.Response(415, json={"error": {"code": "unsupported_format"}}), "HTTP 415 unsupported_format"),
        (lambda r: httpx.Response(429, json={"error": {"code": "rate_limited"}}), "rate_limited after 4 attempts"),
    ],
)
def test_noesis_problems_are_unavailable(monkeypatch, handler, message):
    from impulse_evals.detectors.base import DetectorUnavailable

    with pytest.raises(DetectorUnavailable) as caught:
        _noesis(_noesis_config(), Recorder(handler), _speech(5), monkeypatch)
    assert message in str(caught.value)


def test_noesis_429_then_result_and_timeouts(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    limited = httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"code": "concurrency_limited"}})
    recorder = Recorder(limited, _streamed(RESULT))
    assert _noesis(_noesis_config(), recorder, _speech(5), monkeypatch).label == "voicemail"
    assert _sleep.calls == [2.0]
    assert len({request["headers"]["idempotency-key"] for request in recorder.requests}) == 1

    def slow(request):
        raise httpx.ReadTimeout("no bytes", request=request)

    with pytest.raises(DetectorUnavailable, match="timed out after 2 attempts"):
        _noesis(_noesis_config(max_retries=1), Recorder(slow), _speech(5), monkeypatch)


def test_noesis_409_in_progress_is_retried_with_the_same_key(monkeypatch):
    busy = httpx.Response(409, json={"error": {"code": "operation_in_progress"}})
    recorder = Recorder(busy, _streamed(RESULT))
    assert _noesis(_noesis_config(), recorder, _speech(5), monkeypatch).label == "voicemail"
    assert len({request["headers"]["idempotency-key"] for request in recorder.requests}) == 1


@pytest.mark.parametrize(
    "final",
    [{"label": "voicemail", "category": "machine"}, {"label": "voicemail", "confidence": "high"}, "garbage", {"category": "machine", "confidence": 0.9}],
)
def test_noesis_malformed_final_answer_is_unavailable(monkeypatch, final):
    from impulse_evals.detectors.base import DetectorUnavailable

    with pytest.raises(DetectorUnavailable, match="no valid final"):
        _noesis(_noesis_config(), Recorder(_streamed({**RESULT, "final": final})), _speech(5), monkeypatch)


def test_noesis_no_speech_heard_is_a_result_without_value(monkeypatch):
    detection = _noesis(_noesis_config(), Recorder(_streamed({**RESULT, "final": None, "first": None, "timeline": []})), _speech(5), monkeypatch)
    assert detection.label == "no speech heard" and detection.value is None
    assert detection.details["triage_label"] == "unknown"


def test_long_recordings_are_read_only_as_far_as_needed(tmp_path):
    from conftest import read_wav

    from impulse_evals.detectors.base import AudioInput

    path = tmp_path / "long.wav"
    path.write_bytes(_speech(30, rate=8000))
    prefix = AudioInput(kind="dataset", path=path).read_bytes(max_seconds=5)
    channels, width, rate, frames = read_wav(prefix)
    assert abs(len(frames) / (width * rate) - 5.0) < 0.01
    not_wav = tmp_path / "x.mp3"
    not_wav.write_bytes(b"ID3 not really")
    assert AudioInput(kind="dataset", path=not_wav).read_bytes(max_seconds=5) == b"ID3 not really"


def test_noesis_total_timeout(monkeypatch):
    from impulse_evals.detectors.base import AudioInput, DetectorUnavailable
    from impulse_evals.detectors.detectif import CallAnswerDetector

    monkeypatch.setenv("DETECTIF_API_KEY", KEY)
    detector = CallAnswerDetector(_noesis_config())
    detector.config = detector.config.model_copy(update={"timeout_s": 0.05})

    async def never(*args, **kwargs):
        await asyncio.sleep(5)

    detector._request = never
    with pytest.raises(DetectorUnavailable, match="no answer within"):
        asyncio.run(detector.detect(AudioInput(kind="dataset", wav=_speech(5))))


def test_noesis_never_sends_under_one_second(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    recorder = Recorder(_streamed(RESULT))
    with pytest.raises(DetectorUnavailable, match="shorter than 1 s"):
        _noesis(_noesis_config(), recorder, _speech(0.5), monkeypatch)
    assert recorder.requests == []


@pytest.mark.parametrize(
    ("final", "label"),
    [
        ({"label": "human", "category": "human", "confidence": 0.97}, "human"),
        ({"label": "voicemail", "category": "machine", "confidence": 0.9}, "voicemail"),
        ({"label": "ivr", "category": "machine", "confidence": 0.9}, "ivr"),
        ({"label": "hold", "category": "machine", "confidence": 0.9}, "ivr"),
        ({"label": "announcement", "category": "machine", "confidence": 0.9}, "no_answer"),
        ({"label": "unavailable", "category": "machine", "confidence": 0.9}, "no_answer"),
        ({"label": "call_screener", "category": "machine", "confidence": 0.9}, "unknown"),
        ({"label": "ai_agent", "category": "machine", "confidence": 0.9}, "unknown"),
        ({"label": "machine", "category": "machine", "confidence": 0.9}, "unknown"),
        ({"label": "unknown", "category": "unknown", "confidence": 0.2}, "unknown"),
        ({"label": "voicemail", "category": "machine", "confidence": "high"}, "unknown"),
        ({"label": "voicemail", "category": "machine", "confidence": 1.7}, "unknown"),
        (None, "unknown"),
        ("garbage", "unknown"),
    ],
)
def test_call_answer_mapping(final, label):
    from impulse_evals.detectors.detectif import map_call_answer

    assert map_call_answer({"final": final, "timeline": []})[0] == label


# ---------------------------------------------------------------------------------------------
# Triage: voicemail / IVR / no-answer calls are excluded from agent failures
# ---------------------------------------------------------------------------------------------


def _dataset_project(project, tmp_path, calls):
    """Import ``calls`` (dicts) as dataset ``prod`` with recordings under ``recordings/``."""
    from impulse_evals.datasets.store import import_dataset

    (tmp_path / "recordings").mkdir(exist_ok=True)
    lines = []
    for call in calls:
        if call.get("audio_seconds"):
            (tmp_path / "recordings" / f"{call['call_id']}.wav").write_bytes(_speech(call.pop("audio_seconds")))
            call["audio_path"] = f"recordings/{call['call_id']}.wav"
        call.setdefault("language", "en-US")
        call.setdefault("turns", [{"speaker": "agent", "text": "Hello, this is Sunrise Clinic."},
                                  {"speaker": "caller", "text": "Hi, I want to book.", "start_ms": 1000, "end_ms": 4000}])
        lines.append(json.dumps(call))
    source = tmp_path / "calls.jsonl"
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    import_dataset(source, "prod")


def _install_transport(monkeypatch, handler):
    real_init = httpx.AsyncClient.__init__

    def init(client, *args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        real_init(client, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", init)


def test_triage_excludes_non_human_calls_with_noesis(impulse_project, tmp_path, mock_llm, cli, monkeypatch):
    from impulse_evals.datasets.call_answer import configure_call_answer_classifier

    monkeypatch.setenv("DETECTIF_API_KEY", KEY)
    _dataset_project(impulse_project, tmp_path, [
        {"call_id": "vm-1", "audio_seconds": 5},
        {"call_id": "human-1", "audio_seconds": 5},
        {"call_id": "low-1", "audio_seconds": 5},
        {"call_id": "broken-1", "audio_seconds": 5},
        {"call_id": "noaudio-1"},
    ])
    answers = {
        0: dict(RESULT),
        1: {**RESULT, "final": {"label": "human", "category": "human", "confidence": 0.97}},
        2: {**RESULT, "final": {"label": "voicemail", "category": "machine", "confidence": 0.85}},   # below min_confidence 0.9
        3: b"{broken",
    }
    seen = []

    def handler(request):
        index = len(seen)
        seen.append(request)
        return _streamed(answers[index])(request)

    _install_transport(monkeypatch, handler)
    impulse_project.write_config(
        [impulse_project.scenario("s1")],
        detectors=[{"detector": "detectif_call_answer", "min_confidence": 0.9}],
    )
    mock_llm.set_default({"suggestion": "suspected_failure", "confidence": 0.9,
                          "evidence": [{"turn": 1, "rule": "greet", "detail": "x"}], "summary": "s"})
    try:
        result = cli.invoke("dataset", "triage", "prod", "--config", impulse_project.config_path, "--yes")
    finally:
        configure_call_answer_classifier(None)
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "Notice: a Detectif detector is enabled" in text and "text redaction does not apply to audio" in text
    assert "4 of 5 calls have a recording" in text
    triage = json.loads((impulse_project.root / ".impulse" / "datasets" / "prod" / "triage.json").read_text(encoding="utf-8"))
    by_id = {item["call_id"]: item for item in triage["results"]}
    assert by_id["vm-1"]["suggestion"] == "not_agent_failure"
    for call_id in ("human-1", "low-1", "broken-1", "noaudio-1"):
        assert by_id[call_id]["suggestion"] == "suspected_failure", call_id   # judged as usual, never hidden
    assert by_id["broken-1"]["call_answer"]["detail"].startswith("detector unavailable")
    assert by_id["noaudio-1"]["call_answer"]["label"] == "unknown"
    assert triage["call_answer_classifier"] == "detectif_call_answer"
    assert KEY not in json.dumps(triage) and KEY not in result.output
    assert mock_llm.call_count == 4     # every call but the voicemail went to the judge
    # The notice is shown once per folder.
    result = cli.invoke("dataset", "triage", "prod", "--config", impulse_project.config_path, "--yes")
    configure_call_answer_classifier(None)
    assert "Notice: a Detectif detector is enabled" not in cli.text(result)


def test_triage_without_key_warns_and_runs_without_detection(impulse_project, tmp_path, mock_llm, cli, monkeypatch):
    from impulse_evals.datasets.call_answer import configured_call_answer_classifier

    monkeypatch.delenv("DETECTIF_API_KEY", raising=False)
    _dataset_project(impulse_project, tmp_path, [{"call_id": "vm-1", "audio_seconds": 5}])
    impulse_project.write_config([impulse_project.scenario("s1")], detectors=[{"detector": "detectif_call_answer"}])
    mock_llm.set_default({"suggestion": "no_failure_found", "confidence": 0.9, "evidence": [], "summary": "s"})
    result = cli.invoke("dataset", "triage", "prod", "--config", impulse_project.config_path, "--yes")
    assert result.exit_code == 0 and "DETECTIF_API_KEY is not set" in cli.text(result)
    assert configured_call_answer_classifier() is None


# ---------------------------------------------------------------------------------------------
# impulse dataset detect
# ---------------------------------------------------------------------------------------------


def test_dataset_detect_runs_detectors_on_recordings(impulse_project, tmp_path, cli, monkeypatch):
    monkeypatch.setenv("DETECTIF_API_KEY", KEY)
    _dataset_project(impulse_project, tmp_path, [
        {"call_id": "c-1", "audio_seconds": 12, "turns": [
            {"speaker": "agent", "text": "Hello"}, {"speaker": "caller", "text": "Hi", "start_ms": 0, "end_ms": 11000}]},
        {"call_id": "c-2", "audio_seconds": 12, "turns": [   # a 1.5 s caller turn: too little speech, nothing sent
            {"speaker": "agent", "text": "Hello"}, {"speaker": "caller", "text": "Hi", "start_ms": 1000, "end_ms": 2500}]},
        {"call_id": "c-3"},                               # no recording
    ])
    sent = []

    def handler(request):
        sent.append(request)
        return _ok("fake", 0.91)

    _install_transport(monkeypatch, handler)
    impulse_project.write_config(
        [impulse_project.scenario("s1")],
        detectors=[{"detector": "snr"}, {"detector": "detectif_deepfake", "threshold": 0.5}],
    )
    result = cli.invoke("dataset", "detect", "prod", "--config", impulse_project.config_path, "--yes")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "Notice: a Detectif detector is enabled" in text
    assert "Detect: 2 of 3 calls have a recording." in text
    data = json.loads((impulse_project.root / ".impulse" / "datasets" / "prod" / "detectors.json").read_text(encoding="utf-8"))
    by = {(item["call_id"], item["detector"]): item for item in data["results"]}
    assert by[("c-1", "detectif_deepfake")]["status"] == "ok" and by[("c-1", "detectif_deepfake")]["flagged"] is True
    assert by[("c-2", "detectif_deepfake")]["status"] == "unavailable" and "nothing was sent" in by[("c-2", "detectif_deepfake")]["reason"]
    assert by[("c-1", "snr")]["status"] == "ok"
    assert ("c-3", "snr") not in by
    assert len(sent) == 1
    assert KEY not in json.dumps(data) and KEY not in result.output


def test_dataset_detect_usage_errors(impulse_project, tmp_path, cli):
    _dataset_project(impulse_project, tmp_path, [{"call_id": "c-3"}])
    impulse_project.write_config([impulse_project.scenario("s1")])
    result = cli.invoke("dataset", "detect", "prod", "--config", impulse_project.config_path, "--yes")
    assert result.exit_code == 2 and "enables no detectors" in cli.text(result)
    impulse_project.write_config([impulse_project.scenario("s1")], detectors=[{"detector": "snr"}])
    result = cli.invoke("dataset", "detect", "prod", "--config", impulse_project.config_path, "--yes")
    assert result.exit_code == 2 and "no call of dataset prod has a recording" in cli.text(result)


# ---------------------------------------------------------------------------------------------
# impulse run: the notice, and Detectif on synthetic audio only when asked
# ---------------------------------------------------------------------------------------------


def test_run_notice_only_when_detectif_runs_on_run_audio(impulse_project, mock_llm, cli, monkeypatch):
    from impulse_evals.detectors.notice import MARKER

    impulse_project.write_config([impulse_project.scenario("s1", max_turns=1)], detectors=[{"detector": "detectif_deepfake"}])
    mock_llm.set_default("<END_CALL>")
    result = cli.invoke("run", impulse_project.config_path, "--fail-on", "critical")
    assert "Detectif detector is enabled" not in cli.text(result)
    assert not MARKER.exists()


def test_doctor_rows():
    from impulse_evals.detectors.checks import detector_doctor_rows
    from impulse_evals.detectors.config import (
        DetectifDeepfakeConfig,
        HTTPDetectorConfig,
        SNRDetectorConfig,
    )

    class Cfg:
        voice_config = object()
        detectors = [
            SNRDetectorConfig(detector="snr"),
            HTTPDetectorConfig(detector="http", url="https://x.test/s", api_key_env="VENDOR_KEY"),
            DetectifDeepfakeConfig(detector="detectif_deepfake"),
        ]

    rows = detector_doctor_rows(Cfg(), {"DETECTIF_API_KEY": KEY})
    statuses = {label: status for status, label, _ in rows}
    assert statuses["detector VOICE-041 (snr)"] == "PASS"
    assert statuses["detector VOICE-043 (http)"] == "FAIL"
    assert statuses["DETECTIF_API_KEY"] == "PASS"
    assert KEY not in repr(rows)
    assert ("FAIL", "DETECTIF_API_KEY") in [(status, label) for status, label, _ in detector_doctor_rows(Cfg(), {})]

    class Empty:
        detectors = []

    assert detector_doctor_rows(Empty(), {}) == []


# ---------------------------------------------------------------------------------------------
# Scenario packs
# ---------------------------------------------------------------------------------------------


def test_new_packs_expand_and_are_graded_against_the_system_prompt():
    from impulse_evals.scenario_packs import expand_pack, pack_names

    assert {"deepfake-caller", "outbound-answering"} <= set(pack_names())
    deepfake = expand_pack("deepfake-caller")
    outbound = expand_pack("outbound-answering", language="en-GB")
    assert len(deepfake) == 3 and len(outbound) == 4
    assert all(scenario.direction == "outbound" for scenario in outbound)
    assert all(scenario.name.startswith("pack_outbound_answering_") and scenario.name.endswith("_en_gb") for scenario in outbound)
    for scenario in deepfake + outbound:
        assert "system prompt" in scenario.expected_outcome
        assert scenario.opening_user_message


def test_packs_load_in_a_config(impulse_project):
    impulse_project.write_config([impulse_project.scenario("s1")], scenario_packs=["deepfake-caller", "outbound-answering"])
    cfg = impulse_project.load()
    assert len([s for s in cfg.scenarios if s.name.startswith("pack_")]) == 7
