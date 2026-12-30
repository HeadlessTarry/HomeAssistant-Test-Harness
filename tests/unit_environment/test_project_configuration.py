"""Which of a project's own settings the unit test environment keeps, and when it refuses to start."""

from pathlib import Path

import pytest

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError, RestCommandResponse
from ha_integration_test_harness.unit.client import running_home_assistant

LONDON = 'homeassistant:\n  time_zone: "Europe/London"\n'
UNRELATED_REFERENCE = "rest_command:\n  other:\n    url: !secret token\n"
TIME_ZONE_BY_REFERENCE = "homeassistant:\n  time_zone: !secret tz\n"


def write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(content, encoding="utf-8")


@pytest.fixture
def project(config_root: Path, request: pytest.FixtureRequest) -> None:
    """A project's files, written before ``home_assistant`` starts."""
    write(config_root, request.param)


@pytest.mark.parametrize(
    "project",
    [
        pytest.param({"configuration.yaml": LONDON + UNRELATED_REFERENCE, "fakesecrets.yaml": "token: fake\n"}, id="only fakesecrets"),
        pytest.param({"configuration.yaml": LONDON + UNRELATED_REFERENCE, "secrets.yaml": "token: real\n"}, id="only secrets"),
        pytest.param({"configuration.yaml": LONDON + UNRELATED_REFERENCE}, id="neither"),
        pytest.param({"configuration.yaml": LONDON + "automation: !include automations.yaml\n"}, id="missing include"),
        pytest.param({"configuration.yaml": LONDON + "  packages:\n    one: !include one.yaml\n"}, id="missing package"),
        pytest.param({"configuration.yaml": "homeassistant: !include core.yaml\n", "core.yaml": 'time_zone: "Europe/London"\npackages:\n  one: !include one.yaml\n'}, id="included section"),
    ],
    indirect=True,
)
@pytest.mark.usefixtures("project")
def test_the_time_zone_survives_what_it_does_not_use(home_assistant: HomeAssistant) -> None:
    assert home_assistant.get_config()["time_zone"] == "Europe/London"


@pytest.mark.parametrize(
    ("project", "time_zone"),
    [
        pytest.param({"configuration.yaml": TIME_ZONE_BY_REFERENCE, "fakesecrets.yaml": "tz: Asia/Tokyo\n"}, "Asia/Tokyo", id="fakesecrets"),
        pytest.param({"configuration.yaml": TIME_ZONE_BY_REFERENCE, "fakesecrets.yaml": "tz: Asia/Tokyo\n", "secrets.yaml": "tz: Europe/Paris\n"}, "Europe/Paris", id="secrets wins"),
    ],
    indirect=["project"],
)
@pytest.mark.usefixtures("project")
def test_a_secret_time_zone(home_assistant: HomeAssistant, time_zone: str) -> None:
    assert home_assistant.get_config()["time_zone"] == time_zone


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        pytest.param({"configuration.yaml": TIME_ZONE_BY_REFERENCE}, "Secret tz not defined", id="undefined secret"),
        pytest.param({"configuration.yaml": TIME_ZONE_BY_REFERENCE, "secrets.yaml": "other: x\n", "fakesecrets.yaml": "tz: Asia/Tokyo\n"}, "Secret tz not defined", id="secrets.yaml is used alone"),
        pytest.param({"configuration.yaml": "homeassistant: !include core.yaml\n"}, r"core\.yaml", id="missing section file"),
        pytest.param({"configuration.yaml": "homeassistant: [\n"}, r"configuration\.yaml.*line \d", id="malformed"),
        pytest.param({"configuration.yaml": "homeassistant: nonsense\n"}, "expected a mapping", id="section is not a mapping"),
    ],
)
def test_unreadable_core_settings_fail_with_the_reason(config_root: Path, files: dict[str, str], reason: str) -> None:
    write(config_root, files)

    # What the home_assistant fixture runs, so that its failure can be caught
    with pytest.raises(HomeAssistantClientError, match=f"(?s){reason}"), running_home_assistant():
        pass


def test_a_project_with_no_configuration_runs_with_home_assistants_defaults(config_root: Path) -> None:
    (config_root / "configuration.yaml").unlink()

    with running_home_assistant() as home_assistant:
        assert home_assistant.get_config()["time_zone"] == "UTC"


@pytest.mark.parametrize(
    "project",
    [
        pytest.param({"configuration.yaml": "rest_command:\n  get_price:\n    url: http://prices.invalid\n  other:\n    url: !secret token\nautomation: !include automations.yaml\n"}, id="inline"),
        pytest.param(
            {
                "configuration.yaml": "rest_command: !include rest.yaml\nrest_command more: !include missing.yaml\n",
                "rest.yaml": "get_price:\n  url: http://prices.invalid\nother:\n  url: !secret token\n",
            },
            id="included",
        ),
    ],
    indirect=True,
)
@pytest.mark.usefixtures("project")
def test_a_rest_command_is_stubbed_despite_what_it_does_not_use(home_assistant: HomeAssistant) -> None:
    home_assistant.given_a_rest_command_response("rest_command.get_price", RestCommandResponse(content={"price": 7}))

    assert home_assistant.call_action_with_response("rest_command", "get_price")["content"] == {"price": 7}


