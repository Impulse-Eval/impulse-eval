# Track S: shared-file text (Step 7, easier setup)

Ready-to-paste text for the shared files Track S may not edit. New files written by Track S:
`docs/quickstart-5-minutes.md`, `examples/quickstart/` (agent, system prompt, config),
`impulse_evals/doctor_checks.py`, `RELEASE-CHECKLIST.md` (repo root, left out of the sdist).

Shared files touched (small, grouped, additive): `impulse_evals/cli.py` (`doctor_command`: one import,
the setup rows, the fix lines; the LiveKit "livekit connection" INFO text now says the room join is not
checked, since a new "livekit server" row checks the server), `pyproject.toml` (classifiers, keywords,
`[project.urls]`, sdist excludes), `.gitignore` (`.venv*/`), `tests/test_packaging.py` (new tests).

## CHANGELOG

Under `## Unreleased` in `docs/changelog.md`:

```markdown
### Added
- **The 5-minute example** (`examples/quickstart/`, [docs/quickstart-5-minutes.md](quickstart-5-minutes.md)): a rule-based restaurant phone agent (no model, no network) with two short text scenarios. `--dry-run` needs no model; a real run needs one model for the caller and the judge (hosted with a key, or Ollama). `QUICKSTART_BUG=1` plants a bug (a booking confirmed without the tool call) that the deterministic tool-call check catches.
- **`impulse doctor` says how to fix each problem**: after the summary, a "How to fix:" list gives a plain-language fix for every FAIL row (missing key with the PowerShell and bash commands, unknown model string, refused key, rate limit, unreachable model server or Ollama, missing extra, missing PyTorch, audio conversion, agent not running, bad dataset file, ...). Rows with the same fix share one line. The table rows themselves are unchanged.
- New `impulse doctor` rows: keys that are set but cannot work as pasted (quotes, a line break, a placeholder; FAIL, or INFO when it still works: the model ping passed with it, or the HTTP / Realtime adapter strips it; the value is never shown), every `datasets:` file checked with the dataset validator (FAIL when unreadable or no call is valid; INFO with the first problems by line number and field, never values), audio conversion tools in voice mode (pydub, `audioop-lts` on Python 3.13+, ffmpeg; INFO only), a TCP check of the LiveKit server in `agent.livekit.url` (no room is joined), the `realtime` extra (websockets >= 13), and an INFO row on a Python newer than the tested versions. No new paid call.
- PyPI metadata: project URLs (homepage, docs, source, issues, changelog), more classifiers (`Framework :: Pytest`, `Operating System :: OS Independent`, topics) and keywords. The sdist leaves out the build's planning files, `RELEASE-CHECKLIST.md`, local virtual environments and build output. `RELEASE-CHECKLIST.md` lists the exact build, check, TestPyPI and PyPI commands (nothing is uploaded by the project).

### Changed
- `impulse doctor` on `adapter: livekit`: the "livekit connection" row now reads "the agent joining a room is not checked by impulse doctor"; the new "livekit server" row checks that the server answers.
```

## ROADMAP

Move to done: "5-minute example", "PyPI-ready packaging" (if listed). Add or keep as planned:

```markdown
- **First PyPI release.** The package builds cleanly and passes `twine check --strict`; the upload is the maintainer's step (RELEASE-CHECKLIST.md). Until then, install from GitHub.
- **A real-model timing of the 5-minute example.** Verified with the dry run and with mocked models only; the time with a hosted model and with Ollama on a laptop CPU is still to be measured and written into docs/verified-setups.md.
- **`impulse doctor --json`** (machine-readable rows and fixes for CI and the Claude skill): planned.
```

## README

Fresh-venv walkthrough of the current README (2026-12-20, Windows 11, Python 3.12, local clone, details in
PROGRESS-s.md) found these problems. Ready-to-paste fixes:

1. **The quick start installs without a virtual environment.** `pip install -e .` straight after `cd` installs into the system Python; on Debian/Ubuntu and Homebrew Python it stops with `error: externally-managed-environment` (PEP 668). On Windows, `python` can be the Microsoft Store alias, which opens the Store instead of running. Replace the code block under "60-second quickstart (no API key needed)" with:

````markdown
```bash
git clone https://github.com/Impulse-Eval/impulse-eval
cd impulse-eval
python -m venv .venv                  # Windows: py -m venv .venv
source .venv/bin/activate             # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e .
impulse run examples/config.yaml --dry-run
```

