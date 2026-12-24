# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""impulse serve (Track D, Step 27): the API with FastAPI's TestClient (no real port) and a fake
run executor; one test starts the real subprocess for a dry run."""

import json
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient

TOKEN = "test-server-token-0123456789abcdef"
RUN_ID = "20261220T120000Z-abc123"


def _settings(root, **kwargs):
    from impulse_evals.server.settings import ServerSettings

    values = {"token": TOKEN}
    values.update(kwargs)
    return ServerSettings(root=root, **values)


class FakeExecutor:
    """Writes a run folder like impulse run would and returns a scripted exit code."""

    def __init__(self, root, exit_code=0, write_run=True, output=None, raises=None):
        self.root = Path(root)
        self.exit_code = exit_code
        self.write_run = write_run
        self.output = output
        self.raises = raises
        self.requests = []

    def __call__(self, request, job_id):
        from impulse_evals.server.jobs import ExecResult

        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        if self.write_run:
            folder = self.root / ".impulse" / "runs" / RUN_ID
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "run.json").write_text(
                json.dumps({"run_id": RUN_ID, "total_scenarios": 2, "passed": 2 if self.exit_code == 0 else 1, "failed": 0, "diverged": 0}),
                encoding="utf-8",
            )
            (folder / "report.html").write_text("<html><body>report</body></html>", encoding="utf-8")
        output = self.output if self.output is not None else f"Run {RUN_ID} (text mode): 2 scenarios\n"
        return ExecResult(self.exit_code, RUN_ID if f"Run {RUN_ID}" in output else None, output)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text("simulator: {model: ollama/x}\n", encoding="utf-8")
    return tmp_path


def _client(root, executor=None, **kwargs):
    from impulse_evals.server.app import create_app

    app = create_app(_settings(root, **kwargs), executor=executor or FakeExecutor(root))
    return TestClient(app, base_url="http://127.0.0.1:8787"), app


def _auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def _wait(client, job_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"/runs/{job_id}", headers=_auth()).json()
        if data["finished"]:
            return data
        time.sleep(0.02)
    raise AssertionError(f"run {job_id} did not finish")


def _finish(app):
    app.state.runs.shutdown(wait=True)


def _stored_job(path, timeout=10.0):
    """The job file once its finished version is on disk. The worker marks a job finished in memory
    (what GET /runs/{id} shows) just before it rewrites the file with an atomic os.replace; on
    Windows, opening the file during that replace raises PermissionError. Retry until the file
    holds the finished job."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            text = path.read_text(encoding="utf-8")
            if json.loads(text).get("finished_at"):
                return text
        except (PermissionError, FileNotFoundError, ValueError):
            pass
        if time.monotonic() > deadline:
            raise AssertionError(f"{path.name} was not written with the finished job")
        time.sleep(0.02)


# ---------------------------------------------------------------------------------------------
# Health, auth, OpenAPI
# ---------------------------------------------------------------------------------------------


def test_health_needs_no_token_and_shows_no_project_details(project):
    client, app = _client(project)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert str(project) not in response.text
    _finish(app)


@pytest.mark.parametrize("header", [None, "Bearer wrong-token-value-xxxxxxxx", f"Basic {TOKEN}", TOKEN])
def test_endpoints_need_the_bearer_token(project, header):
    client, app = _client(project)
    headers = {"Authorization": header} if header else {}
    for method, path in (("get", "/runs"), ("post", "/runs"), ("get", "/runs/" + "a" * 32), ("post", "/datasets")):
        response = getattr(client, method)(path, headers=headers)
        assert response.status_code == 401, (method, path)
        assert TOKEN not in response.text
    _finish(app)


def test_openapi_is_generated(project):
    client, app = _client(project)
    spec = client.get("/openapi.json").json()
    for path in ("/runs", "/runs/{run_id}", "/runs/{run_id}/report", "/datasets", "/health"):
        assert path in spec["paths"]
    _finish(app)