@pytest.mark.parametrize(
    ("project", "reason"),
    [
        pytest.param({"configuration.yaml": "rest_command:\n  get_price:\n    url: !secret price_url\n"}, "Secret price_url not defined", id="undefined secret"),
        pytest.param({"configuration.yaml": "rest_command: !include rest.yaml\n"}, r"rest\.yaml", id="missing file"),
    ],
    indirect=["project"],
)
@pytest.mark.usefixtures("project")
def test_a_rest_command_that_cannot_be_read_fails_with_the_reason(home_assistant: HomeAssistant, reason: str) -> None:
    with pytest.raises(HomeAssistantClientError, match=f"(?s){reason}"):
        home_assistant.given_a_rest_command_response("rest_command.get_price", RestCommandResponse())


@pytest.mark.parametrize("project", [{"fakesecrets.yaml": "greeting: hello\n", "templates.yaml": "sensor:\n  - name: Greeting\n    state: !secret greeting\n"}], indirect=True)
@pytest.mark.usefixtures("project")
def test_a_template_definition_file_takes_a_secret_from_fakesecrets(home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities("templates.yaml")

    home_assistant.assert_entity_state("sensor.greeting", "hello")


@pytest.mark.parametrize(
    "project",
    [
        pytest.param({"configuration.yaml": 'homeassistant:\n  time_zone:\t"Europe/London"\n'}, id="tab after a key"),
        pytest.param(
            {"configuration.yaml": "homeassistant: !include_dir_merge_named core\n", "core/a.yaml": 'time_zone: "Europe/London"\n', "core/b.yaml": "packages:\n  one: !include one.yaml\n"},
            id="merged folder",
        ),
    ],
    indirect=True,
)
@pytest.mark.usefixtures("project")
def test_the_time_zone_of_a_configuration_home_assistant_can_read(home_assistant: HomeAssistant) -> None:
    assert home_assistant.get_config()["time_zone"] == "Europe/London"


@pytest.mark.parametrize(
    "project",
    [{"configuration.yaml": "homeassistant:\n  elevation: !secret height\n  latitude: !secret unset\n", "fakesecrets.yaml": "height: 12.5\nunset:\n"}],
    indirect=True,
)
@pytest.mark.usefixtures("project")
def test_a_fake_secret_keeps_its_type(home_assistant: HomeAssistant) -> None:
    assert home_assistant.get_config()["elevation"] == 12


@pytest.mark.parametrize(
    ("project", "reason"),
    [
        pytest.param({"configuration.yaml": "rest_command:\n  get_price:\n    method: get\n"}, "url", id="invalid definition"),
    ],
    indirect=["project"],
)
@pytest.mark.usefixtures("project")
def test_an_invalid_rest_command_fails_with_the_reason(home_assistant: HomeAssistant, reason: str) -> None:
    with pytest.raises(HomeAssistantClientError, match=reason):
        home_assistant.given_a_rest_command_response("rest_command.get_price", RestCommandResponse())


@pytest.mark.parametrize(
    "project",
    [{"configuration.yaml": "rest_command: !include_dir_merge_named rest\n", "rest/a.yaml": "get_price:\n  url: http://prices.invalid\n", "rest/b.yaml": "other:\n  url: !secret token\n"}],
    indirect=True,
)
@pytest.mark.usefixtures("project")
def test_a_rest_command_in_a_merged_folder_is_stubbed(home_assistant: HomeAssistant) -> None:
    home_assistant.given_a_rest_command_response("rest_command.get_price", RestCommandResponse(content={"price": 7}))

    assert home_assistant.call_action_with_response("rest_command", "get_price")["content"] == {"price": 7}


@pytest.mark.parametrize(
    "project",
    [
        {
            "configuration.yaml": "rest_command: !include_dir_named rest\n",
            "rest/get_price.yaml": "url: http://prices.invalid\n",
            "rest/unresolved.yaml": "url: !secret token\n",
            "rest/malformed.yaml": "url: [\n",
        }
    ],
    indirect=True,
)
@pytest.mark.usefixtures("project")
def test_a_rest_command_in_its_own_file_of_a_folder_is_stubbed(home_assistant: HomeAssistant) -> None:
    home_assistant.given_a_rest_command_response("rest_command.get_price", RestCommandResponse(content={"price": 7}))

    assert home_assistant.call_action_with_response("rest_command", "get_price")["content"] == {"price": 7}


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"configuration.yaml": "homeassistant: !include core.yaml\n", "core.yaml": "!include core.yaml\n"}, id="section"),
        pytest.param({"configuration.yaml": "homeassistant:\n  time_zone: !include tz.yaml\n", "tz.yaml": "!include tz.yaml\n"}, id="setting"),
    ],
)
def test_files_that_include_each_other_fail_with_the_reason(config_root: Path, files: dict[str, str]) -> None:
    write(config_root, files)

    with pytest.raises(HomeAssistantClientError, match="include each other"), running_home_assistant():
        pass