On Windows, if `python` opens the Microsoft Store, install Python from python.org and use `py`. If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope Process Bypass` first (this terminal only).
````

1b. **"60-second" is the run, not the install.** In the walkthrough `pip install -e .` into a new virtual environment took 454 s (LiteLLM and its dependencies, on an 8 GB laptop that was busy); the dry run itself took a few seconds. Suggested heading and first line:

```markdown
## Quickstart (no API key needed)

Requires Python 3.11 or newer. The install takes a few minutes (LiteLLM and its dependencies); the dry run then takes seconds.
```

2. **Point new users at the 5-minute example** (a real run with a judge, not only the dry run). After the "What success looks like" paragraph:

```markdown
**Next: [the 5-minute example](docs/quickstart-5-minutes.md).** A small restaurant agent, two scenarios, a real simulated caller and judge: one model (hosted with your key, or Ollama) and about five minutes. It also shows Impulse catching a planted bug.
```

3. **"Your first real run": doctor now prints fixes.** Replace the comment on the doctor line with:

```markdown
impulse doctor examples/config.yaml   # exits 2 until no row says FAIL; "How to fix:" says what to do
```

4. **The extras list is out of date** (Tracks B and C added extras). Replace the sentence under "Install extras" with:

```markdown
The extras are `local`, `light`, `voice`, `livekit`, `pipecat`, `realtime`, `hf-local` and `dev`; what each adds is in [Getting started](docs/getting-started.md#optional-extras). Package `impulse-evals`, command `impulse`, import package `impulse_evals` (formerly PULSE).
```

(Getting started's "Optional extras" table needs `realtime` and `hf-local` rows too, if Track B did not add them: `realtime`: websockets >= 13 for `adapter: realtime`; `hf-local`: transformers, soundfile, huggingface_hub for the local Hugging Face voice route.)

5. **Relative links break on PyPI.** PyPI shows README.md as the project page and does not resolve relative links (`docs/...`, `ROADMAP.md`, `CONTRIBUTING.md`, `LICENSE`, ...). Before the first upload, make every relative link absolute: replace `](docs/` with `](https://github.com/Impulse-Eval/impulse-eval/blob/main/docs/`, and `](ROADMAP.md)`, `](CONTRIBUTING.md)`, `](CONTRIBUTORS.md)`, `](SECURITY.md)`, `](CODE_OF_CONDUCT.md)`, `](LICENSE)`, `](NOTICE)`, `](LICENSING.md)` with `](https://github.com/Impulse-Eval/impulse-eval/blob/main/<same file>)`. GitHub renders absolute links the same way. If tests/test_docs_examples.py checks README links as relative files, it needs the matching change (or keep relative links and accept broken ones on PyPI). Also: the `> [!TIP]` block renders as a plain quote on PyPI (harmless).

6. Optional: in "Documentation", add `- [The 5-minute example](docs/quickstart-5-minutes.md): a real run in five minutes, and a planted bug to catch`.

## docs index

Add to the navigation of `docs/index.md`, right after "Getting started":

```markdown
- [The 5-minute example](quickstart-5-minutes.md): a complete run (simulated caller and judge) against a small example agent, plus a planted bug to catch.
```

Nav footer wiring (if the `<!-- docs-nav -->` footers are kept): put `quickstart-5-minutes.md` between `getting-started.md` and the page that follows it. The new page has no footer yet. Add it to `DOC_PAGES` in `tests/test_docs_examples.py` once the README links it.

One line for `docs/getting-started.md`, at the end of "2. Make a dry run":

```markdown
Want a real run with a judge in five minutes before setting up your own agent? See [The 5-minute example](quickstart-5-minutes.md).
```

## CLI reference

For `docs/cli.md`, section `impulse doctor`:

```markdown
After the table and the summary line, `impulse doctor` prints "How to fix:" (when a row failed) or "Suggestions:" (when only INFO rows have advice), one line per fix: `- <check>[, <check>...]: <what to do>`. The table rows stay one line each.

Rows added in this release:

| row | status | what it checks |
|---|---|---|
| `key <NAME>` | FAIL / INFO | a key that is set but wrapped in quotes, has a line break or space inside, or is a placeholder (FAIL; INFO when it still works: every model using it passed its ping, or the HTTP / Realtime adapter strips it); spaces at either end (INFO). The value is never shown. |
| `dataset <name>` | PASS / FAIL / INFO | each `datasets:` file read with the dataset validator: the number of valid calls; FAIL when it cannot be read or holds no valid call; INFO with the first problems (line numbers and field names) when records are skipped. |
| `audio conversion` | PASS / INFO | voice mode: pydub, `audioop-lts` (Python 3.13+) and ffmpeg, needed only for MP3 / OGG / FLAC audio. Never FAIL. |
| `livekit server` | PASS / FAIL | `adapter: livekit`: a TCP connect to the host and port of `agent.livekit.url` (no room is joined). |
| `realtime extra` | PASS / FAIL | `adapter: realtime`: websockets 13 or newer. |
| `python version` | INFO | Python newer than the tested versions (3.11 to 3.14). |

In the same section, the LiveKit sentence that says the connection itself is not checked becomes: "For `adapter: livekit`, `impulse doctor` checks that the LiveKit server answers (a TCP connect to `agent.livekit.url`); the agent joining a room is not checked."

`impulse doctor` makes no paid call beyond the existing 5-token model pings (and the voice provider round trip for HTTP voice providers).
```

## configuration

No new configuration keys.

## metrics

No new metric IDs.

## FAQ

```markdown
### What is the fastest way to see Impulse work?
`impulse run examples/config.yaml --dry-run` (no model, no key) proves the install. For a real run with a simulated caller and a judge, follow [the 5-minute example](quickstart-5-minutes.md): one model, hosted or Ollama, and two short scenarios.

### impulse doctor shows FAIL. What now?
Read the "How to fix:" lines under the summary: each failed row has a plain-language fix (the command to set a missing key in PowerShell and bash, the extra to install, the server to start). Run `impulse doctor` again until it ends with "All checks passed."
```

## SKILL.md

Add to `skills/impulse-evals/SKILL.md` (setup section):

```markdown
- `impulse doctor <config>` lists PASS / FAIL / INFO rows, then "How to fix:" with one plain-language fix per failed row. Apply the fixes in order and run it again; never print or ask the user to paste a key value into the chat (doctor never shows them either).
- New users: `impulse run examples/quickstart/config.yaml --dry-run` (no model), then the same without `--dry-run` once `IMPULSE_MODEL_PRIMARY`, `IMPULSE_MODEL_FAST`, `IMPULSE_MODEL_SIMULATOR` (and the provider key) are set. `QUICKSTART_BUG=1` makes the booking scenario fail on purpose (UNIV-025).
- Datasets in config.yaml: a `dataset <name>` FAIL row means the file is missing, unreadable or has no valid call; fix the file or `datasets[].path` / `format` before `impulse run`.
```

## Needs from other tracks

- **Track D (`impulse serve`, detectors):** no doctor rows were added for them (per the lead). Suggested, in `impulse_evals/doctor_checks.py` style (a function returning `(status, check, detail)` rows, called from `setup_rows`, plus a branch in `fix_for`): `server extra` (FAIL when `impulse-evals[server]` is missing and the config or command uses the server), the bearer-token variable set when binding to a non-loopback host, and for each enabled detector: its extra, its key variable (`DETECTIF_API_KEY`, via `key_shape_problem` too), and the audio-leaves-the-machine notice as INFO. `fix_for` falls back to a generic fix for unknown rows, so new rows never print without one.
- **Track A:** used `impulse_evals.datasets.formats.validate_dataset_file` as documented; no change needed. Note: its error texts say "pass --format jsonl or csv" (CLI wording); the doctor's fix line tells config users to set `datasets[].format` instead.
- **Lead / merge:** `tests/test_packaging.py` got new tests appended (no existing test changed). `pyproject.toml` changes are grouped under "Track S" comments.

## Questions for the user

- **Authors / maintainers in the package metadata.** `pyproject.toml` has no `authors` / `maintainers`; PyPI shows none. Add a name or organisation (and a contact address) if you want one; Track S did not add personal details.
- **README links on PyPI.** Switch README links to absolute GitHub URLs before the first upload (README fix 5), or keep relative links (fine on GitHub, broken on PyPI)?
- **The 5-minute example has not been timed with a real model** (no key and no Ollama on the build machine). Please run it once with your usual hosted model and add a row to docs/verified-setups.md.