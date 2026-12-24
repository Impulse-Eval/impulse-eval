# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Track D, Step 29a: the detector interface, the SNR reference detector, the HTTP detector template,
and detectors in impulse run (off and report-only by default; unavailable is never a verdict)."""

import asyncio
import json

import httpx
import numpy as np
import pytest
from conftest import pcm_tone, wav_bytes
from test_runner_voice import (  # the voice-mode setup of the runner tests
    AUDIO_AGENT,
    _voice_config,
)

# ---------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------


def _wav(samples, rate=16000):
    from impulse_evals.voice.audio_utils import encode_wav

    return encode_wav(np.asarray(samples, dtype=np.float32), rate)


def _speech_with_noise(snr_db, seconds=3.0, rate=16000, seed=1):
    """A tone that is on half the time (speech-like pauses) plus white noise at ``snr_db``."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * rate)) / rate
    gate = (np.floor(t * 2) % 2 == 0).astype(np.float32)          # 0.5 s on, 0.5 s off
    tone = 0.3 * np.sin(2 * np.pi * 220 * t) * gate
    speech_power = np.mean((0.3 * np.sin(2 * np.pi * 220 * t)) ** 2)
    noise = rng.normal(0, np.sqrt(speech_power / 10 ** (snr_db / 10)), len(t))
    return (tone + noise).astype(np.float32)


def _http_config(**fields):
    from impulse_evals.detectors.config import HTTPDetectorConfig

    values = {"detector": "http", "url": "https://detector.example.test/v1/score", "api_key_env": "MY_DETECTOR_API_KEY"}
    values.update(fields)
    return HTTPDetectorConfig(**values)


def _audio():
    from impulse_evals.detectors.base import AudioInput

    return AudioInput(kind="recording", wav=wav_bytes(pcm_tone(1.0)))


async def _no_sleep(seconds):
    _no_sleep.calls.append(seconds)


_no_sleep.calls = []


# ---------------------------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------------------------


def test_detectors_are_off_by_default(impulse_project):
    impulse_project.write_config([impulse_project.scenario("s1")])
    assert impulse_project.load().detectors == []


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"detector": "magic"}, "detector"),
        ({"detector": "snr", "threshold": True}, "boolean"),
        ({"detector": "snr", "threshold": ".nan"}, "finite"),
        ({"detector": "snr", "audio": "everything"}, "audio"),
        ({"detector": "snr", "colour": "red"}, "colour"),
        ({"detector": "http"}, "url"),
        ({"detector": "http", "url": "ftp://x"}, "http"),
        ({"detector": "http", "url": "https://u:p@x.test/score"}, "credentials"),
        ({"detector": "http", "url": "https://x.test/score?api_key=abc"}, "query"),
        ({"detector": "http", "url": "https://x.test/s", "api_key_env": "not a name"}, "NAME"),
        ({"detector": "detectif_deepfake", "audio": "caller"}, "synthetic"),
        ({"detector": "detectif_deepfake", "threshold": 1.5}, "between 0 and 1"),
        ({"detector": "detectif_deepfake", "min_speech_s": 1}, "min_speech_s"),
        ({"detector": "detectif_call_answer", "threshold": 0.5}, "no threshold"),
        ({"detector": "detectif_call_answer", "language": "fr"}, "language"),
    ],
)
def test_invalid_detector_entries_are_config_errors(impulse_project, entry, message):
    from impulse_evals.config import ConfigError

    raw = dict(entry)
    if raw.get("threshold") == ".nan":
        raw["threshold"] = float("nan")
    impulse_project.write_config([impulse_project.scenario("s1")], detectors=[raw])
    with pytest.raises(ConfigError) as caught:
        impulse_project.load()
    assert "detectors[0]" in str(caught.value)
    assert message.lower() in str(caught.value).lower()


