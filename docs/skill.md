<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# Claude skill

This page shows how to give Claude Code, Codex or the Claude apps the Impulse Evals skill, so a coding agent can set up, run and read Impulse the same way you would by hand.

## Quick version

- **What it is.** An agent skill in `skills/impulse-evals/`. Its `SKILL.md` holds the quickstart, every `config.yaml` key, the adapters, the voice providers, production datasets, every metric ID and compliance rule, the command line with its exit codes, and the most common errors. `references/documentation.md` holds these docs as one file, which the agent opens only when a question needs a detail. There is no MCP server: the integration is the skill plus the `impulse` command line.
- **The one command**, for Claude Code and Codex at once (needs Node.js 22.20 or newer):

  ```bash
  npx skills add Impulse-Eval/impulse-eval --skill impulse-evals -a claude-code -a codex
  ```

- **What success looks like.** The folder `impulse-evals/` with its `SKILL.md` appears in `.claude/skills/` (Claude Code) and `.agents/skills/` (Codex) of your project. Start a new session and ask "what does UNIV-025 check?". The agent answers with the code-checked `expected_tool_calls` and `forbidden_tool_calls` (not verified: the `skills` command was not run in this build).

## Details

Terms used below: TTS is text-to-speech, STT is speech-to-text, and SNR is signal-to-noise ratio.

### What is inside

| file | what it holds |
|---|---|
| `skills/impulse-evals/SKILL.md` | about 320 lines: when the agent should use the skill, how to help (doctor, then dry run, then run), the quickstart, models and keys (Hugging Face included), every `config.yaml` key and scenario field, the adapters with a custom adapter skeleton, voice providers, noise simulation (experimental), every metric ID, every compliance rule with its severity, every top-level command, `--fail-on` and exit codes 0 to 3, CI and pytest, production datasets, the API server, detectors, the most common errors, and the known limitations. A test (`tests/test_skill_commands.py`) checks that it names every top-level command of the CLI |
| `skills/impulse-evals/references/documentation.md` | every page of `docs/` in one file, in the order of [Documentation home](index.md). Claude searches it by heading, for example "UNIV-025 rules" or "The exact JSON" |
| `scripts/build_skill_reference.py` | rebuilds `references/documentation.md` from `docs/` |

The folder name `impulse-evals` must match the `name:` line of `SKILL.md`. An upload fails when they differ.

### Install it

