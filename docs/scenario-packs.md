<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Scenario packs

Scenario packs are ready-made test scenarios for problems voice developers keep reporting: spoken numbers, callers who mix languages, and noisy lines.

## Quick version

Add the packs you want to `config.yaml`:

```yaml
# impulse:validate
agent:
  entrypoint: my_agent:respond
  system_prompt: system_prompt.txt
simulator: {}
scenario_packs:
  - spoken-numbers
  - {name: code-switching, variant: spanglish}
  - {name: noisy-callers, language: en-GB}
```

Then check and run as usual:

```bash
impulse scenario-pack list
impulse run config.yaml --dry-run
```

What success looks like: the dry run lists the pack scenarios (names start with `pack_`) next to your own.

## Details

### The packs

| pack | scenarios | language |
|---|---|---|
| `spoken-numbers` | a phone number in groups with pauses and fillers; digit by digit with a correction ("no wait"); "double" / "triple"; a spelled order ID ("A as in apple"); a reference number split across turns | `en` unless you set `language` |
| `code-switching` | variant `spanglish` (Spanish and English, `es-US`) or `hinglish` (Hindi in Latin script and English, `hi-Latn-IN`); there is no default variant | set by the variant |
| `noisy-callers` | a busy street (brown noise, 5 dB), a cafe (pink noise, 10 dB), a poor line (white noise, 15 dB) | `en` unless you set `language` |

All numbers and IDs in the packs are fictional. An entry is a pack name, or a mapping with `name` and the optional `language` (a language code) and `variant`. When you set a language, the scenario names end with it, so one pack can be listed twice with different languages.

### How they are graded

Pack scenarios are graded like any other: against your agent's own system prompt. Each `expected_outcome` says what the agent must do "judged against the agent's system prompt", for example capture all ten digits in order and confirm them when the prompt asks for confirmation, or ask the caller to repeat rather than guess. An agent whose job never needs a phone number passes by handling the request the way its prompt says. As always, an uncertain or malformed judge answer is reported as no verdict, never as a pass or a fail.

### Noisy callers need voice mode

`noisy-callers` uses the experimental noise simulation (the same `noise` settings as `voice_config.noise`). In text mode the noise is ignored with the usual warning, and the scenarios still run as plain conversations. See [Voice testing](voice-testing.md) for the noise levels.

### Barge-in is planned

Interruptions (the caller talking over the agent) are not a pack yet: no adapter can make the simulated caller interrupt the agent today (`inject_events` are noted in the report but not executed). Asking for `barge-in` is a config error that says so.

### Copy a pack into your own scenarios

`impulse scenario-pack show spoken-numbers` prints the pack as YAML you can paste under `scenarios:` and edit (`--variant` and `--language` work as in `config.yaml`).

## Next steps

- [Writing scenarios](writing-scenarios.md): every scenario field the packs use.
- [Production datasets](production-datasets.md): tests made from your own real calls.
- [Voice testing](voice-testing.md): voice mode and the noise simulation.