def test_valid_detector_entries_load(impulse_project):
    impulse_project.write_config(
        [impulse_project.scenario("s1")],
        detectors=[
            {"detector": "snr"},
            {"detector": "http", "url": "https://x.test/s", "threshold": 0.7, "name": "vendor"},
            {"detector": "detectif_deepfake"},
            {"detector": "detectif_call_answer", "enabled": False},
            {"detector": "detectif_deepfake", "audio": "caller", "allow_synthetic_audio": True},
        ],
        voice_config=_voice_config(),
    )
    cfg = impulse_project.load()
    assert [entry.detector for entry in cfg.detectors] == ["snr", "http", "detectif_deepfake", "detectif_call_answer", "detectif_deepfake"]
    assert cfg.detectors[2].store_audio is False and cfg.detectors[3].record is False
    assert all(entry.threshold is None for entry in cfg.detectors if entry.detector != "http")


def test_metric_ids_are_new_odd_and_registered():
    from impulse_evals.detectors.config import DETECTOR_METRIC_IDS
    from impulse_evals.metrics.base import DETECTOR_METRIC_IDS as REGISTERED
    from impulse_evals.metrics.base import KNOWN_METRIC_IDS

    assert tuple(DETECTOR_METRIC_IDS.values()) == REGISTERED == ("VOICE-041", "VOICE-043", "VOICE-045", "VOICE-047")
    assert not set(REGISTERED) & set(KNOWN_METRIC_IDS)
    highest = max(int(metric_id.split("-")[1]) for metric_id in KNOWN_METRIC_IDS if metric_id.startswith("VOICE-"))
    assert all(int(metric_id.split("-")[1]) > highest and int(metric_id.split("-")[1]) % 2 for metric_id in REGISTERED)


# ---------------------------------------------------------------------------------------------
# to_metric: report-only by default, threshold only when set, unavailable never a verdict
# ---------------------------------------------------------------------------------------------


class _Fake:
    name = "fake"
    metric_id = "VOICE-043"
    metric_name = "Fake"
    fail_when = "above"


def test_report_only_is_informational_and_never_poor():
    from impulse_evals.detectors.base import Detection, to_metric

    for flagged in (False, True):
        metric = to_metric(_Fake(), Detection(value=0.99, flagged=flagged, summary="s"), None)
        assert metric.informational is True and metric.label in ("good", "warning") and not metric.skipped
        assert "report only" in metric.reason


def test_threshold_crossing():
    from impulse_evals.detectors.base import Detection, to_metric

    assert to_metric(_Fake(), Detection(value=0.8), 0.7).label == "poor"
    assert to_metric(_Fake(), Detection(value=0.6), 0.7).label == "good"
    assert to_metric(_Fake(), Detection(value=0.9, can_fail=False), 0.7).label == "good"
    below = _Fake()
    below.fail_when = "below"
    assert to_metric(below, Detection(value=10.0), 15.0).label == "poor"
    missing = to_metric(_Fake(), Detection(value=None), 0.7)
    assert missing.skipped and missing.reason.startswith("detector unavailable")
    assert to_metric(_Fake(), Detection(value=float("nan")), 0.7).skipped


# ---------------------------------------------------------------------------------------------
# SNR
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("snr_db", [5.0, 15.0, 25.0])
def test_snr_estimate_tracks_the_true_snr(snr_db):
    from impulse_evals.detectors.snr import estimate_snr_db

    estimate = estimate_snr_db(_speech_with_noise(snr_db), 16000)
    assert abs(estimate - snr_db) < 6.0, estimate


def test_snr_clean_audio_and_unusable_audio():
    from impulse_evals.detectors.base import DetectorUnavailable
    from impulse_evals.detectors.snr import MAX_SNR_DB, estimate_snr_db

    t = np.arange(32000) / 16000
    clean = (0.3 * np.sin(2 * np.pi * 220 * t) * (np.floor(t * 2) % 2 == 0)).astype(np.float32)
    assert estimate_snr_db(clean, 16000) == MAX_SNR_DB
    with pytest.raises(DetectorUnavailable):
        estimate_snr_db(clean[:8000], 16000)                    # under 1 s
    with pytest.raises(DetectorUnavailable):
        estimate_snr_db(np.zeros(32000, dtype=np.float32), 16000)
    with pytest.raises(DetectorUnavailable):
        estimate_snr_db(np.random.default_rng(0).normal(0, 0.1, 32000).astype(np.float32), 16000)


