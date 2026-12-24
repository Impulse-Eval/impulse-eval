# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The composite GitHub Action (build spec step 25): ``action.yml`` at the repository root, and
``impulse_evals.github_summary`` (the JUnit job summary and annotations).

The action has not run on GitHub Actions. These tests parse ``action.yml`` and run its shell steps
locally with bash, the way GitHub does (``bash --noprofile --norc -eo pipefail FILE``), against the
Impulse installed in this environment (never PyPI): a real ``--dry-run`` of ``examples/config.yaml``,
and fake ``impulse`` / ``python`` commands for exit codes and the install spec. They are skipped when
no bash is found (on Windows: Git for Windows' bash, or MinGit's ``usr/bin/sh.exe``, which is bash).
"""

import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ACTION = REPO_ROOT / "action.yml"
EXAMPLE_CONFIG = REPO_ROOT / "examples" / "config.yaml"


def _action():
    return yaml.safe_load(ACTION.read_text(encoding="utf-8"))


def _step(name):
    for step in _action()["runs"]["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"action.yml has no step {name!r}")


def _find_bash():
    candidates = []
    found = shutil.which("bash")
    if found and "system32" not in found.lower():   # C:\Windows\System32\bash.exe is the WSL launcher
        candidates.append(Path(found))
    git = shutil.which("git")
    if git and os.name == "nt":
        for parent in list(Path(git).resolve().parents)[:3]:
            candidates += [parent / "bin" / "bash.exe", parent / "usr" / "bin" / "bash.exe", parent / "usr" / "bin" / "sh.exe"]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            done = subprocess.run([str(candidate), "-c", 'echo "$BASH_VERSION"'], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0 and done.stdout.strip():
            return str(candidate)
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no bash found to run the action's shell steps")


def _posix(path):
    return Path(path).as_posix()


def _run_step(name, tmp_path, cwd, env_extra, fake_bin=None):
    """Run one ``run:`` step of action.yml with bash; returns ``(returncode, stdout+stderr, outputs)``."""
    step = _step(name)
    script = tmp_path / f"step_{abs(hash(name))}.sh"
    script.write_bytes(step["run"].encode("utf-8"))
    output_file = tmp_path / "github_output.txt"
    output_file.write_text("", encoding="utf-8")
    env = dict(os.environ)
    path = [str(Path(sys.executable).parent)]
    if fake_bin is not None:
        path.insert(0, str(fake_bin))
    env["PATH"] = os.pathsep.join(path + [env.get("PATH", "")])
    env.update(
        GITHUB_OUTPUT=_posix(output_file),
        RUNNER_TEMP=_posix(tmp_path),
        GITHUB_STEP_SUMMARY=_posix(tmp_path / "summary.md"),
        PYTHONIOENCODING="utf-8",
    )
    env.update({key: str(value) for key, value in env_extra.items()})
    done = subprocess.run(
        [BASH, "--noprofile", "--norc", "-eo", "pipefail", _posix(script)],
        cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    outputs = {}
    for line in output_file.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        outputs[key] = value
    return done.returncode, done.stdout + done.stderr, outputs


# =============================================================================================
# action.yml structure
# =============================================================================================


def test_action_is_composite_with_the_documented_inputs_and_outputs():
    action = _action()
    assert action["runs"]["using"] == "composite"
    assert action["inputs"]["config"]["required"] is True
    assert action["inputs"]["fail-on"]["default"] == "high"
    assert action["inputs"]["version"]["default"] == ""
    assert set(action["outputs"]) == {"exit-code", "run-dir", "junit-path", "report-path"}
    assert ACTION.read_text(encoding="utf-8").startswith("# SPDX-License-Identifier: Apache-2.0")


def test_scripts_read_inputs_only_from_the_environment():
    """No ${{ }} inside a script: an input value can never be run as shell code."""
    for step in _action()["runs"]["steps"]:
        if "run" in step:
            assert "${{" not in step["run"], step["name"]
            assert step["shell"] == "bash", step["name"]


def test_upload_publish_and_gate_run_always():
    upload = _step("Upload the report")
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["if"].startswith("always()")
    assert upload["with"]["include-hidden-files"] is True   # the run folder is under .impulse/
    assert _step("Publish the JUnit results")["if"].startswith("always()")
    assert _step("Publish the JUnit results")["continue-on-error"] is True
    assert _step("Gate on --fail-on")["if"] == "always()"
    names = [step.get("name") for step in _action()["runs"]["steps"]]
    assert names.index("Gate on --fail-on") == len(names) - 1   # the job fails only after the upload


# =============================================================================================
# The shell steps, run with bash
# =============================================================================================


@needs_bash
def test_run_step_dry_run_of_the_example_finds_the_new_run_folder(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    env = {"INPUT_CONFIG": _posix(EXAMPLE_CONFIG), "INPUT_FAIL_ON": "high", "INPUT_ARGS": "--dry-run",
           "INPUT_JUNIT_PATH": "", "INPUT_WORKDIR": "."}
    code, text, outputs = _run_step("Run Impulse", tmp_path, work, env)
    assert code == 0, text
    assert outputs["exit-code"] == "0", text
    first = outputs["run-dir"]
    assert first.startswith(".impulse/runs/") and (work / first / "run.json").is_file(), outputs
    assert outputs["report-path"] == f"{first}/report.html"
    junit = Path(outputs["junit-path"])
    assert junit == tmp_path / "impulse-junit.xml" and junit.is_file()
    suite = ET.parse(junit).getroot().find("testsuite")
    assert int(suite.get("tests")) >= 1 and suite.get("skipped") == suite.get("tests")   # a dry run judges nothing

    # A second run in the same folder: the new folder is found, not the old one.
    code, text, outputs = _run_step("Run Impulse", tmp_path, work, env)
    assert code == 0, text
    assert outputs["run-dir"] != first and (work / outputs["run-dir"] / "run.json").is_file()

    summary_env = {"JUNIT_PATH": outputs["junit-path"]}
    code, text, _ = _run_step("Publish the JUnit results", tmp_path, work, summary_env)
    assert code == 0, text
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert summary.startswith("## Impulse results") and "| scenario | result | details |" in summary


FAKE_IMPULSE = """#!/bin/sh
python - "$@" <<'EOF'
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_RECORD"], "a", encoding="utf-8") as handle:
    handle.write(repr(args) + "\\n")
