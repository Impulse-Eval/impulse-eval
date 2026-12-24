# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""The pytest plugin (build spec step 23): entry point ``pytest11`` ``impulse``, the ``impulse``
fixture, and opt-in collection of scenarios as test items (``--impulse-scenarios``).

pytest is a base dependency, so the plugin loads in every session where impulse-evals is installed,
this suite included: importing it must load neither Impulse's config nor LiteLLM, and a session that
does not use it must behave exactly as before. Inner sessions run with ``pytester`` in this process,
so the outer ``llm_router`` mock answers their judge and simulator calls.
"""

import os
import subprocess
import sys
from importlib.metadata import entry_points

import pytest
from conftest import KEY_ENV_VARS, MODEL_ENV_VARS, ImpulseProject

pytest_plugins = ("pytester",)
pytestmark = pytest.mark.skipif(
    bool(os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD")), reason="entry-point plugins are not loaded (PYTEST_DISABLE_PLUGIN_AUTOLOAD)"
)


@pytest.fixture(autouse=True)
def _keep_imported_modules(monkeypatch):
    """pytester removes every module an in-process inner session imported when it ends. A second
    import of numpy, LiteLLM or OpenAI in the same process fails (numpy refuses to load twice;
    package-metadata lookups break), so keep them: inner sessions here import only Impulse, its
    dependencies, and uniquely named agent and test modules."""
    import _pytest.pytester

    monkeypatch.setattr(_pytest.pytester.SysModulesSnapshot, "restore", lambda self: None)

CONSENT = "dpdp.consent_before_pii"   # critical
CRASHING_AGENT = """
def respond(user_text, history):
    raise RuntimeError("agent crashed while answering")
"""


@pytest.fixture
def project(llm_router, pytester, monkeypatch):
    """An ``ImpulseProject`` in the pytester folder; ``llm_router`` (LiteLLM mocked) is set up first."""
    for name in KEY_ENV_VARS + MODEL_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    return ImpulseProject(pytester.path)


def _two_scenarios(project, llm_router, *, crash=False):
    if crash:
        project.write_agent(CRASHING_AGENT)
    else:
        project.write_agent()
    llm_router.on_judge(llm_router.verdict("fail", reason="asked for the ID first", turn_index=2),
                        criterion=CONSENT, transcript="bad_call")
    return project.write_config(
        [
            project.scenario("good_call", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1),
            project.scenario("bad_call", assertions=[CONSENT], metrics=["UNIV-013"], max_turns=1),
        ]
    )


# =============================================================================================
# Registration and a light import
# =============================================================================================


def test_entry_point_is_registered():
    found = [ep for ep in entry_points(group="pytest11") if ep.name == "impulse"]
    assert [ep.value for ep in found] == ["impulse_evals.pytest_plugin"]


def test_plugin_is_loaded_in_this_session(pytestconfig):
    assert pytestconfig.pluginmanager.has_plugin("impulse")


def test_importing_the_plugin_loads_no_impulse_internals_and_no_litellm():
    code = (
        "import sys, impulse_evals.pytest_plugin; "
        "print(sorted(m for m in sys.modules if m.startswith(('litellm', 'impulse_evals.'))))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "['impulse_evals.pytest_plugin']"


def test_an_unrelated_session_is_unchanged(pytester):
    pytester.makepyfile("def test_plain():\n    assert True\n")
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    assert pytester.runpytest("-p", "no:impulse").ret == 0


def test_help_lists_the_options(pytester):
    result = pytester.runpytest("--help")
    result.stdout.fnmatch_lines(["*--impulse-config*", "*--impulse-fail-on*", "*--impulse-scenarios*"])


# =============================================================================================
# The impulse fixture
# =============================================================================================


def test_fixture_check_passes_and_fails_like_impulse_run(project, pytester, llm_router):
    _two_scenarios(project, llm_router)
    pytester.makepyfile(
        """
        def test_good(impulse):
            run = impulse.check("config.yaml", scenario="good_call")
            assert run.passed == 1

        def test_bad(impulse):
            impulse.check("config.yaml", scenario="bad_call")

        def test_bad_fails_at_critical_too(impulse):
            run = impulse.run(scenario="bad_call")
            impulse.assert_passed(run, fail_on="critical")
        """
    )
    result = pytester.runpytest("--impulse-config", "config.yaml", "--junitxml", "inner.xml")
    result.assert_outcomes(passed=1, failed=2)
    result.stdout.fnmatch_lines([
        "*AssertionError: run * failed at --fail-on high:*",
        f"*bad_call: {CONSENT} failed (critical) at turn 2: asked for the ID first*",
    ])
    assert "impulse_run_id" in (pytester.path / "inner.xml").read_text(encoding="utf-8")


def test_fixture_no_verdict_is_not_a_pass(project, pytester, llm_router):
    _two_scenarios(project, llm_router, crash=True)
    pytester.makepyfile(
        """
        def test_crash(impulse):
            impulse.check("config.yaml", scenario="good_call")
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*ImpulseInconclusive: run * no verdict (not a pass, not a judged failure)*"])
    assert not any(line.startswith("E") and "AssertionError" in line for line in result.outlines), result.outlines

    pytester.makeini("[pytest]\nimpulse_inconclusive = skip\n")
    result = pytester.runpytest()
    result.assert_outcomes(skipped=1)