def test_snr_detector_on_a_wav_and_undecodable_audio():
    from impulse_evals.detectors.base import AudioInput, DetectorUnavailable
    from impulse_evals.detectors.snr import SNRDetector

    detection = asyncio.run(SNRDetector().detect(AudioInput(kind="agent", wav=_wav(_speech_with_noise(15.0)))))
    assert 9 < detection.value < 21 and "agent audio" in detection.summary
    with pytest.raises(DetectorUnavailable):
        asyncio.run(SNRDetector().detect(AudioInput(kind="agent", wav=b"not audio at all")))


# ---------------------------------------------------------------------------------------------
# HTTP detector template
# ---------------------------------------------------------------------------------------------


def _detect(config, handler, monkeypatch, key="vendor-key-0123456789"):
    from impulse_evals.detectors.http import HTTPDetector

    if key is None:
        monkeypatch.delenv("MY_DETECTOR_API_KEY", raising=False)
    else:
        monkeypatch.setenv("MY_DETECTOR_API_KEY", key)
    _no_sleep.calls = []
    detector = HTTPDetector(config, transport=httpx.MockTransport(handler), sleep=_no_sleep)
    return asyncio.run(detector.detect(_audio()))


def test_http_detector_success_sends_key_only_in_the_header(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"result": {"score": 0.42, "verdict": "fake"}})

    detection = _detect(_http_config(score_field="result.score", label_field="result.verdict", flag_labels=["FAKE"]), handler, monkeypatch)
    assert detection.value == 0.42 and detection.label == "fake" and detection.flagged
    request = seen[0]
    assert request.headers["authorization"] == "Bearer vendor-key-0123456789"
    assert "vendor-key" not in str(request.url)
    assert request.headers["idempotency-key"]
    assert b'name="file"' in request.content


def test_http_detector_retries_429_with_the_same_idempotency_key(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.headers["idempotency-key"])
        if len(seen) < 3:
            return httpx.Response(429, headers={"Retry-After": "7"}, json={"error": {"code": "rate_limited"}})
        return httpx.Response(200, json={"score": 0.1})

    detection = _detect(_http_config(max_retries=3), handler, monkeypatch)
    assert detection.value == 0.1
    assert len(set(seen)) == 1 and len(seen) == 3
    assert _no_sleep.calls == [7.0, 7.0]


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (lambda r: httpx.Response(429, json={"error": {"code": "rate_limited"}}), "rate_limited after 3 attempts"),
        (lambda r: httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "vendor-key-0123456789 bad"}}), "HTTP 401 invalid_api_key"),
        (lambda r: httpx.Response(200, content=b"{not json"), "not JSON"),
        (lambda r: httpx.Response(200, json={"score": "high"}), "no number"),
        (lambda r: httpx.Response(200, json={"score": True}), "no number"),
        (lambda r: httpx.Response(200, json={"other": 1}), "no number"),
    ],
)
def test_http_detector_problems_are_unavailable(monkeypatch, handler, message):
    from impulse_evals.detectors.base import DetectorUnavailable

    with pytest.raises(DetectorUnavailable) as caught:
        _detect(_http_config(max_retries=2), handler, monkeypatch)
    assert message in str(caught.value)
    assert "vendor-key" not in str(caught.value)


def test_http_detector_timeouts_and_missing_key(monkeypatch):
    from impulse_evals.detectors.base import DetectorUnavailable

    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(DetectorUnavailable, match="timed out after 2 attempts"):
        _detect(_http_config(max_retries=1), timeout, monkeypatch)
    with pytest.raises(DetectorUnavailable, match="MY_DETECTOR_API_KEY is not set"):
        _detect(_http_config(), lambda r: httpx.Response(200, json={"score": 1}), monkeypatch, key=None)