if args and args[0] == "run":
    folder = os.path.join(".impulse", "runs", os.environ.get("FAKE_RUN_ID", "20270101T000000Z-abcdef"))
    os.makedirs(folder, exist_ok=True)
    open(os.path.join(folder, "run.json"), "w").write("{}")
    open(args[args.index("--junit-xml") + 1], "w").write("<testsuites/>")
    sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
print("impulse-evals 0.0.0 (fake)")
EOF
"""


def _fake_bin(tmp_path, name, body):
    folder = tmp_path / "fake_bin"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(body.encode("utf-8"))
    path.chmod(0o755)
    return folder


@needs_bash
@pytest.mark.parametrize("status", [0, 1, 2, 3])
def test_run_step_keeps_the_exit_code_under_bash_e(tmp_path, status):
    work = tmp_path / "work"
    (work / ".impulse" / "runs" / "20200101T000000Z-000000").mkdir(parents=True)
    (work / ".impulse" / "runs" / "20200101T000000Z-000000" / "run.json").write_text("{}", encoding="utf-8")
    record = tmp_path / "record.txt"
    fake = _fake_bin(tmp_path, "impulse", FAKE_IMPULSE)
    env = {"INPUT_CONFIG": "evals/my config.yaml", "INPUT_FAIL_ON": "critical", "INPUT_ARGS": "--repeat 3  --pass-rate 0.67 *",
           "INPUT_JUNIT_PATH": "out/junit 1.xml", "INPUT_WORKDIR": "sub/dir/", "FAKE_EXIT": status, "FAKE_RECORD": _posix(record)}
    (work / "out").mkdir()
    code, text, outputs = _run_step("Run Impulse", tmp_path, work, env, fake_bin=fake)
    assert code == 0, text   # the step itself never fails: the gate step does
    assert outputs["exit-code"] == str(status)
    assert outputs["run-dir"] == ".impulse/runs/20270101T000000Z-abcdef"
    assert outputs["junit-path"] == "sub/dir/out/junit 1.xml"
    args = eval(record.read_text(encoding="utf-8").splitlines()[0])   # noqa: S307 - our own repr() line
    assert args == ["run", "evals/my config.yaml", "--fail-on", "critical", "--junit-xml", "out/junit 1.xml",
                    "--repeat", "3", "--pass-rate", "0.67", "*"]


@needs_bash
def test_run_step_with_no_new_run_folder(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    fake = _fake_bin(tmp_path, "impulse", "#!/bin/sh\necho 'Error: config error' >&2\nexit 2\n")
    env = {"INPUT_CONFIG": "missing.yaml", "INPUT_FAIL_ON": "high", "INPUT_ARGS": "", "INPUT_JUNIT_PATH": "", "INPUT_WORKDIR": "."}
    code, text, outputs = _run_step("Run Impulse", tmp_path, work, env, fake_bin=fake)
    assert code == 0, text
    assert outputs["exit-code"] == "2" and outputs["run-dir"] == "" and outputs["report-path"] == ""


@needs_bash
@pytest.mark.parametrize("status, expected", [("0", 0), ("1", 1), ("2", 2), ("3", 3), ("", 1), ("9", 1)])
def test_gate_step_fails_the_job_per_exit_code(tmp_path, status, expected):
    code, text, _ = _run_step("Gate on --fail-on", tmp_path, tmp_path, {"STATUS": status, "INPUT_FAIL_ON": "high"})
    assert code == expected, text
    assert ("::error" in text) == (expected != 0), text
    if status == "3":
        assert "incomplete run (exit 3)" in text


FAKE_PYTHON = """#!/bin/sh
echo "$@" >> "$FAKE_RECORD"
"""


@needs_bash
@pytest.mark.parametrize(
    "version, extras, expected",
    [
        ("", "", "{action}"),
        ("", "livekit, pipecat", "{action}[livekit,pipecat]"),
        ("0.2.0", "", "impulse-evals==0.2.0"),
        ("0.2.0rc1", "livekit", "impulse-evals[livekit]==0.2.0rc1"),
        ("git+https://github.com/Impulse-Eval/impulse-eval@v0.2.0", "", "git+https://github.com/Impulse-Eval/impulse-eval@v0.2.0"),
    ],
)
def test_install_step_spec(tmp_path, version, extras, expected):
    record = tmp_path / "record.txt"
    fake = _fake_bin(tmp_path, "python", FAKE_PYTHON)
    _fake_bin(tmp_path, "impulse", "#!/bin/sh\necho impulse-evals 0.0.0\n")
    action_path = _posix(REPO_ROOT)
    env = {"ACTION_PATH": action_path, "INPUT_VERSION": version, "INPUT_EXTRAS": extras, "FAKE_RECORD": _posix(record)}
    code, text, _ = _run_step("Install Impulse", tmp_path, tmp_path, env, fake_bin=fake)
    assert code == 0, text
    line = record.read_text(encoding="utf-8").strip()
    assert line == f"-m pip install --disable-pip-version-check {expected.format(action=action_path)}"


# =============================================================================================
# impulse_evals.github_summary
# =============================================================================================

JUNIT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="4"><testsuite name="impulse" tests="4">
<properties><property name="run_id" value="20261220T000000Z-abcdef"/><property name="fail_on" value="high"/>
<property name="exit_code" value="1"/></properties>
<testcase name="good" classname="impulse.config"/>
<testcase name="bad | &lt;b&gt;" classname="impulse.config"><failure message="x failed (critical) at turn 2: 100% wrong, a:b&#10;::error::injected" type="fail-on-high">t</failure></testcase>
<testcase name="down" classname="impulse.config"><error message="no verdict: scenario error: TimeoutError" type="inconclusive"/></testcase>
<testcase name="dry" classname="impulse.config"><skipped message="dry run"/></testcase>
</testsuite></testsuites>
"""