def test_no_token_on_loopback_allows_calls(project):
    client, app = _client(project, token=None)
    assert client.get("/runs").status_code == 200
    _finish(app)


# ---------------------------------------------------------------------------------------------
# Runs: statuses map the exit codes of impulse run; uncertain is never passed
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exit_code", "dry_run", "write_run", "status"),
    [
        (0, False, True, "passed"),
        (1, False, True, "failed"),
        (3, False, True, "inconclusive"),
        (2, False, False, "config_error"),
        (0, True, True, "validated"),
        (0, False, False, "error"),      # exit 0 without run.json is not a verdict
        (3, False, False, "error"),
        (137, False, True, "error"),
        (None, False, False, "error"),   # timeout / crash
    ],
)
def test_run_status_follows_the_exit_code(project, exit_code, dry_run, write_run, status):
    executor = FakeExecutor(project, exit_code=exit_code, write_run=write_run)
    client, app = _client(project, executor=executor)
    response = client.post("/runs", json={"config": "config.yaml", "dry_run": dry_run}, headers=_auth())
    assert response.status_code == 202, response.text
    job = _wait(client, response.json()["id"])
    assert job["status"] == status
    assert job["status"] != "passed" or (exit_code == 0 and not dry_run and write_run)
    _finish(app)


def test_executor_crash_is_an_error_never_a_verdict(project):
    client, app = _client(project, executor=FakeExecutor(project, raises=RuntimeError("boom")))
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    assert job["status"] == "error"
    assert "could not start" in job["message"]
    _finish(app)


def test_run_summary_report_json_and_html(project):
    client, app = _client(project)
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    assert job["run_id"] == RUN_ID and job["summary"]["total_scenarios"] == 2
    report = client.get(f"/runs/{job['id']}/report", headers=_auth())
    assert report.status_code == 200 and report.json()["run_id"] == RUN_ID
    html = client.get(f"/runs/{job['id']}/report?format=html", headers=_auth())
    assert html.status_code == 200 and "report" in html.text
    assert "sandbox" in html.headers["content-security-policy"]
    assert client.get(f"/runs/{job['id']}/report?format=xml", headers=_auth()).status_code == 422
    listing = client.get("/runs", headers=_auth()).json()["runs"]
    assert [item["id"] for item in listing] == [job["id"]]
    _finish(app)


def test_report_of_unfinished_run_is_409(project):
    import threading

    gate = threading.Event()

    class Slow(FakeExecutor):
        def __call__(self, request, job_id):
            gate.wait(5)
            return super().__call__(request, job_id)

    client, app = _client(project, executor=Slow(project))
    job_id = client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"]
    assert client.get(f"/runs/{job_id}/report", headers=_auth()).status_code == 409
    gate.set()
    _wait(client, job_id)
    _finish(app)


def test_run_options_reach_the_executor(project):
    executor = FakeExecutor(project)
    client, app = _client(project, executor=executor)
    body = {"config": "config.yaml", "fail_on": "any", "sample": 3, "repeat": 2}
    _wait(client, client.post("/runs", json=body, headers=_auth()).json()["id"])
    request = executor.requests[0]
    assert (request.fail_on, request.sample, request.repeat) == ("any", 3, 2)
    assert request.config == (project / "config.yaml").resolve()
    _finish(app)


def test_unknown_run_id_and_bad_ids(project):
    client, app = _client(project)
    for value in ("a" * 32, "..%2F..%2Fsecrets", "abc"):
        assert client.get(f"/runs/{value}", headers=_auth()).status_code == 404
    _finish(app)


@pytest.mark.parametrize(
    "config",
    [
        "../outside.yaml", "..\\outside.yaml", "/etc/passwd", "C:\\Windows\\win.ini", "C:config.yaml",
        "config.yaml:stream", "sub/../../outside.yaml", "missing.yaml", "notes.txt", ".impulse/config.toml",
        "\\\\server\\share\\config.yaml", "",
    ],
)
def test_config_paths_cannot_leave_the_server_folder(project, config):
    (project.parent / "outside.yaml").write_text("simulator: {model: x}\n", encoding="utf-8")
    (project / "notes.txt").write_text("x", encoding="utf-8")
    executor = FakeExecutor(project)
    client, app = _client(project, executor=executor)
    response = client.post("/runs", json={"config": config}, headers=_auth())
    assert response.status_code in (400, 422)
    assert executor.requests == []
    _finish(app)