def test_rate_limiter_caps_per_minute_and_concurrency():
    from impulse_evals.detectors.http import RateLimiter

    now = [0.0]
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    async def main():
        limit = RateLimiter(max_per_minute=2, max_concurrent=1, clock=lambda: now[0], sleep=fake_sleep)
        active = [0]
        peak = [0]

        async def one():
            async with limit:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
                await asyncio.sleep(0)
                active[0] -= 1

        await asyncio.gather(*(one() for _ in range(3)))
        return peak[0]

    assert asyncio.run(main()) == 1
    assert sleeps and abs(sum(sleeps) - 60.0) < 0.1   # the third start waited for the minute to roll


# ---------------------------------------------------------------------------------------------
# impulse run
# ---------------------------------------------------------------------------------------------


async def _run(cfg):
    from impulse_evals.runner import run

    return await run(cfg)


def _metric(result, metric_id):
    return next(metric for metric in result.scenario_results[0].metric_results if metric.metric_id == metric_id)


@pytest.mark.asyncio
async def test_no_detectors_means_no_detector_results(impulse_project, llm_router):
    impulse_project.write_config([impulse_project.scenario("s1", max_turns=1)])
    result = await _run(impulse_project.load())
    assert not any(metric.metric_id in ("VOICE-041", "VOICE-043") for metric in result.scenario_results[0].metric_results)