def test_summary_and_annotations(tmp_path, capsys):
    from impulse_evals.github_summary import main

    junit = tmp_path / "junit.xml"
    junit.write_text(JUNIT, encoding="utf-8")
    summary = tmp_path / "summary.md"
    assert main([str(junit), "--summary", str(summary)]) == 0
    text = summary.read_text(encoding="utf-8")
    assert "1 passed, 1 failed, 1 no verdict, 1 skipped (run `20261220T000000Z-abcdef`; --fail-on high; exit code 1)" in text
    assert "| bad \\| &lt;b&gt; | failed | x failed (critical) at turn 2: 100% wrong, a:b ::error::injected |" in text
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "::error title=Impulse%3A bad | <b>::x failed (critical) at turn 2: 100%25 wrong, a:b%0A::error::injected",
        "::warning title=Impulse (no verdict)%3A down::no verdict: scenario error: TimeoutError",
    ]


def test_summary_of_a_missing_file_is_not_an_error(tmp_path, capsys):
    from impulse_evals.github_summary import main

    summary = tmp_path / "summary.md"
    assert main([str(tmp_path / "none.xml"), "--summary", str(summary)]) == 0
    assert "stopped before writing them" in summary.read_text(encoding="utf-8")
    assert capsys.readouterr().out == ""


def test_annotation_limit(tmp_path):
    from impulse_evals.github_summary import annotations

    cases = "".join(f'<testcase name="s{i}"><failure message="m{i}"/></testcase>' for i in range(15))
    root = ET.fromstring(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")
    assert len(annotations(root)) == 10
    assert len(annotations(root, 3)) == 3
