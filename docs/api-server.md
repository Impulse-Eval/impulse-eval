<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 VITAF Technologies -->
# API server

`impulse serve` runs a small self-hosted HTTP API (application programming interface) so another service, such as your voice agent platform, can start Impulse runs, read their reports and upload production calls.

## Quick version

```bash
pip install "impulse-evals[server]"
export IMPULSE_SERVER_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
cd my-agent-project            # the folder with config.yaml
impulse serve                  # http://127.0.0.1:8787, OpenAPI docs at /docs
```

From another terminal:

```bash
curl -s -X POST http://127.0.0.1:8787/runs \
  -H "Authorization: Bearer $IMPULSE_SERVER_TOKEN" -H "Content-Type: application/json" \
  -d '{"config": "config.yaml"}'
# {"id": "5f0c...", "status": "queued", ...}

curl -s http://127.0.0.1:8787/runs/5f0c... -H "Authorization: Bearer $IMPULSE_SERVER_TOKEN"
# {"status": "passed", "exit_code": 0, "run_id": "20261220T120000Z-a3f9c2", "summary": {...}, ...}

curl -s "http://127.0.0.1:8787/runs/5f0c.../report?format=html" \
  -H "Authorization: Bearer $IMPULSE_SERVER_TOKEN" -o report.html
```

What success looks like: the run moves from `queued` to `running` to a final status, and the report is the same `report.html` that `impulse run` writes. On Windows PowerShell, set the token with `$env:IMPULSE_SERVER_TOKEN = "..."` and use `curl.exe`.

## Details

### What it is (and is not)

- **Self-hosted and single-tenant.** One server serves one team and one project folder. There are no users, accounts or tenants; whoever holds the token can do everything. There is no hosted Impulse service.
- **The same code path as `impulse run`.** Every run is `python -m impulse_evals run <config> --reporter all` started in the server folder, so configs, `.impulse/config.toml`, keys, datasets, run folders (`.impulse/runs/<run_id>/`) and exit codes are exactly those of the command line. Runs wait in a queue and at most `--max-concurrent-runs` (default 1) run at the same time.

### Starting the server

| option | default | meaning |
|---|---|---|
| `--host` | `127.0.0.1` | address to listen on (this machine only by default) |
| `--port` | `8787` | port; `0` picks any free port |
| `--root` | `.` | the project folder: configs are read from it, runs and datasets go to its `.impulse/` |
| `--max-concurrent-runs` | `1` | runs at the same time (each calls your agent and your model providers) |
| `--max-upload-mb` | `50` | largest dataset upload; other request bodies are limited to 64 KB |
| `--run-timeout` | `3600` | seconds before a run is stopped (status `error`) |
| `--allow-no-token` | off | listen on a non-loopback address without a token (unsafe) |

### Authentication

Set `IMPULSE_SERVER_TOKEN` to a long random value (16 characters at least; 32 or more is better). Every endpoint except `GET /health` and the API docs (`/docs`, `/openapi.json`) then needs `Authorization: Bearer <token>`. The token is never accepted in a URL and never appears in responses or logs.

- On `127.0.0.1` without a token, the server starts with a note: any program on this machine can call it. Web pages cannot: a loopback server answers only requests whose `Host` is `127.0.0.1`, `localhost` or `[::1]` (against DNS rebinding), and without a token it refuses any request that a browser marks as coming from another site (`Origin`).
- On any other address without a token, the server **refuses to start**, unless you pass `--allow-no-token`, which prints a loud warning.
- The API is plain HTTP. Put it behind HTTPS (a reverse proxy) before you expose it beyond a trusted network.

### Endpoints

| method and path | what it does |
|---|---|
| `GET /health` | `{"status": "ok", "version", "active_runs"}`; no token needed |
| `POST /runs` | queue a run; JSON body below; answers `202` with the run record |
| `GET /runs` | the most recent runs first (`?limit=50`) |
| `GET /runs/{id}` | one run record |
| `GET /runs/{id}/report?format=json` | the run's `run.json` |
| `GET /runs/{id}/report?format=html` | the run's `report.html` (served with a restrictive content security policy) |
| `POST /datasets` | upload production calls (multipart: `file`, `name`, optional `format` and `overwrite`) |

`POST /runs` body:

| field | default | meaning |
|---|---|---|
| `config` | required | config file **inside the server folder**, as a relative path (`config.yaml`, `configs/prod.yaml`) |
| `dry_run` | `false` | validate only (`impulse run --dry-run`) |
| `fail_on` | `high` | `critical`, `high` or `any` (`impulse run --fail-on`) |
| `sample` | none | `impulse run --sample N` |
| `repeat` | `1` | `impulse run --repeat N` (1-20) |
| `dataset` | none | the name of a dataset uploaded with `POST /datasets`, run as an extra `datasets:` entry |
| `dataset_mode` | `resimulate` | `resimulate`, `replay` or `both` |
| `dataset_use` | `failed_only` | `failed_only` or `all` |

Configs cannot be sent in the request: a config names the agent code Impulse imports, so only config files you put in the server folder can run. A path that leaves the folder (`..`, an absolute path, a drive, a link that points outside, anything under `.impulse/`) is refused with `400`.

### Run statuses

| status | `impulse run` exit code | meaning |
|---|---|---|
| `queued`, `running` | | waiting or in progress |
| `passed` | 0 | every scenario passed at the `fail_on` level, and the run folder exists |
| `failed` | 1 | a scenario failed at the `fail_on` level |
| `inconclusive` | 3 | nothing failed, but at least one scenario got no verdict (agent unreachable, provider outage, judge without a usable answer). **Not a pass.** |
| `config_error` | 2 | a usage or configuration problem; see `log_tail` |
| `validated` | 0 | a dry run: the config is valid; nothing was judged |
| `error` | other | the run crashed, timed out, or left no run folder |

An uncertain run is never `passed`: `passed` needs exit code 0 from a real run and its `run.json`, which must name the run ID of the last summary line `impulse run` printed and must have started after the job did. A crash of `impulse run` ("unexpected error", exit 2) is `error`, not `config_error`. A run record also has `exit_code`, `run_id`, `summary` (scenario counts from `run.json`), `message`, and `log_tail` (the last lines `impulse run` printed, with every known key and the server token redacted). Records are kept in `.impulse/server/jobs/`; a run that was queued or running when the server stopped becomes `error` on the next start.

### Uploading production calls

```bash
curl -s -X POST http://127.0.0.1:8787/datasets \
  -H "Authorization: Bearer $IMPULSE_SERVER_TOKEN" \
  -F "name=prod" -F "file=@prod_calls.jsonl"
# {"name": "prod", "calls": 120, "skipped": 2, "redacted": true, "redaction_counts": {"PHONE": 40, ...}, ...}

curl -s -X POST http://127.0.0.1:8787/runs \
  -H "Authorization: Bearer $IMPULSE_SERVER_TOKEN" -H "Content-Type: application/json" \
  -d '{"config": "config.yaml", "dataset": "prod", "dataset_mode": "replay"}'
```

A dataset name that exists already (from an upload or from `impulse dataset import`) is refused with `409` unless you send `overwrite=true`, which replaces it and drops its triage suggestions and clusters. One upload is imported at a time; another one meanwhile gets `503` with `Retry-After`.

An upload goes through exactly the same import as `impulse dataset import` (formats, validation, local PII redaction, `.impulse/datasets/<name>/`; see [Production datasets](production-datasets.md)). Through the API it is **always redacted**; there is no `--no-redact`. The raw upload is written to a temporary file under `.impulse/server/uploads/`, imported, and deleted at once; the file name you send is never used as a path. A redacted copy is kept in `.impulse/server/datasets/<name>.jsonl` so runs can use the dataset. For a run with `dataset`, the server writes a temporary copy of your config next to it (`.impulse-serve-<id>.yaml`, with one more `datasets:` entry) and deletes it when the run ends.

### Limits and safety

- Request bodies: 64 KB for JSON, `--max-upload-mb` for uploads (`413` when larger).
- At most 100 runs wait in the queue (`429` when full).
- Run and report IDs are checked against fixed patterns before any file is opened.
- Validation errors never echo what you sent.
- The server passes its environment to runs, except `IMPULSE_SERVER_TOKEN`.
- Ctrl+C stops the server and the runs in progress (only the `impulse run` process itself: processes your agent started may keep running); they show as `error` on the next start.

### Checking the setup

`impulse doctor` can report whether the server extra is installed and whether `IMPULSE_SERVER_TOKEN` is set (never its value); see `impulse_evals/server/checks.py`.

## Next steps

- [CI and pytest](ci-and-pytest.md): exit codes and gating in CI, which the run statuses mirror.
- [Production datasets](production-datasets.md): the import and redaction that uploads use.
- [Reading the report](reading-the-report.md): what `report.html` and `run.json` contain.