@pytest.mark.asyncio
async def test_text_mode_skips_detectors_without_changing_the_verdict(impulse_project, llm_router):
    from impulse_evals.config import ConfigError

    impulse_project.write_config(
        [impulse_project.scenario("s1", max_turns=1)], detectors=[{"detector": "snr", "threshold": 20}],
    )
    with pytest.raises(ConfigError, match="needs voice mode"):   # a threshold could never have a verdict
        impulse_project.load()
    impulse_project.write_config([impulse_project.scenario("s1", max_turns=1)], detectors=[{"detector": "snr"}])
    result = await _run(impulse_project.load())
    scenario = result.scenario_results[0]
    metric = _metric(result, "VOICE-041")
    assert metric.skipped and "text mode" in metric.reason
    assert scenario.error is None and scenario.passed is True
    assert any("skipped in text mode" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_voice_run_snr_report_only_then_gating(impulse_project, llm_router, mock_voice_server):
    project = impulse_project
    # The agent's speech has pauses (0.3 s on / 0.3 s off), so the noise floor can be measured.
    project.write_agent(AUDIO_AGENT.replace("int(16000 * math.sin(2 * math.pi * 330 * i / rate))",
                                            "int(16000 * math.sin(2 * math.pi * 330 * i / rate)) * (int(i / (0.3 * rate)) % 2)")
                        .replace("seconds=0.8", "seconds=1.8"))
    scenario = project.scenario("voice_snr", max_turns=1, metrics=["UNIV-001"])
    project.write_config([scenario], voice_config=_voice_config(), detectors=[{"detector": "snr", "audio": "agent"}])
    result = await _run(project.load())
    metric = _metric(result, "VOICE-041")
    assert metric.informational and not metric.skipped and metric.raw_value is not None, metric.reason
    assert result.scenario_results[0].passed is True

    project.write_config([scenario], voice_config=_voice_config(), detectors=[{"detector": "snr", "audio": "agent", "threshold": 100}])
    result = await _run(project.load())
    metric = _metric(result, "VOICE-041")
    assert metric.label == "poor" and not metric.informational
    assert result.scenario_results[0].passed is False


@pytest.mark.asyncio
async def test_unavailable_detector_report_only_vs_gating(impulse_project, llm_router, mock_voice_server, monkeypatch):
    """The mocked voice server answers 404 for the detector URL: unavailable. Report-only: a skipped,
    informational result and the scenario still passes. With a threshold: no verdict (error)."""
    from impulse_evals import gate

    monkeypatch.setenv("MY_DETECTOR_API_KEY", "vendor-key-0123456789")
    project = impulse_project
    project.write_agent(AUDIO_AGENT)
    scenario = project.scenario("voice_http", max_turns=1, metrics=["UNIV-001"])
    entry = {"detector": "http", "url": "http://localhost:8000/v1/detect", "api_key_env": "MY_DETECTOR_API_KEY", "max_retries": 0}
    project.write_config([scenario], voice_config=_voice_config(), detectors=[entry])
    result = await _run(project.load())
    metric = _metric(result, "VOICE-043")
    assert metric.skipped and metric.reason.startswith("detector unavailable: HTTP 404")
    assert result.scenario_results[0].passed is True and result.scenario_results[0].error is None

    project.write_config([scenario], voice_config=_voice_config(), detectors=[{**entry, "threshold": 0.5}])
    result = await _run(project.load())
    scenario_result = result.scenario_results[0]
    assert scenario_result.passed is False
    assert "VOICE-043 unavailable" in scenario_result.error
    attempt = gate.classify(scenario_result, "high")
    assert attempt.outcome == gate.INCONCLUSIVE    # never a pass, never a fail
    assert "vendor-key" not in json.dumps(result.model_dump(mode="json"))


@pytest.mark.asyncio
async def test_detectif_detectors_do_not_run_on_run_audio_by_default(impulse_project, llm_router, mock_voice_server):
    project = impulse_project
    project.write_agent(AUDIO_AGENT)
    project.write_config(
        [project.scenario("voice_df", max_turns=1, metrics=["UNIV-001"])], voice_config=_voice_config(),
        detectors=[{"detector": "detectif_deepfake"}, {"detector": "detectif_call_answer"}],
    )
    result = await _run(project.load())
    assert not any(metric.metric_id in ("VOICE-045", "VOICE-047") for metric in result.scenario_results[0].metric_results)
    assert any("synthetic" in warning for warning in result.warnings)
    assert mock_voice_server.requests_to("/deepfake/detect") == []


def test_dry_run_shows_detector_checks_and_audio_minutes(impulse_project, cli):
    impulse_project.write_config(
        [impulse_project.scenario("s1", max_turns=3), impulse_project.scenario("s2", max_turns=3)],
        voice_config=_voice_config(),
        detectors=[
            {"detector": "snr", "audio": "caller"},
            {"detector": "detectif_deepfake"},
            {"detector": "detectif_call_answer", "audio": "recording", "allow_synthetic_audio": True},
            {"detector": "http", "url": "https://x.test/s", "enabled": False},
        ],
    )
    result = cli.invoke("run", impulse_project.config_path, "--dry-run", "--repeat", "2")
    text = cli.text(result)
    assert result.exit_code == 0, text
    assert "VOICE-041 Signal-to-noise ratio (estimate): 4 checks of the caller audio, up to about 1.2 audio minutes (local, no network; report-only)" in text
    assert "VOICE-045 AI-generated speech (Detectif): not run on this run's synthetic audio; 0 checks" in text
    assert "VOICE-047 Who answered (Detectif): 4 checks of the recording audio, up to about 2.4 audio minutes (sent to Detectif" in text
    assert "VOICE-043" not in text


def test_dry_run_without_detectors_prints_no_detector_lines(impulse_project, cli):
    impulse_project.write_config([impulse_project.scenario("s1")])
    result = cli.invoke("run", impulse_project.config_path, "--dry-run")
    assert result.exit_code == 0 and "Detectors" not in result.output


def test_detector_key_names_are_redacted_by_the_run_redactor(impulse_project, monkeypatch):
    from impulse_evals.runner import config_redactor

    monkeypatch.setenv("VENDOR_TOKEN", "abcd-1234-zz")
    impulse_project.write_config(
        [impulse_project.scenario("s1")],
        detectors=[{"detector": "http", "url": "https://x.test/s", "api_key_env": "VENDOR_TOKEN"}],
    )
    redact = config_redactor(impulse_project.load(), None)
    assert redact("key abcd-1234-zz") == "key [REDACTED]"
