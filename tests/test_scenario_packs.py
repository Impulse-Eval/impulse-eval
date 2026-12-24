# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 VITAF Technologies
"""Built-in scenario packs (Track A, step 5)."""

import pytest


def test_every_pack_expands_to_valid_scenarios_graded_against_the_system_prompt():
    from impulse_evals.config import check_scenarios
    from impulse_evals.scenario_packs import expand_pack, pack_names

    for name in pack_names():
        variants = ["spanglish", "hinglish"] if name == "code-switching" else [None]
        for variant in variants:
            scenarios = expand_pack(name, variant=variant)
            assert scenarios
            check_scenarios(scenarios)
            for scenario in scenarios:
                assert scenario.name.startswith("pack_")
                assert "system prompt" in scenario.expected_outcome
                assert scenario.opening_user_message


def test_defaults_are_neutral_and_code_switching_has_no_default_variant():
    from impulse_evals.scenario_packs import PackError, expand_pack

    assert {scenario.language for scenario in expand_pack("spoken-numbers")} == {"en"}
    with pytest.raises(PackError, match="needs a variant: spanglish, hinglish"):
        expand_pack("code-switching")
    assert {s.language for s in expand_pack("code-switching", variant="spanglish")} == {"es-US"}
    assert {s.language for s in expand_pack("code-switching", variant="hinglish")} == {"hi-Latn-IN"}
    assert all(s.code_switching for s in expand_pack("code-switching", variant="hinglish"))


def test_noisy_callers_reuse_the_noise_simulation():
    from impulse_evals.models import NoiseSettings
    from impulse_evals.scenario_packs import expand_pack

    scenarios = expand_pack("noisy-callers", language="en-GB")
    assert all(isinstance(scenario.noise, NoiseSettings) for scenario in scenarios)
    assert all(scenario.name.endswith("_en_gb") for scenario in scenarios)


def test_barge_in_is_planned_not_available():
    from impulse_evals.scenario_packs import PackError, expand_pack

    with pytest.raises(PackError, match="planned"):
        expand_pack("barge-in")


def test_config_scenario_packs_block(impulse_project):
    impulse_project.write_config(
        [impulse_project.scenario("mine")],
        scenario_packs=["spoken-numbers", {"name": "code-switching", "variant": "spanglish"}, {"name": "noisy-callers"}],
    )
    cfg = impulse_project.load()
    names = [scenario.name for scenario in cfg.scenarios]
    assert names[0] == "mine" and "pack_spoken_numbers_phone_in_groups" in names
    assert "pack_code_switching_reschedule_mixed_spanglish" in names
    # Text mode: the noise settings are ignored with the existing warning.
    assert any("noise simulation needs voice mode" in warning for warning in cfg.warnings)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("barge-in", "scenario_packs[0]: barge-in (interruptions) is planned"),
        ("nope", "scenario_packs[0]: unknown scenario pack nope"),
        ({"name": "code-switching"}, "needs a variant"),
        ({"name": "spoken-numbers", "language": "English"}, "invalid language code"),
    ],
)
def test_config_errors(impulse_project, entry, message):
    from impulse_evals.config import ConfigError

    impulse_project.write_config([impulse_project.scenario("mine")], scenario_packs=[entry])
    import re

    with pytest.raises(ConfigError, match=re.escape(message)):
        impulse_project.load()


def test_dry_run_with_a_pack(impulse_project, cli):
    config = impulse_project.write_config([], scenario_packs=["spoken-numbers"])
    result = cli.invoke("run", config, "--dry-run")
    assert result.exit_code == 0, cli.text(result)
    assert "5 scenarios" in cli.text(result)


def test_cli_list_and_show(impulse_project, cli):
    import yaml

    listed = cli.text(cli.invoke("scenario-pack", "list"))
    assert "spoken-numbers" in listed and "code-switching" in listed and "barge-in planned" in listed
    shown = cli.invoke("scenario-pack", "show", "code-switching", "--variant", "hinglish")
    assert shown.exit_code == 0
    data = yaml.safe_load(shown.output)
    assert [item["language"] for item in data] == ["hi-Latn-IN", "hi-Latn-IN"]
    assert cli.invoke("scenario-pack", "show", "code-switching").exit_code == 2