def test_config_in_a_subfolder_is_allowed(project):
    (project / "configs").mkdir()
    (project / "configs" / "a.yml").write_text("simulator: {model: x}\n", encoding="utf-8")
    executor = FakeExecutor(project)
    client, app = _client(project, executor=executor)
    response = client.post("/runs", json={"config": "configs\\a.yml"}, headers=_auth())
    assert response.status_code == 202
    _wait(client, response.json()["id"])
    _finish(app)


def test_unknown_body_fields_are_rejected_without_echo(project):
    client, app = _client(project)
    response = client.post("/runs", json={"config": "config.yaml", "secret_thing": "do-not-echo-me"}, headers=_auth())
    assert response.status_code == 422
    assert "do-not-echo-me" not in response.text
    _finish(app)


def test_json_body_size_limit(project):
    client, app = _client(project, max_json_bytes=1000)
    response = client.post("/runs", content=b'{"config": "' + b"a" * 5000 + b'"}', headers={**_auth(), "content-type": "application/json"})
    assert response.status_code == 413
    _finish(app)


def test_queue_limit(project):
    import threading

    gate = threading.Event()

    class Blocked(FakeExecutor):
        def __call__(self, request, job_id):
            gate.wait(5)
            return super().__call__(request, job_id)

    client, app = _client(project, executor=Blocked(project), max_queued_runs=1)
    first = client.post("/runs", json={"config": "config.yaml"}, headers=_auth())
    deadline = time.monotonic() + 5
    while client.get(f"/runs/{first.json()['id']}", headers=_auth()).json()["status"] != "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    second = client.post("/runs", json={"config": "config.yaml"}, headers=_auth())
    third = client.post("/runs", json={"config": "config.yaml"}, headers=_auth())
    assert second.status_code == 202 and third.status_code == 429
    gate.set()
    _wait(client, second.json()["id"])
    _finish(app)


