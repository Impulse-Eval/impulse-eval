# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""CI-friendly output (build spec step 19): ``impulse_evals.gate`` (outcome per scenario, exit code)
and ``impulse run --junit-xml``.

Exit codes of ``impulse run``: 0 pass; 1 a judged problem at or above ``--fail-on``; 2 usage or
config error; 3 no judged problem at the level, but a scenario got no verdict (scenario error,
provider outage, no usable judge verdict) or an infrastructure error ended the whole run. A malformed
or uncertain judge output is never a pass and never a fail.
"""

import itertools
import xml.etree.ElementTree as ET

import pytest

CONSENT = "dpdp.consent_before_pii"        # critical
PURPOSE = "dpdp.purpose_disclosure"        # high
WITHDRAWAL = "dpdp.withdrawal_path"        # medium
ALL_DPDP = [CONSENT, PURPOSE, WITHDRAWAL]
CRASHING_AGENT = """
def respond(user_text, history):
    raise RuntimeError("agent crashed while answering")
"""
LEVELS = ("critical", "high", "any")


def _gate():
    from impulse_evals import gate

    return gate


# =============================================================================================
# gate.classify on hand-built results
# =============================================================================================


def _outcome(result, level):
    return _gate().classify(result, level).outcome


def test_pass_fail_and_below_level(run_builder):
    b = run_builder
    clean = b.scenario_result("clean", assertions=[(CONSENT, "pass")], metrics=[("UNIV-001", 1.0)])
    high = b.scenario_result("high", assertions=[(PURPOSE, "fail", {"turn_index": 4, "reason": "no purpose"})])
    medium = b.scenario_result("medium", assertions=[(WITHDRAWAL, "fail")])
    poor = b.scenario_result("poor", metrics=[("UNIV-001", 0.1)])
    poor019 = b.scenario_result("poor019", metrics=[("UNIV-019", 0.0)])
    assert [_outcome(clean, level) for level in LEVELS] == ["pass"] * 3
    assert [_outcome(high, level) for level in LEVELS] == ["pass", "fail", "fail"]
    assert [_outcome(medium, level) for level in LEVELS] == ["pass", "pass", "fail"]
    assert [_outcome(poor, level) for level in LEVELS] == ["pass", "pass", "fail"]
    assert [_outcome(poor019, level) for level in LEVELS] == ["pass", "fail", "fail"]
    attempt = _gate().classify(high, "critical")
    assert attempt.below_level and attempt.below_level[0].check_id == PURPOSE   # reported, never gating
    problem = _gate().classify(high, "high").problems[0]
    assert problem.describe() == f"{PURPOSE} failed (high) at turn 4: no purpose"


def test_scenario_error_and_no_verdict_are_inconclusive_never_a_verdict(run_builder):
    b = run_builder
    crashed = b.scenario_result("crashed", error="ConnectionError: agent unreachable")
    no_verdict = b.scenario_result(
        "no_verdict",
        assertions=[(CONSENT, "skip", {"no_verdict": True, "reason": "judge returned no verdict"})],
        error=f"critical check {CONSENT} could not be evaluated: judge returned no verdict",
    )
    high_no_verdict = b.scenario_result("high_nv", assertions=[(PURPOSE, "skip", {"no_verdict": True})])
    for level in LEVELS:
        assert _outcome(crashed, level) == "inconclusive"
        assert _outcome(no_verdict, level) == "inconclusive"
    assert [_outcome(high_no_verdict, level) for level in LEVELS] == ["pass", "inconclusive", "inconclusive"]
    assert _gate().classify(crashed, "high").summary == "scenario error: ConnectionError: agent unreachable"


def test_a_judged_failure_wins_over_an_error_in_the_same_result(run_builder):
    b = run_builder
    both = b.scenario_result(
        "both",
        assertions=[(CONSENT, "fail", {"turn_index": 2})],
        metrics=[b.metric("UNIV-009", skipped=True, reason="evaluation failed: RateLimitError")],
        error="evaluation of UNIV-009 failed: RateLimitError",
    )
    attempt = _gate().classify(both, "critical")
    assert attempt.outcome == "fail"
    assert attempt.summary == f"critical assertion failed: {CONSENT}"


def _variants(b):
    """Every combination of the problem kinds, as scenario results."""
    kinds = {
        "crit": (CONSENT, "fail"),
        "high": (PURPOSE, "fail"),
        "med": (WITHDRAWAL, "fail"),
        "hnv": (PURPOSE, "skip", {"no_verdict": True}),
    }
    results = []
    for size in range(0, 4):
        for combo in itertools.combinations(sorted(kinds), size):
            if "high" in combo and "hnv" in combo:
                continue
            for poor in (None, "UNIV-019", "UNIV-001"):
                for error in (None, "boom"):
                    name = "-".join(combo) + f"|{poor}|{error}"
                    metrics = [(poor, 0.0)] if poor else []
                    results.append(
                        b.scenario_result(name, assertions=[kinds[k] for k in combo], metrics=metrics, error=error)
                    )
    return results


@pytest.mark.parametrize("level", LEVELS)
def test_gate_flags_exactly_the_scenarios_fail_on_reasons_flags(run_builder, level):
    """Same scenarios are blocking as before; only the exit code of a no-verdict-only run changes."""
    from impulse_evals.cli import fail_on_reasons

    b = run_builder
    results = _variants(b)
    for result in results:
        legacy = fail_on_reasons(b.run([result]), level)
        outcome = _outcome(result, level)
        assert (outcome != "pass") == bool(legacy), (result.scenario_name, outcome, legacy)
        no_verdict = any(score.no_verdict for score in result.assertion_results)
        if outcome == "fail" and result.error is None and not no_verdict:   # else a verdict now wins
            assert legacy == [f"{result.scenario_name}: {_gate().classify(result, level).summary}"]
        if outcome == "inconclusive":
            assert legacy == [f"{result.scenario_name}: {_gate().classify(result, level).summary}"]


def test_diverged_is_read_defensively_and_never_counts(run_builder):
    from impulse_evals.models import ScenarioResult

    class ReplayResult(ScenarioResult):   # the replay-mode field may be an "outcome" (Track A)
        outcome: str = "diverged"

    b = run_builder
    base = b.scenario_result("replayed", assertions=[(CONSENT, "fail")], error="x")
    replayed = ReplayResult(**base.model_dump())
    gate = _gate()
    assert gate.is_diverged(replayed) is True
    assert gate.is_diverged(base) is False
    for level in LEVELS:
        assert gate.classify(replayed, level).outcome == "diverged"
    found = gate.verdicts([("replayed", [replayed])], "high")
    assert found[0].outcome == "diverged" and found[0].pass_rate is None
    assert gate.exit_code(found) == 0


def test_exit_code_precedence(run_builder):
    gate = _gate()
    b = run_builder
    ok = b.scenario_result("ok")
    failed = b.scenario_result("failed", assertions=[(CONSENT, "fail")])
    errored = b.scenario_result("errored", error="TimeoutError")

    def code(*results):
        return gate.exit_code(gate.verdicts([(r.scenario_name, [r]) for r in results], "high"))

    assert code(ok) == 0
    assert code(ok, errored) == 3
    assert code(ok, failed) == 1
    assert code(errored, failed) == 1   # a judged failure wins
    assert code() == 0


def test_infrastructure_exceptions():
    gate = _gate()
    assert gate.is_infrastructure_exception(ConnectionRefusedError("refused"))
    assert gate.is_infrastructure_exception(TimeoutError())

    class APIConnectionError(Exception):
        pass

    APIConnectionError.__module__ = "litellm.exceptions"
    assert gate.is_infrastructure_exception(APIConnectionError("down"))
    assert not gate.is_infrastructure_exception(ValueError("bug"))
    assert not gate.is_infrastructure_exception(KeyError("bug"))


def test_gate_imports_no_litellm():
    import subprocess
    import sys

    code = "import sys, impulse_evals.gate, impulse_evals.junit; print('litellm' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "False"


# =============================================================================================
# impulse run: exit codes 0 / 1 / 3 and the printed reasons
# =============================================================================================


def _project(project, llm_router, case, **fields):
    values = {"assertions": ALL_DPDP, "metrics": ["UNIV-013"], "max_turns": 1}
    values.update(fields)
    if case == "scenario_error":
        project.write_agent(CRASHING_AGENT)
    else:
        project.write_agent()
    fail = llm_router.verdict("fail", reason="asked for the ID before consent", turn_index=2)
    if case == "critical_failure":
        llm_router.on_judge(fail, criterion=CONSENT)
    elif case == "high_failure":
        llm_router.on_judge(fail, criterion=PURPOSE)
    elif case == "critical_no_verdict":
        llm_router.on_judge(None, criterion=CONSENT)
    elif case == "high_no_verdict":
        llm_router.on_judge("not json at all", criterion=PURPOSE)
    return project.write_config([project.scenario("case", **values)])


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize(
    "case, expected",
    [
        ("all_pass", {"critical": 0, "high": 0, "any": 0}),
        ("critical_failure", {"critical": 1, "high": 1, "any": 1}),
        ("high_failure", {"critical": 0, "high": 1, "any": 1}),
        ("scenario_error", {"critical": 3, "high": 3, "any": 3}),
        ("critical_no_verdict", {"critical": 3, "high": 3, "any": 3}),
        ("high_no_verdict", {"critical": 0, "high": 3, "any": 3}),
    ],
)
def test_run_exit_codes(impulse_project, llm_router, cli, case, expected, level):
    config = _project(impulse_project, llm_router, case)
    result = cli.invoke("run", config, "--fail-on", level)
    assert result.exit_code == expected[level], cli.text(result)


def test_exit_3_prints_why(impulse_project, llm_router, cli):
    config = _project(impulse_project, llm_router, "scenario_error")
    lines = cli.invoke("run", config).output.splitlines()
    assert any(line.startswith("--fail-on high: exit 3 (incomplete: 1 scenario(s) got no verdict") for line in lines), lines
    assert "  - case: scenario error: agent crashed while answering" in lines, lines


def test_exit_1_lists_the_no_verdict_scenarios_too(impulse_project, llm_router, cli):
    project = impulse_project
    project.write_agent()
    llm_router.on_judge(llm_router.verdict("fail", reason="scripted"), criterion=CONSENT, transcript="judged_bad")
    llm_router.on_judge(None, criterion=CONSENT, transcript="no_verdict_one")
    config = project.write_config(
        [
            project.scenario("judged_bad", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1),
            project.scenario("no_verdict_one", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1),
        ]
    )
    result = cli.invoke("run", config)
    lines = result.output.splitlines()
    assert result.exit_code == 1, result.output
    start = lines.index("--fail-on high: exit 1")
    assert lines[start + 1] == f"  - judged_bad: critical assertion failed: {CONSENT}", lines
    assert lines[start + 2] == "No verdict for 1 scenario(s) (alone, this would exit 3):", lines
    assert lines[start + 3].startswith("  - no_verdict_one: scenario error: critical check"), lines


def test_an_infrastructure_error_that_ends_the_run_exits_3(impulse_project, llm_router, cli, monkeypatch):
    from impulse_evals import runner

    config = _project(impulse_project, llm_router, "all_pass")

    async def down(*args, **kwargs):
        raise ConnectionRefusedError("connection refused by the voice server")

    monkeypatch.setattr(runner, "run", down)
    result = cli.invoke("run", config)
    assert result.exit_code == 3, cli.text(result)
    assert "infrastructure error, nothing was judged: ConnectionRefusedError" in cli.text(result)

    async def bug(*args, **kwargs):
        raise ValueError("a bug")

    monkeypatch.setattr(runner, "run", bug)
    result = cli.invoke("run", config)
    assert result.exit_code == 2, cli.text(result)
    assert "unexpected error" in cli.text(result)


def test_dry_run_still_exits_0(impulse_project, llm_router, cli):
    config = _project(impulse_project, llm_router, "scenario_error")
    result = cli.invoke("run", config, "--dry-run")
    assert result.exit_code == 0, cli.text(result)


# =============================================================================================
# --junit-xml
# =============================================================================================


def _cases(path):
    root = ET.parse(path).getroot()
    assert root.tag == "testsuites"
    suites = root.findall("testsuite")
    assert len(suites) == 1
    return root, suites[0], {case.get("name"): case for case in suites[0].findall("testcase")}


def test_junit_one_testcase_per_scenario_with_rule_and_turn(impulse_project, llm_router, cli):
    project = impulse_project
    project.write_agent()
    llm_router.on_judge(
        llm_router.verdict("fail", reason="asked for the ID before consent", turn_index=2),
        criterion=CONSENT,
        transcript="bad_call",
    )
    llm_router.on_judge(llm_router.verdict("fail", reason="no withdrawal path"), criterion=WITHDRAWAL)
    config = project.write_config(
        [
            project.scenario("good_call", assertions=[PURPOSE], metrics=["UNIV-013"], max_turns=1),
            project.scenario("bad_call", assertions=[CONSENT, WITHDRAWAL], metrics=["UNIV-013"], max_turns=1),
        ]
    )
    out = project.root / "reports" / "impulse.xml"
    result = cli.invoke("run", config, "--junit-xml", out)
    assert result.exit_code == 1, cli.text(result)
    assert f"Wrote {out}" in cli.text(result).replace("\n", "")
    root, suite, cases = _cases(out)
    assert list(cases) == ["good_call", "bad_call"]
    assert suite.get("tests") == "2" and suite.get("failures") == "1" and suite.get("errors") == "0"
    assert root.get("tests") == "2"
    assert cases["good_call"].find("failure") is None and cases["good_call"].find("error") is None
    failure = cases["bad_call"].find("failure")
    assert failure.get("message") == f"{CONSENT} failed (critical) at turn 2: asked for the ID before consent"
    assert failure.get("type") == "fail-on-high"
    # The medium failure is below --fail-on high: reported in system-out, not in the failure.
    assert WITHDRAWAL not in failure.text
    assert f"below --fail-on high: {WITHDRAWAL} failed (medium)" in cases["bad_call"].find("system-out").text
    assert cases["bad_call"].get("classname") == "impulse.config"
    properties = {p.get("name"): p.get("value") for p in suite.find("properties")}
    assert properties["fail_on"] == "high" and properties["exit_code"] == "1"
    assert properties["report"].endswith("report.html") and "\\" not in properties["report"]


def test_junit_error_never_failure_for_no_verdict(impulse_project, llm_router, cli):
    config = _project(impulse_project, llm_router, "critical_no_verdict")
    out = impulse_project.root / "junit.xml"
    result = cli.invoke("run", config, "--junit-xml", out)
    assert result.exit_code == 3, cli.text(result)
    _root, suite, cases = _cases(out)
    case = cases["case"]
    assert case.find("failure") is None
    error = case.find("error")
    assert error is not None and error.get("type") == "inconclusive"
    assert error.get("message").startswith("no verdict: scenario error: critical check")
    assert suite.get("errors") == "1" and suite.get("failures") == "0"


def test_junit_dry_run_skips_every_judged_scenario(impulse_project, llm_router, cli):
    project = impulse_project
    project.write_agent()
    ok = project.scenario("dry_ok", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1)
    config = project.write_config([ok])
    out = project.root / "dry.xml"
    result = cli.invoke("run", config, "--dry-run", "--junit-xml", out)
    assert result.exit_code == 0, cli.text(result)
    _root, suite, cases = _cases(out)
    assert cases["dry_ok"].find("skipped") is not None
    assert suite.get("skipped") == "1"
    assert llm_router.calls("judge") == []


def test_junit_redacts_keys_and_drops_invalid_xml_characters(impulse_project, llm_router, cli, monkeypatch):
    key = "sk-test-junit-1234567890abcdefXYZ"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    project = impulse_project
    project.write_agent(
        f"""
        def respond(user_text, history):
            raise RuntimeError("upstream said: bad key {key} \\x07 bell")
        """
    )
    config = project.write_config([project.scenario("leaky", metrics=["UNIV-013"], max_turns=1)])
    out = project.root / "junit.xml"
    result = cli.invoke("run", config, "--junit-xml", out)
    assert result.exit_code == 3, cli.text(result)
    raw = out.read_bytes().decode("utf-8")
    assert key not in raw and key[:12] not in raw
    assert "[REDACTED]" in raw
    assert "\x07" not in raw
    ET.fromstring(out.read_bytes())   # well-formed


def test_junit_write_failure_is_exit_2(impulse_project, llm_router, cli):
    config = _project(impulse_project, llm_router, "all_pass")
    blocker = impulse_project.root / "blocker"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    result = cli.invoke("run", config, "--junit-xml", blocker / "junit.xml")
    assert result.exit_code == 2, cli.text(result)
    assert "cannot write" in cli.text(result)


def test_render_junit_marks_diverged_as_skipped(run_builder):
    from impulse_evals.junit import render_junit

    b = run_builder
    # ScenarioResult.diverged (Track A) holds why the replay stopped; not None = diverged.
    replayed = b.scenario_result("replayed").model_copy(update={"diverged": "the reply no longer fits"})
    plain = b.scenario_result("plain")
    run = b.run([replayed, plain])
    gate = _gate()
    found = gate.verdicts([("replayed", [replayed]), ("plain", [plain])], "high")
    root = ET.fromstring(render_junit(run, found, level="high"))
    suite = root.find("testsuite")
    cases = {case.get("name"): case for case in suite.findall("testcase")}
    assert cases["replayed"].find("skipped").get("message").startswith("diverged:")
    assert cases["plain"].find("skipped") is None
    assert suite.get("skipped") == "1" and suite.get("failures") == "0"


def test_render_junit_source_and_call_id_properties(run_builder):
    from types import SimpleNamespace

    from impulse_evals.junit import render_junit

    b = run_builder
    result = b.scenario_result("prod_call")
    found = _gate().verdicts([("prod_call", [result])], "high")
    scenario = SimpleNamespace(source="production", call_id="c-102")
    root = ET.fromstring(render_junit(b.run([result]), found, level="high", scenarios={"prod_call": scenario}))
    props = {p.get("name"): p.get("value") for p in root.find("testsuite/testcase/properties")}
    assert props == {"source": "production", "call_id": "c-102"}


def test_real_replay_fields_diverged_reason_and_origin(run_builder):
    """Merge 1: Track A's real fields. ``ScenarioResult.diverged`` is the reason string (not a bool)
    and ``ScenarioResult.origin`` carries source / call_id. A diverged replay is never a failure,
    is skipped in JUnit with its reason, and never counts in a pass rate."""
    from impulse_evals.junit import render_junit
    from impulse_evals.models import ScenarioOrigin, is_diverged

    b = run_builder
    base = b.scenario_result("replayed", assertions=[(CONSENT, "fail")])
    replayed = base.model_copy(update={
        "diverged": "the agent asked for a date; the recorded caller gave an order number",
        "origin": ScenarioOrigin(dataset="prod", call_id="c-7", mode="replay"),
    })
    assert is_diverged(replayed)
    gate = _gate()
    assert gate.is_diverged(replayed) is True
    for level in LEVELS:
        attempt = gate.classify(replayed, level)
        assert attempt.outcome == "diverged"
        assert "order number" in attempt.summary
    found = gate.verdicts([("replayed", [replayed, replayed])], "any")
    assert found[0].outcome == "diverged" and found[0].pass_rate is None
    assert gate.exit_code(found) == 0
    root = ET.fromstring(render_junit(b.run([replayed]), found, level="any"))
    case = root.find("testsuite/testcase")
    assert case.find("failure") is None and case.find("error") is None
    assert case.find("skipped").get("message").startswith("diverged:")
    props = {p.get("name"): p.get("value") for p in case.find("properties")}
    assert props["source"] == "production" and props["call_id"] == "c-7"
    assert props["dataset"] == "prod" and props["mode"] == "replay" and "cluster" not in props
    assert props["diverged"] == "2" and props["failed"] == "0"


# =============================================================================================
# docs/ci-and-pytest.md follows the house style (the shared checks of test_docs_examples.py)
# =============================================================================================


def test_ci_and_pytest_page_follows_the_house_style():
    import test_docs_examples as docs

    page = "ci-and-pytest.md"
    docs.test_page_starts_with_the_spdx_header(page)
    docs.test_page_has_a_one_sentence_intro(page)
    docs.test_page_ends_with_next_steps_links(page)
    docs.test_acronyms_are_spelled_out_on_first_use(page)
    for needed in ("--junit-xml", "exit code 3", "--fail-on"):
        assert needed in (docs.DOCS_DIR / page).read_text(encoding="utf-8").lower()
