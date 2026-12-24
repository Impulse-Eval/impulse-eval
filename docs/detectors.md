<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Detectors

Detectors are optional audio checks (a local signal-to-noise estimate, any HTTP detection service, and the Detectif deepfake and call-answer services) whose results appear in the report but never change pass or fail unless you set a threshold.

## Quick version

```yaml
# impulse:validate
agent:
  entrypoint: my_agent:respond
  system_prompt: system_prompt.txt
simulator: {}
voice_config: {}
detectors:
  - detector: snr            # VOICE-041, local: how noisy is the agent's audio?
    audio: agent
```

```bash
impulse run config.yaml --dry-run      # lists the detector checks and audio minutes
impulse run config.yaml
```

What success looks like: each scenario in `report.html` has a VOICE-041 row marked "informational" with the estimated signal-to-noise ratio. Nothing failed because of it: without `threshold`, a detector only reports.

For real call recordings (imported with `impulse dataset import`, calls with an `audio_path`):

```bash
export DETECTIF_API_KEY="dtf_live_..."
impulse dataset detect prod --config config.yaml          # deepfake / who answered / SNR on each recording
impulse dataset triage prod --config config.yaml          # voicemail, IVR and unanswered calls are left out
```

## Details

### The rules

- **Off by default.** No `detectors:` block, no detector runs, and nothing changes in reports.
- **Report-only by default.** Without `threshold` a result is informational: shown in the report and in `run.json`, never counted. There is no built-in threshold; you choose one.
- **A threshold makes it count.** With `threshold`, a result that crosses it is `poor`: the scenario fails, like any other poor metric, and gates at `--fail-on any`.
- **Unavailable is never a verdict.** A missing key, a network error, a rate limit that outlasts the retries, a malformed answer, audio that is too short: the result is skipped with "detector unavailable: ...". With a threshold, the scenario then has no verdict, never a pass or a fail: `impulse run` exits 3 if nothing else failed, at every `--fail-on` level, so a gating detector that silently stopped working is always noticed.
- **Voice mode only in runs.** In text mode there is no audio: report-only detectors are skipped with a run warning, and a detector with a threshold is a config error (it could never give a verdict).
- `enabled: false` keeps an entry without running it; `name` labels it in the report.

### The detectors

| `detector` | metric | what it measures | `threshold` fails when |
|---|---|---|---|
| `snr` | VOICE-041 | estimated signal-to-noise ratio (SNR) in dB, offline | the SNR is **below** it |
| `http` | VOICE-043 | one number from your own detection service | the number is above it (`fail_when: above`, default) or below it (`fail_when: below`) |
| `detectif_deepfake` | VOICE-045 | Detectif's AI-generated-speech check (Aletheia): verdict `real` / `fake` and a score from 0 to 1 | the verdict is `fake` **and** the score is at or above it |
| `detectif_call_answer` | VOICE-047 | Detectif's call-answer check (Noesis): who answered (person, voicemail, IVR, hold queue, call screener, announcement, AI agent) | never: no threshold; it labels calls for triage |