**Claude Code and Codex, with one command.** The [`skills`](https://github.com/vercel-labs/skills) command line (Node.js 22.20 or newer) finds `skills/impulse-evals/SKILL.md` in this repository by itself:

```bash
# this project only: .claude/skills/ (Claude Code) and .agents/skills/ (Codex)
npx skills add Impulse-Eval/impulse-eval --skill impulse-evals -a claude-code -a codex

# every project on this machine: ~/.claude/skills/ and ~/.agents/skills/
npx skills add Impulse-Eval/impulse-eval --skill impulse-evals -a claude-code -a codex -g

# see what the repository offers, install nothing
npx skills add Impulse-Eval/impulse-eval --list
```

- `-y` skips the questions (for scripts). Pin a release with `Impulse-Eval/impulse-eval@v0.2.0` once one is tagged.
- By default the command links each agent's folder to one copy; `--copy` makes independent copies.
- Not verified: these commands follow the `skills` documentation of December 2026 and were not run in this build.

**Claude Code and Codex, without Node.js.** Copy the folder from a clone:

```bash
# Claude Code: this project, or every project (~/.claude/skills/)
mkdir -p .claude/skills && cp -r skills/impulse-evals .claude/skills/
cp -r skills/impulse-evals ~/.claude/skills/

# Codex: this project, or every project (~/.agents/skills/)
mkdir -p .agents/skills && cp -r skills/impulse-evals .agents/skills/
mkdir -p ~/.agents/skills && cp -r skills/impulse-evals ~/.agents/skills/
```

```powershell
# Claude Code, this project
New-Item -ItemType Directory -Force .claude\skills | Out-Null; Copy-Item -Recurse skills\impulse-evals .claude\skills\
# Codex, this project
New-Item -ItemType Directory -Force .agents\skills | Out-Null; Copy-Item -Recurse skills\impulse-evals .agents\skills\
```

Codex reads skills from `.agents/skills/` in the repository (from the current folder up to the repository root) and from `~/.agents/skills/`, as [OpenAI's Codex docs](https://developers.openai.com/codex/skills.md) describe in December 2026. Older Codex setups used `~/.codex/skills/`; copy the folder there too if your Codex version does not find it. Start a new session afterwards.

**Claude apps (web, desktop).** Skills need code execution:

1. Turn on code execution: Settings > Capabilities (Free, Pro and Max plans). On Team and Enterprise plans, an owner enables it with skills in the organization settings.
2. Package the skill, from the root of a clone: `cd skills && zip -r ../impulse-evals-skill.zip impulse-evals` (PowerShell: `Compress-Archive skills\impulse-evals impulse-evals-skill.zip`). The zip holds the folder `impulse-evals/` with `SKILL.md` directly in it.
3. Open Customize > Skills, click "+", then "Create skill", then "Upload a skill", and choose `impulse-evals-skill.zip`.
4. Check that the skill's toggle is on.

These steps follow Claude's help center in November 2026; menu names can change.

Skills enabled in the Claude apps also load in Claude Code when you sign in with the same account.

**Any other assistant.** Paste the contents of `SKILL.md` at the start of the conversation. It reads as plain Markdown.

Success: the skill is listed and switched on. A question such as "set up Impulse for my Pipecat bot" gets the eval-mode config, the `-t eval` start command and the `impulse doctor` check, without you pasting any docs (not verified).

### When Claude uses it

Claude reads the skill's `description` and opens the skill when a conversation mentions any of:

- Impulse, `impulse-evals` or PULSE;
- `impulse run`, `impulse doctor`, `impulse dataset` or another `impulse` command;
- a `config.yaml` with `agent`, `judge`, `simulator`, `scenarios` or `datasets` blocks;
- turning real production calls into tests;
- a metric ID such as UNIV-023 or VOICE-009, or a rule such as `dpdp.consent_before_pii` or `rbi_kyc.no_credential_request`;
- testing or regression-gating a voice agent with a simulated caller and an LLM judge.

If Claude does not pick it up, name it: "Use the impulse-evals skill to ...".

### Good first questions

- "Write a `config.yaml` that tests my clinic booking agent in English and Hindi, and catches double bookings."
- "My LiveKit agent never joins the room. Here is the `impulse doctor` output."
- "Which metrics and compliance rules should I use for an outbound loan reminder bot in India?"
- "Add a clean and a noisy run of my scenarios, and compare them."
- "Set up a GitHub Actions job that blocks the merge when a high-severity check newly fails."
- "Explain this failed scenario from my report." (paste the scenario's rows)
- "Import last week's failed calls from `calls.jsonl` and turn them into tests."
- "Why did `impulse run` exit 3 in CI?"

### What the skill tells Claude to do

- Suggest the safe order: `impulse doctor CONFIG`, fix every `FAIL` row, then `impulse run CONFIG --dry-run`, then `impulse run CONFIG`.
- Write complete YAML with only real keys, metric IDs, rule IDs and flags; `config.yaml` rejects anything else.
- Say what is not verified, for example the free path with Ollama models, LiveKit Cloud, and noise simulation against a live agent.
- Say that a compliance result is a technical signal only, not legal certification.
- Never ask for, print or paste a key value; never pass `--no-redact` or `--allow-no-token` unless you ask for exactly that.
- Report exit code 3, "needs review", "diverged" and "detector unavailable" as what they are, never as a pass or a fail.

### Keep the skill in sync with the docs

The skill is a summary of these pages, so it goes stale when they change.

1. **When a page in `docs/` changes**, rebuild the reference file:

   ```bash
   python scripts/build_skill_reference.py
   ```

   Success: it prints `Wrote skills/impulse-evals/references/documentation.md` and the number of pages, and exits 0.
2. **When a default, a key, a flag, a metric, a rule or an error message changes**, update the matching line of `SKILL.md` too. For example, the default of `impulse run --fail-on` (`high`), the `--fail-on` levels, and the noise keys are written out there.
3. **When a command is added**, mention it in `SKILL.md` as `impulse <command>`; `tests/test_skill_commands.py` fails until you do.
4. **Install again.** `npx skills add` again, copy the folder again, or package and upload again: the Claude apps keep the uploaded version until you upload a new one.

### Licence

The skill folder and the script are under the Apache License 2.0, like the rest of Impulse ([Contributing](contributing.md#licensing-of-contributions)). `SKILL.md` starts with the YAML block Claude needs, so its SPDX header comes right after that block.

## Next steps

- [Getting started](getting-started.md): run Impulse yourself in a few minutes.
- [Writing scenarios](writing-scenarios.md): what to ask Claude to write for you.
- [CI integration](ci-integration.md): gate merges on the results.
- [Contributing](contributing.md): send a fix to the skill or the docs.

---

<!-- docs-nav -->
[← Previous: Roadmap](../ROADMAP.md) | [Docs home](index.md)