def test_fixture_without_a_config_is_a_usage_error(pytester):
    pytester.makepyfile(
        """
        def test_no_config(impulse):
            impulse.run()
        """
    )
    result = pytester.runpytest()
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*impulse fixture: no config given*"])


def test_ini_config_is_relative_to_the_rootdir(project, pytester, llm_router):
    _two_scenarios(project, llm_router)
    pytester.makeini("[pytest]\nimpulse_config = config.yaml\nimpulse_fail_on = critical\n")
    pytester.makepyfile(
        """
        def test_default_config(impulse):
            assert impulse.fail_on == "critical"
            run = impulse.run(scenario="good_call")
            assert run.total_scenarios == 1
        """
    )
    pytester.runpytest().assert_outcomes(passed=1)


def test_bad_fail_on_level_is_rejected(pytester):
    pytester.makepyfile("def test_x():\n    pass\n")
    result = pytester.runpytest("--impulse-fail-on", "sometimes")
    assert result.ret == pytest.ExitCode.USAGE_ERROR


# =============================================================================================
# Scenarios as test items
# =============================================================================================


def test_scenarios_are_collected_and_the_config_runs_once(project, pytester, llm_router):
    _two_scenarios(project, llm_router)
    collected = pytester.runpytest("--impulse-scenarios", "config.yaml", "--collect-only", "-q")
    collected.stdout.fnmatch_lines(["config.yaml::good_call", "config.yaml::bad_call"])

    result = pytester.runpytest("--impulse-scenarios", "config.yaml", "-p", "no:cacheprovider")
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines([f"*bad_call: {CONSENT} failed (critical) at turn 2*"])
    run_folders = [p for p in (pytester.path / ".impulse" / "runs").iterdir() if (p / "run.json").is_file()]
    assert len(run_folders) == 1, "the config ran once for both items (plus the collect-only run: none)"


def test_scenarios_are_not_collected_without_the_option(project, pytester, llm_router):
    _two_scenarios(project, llm_router)
    pytester.makepyfile("def test_plain():\n    assert True\n")
    result = pytester.runpytest(".")
    result.assert_outcomes(passed=1)
    assert not (pytester.path / ".impulse").exists()


def test_a_config_error_is_a_collection_error(project, pytester):
    project.write_agent()
    bad = project.scenario("bad")
    bad["metrics"] = ["UNIV-999"]
    project.write_config([bad])
    result = pytester.runpytest("--impulse-scenarios", "config.yaml")
    assert result.ret == pytest.ExitCode.INTERRUPTED
    result.stdout.fnmatch_lines(["*scenarios[[]0[]].metrics[[]0[]]*"])


def test_assert_passed_never_passes_a_run_that_only_diverged(request, run_builder):
    from impulse_evals.models import ScenarioResult
    from impulse_evals.pytest_plugin import ImpulseFixture

    class Replay(ScenarioResult):
        outcome: str = "diverged"

    b = run_builder
    replayed = Replay(**b.scenario_result("replayed").model_dump())
    fixture = ImpulseFixture(request)
    with pytest.raises(pytest.skip.Exception, match="diverged"):
        fixture.assert_passed(b.run([replayed]))
    fixture.assert_passed(b.run([replayed, b.scenario_result("plain")]))   # a real pass alongside: passes
