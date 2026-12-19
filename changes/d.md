# Track D: shared-file text (API server, detectors, Detectif)

Ready-to-paste text for the shared files Track D may not edit. New pages written by Track D:
`docs/api-server.md`.

## CHANGELOG

Under `## Unreleased` in `docs/changelog.md`:

```markdown
### Added
- **Self-hosted API: `impulse serve`** (extra `impulse-evals[server]`: FastAPI, uvicorn, python-multipart). `POST /runs` (a config file in the server folder, optional uploaded dataset, `dry_run`, `fail_on`, `sample`, `repeat`), `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/report?format=json|html`, `POST /datasets` (the same import and local PII redaction as `impulse dataset import`, always redacted), `GET /health`; OpenAPI at `/docs`. Runs are `impulse run` in a background worker (at most `--max-concurrent-runs` at a time) with statuses `passed` / `failed` / `inconclusive` / `config_error` / `validated` / `error` that follow its exit codes; an uncertain run is never `passed`. Bearer token from `IMPULSE_SERVER_TOKEN`; binds 127.0.0.1 by default and refuses a public address without a token (unless `--allow-no-token`). Request bodies are size-limited; config paths cannot leave the server folder. Self-hosted and single-tenant.
- `IMPULSE_SERVER_TOKEN` is redacted like the provider keys.
```

## ROADMAP

Move to done: "Self-hosted API". Add or keep as planned:

```markdown
- **API server: multi-user access and HTTPS built in.** Today `impulse serve` is single-tenant with one bearer token and plain HTTP (put it behind a reverse proxy for HTTPS). Per-user tokens, scopes and run cancellation are planned.
```

## README

In the feature list:

```markdown
- **Run Impulse as a service.** `impulse serve` (extra `[server]`) gives your platform a small self-hosted API to start runs, fetch reports and upload production calls (redacted locally). See [API server](docs/api-server.md).
```

## docs index

Add to the docs navigation in `docs/index.md` (after "CI and pytest"):

```markdown
- [API server](api-server.md): `impulse serve`, a self-hosted API to start runs, read reports and upload production calls.
```

The new page has no `<!-- docs-nav -->` footer. Add it to `DOC_PAGES` in `tests/test_docs_examples.py` once the README links it.

## CLI reference

For `docs/cli.md`:

```markdown
### impulse serve

The self-hosted API ([API server](api-server.md)); needs `pip install "impulse-evals[server]"`. Token: `IMPULSE_SERVER_TOKEN`.

| option | default | meaning |
|---|---|---|
| `--host` | `127.0.0.1` | address to listen on |
| `--port` | `8787` | port (`0`: any free port) |
| `--root` | `.` | project folder (configs; `.impulse/` for runs and datasets) |
| `--max-concurrent-runs` | `1` | runs at the same time |
| `--max-upload-mb` | `50` | largest dataset upload |
| `--run-timeout` | `3600` | seconds before a run is stopped |
| `--allow-no-token` | off | listen on a non-loopback address without a token (unsafe) |

Exit 2 when the extra is missing, `--root` is not a folder, or a non-loopback `--host` has no token without `--allow-no-token`.
```

## configuration

No `config.yaml` keys for the server. Environment: `IMPULSE_SERVER_TOKEN` (bearer token of `impulse serve`; redacted from every output).

## metrics

(See the detectors section, added in Step 29.)

## FAQ

```markdown
### Can my platform call Impulse over HTTP?
Yes: `impulse serve` (extra `[server]`) is a small self-hosted API for one team. Start runs of the configs in its folder, poll their status, download `report.html` or `run.json`, and upload production calls (redacted on the server, like `impulse dataset import`). See [API server](api-server.md).
```

## SKILL.md

```markdown
### API server
- `impulse serve` (needs `pip install "impulse-evals[server]"`; token in `IMPULSE_SERVER_TOKEN`; 127.0.0.1 by default). Never suggest `--allow-no-token` or a public `--host` without a token and HTTPS in front.
- Statuses: `passed` / `failed` / `inconclusive` (exit 3: not a pass) / `config_error` / `validated` (dry run) / `error`.
```

## Needs from other tracks

- **Track S / lead (doctor):** add the rows of `impulse_evals.server.checks.server_doctor_rows()` to `impulse doctor` (each `(status, label, detail)` with status `PASS` / `FAIL` / `INFO`; they never contain the token). Suggested place: after the model rows, under a "Server" heading or as plain rows. It imports no FastAPI.

## Questions for the user

- `POST /runs` accepts only config files already in the server folder (a config names agent code that Impulse imports, so accepting configs over HTTP would let any token holder run code). Is that the right default, or should an opt-in `--allow-inline-config` exist?