def test_log_tail_redacts_keys_and_token(project, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-value-123456")
    output = f"Run {RUN_ID} (text mode): 2 scenarios\nerror sk-test-secret-value-123456 and {TOKEN}\n"
    client, app = _client(project, executor=FakeExecutor(project, output=output))
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    text = json.dumps(job)
    assert "sk-test-secret-value-123456" not in text and TOKEN not in text
    assert "[REDACTED]" in text
    stored = _stored_job(project / ".impulse" / "server" / "jobs" / f"{job['id']}.json")
    assert TOKEN not in stored and "sk-test-secret-value-123456" not in stored
    _finish(app)


def test_jobs_survive_a_restart_and_unfinished_ones_become_errors(project):
    client, app = _client(project)
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    _finish(app)
    jobs_dir = project / ".impulse" / "server" / "jobs"
    stale = json.loads((jobs_dir / f"{job['id']}.json").read_text(encoding="utf-8"))
    stale.update({"id": "b" * 32, "status": "running", "run_id": None})
    (jobs_dir / f"{'b' * 32}.json").write_text(json.dumps(stale), encoding="utf-8")
    client2, app2 = _client(project)
    assert client2.get(f"/runs/{job['id']}", headers=_auth()).json()["status"] == "passed"
    restarted = client2.get(f"/runs/{'b' * 32}", headers=_auth()).json()
    assert restarted["status"] == "error" and "stopped" in restarted["message"]
    _finish(app2)


# ---------------------------------------------------------------------------------------------
# Datasets: the same import + PII redaction as impulse dataset import
# ---------------------------------------------------------------------------------------------

CALLS = (
    json.dumps({"call_id": "c-1", "outcome": "failed", "language": "en-US", "turns": [
        {"speaker": "caller", "text": "My number is 415 555 0199 and email jane.doe@example.com"},
        {"speaker": "agent", "text": "Thanks, booked."}]}) + "\n"
    + json.dumps({"call_id": "c-2", "outcome": "passed", "language": "en-US", "turns": [
        {"speaker": "caller", "text": "Hi"}, {"speaker": "agent", "text": "Hello"}]}) + "\n"
    + "not json\n"
)


def test_dataset_upload_is_redacted_like_the_cli(project):
    client, app = _client(project)
    response = client.post(
        "/datasets", headers=_auth(), data={"name": "prod"},
        files={"file": ("../../evil name.jsonl", CALLS.encode("utf-8"), "application/octet-stream")},
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["calls"] == 2 and data["skipped"] == 1 and data["redacted"] is True
    assert data["redaction_counts"].get("PHONE") and data["redaction_counts"].get("EMAIL")
    stored = (project / ".impulse" / "datasets" / "prod" / "calls.jsonl").read_text(encoding="utf-8")
    assert "415 555 0199" not in stored and "jane.doe@example.com" not in stored
    # The raw upload is gone; only redacted copies remain; nothing escaped the server folder.
    uploads = project / ".impulse" / "server" / "uploads"
    assert not any(uploads.rglob("*.*")) if uploads.exists() else True
    assert not (project.parent / "evil name.jsonl").exists()
    copy = (project / ".impulse" / "server" / "datasets" / "prod.jsonl").read_text(encoding="utf-8")
    assert "415 555 0199" not in copy
    # The CLI sees the same dataset, and the run config path uses it without a re-import.
    from impulse_evals.datasets.store import load_dataset

    assert load_dataset("prod").manifest.redaction_counts == data["redaction_counts"]
    _finish(app)


def test_dataset_upload_errors(project):
    client, app = _client(project, max_upload_bytes=1000)
    bad_name = client.post("/datasets", headers=_auth(), data={"name": "../x"}, files={"file": ("a.jsonl", b"{}", "text/plain")})
    assert bad_name.status_code == 400
    bad_format = client.post("/datasets", headers=_auth(), data={"name": "x", "format": "xml"}, files={"file": ("a.jsonl", b"{}", "text/plain")})
    assert bad_format.status_code == 400
    empty = client.post("/datasets", headers=_auth(), data={"name": "x"}, files={"file": ("a.jsonl", b"nothing valid\n", "text/plain")})
    assert empty.status_code == 400 and "upload" in empty.json()["detail"]
    big = client.post("/datasets", headers=_auth(), data={"name": "x"}, files={"file": ("a.jsonl", b"x" * 5000, "text/plain")})
    assert big.status_code == 413
    _finish(app)


def test_run_with_uploaded_dataset_writes_and_removes_a_derived_config(project):
    from impulse_evals.server.jobs import SubprocessRunExecutor

    client, app = _client(project)
    client.post("/datasets", headers=_auth(), data={"name": "prod"}, files={"file": ("c.jsonl", CALLS.encode("utf-8"), "text/plain")})
    seen = {}

    class Capture(SubprocessRunExecutor):
        def __call__(self, request, job_id):
            from impulse_evals.server import jobs

            real_popen = jobs.subprocess.Popen

            class FakePopen:
                returncode = 2

                def __init__(self, args, **kwargs):
                    config = Path(args[4])
                    seen["text"] = config.read_text(encoding="utf-8")
                    seen["path"] = config

                def communicate(self, timeout=None):
                    return b"Error: test\n", None

                def kill(self):
                    pass

            jobs.subprocess.Popen = FakePopen
            try:
                return super().__call__(request, job_id)
            finally:
                jobs.subprocess.Popen = real_popen

    app.state.runs.executor = Capture(app.state.settings)
    missing = client.post("/runs", json={"config": "config.yaml", "dataset": "other"}, headers=_auth())
    assert missing.status_code == 404
    job = _wait(client, client.post("/runs", json={"config": "config.yaml", "dataset": "prod"}, headers=_auth()).json()["id"])
    assert job["status"] == "config_error"
    assert "name: prod" in seen["text"] and "prod.jsonl" in seen["text"]
    assert seen["path"].parent == project.resolve() and not seen["path"].exists()
    _finish(app)


# ---------------------------------------------------------------------------------------------
# Review fixes: browsers, run IDs, overwrites, chunked bodies, crashes
# ---------------------------------------------------------------------------------------------


def test_loopback_server_refuses_other_host_headers(project):
    """DNS rebinding: a page whose domain points at 127.0.0.1 sends its own Host header."""
    client, app = _client(project, token=None)
    assert client.get("/runs", headers={"Host": "evil.example:8787"}).status_code == 403
    assert client.get("/runs", headers={"Host": "localhost:8787"}).status_code == 200
    assert client.get("/runs", headers={"Host": "[::1]:8787"}).status_code == 200
    _finish(app)


def test_without_token_cross_site_requests_are_refused(project):
    executor = FakeExecutor(project)
    client, app = _client(project, token=None, executor=executor)
    for origin in ("https://evil.example", "null"):
        response = client.post("/datasets", headers={"Origin": origin}, data={"name": "x"}, files={"file": ("a.jsonl", b"{}", "text/plain")})
        assert response.status_code == 403
        assert client.post("/runs", headers={"Origin": origin}, json={"config": "config.yaml"}).status_code == 403
    assert executor.requests == []
    assert client.get("/runs", headers={"Origin": "http://127.0.0.1:8787"}).status_code == 200
    _finish(app)


def test_the_last_run_line_counts_and_run_json_must_match(project):
    other = "20261220T110000Z-000000"
    output = f"Run {other} (text mode): agent printed this\nRun {RUN_ID} (text mode): 2 scenarios\n"
    client, app = _client(project, executor=FakeExecutor(project, output=output))
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    assert job["run_id"] == RUN_ID and job["status"] == "passed"
    _finish(app)

    class Mismatch(FakeExecutor):
        def __call__(self, request, job_id):
            result = super().__call__(request, job_id)
            path = self.root / ".impulse" / "runs" / RUN_ID / "run.json"
            path.write_text(json.dumps({"run_id": other}), encoding="utf-8")
            return result

    client, app = _client(project, executor=Mismatch(project))
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    assert job["status"] == "error" and job["run_id"] is None
    assert client.get(f"/runs/{job['id']}/report", headers=_auth()).status_code == 404
    _finish(app)


def test_unexpected_crash_is_error_not_config_error(project, monkeypatch):
    from impulse_evals.server import jobs

    class FakePopen:
        returncode = 2

        def __init__(self, args, **kwargs):
            pass

        def communicate(self, timeout=None):
            return b"Error: unexpected error: RuntimeError: boom\n", None

    monkeypatch.setattr(jobs.subprocess, "Popen", FakePopen)
    client, app = _client(project)
    app.state.runs.executor = jobs.SubprocessRunExecutor(app.state.settings)
    job = _wait(client, client.post("/runs", json={"config": "config.yaml"}, headers=_auth()).json()["id"])
    assert job["status"] == "error" and "unexpected" in job["message"]
    _finish(app)


def test_dataset_upload_needs_overwrite_to_replace(project):
    client, app = _client(project)
    files = {"file": ("c.jsonl", CALLS.encode("utf-8"), "text/plain")}
    assert client.post("/datasets", headers=_auth(), data={"name": "prod"}, files=files).status_code == 201
    again = client.post("/datasets", headers=_auth(), data={"name": "prod"}, files=files)
    assert again.status_code == 409 and "overwrite" in again.json()["detail"]
    assert client.post("/datasets", headers=_auth(), data={"name": "prod", "overwrite": "true"}, files=files).status_code == 201
    _finish(app)


def test_chunked_oversized_body_is_413(project):
    client, app = _client(project, max_json_bytes=1000)

    def chunks():
        yield b'{"config": "'
        for _ in range(10):
            yield b"a" * 500
        yield b'"}'

    response = client.post("/runs", content=chunks(), headers={**_auth(), "content-type": "application/json"})
    assert response.status_code == 413
    _finish(app)


# ---------------------------------------------------------------------------------------------
# Settings and the CLI command
# ---------------------------------------------------------------------------------------------


def test_bind_policy():
    from impulse_evals.server.settings import bind_problems, is_loopback

    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1") and is_loopback("[::1]")
    assert not is_loopback("0.0.0.0") and not is_loopback("192.168.1.5")
    refusal, _ = bind_problems("0.0.0.0", None, allow_no_token=False)
    assert refusal and "refusing" in refusal
    refusal, notes = bind_problems("0.0.0.0", None, allow_no_token=True)
    assert refusal is None and any("WITHOUT A TOKEN" in note for note in notes)
    refusal, notes = bind_problems("127.0.0.1", None, allow_no_token=False)
    assert refusal is None and notes
    _, notes = bind_problems("127.0.0.1", "short", allow_no_token=False)
    assert any("shorter" in note for note in notes)


def test_serve_refuses_public_bind_without_token(cli, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("IMPULSE_SERVER_TOKEN", raising=False)
    started = []
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: started.append(k))
    result = cli.invoke("serve", "--host", "0.0.0.0")
    assert result.exit_code == 2 and "refusing" in cli.text(result)
    assert started == []
    monkeypatch.setenv("IMPULSE_SERVER_TOKEN", TOKEN)
    result = cli.invoke("serve", "--host", "0.0.0.0", "--port", "0")
    assert result.exit_code == 0, result.output
    assert started and started[0]["host"] == "0.0.0.0"
    assert TOKEN not in result.output


def test_doctor_rows_never_show_the_token():
    from impulse_evals.server.checks import server_doctor_rows

    rows = server_doctor_rows({"IMPULSE_SERVER_TOKEN": TOKEN})
    assert any(status == "PASS" for status, _, _ in rows)
    assert TOKEN not in repr(rows)
    assert any(status == "FAIL" for status, _, _ in server_doctor_rows({"IMPULSE_SERVER_TOKEN": "short"}))


def test_server_token_and_detectif_key_are_redacted(monkeypatch):
    from impulse_evals.config import redact, static_key_values

    monkeypatch.setenv("IMPULSE_SERVER_TOKEN", "tok-1234")       # short: still redacted (named variable)
    monkeypatch.setenv("DETECTIF_API_KEY", "dtf_live_abc")
    assert redact("a tok-1234 b dtf_live_abc") == "a [REDACTED] b [REDACTED]"
    assert "tok-1234" in static_key_values()


def test_real_subprocess_dry_run(tmp_path, monkeypatch):
    """The real executor: python -m impulse_evals run --dry-run in the server folder."""
    from impulse_evals.server.jobs import RunRequest, SubprocessRunExecutor, status_for
    from impulse_evals.server.settings import ServerSettings

    monkeypatch.chdir(tmp_path)
    agent = tmp_path / "echo_agent.py"
    agent.write_text("def respond(text, history=None):\n    return 'ok'\n", encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(
        "agent: {type: chat, adapter: generic, entrypoint: 'echo_agent:respond'}\n"
        "judge: {primary_model: ollama/a, fast_model: ollama/b}\n"
        "simulator: {model: ollama/c}\n"
        "scenarios:\n  - {name: s1, language: en, persona: a caller, opening_user_message: hi, max_turns: 1, metrics: [UNIV-001]}\n",
        encoding="utf-8",
    )
    settings = ServerSettings(root=tmp_path, run_timeout_s=120)
    result = SubprocessRunExecutor(settings)(RunRequest(config=config.resolve(), config_label="config.yaml", dry_run=True), "c" * 32)
    assert result.exit_code == 0, result.output
    assert result.run_id is not None
    assert (tmp_path / ".impulse" / "runs" / result.run_id / "run.json").is_file()
    assert status_for(result.exit_code, dry_run=True, run_found=True) == "validated"
    assert sys.executable
