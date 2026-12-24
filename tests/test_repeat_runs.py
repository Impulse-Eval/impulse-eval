# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Repeat runs and flakiness (build spec step 21): ``impulse run --repeat N`` and ``--pass-rate``.

Every scenario runs N times in one run folder (``name #1`` ... ``name #N``); the pass rate per
scenario counts only repeats with a verdict; a scenario is flaky when one repeat passed and one
failed. ``--pass-rate R`` (default 1: every repeat must pass) is the threshold ``--fail-on``
applies per scenario. A repeat with no verdict is never counted as a pass or as a fail: when it
could decide the threshold, the scenario is inconclusive (exit 3).
"""

import json
import xml.etree.ElementTree as ET

import pytest

CONSENT = "dpdp.consent_before_pii"   # critical


def _gate():
    from impulse_evals import gate

    return gate


# =============================================================================================
# plan_repeats
# =============================================================================================


def test_plan_repeats_expands_and_keeps_names_unique(impulse_project):
    from impulse_evals.repeat import plan_repeats

    project = impulse_project
    project.write_config([project.scenario("refund"), project.scenario("refund #1"), project.scenario("other")])
    cfg = project.load()
    same = plan_repeats(cfg, 1)
    assert same.config is cfg and same.names == {"refund": ["refund"], "refund #1": ["refund #1"], "other": ["other"]}

    plan = plan_repeats(cfg, 2)
    names = [scenario.name for scenario in plan.config.scenarios]
    assert names == ["refund #1'", "refund #2", "refund #1 #1", "refund #1 #2", "other #1", "other #2"]
    assert len(set(names)) == len(names)
    assert plan.names["refund"] == ["refund #1'", "refund #2"]
    assert [scenario.name for scenario in cfg.scenarios] == ["refund", "refund #1", "other"]   # untouched
    assert plan.config.scenarios[0].persona == cfg.scenarios[0].persona
    with pytest.raises(ValueError):
        plan_repeats(cfg, 0)


def test_group_results_puts_unknown_names_in_their_own_group(run_builder):
    from impulse_evals.repeat import RepeatPlan, group_results

    b = run_builder
    run = b.run([b.scenario_result("a #1"), b.scenario_result("extra"), b.scenario_result("a #2")])
    plan = RepeatPlan(config=None, repeat=2, names={"a": ["a #1", "a #2"]})
    groups = group_results(plan, run)
    assert [(name, [r.scenario_name for r in results]) for name, results in groups] == [
        ("a", ["a #1", "a #2"]),
        ("extra", ["extra"]),
    ]


# =============================================================================================
# Pass rate, threshold, flakiness (gate.verdicts)
# =============================================================================================


def _results(b, *outcomes):
    made = []
    for index, outcome in enumerate(outcomes):
        name = f"s #{index + 1}"
        if outcome == "pass":
            made.append(b.scenario_result(name))
        elif outcome == "fail":
            made.append(b.scenario_result(name, assertions=[(CONSENT, "fail", {"turn_index": 3})]))
        elif outcome == "none":
            made.append(b.scenario_result(name, error="RateLimitError: quota"))
        elif outcome == "diverged":
            from impulse_evals.models import ScenarioResult

            class Replay(ScenarioResult):
                outcome: str = "diverged"

            made.append(Replay(**b.scenario_result(name).model_dump()))
    return made


@pytest.mark.parametrize(
    "outcomes, rate, expected",
    [
        (("pass", "pass", "pass"), None, "pass"),
        (("pass", "pass", "fail"), None, "fail"),
        (("pass", "pass", "fail"), 0.6, "pass"),
        (("pass", "pass", "fail"), 0.7, "fail"),
        (("pass", "pass", "none"), None, "inconclusive"),   # the missing verdict could be a fail
        (("pass", "pass", "none"), 0.6, "pass"),            # even as a fail: 2/3 >= 0.6
        (("pass", "fail", "none"), 0.5, "inconclusive"),    # 1/3 or 2/3 around 0.5
        (("pass", "fail", "none"), 0.7, "fail"),            # even as a pass: 2/3 < 0.7
        (("none", "none"), 0.0, "inconclusive"),            # no verdict at all is never a pass
        (("pass", "pass", "diverged"), None, "pass"),       # diverged is not counted
        (("diverged", "diverged"), None, "diverged"),
        (("fail",), 0.0, "pass"),                           # a threshold of 0 tolerates every failure
    ],
)
def test_scenario_outcome_against_the_threshold(run_builder, outcomes, rate, expected):
    found = _gate().verdicts([("s", _results(run_builder, *outcomes))], "high", rate)
    assert found[0].outcome == expected


def test_pass_rate_and_flaky(run_builder):
    verdict = _gate().verdicts([("s", _results(run_builder, "pass", "fail", "none", "diverged", "pass"))], "high")[0]
    assert (verdict.passed, verdict.failed, verdict.inconclusive, verdict.diverged) == (2, 1, 1, 1)
    assert verdict.pass_rate == pytest.approx(2 / 3)   # no-verdict and diverged repeats are not counted
    assert verdict.flaky is True
    steady = _gate().verdicts([("s", _results(run_builder, "fail", "none", "fail"))], "high")[0]
    assert steady.flaky is False and steady.pass_rate == 0.0
    nothing = _gate().verdicts([("s", _results(run_builder, "none"))], "high")[0]
    assert nothing.pass_rate is None


def test_invalid_threshold_is_rejected(run_builder):
    with pytest.raises(ValueError):
        _gate().verdicts([("s", _results(run_builder, "pass"))], "high", 1.5)


def test_describe_a_failed_repeated_scenario(run_builder):
    gate = _gate()
    verdict = gate.verdicts([("s", _results(run_builder, "pass", "fail", "fail"))], "high", 0.5)[0]
    assert gate.describe_verdict(verdict, "high") == (
        f"s: passed 1 of 3 repeats with a verdict, below --pass-rate 0.5 at --fail-on high; "
        f"first: critical assertion failed: {CONSENT}"
    )


# =============================================================================================
# impulse run --repeat
# =============================================================================================


def _flaky_project(project, llm_router, fails=1):
    """One scenario judged on the critical consent rule; the judge fails it on the first ``fails`` calls."""
    project.write_agent()
    llm_router.on_judge(llm_router.verdict("fail", reason="asked for the ID first", turn_index=2),
                        criterion=CONSENT, times=fails)
    return project.write_config([project.scenario("refund", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1)])


def test_repeat_runs_every_scenario_n_times_in_one_run(impulse_project, llm_router, cli):
    config = _flaky_project(impulse_project, llm_router)
    junit = impulse_project.root / "junit.xml"
    result = cli.invoke("run", config, "--repeat", "3", "--junit-xml", junit)
    assert result.exit_code == 1, result.output
    run = impulse_project.read_run()
    assert [r.scenario_name for r in run.scenario_results] == ["refund #1", "refund #2", "refund #3"]
    assert [r.passed for r in run.scenario_results] == [False, True, True]
    assert len(llm_router.judge_calls_for(CONSENT)) == 3
    flaky = "Flaky scenario refund: passed 2 and failed 1 of 3 repeats at --fail-on high"
    assert flaky in run.warnings
    lines = result.output.splitlines()
    assert "  FAIL        refund  2/3 passed (67%)  FLAKY" in lines, lines
    assert "Flaky scenarios: 1" in lines
    assert (
        f"  - refund: passed 2 of 3 repeats with a verdict, below --pass-rate 1 at --fail-on high; "
        f"first: critical assertion failed: {CONSENT}" in lines
    ), lines

    document = json.loads((impulse_project.only_run_dir() / "repeat.json").read_text(encoding="utf-8"))
    assert document["repeat"] == 3 and document["fail_on"] == "high" and document["min_pass_rate"] == 1.0
    (entry,) = document["scenarios"]
    assert entry["name"] == "refund" and entry["flaky"] is True and entry["outcome"] == "fail"
    assert entry["pass_rate"] == pytest.approx(2 / 3)
    assert [a["outcome"] for a in entry["attempts"]] == ["fail", "pass", "pass"]

    suite = ET.parse(junit).getroot().find("testsuite")
    (case,) = suite.findall("testcase")
    assert case.get("name") == "refund"
    props = {p.get("name"): p.get("value") for p in case.find("properties")}
    assert props["repeats"] == "3" and props["passed"] == "2" and props["flaky"] == "true"
    assert props["pass_rate"] == "0.6667"
    failure = case.find("failure")
    assert failure.get("message").startswith("pass rate 67% (2 of 3) is below 100%; repeat 1 of 3: ")
    assert f"{CONSENT} failed (critical) at turn 2" in failure.get("message")
    suite_props = {p.get("name"): p.get("value") for p in suite.find("properties")}
    assert suite_props["repeat"] == "3"


def test_min_pass_rate_tolerates_a_flaky_failure(impulse_project, llm_router, cli):
    config = _flaky_project(impulse_project, llm_router)
    result = cli.invoke("run", config, "--repeat", "3", "--pass-rate", "0.6")
    assert result.exit_code == 0, result.output
    assert "  PASS        refund  2/3 passed (67%)  FLAKY" in result.output.splitlines()


def test_min_pass_rate_does_not_count_a_missing_verdict_as_a_pass(impulse_project, llm_router, cli):
    project = impulse_project
    project.write_agent()
    llm_router.on_judge(None, criterion=CONSENT, times=1)   # repeat 1: no verdict
    config = project.write_config([project.scenario("refund", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1)])
    result = cli.invoke("run", config, "--repeat", "2")
    assert result.exit_code == 3, result.output
    assert "  NO VERDICT  refund  1/1 passed (100%), 1 no verdict" in result.output.splitlines()
    result = cli.invoke("run", config, "--repeat", "2", "--pass-rate", "0.5")   # 1 of 2 is enough
    assert result.exit_code == 0, result.output


def test_repeat_without_flag_writes_no_repeat_file(impulse_project, llm_router, cli):
    config = _flaky_project(impulse_project, llm_router, fails=0)
    result = cli.invoke("run", config)
    assert result.exit_code == 0, result.output
    run_dir = impulse_project.only_run_dir()
    assert not (run_dir / "repeat.json").exists()
    assert [r.scenario_name for r in impulse_project.read_run().scenario_results] == ["refund"]
    assert "Repeat runs" not in result.output


@pytest.mark.parametrize("args", [("--repeat", "0"), ("--pass-rate", "1.5"), ("--pass-rate", "-0.1")])
def test_invalid_repeat_options_are_usage_errors(impulse_project, llm_router, cli, args):
    config = _flaky_project(impulse_project, llm_router)
    result = cli.invoke("run", config, *args)
    assert result.exit_code == 2, result.output
    assert impulse_project.run_dirs() == []


def test_dry_run_with_repeat(impulse_project, llm_router, cli):
    config = _flaky_project(impulse_project, llm_router)
    result = cli.invoke("run", config, "--dry-run", "--repeat", "2")
    assert result.exit_code == 0, result.output
    assert [r.scenario_name for r in impulse_project.read_run().scenario_results] == ["refund #1", "refund #2"]
    assert llm_router.calls("judge") == []
    lines = result.output.splitlines()
    assert "Repeat runs: 2 per scenario (dry run: nothing was judged, so there is no pass rate)" in lines
    assert not any("passed (" in line for line in lines), lines   # no pass rate for a dry run
    document = json.loads((impulse_project.only_run_dir() / "repeat.json").read_text(encoding="utf-8"))
    assert document["dry_run"] is True