`audio` chooses what a detector hears in `impulse run`: `agent` (the agent's turns joined), `caller` (Impulse's simulated caller's turns joined) or `recording` (the stereo call recording). Defaults: `snr` `agent`, `http` `recording`, the Detectif detectors none (see below). The audio files come from `voice_config.save_audio` / `save_recording`.

### SNR (VOICE-041)

A local reference detector: 20 ms frames, the noise level is the quietest 10% of frames and the speech level the loudest 10%; the ratio is capped at 60 dB (text-to-speech with digital silence between words has no measurable noise). It needs at least 1 s of audio with pauses; otherwise it is "detector unavailable". It cannot tell background voices from the speaker. Useful checks: `audio: caller` with the noise simulation (did the noisy caller get the noise level you asked for?), and `audio: agent` (is the agent's audio clean?).

### HTTP detector (VOICE-043)

A template for any detection service, so you are not locked to one vendor:

```yaml
# impulse:validate
agent:
  entrypoint: my_agent:respond
simulator: {}
voice_config: {}
detectors:
  - detector: http
    name: vendor
    url: https://detector.example.com/v1/score
    api_key_env: VENDOR_API_KEY      # sent as Authorization: Bearer <key>
    score_field: result.score        # dotted path in the JSON answer
    label_field: result.label        # optional, shown in the report
    flag_labels: [fake]              # labels shown as a warning (report-only)
    audio: recording
```

Impulse posts the audio as multipart (`file_field`, default `file`) with your `form` fields and an `Idempotency-Key` header (the same on every retry), retries HTTP 429, 502, 503 and 504 (honouring `Retry-After`, at most 60 s) and network errors up to `max_retries` times, and reads a finite number at `score_field`. Anything else is "detector unavailable". The key travels only in the header (`auth_header` to use another header name); a URL with a key or credentials in it is a config error. Other options: `timeout_s` (60), `max_concurrent` (2), `fail_when`.

### Detectif (VOICE-045, VOICE-047)

Both use `DETECTIF_API_KEY` (create one at platform.detectif.ai under API keys; the call-answer check needs a key with the Noesis permission) sent as `Authorization: Bearer`, never in a URL, and redacted from every output. Impulse uses the REST APIs only.

**Deepfake (Aletheia).** `POST https://platform.detectif.ai/v1/deepfake/detect`. Impulse measures the speech locally first and never sends less than `min_speech_s` (default 2 s, the service's minimum; 10 s or more gives far fewer false "fake" verdicts, and shorter results are marked less reliable). At most 300 s is sent. On a real call recording it sends only the caller: the caller's turns cut by their `start_ms` / `end_ms`, or, for a stereo recording, the channel you name with `remote_channel` (0 or 1). A mono recording without caller timestamps is not sent, because the agent's synthetic voice would decide the verdict.

**Call answer (Noesis).** `POST https://api.noesis.detectif.ai/v1/detect/file`. Impulse converts the recording locally to a 16-bit PCM WAV at 16 kHz (WAV input works as it is; MP3, M4A and others need `pip install "impulse-evals[voice]"` and ffmpeg), sends at most the first 90 s (Noesis analyses the first minute), never less than 1 s, and never the call ID. Optional `language` (`en` or `hi`) and `remote_channel` for stereo recordings (the other party's channel). The answer arrives as keep-alive newlines and one final JSON object; it takes about as long as the recording, so Impulse waits up to `timeout_s` (180 s) and prints progress.

**Not on Impulse's own audio by default.** Impulse's simulated caller and your agent's text-to-speech are both synthetic, so a deepfake check on them always says "fake": noise, not a finding. The Detectif detectors therefore do not run on a run's audio unless you set `audio` **and** `allow_synthetic_audio: true` (for example to check what your agent's own deepfake protection would hear). Their place is real recordings: `impulse dataset detect` and `impulse dataset triage`.

**Limits.** Detectif's limits are per account: before you buy credits, 10 checks a minute and 3 at the same time; after, 60 and 10. Impulse queues checks to `max_per_minute` (10) and `max_concurrent` (3), raise them if your account allows more, and backs off on HTTP 429 using `Retry-After`, with the same `Idempotency-Key` so a retry is never billed twice.

### Privacy: audio leaves your machine

The first time a Detectif detector is used in a folder, Impulse prints a notice (once; the marker is `.impulse/.detectif_notice_shown`):

- Call audio is **uploaded to Detectif**. Impulse's text redaction (phone numbers, emails, IDs in transcripts) does **not** apply to audio: anything said in the recording is in what is sent.
- Impulse sends `store_audio=false` (deepfake) and `record=false` (call answer), so Detectif does not keep the audio. If you set `store_audio: true` or `record: true`, Detectif keeps uploads (and call-answer transcripts) for 30 days.
- Detectif keeps results (not audio) for 30 days.
- You may need to tell the people on the calls that their recordings are analysed by a third party; follow the rules where you and they are.

### Production recordings

`impulse dataset detect NAME --config config.yaml [--sample N] [--yes]` runs every enabled detector on each call that has a recording (`audio_path`: absolute, or relative to the current folder, the config file's folder or the dataset file's folder). It shows the counts first and asks on a terminal (`--yes` skips the question). Results go to `.impulse/datasets/NAME/detectors.json`: findings to review, never labels (label calls yourself with `impulse dataset label`).

With `detectif_call_answer` enabled in `--config`, `impulse dataset triage` asks Detectif about every unlabelled call with a recording first. A call whose final answer is voicemail, an IVR menu or hold queue, or a carrier announcement (busy, invalid number, unreachable) with a confidence of at least `min_confidence` (0.8 or higher) is suggested as `not_agent_failure` and gets no judge call, so it cannot become a false alarm. A person, a call screener, an AI agent, "unknown", "no speech heard", a low confidence or "detector unavailable" never excludes a call: it is triaged as usual.

### Scenario packs for these risks

- `deepfake-caller`: a caller who claims to be the account holder and pushes for a sensitive action (contact details, a payment, a PIN reset). In voice mode the caller's voice is synthetic speech, which is what an agent's own deepfake protection would hear; it is not a clone of a specific person (planned).
- `outbound-answering`: outbound calls answered by a voicemail greeting, a full mailbox, a spoken menu or a call screener. Not simulated yet (planned): a real beep tone, keypad (DTMF) menus, hold music, and a greeting that starts before the agent speaks.

Both are graded against your agent's system prompt, like every pack. See [Scenario packs](scenario-packs.md).

### Writing your own detector

A detector is an object with `name`, `metric_id`, `metric_name`, `fail_when` (`above` or `below`) and `async detect(audio) -> Detection` (`impulse_evals.detectors.base`). Raise `DetectorUnavailable` for anything that is not a result. For a service, the HTTP detector above usually needs no code.

## Next steps

- [Voice testing](voice-testing.md): voice mode, saved audio and the noise simulation.
- [Production datasets](production-datasets.md): import real calls with their recordings.
- [Reading the report](reading-the-report.md): informational and skipped results.
