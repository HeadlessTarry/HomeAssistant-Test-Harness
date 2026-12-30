"""Template entities loaded into the unit test environment."""

import time as time_module
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError, RestCommandResponse, TimeMachine

REAL_YEAR = datetime.now(UTC).year

DOUBLE = {"sensor": [{"name": "Double", "state": "{{ states('sensor.input') | int(0) * 2 }}", "attributes": {"source": "{{ states('sensor.input') }}"}}]}


def test_a_dict_definition_renders_from_the_states_the_test_sets(home_assistant: HomeAssistant) -> None:
    home_assistant.given_an_entity("sensor.input", "21")

    home_assistant.given_template_entities(DOUBLE)

    home_assistant.assert_entity_state("sensor.double", "42", expected_attributes={"source": 21})


def test_a_yaml_definition_is_read_from_the_configuration_root(config_root: Path, home_assistant: HomeAssistant) -> None:
    (config_root / "templates.yaml").write_text("- binary_sensor:\n    - name: Hot\n      state: \"{{ states('sensor.temp') | float > 25 }}\"\n", encoding="utf-8")
    home_assistant.given_an_entity("sensor.temp", "30")

    home_assistant.given_template_entities("templates.yaml")

    home_assistant.assert_entity_state("binary_sensor.hot", "on")


def test_several_definitions_load_over_several_calls_and_read_each_other(home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities(
        DOUBLE,
        {"triggers": [{"trigger": "state", "entity_id": "sensor.double"}], "sensor": [{"name": "Quadruple", "state": "{{ states('sensor.double') | int(0) * 2 }}"}]},
    )
    home_assistant.given_template_entities({"sensor": [{"name": "Octuple", "state": "{{ states('sensor.quadruple') | int(0) * 2 }}"}]})

    home_assistant.set_state("sensor.input", "1")

    home_assistant.assert_entity_state("sensor.octuple", "8")


def test_a_state_trigger_and_variables_and_this(home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities(
        {
            "triggers": [{"trigger": "state", "entity_id": "binary_sensor.button"}],
            "variables": {"step": 5},
            "sensor": [{"name": "Count", "state": "{{ (this.state | int(0) if this is defined else 0) + step }}"}],
        }
    )
    home_assistant.given_an_entity("binary_sensor.button", "off")
    home_assistant.set_state("binary_sensor.button", "on")

    home_assistant.assert_entity_state("sensor.count", "10")


def test_an_event_trigger(home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities(
        {"triggers": [{"trigger": "event", "event_type": "doorbell"}], "sensor": [{"name": "Last caller", "state": "{{ trigger.event.data.who }}"}]},
        {
            "triggers": [{"trigger": "state", "entity_id": "sensor.who"}],
            "actions": [{"event": "doorbell", "event_data": {"who": "{{ trigger.to_state.state }}"}}],
            "sensor": [{"name": "Relay", "state": "sent"}],
        },
    )

    home_assistant.set_state("sensor.who", "postman")

    home_assistant.assert_entity_state("sensor.last_caller", "postman")


def test_a_time_pattern_trigger_fires_as_time_advances(home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
    time_machine.jump_to_next(hour=10, minute=2, second=0)
    home_assistant.given_template_entities({"triggers": [{"trigger": "time_pattern", "minutes": "/5"}], "sensor": [{"name": "Tick", "state": "{{ now().minute }}"}]})

    time_machine.fast_forward(timedelta(minutes=3))

    home_assistant.assert_entity_state("sensor.tick", "5")


def test_delay_on(home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
    home_assistant.given_an_entity("binary_sensor.motion", "off")
    home_assistant.given_template_entities({"binary_sensor": [{"name": "Occupied", "state": "{{ is_state('binary_sensor.motion', 'on') }}", "delay_on": {"minutes": 5}}]})
    home_assistant.set_state("binary_sensor.motion", "on")
    time_machine.fast_forward(timedelta(minutes=4))
    home_assistant.assert_entity_state("binary_sensor.occupied", "off")

    time_machine.fast_forward(timedelta(minutes=2))

    home_assistant.assert_entity_state("binary_sensor.occupied", "on")


def test_templates_that_select_by_label_and_by_area(home_assistant: HomeAssistant) -> None:
    home_assistant.given_an_entity("binary_sensor.window", "on").in_area("kitchen").with_labels(["opening"])
    home_assistant.given_template_entities(
        {
            "sensor": [
                {"name": "Open labelled", "state": "{{ label_entities('opening') | select('is_state', 'on') | list | count }}"},
                {"name": "Open in kitchen", "state": "{{ area_entities('kitchen') | select('is_state', 'on') | list | count }}"},
            ]
        }
    )

    home_assistant.assert_entity_state("sensor.open_labelled", "1")
    home_assistant.assert_entity_state("sensor.open_in_kitchen", "1")


def test_a_macro_from_the_projects_custom_templates(config_root: Path, home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities({"sensor": [{"name": "Greeting", "state": "{% from 'greet.jinja' import greet %}{{ greet('rat') }}"}]})

    home_assistant.assert_entity_state("sensor.greeting", "hello rat")


def test_actions_that_use_a_stubbed_response(home_assistant: HomeAssistant) -> None:
    home_assistant.given_an_action_response("weather.get_forecasts", {"weather.home": {"forecast": [{"temperature": 4}]}})
    home_assistant.given_template_entities(
        {
            "triggers": [{"trigger": "state", "entity_id": "sensor.go"}],
            "actions": [{"action": "weather.get_forecasts", "target": {"entity_id": "weather.home"}, "data": {"type": "daily"}, "response_variable": "forecasts"}],
            "sensor": [{"name": "Tomorrow", "state": "{{ forecasts['weather.home'].forecast[0].temperature }}"}],
        }
    )

    home_assistant.set_state("sensor.go", "now")

    home_assistant.assert_entity_state("sensor.tomorrow", "4")


def test_an_input_the_test_never_set_behaves_as_in_home_assistant(home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities(DOUBLE)

    home_assistant.assert_entity_state("sensor.double", "0", expected_attributes={"source": "unknown"})


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        ({"sensor": [{"name": "No state"}]}, "state"),
        ({"sensor": [{"name": "Bad", "state": "{{ 1 +"}]}, "invalid template"),
        ({"triggers": [{"trigger": "nonsense"}], "sensor": [{"name": "Bad", "state": "1"}]}, "nonsense"),
        ({"triggers": [{"trigger": "event", "event_type": "x"}], "actions": [{"nonsense": 1}], "sensor": [{"name": "Bad", "state": "1"}]}, "nonsense|Unable to determine action"),
        ({"sensor": [{"name": "One", "unique_id": "same", "state": "1"}, {"name": "Two", "unique_id": "same", "state": "2"}]}, "unique"),
    ],
)
def test_an_invalid_definition_fails_at_load_with_home_assistants_message(home_assistant: HomeAssistant, definition: dict[str, Any], message: str) -> None:
    with pytest.raises(HomeAssistantClientError, match=message):
        home_assistant.given_template_entities(definition)


def test_history_assertions_are_not_supported(home_assistant: HomeAssistant) -> None:
    window = (time(1), time(2))

    with pytest.raises(HomeAssistantClientError, match="does not support assert_entity_was_in_state"):
        home_assistant.assert_entity_was_in_state("sensor.any", "on", between=window)


def test_a_failed_state_assertion_reports_expected_and_actual_without_history(home_assistant: HomeAssistant) -> None:
    home_assistant.set_state("sensor.any", "off")

    with pytest.raises(AssertionError) as failure:
        home_assistant.assert_entity_state("sensor.any", "on", timeout=0)

    assert str(failure.value) == "Entity sensor.any did not reach expected conditions within 0s. state did not match 'on' (current: 'off')"


@pytest.mark.parametrize("run", [1, 2])
def test_nothing_leaks_between_unit_tests(home_assistant: HomeAssistant, time_machine: TimeMachine, run: int) -> None:
    assert home_assistant.get_state("sensor.leftover") is None
    assert time_machine.get_current_local_time().year == REAL_YEAR
    home_assistant.set_state("sensor.leftover", str(run))
    time_machine.fast_forward(timedelta(days=400))


def test_the_process_clock_is_real_again_after_a_unit_test() -> None:
    assert time_module.time.__module__ == "time"


def test_a_rest_command_stub_answers_a_call_from_a_definitions_actions(config_root: Path, home_assistant: HomeAssistant) -> None:
    (config_root / "configuration.yaml").write_text("rest_command:\n  get_price:\n    url: http://prices.invalid/now\n  unstubbed:\n    url: http://prices.invalid/other\n", encoding="utf-8")
    home_assistant.given_a_rest_command_response("rest_command.get_price", RestCommandResponse(content={"price": 7}))
    home_assistant.given_template_entities(
        {
            "triggers": [{"trigger": "state", "entity_id": "sensor.go"}],
            "actions": [{"action": "rest_command.get_price", "response_variable": "reply"}],
            "sensor": [{"name": "Price", "state": "{{ reply.content.price }}"}],
        }
    )

    home_assistant.set_state("sensor.go", "now")

    home_assistant.assert_entity_state("sensor.price", "7")
    home_assistant.assert_rest_command_called("rest_command.get_price")
    with pytest.raises(HomeAssistantClientError):
        home_assistant.call_action("rest_command", "unstubbed")


def test_a_second_rest_command_stub_keeps_the_first(config_root: Path, home_assistant: HomeAssistant) -> None:
    (config_root / "configuration.yaml").write_text("rest_command:\n  one:\n    url: http://a.invalid\n  two:\n    url: http://b.invalid\n", encoding="utf-8")
    home_assistant.given_a_rest_command_response("rest_command.one", RestCommandResponse(content={"n": 1}))
    home_assistant.given_a_rest_command_response("rest_command.two", RestCommandResponse(content={"n": 2}))

    assert home_assistant.call_action_with_response("rest_command", "one")["content"] == {"n": 1}
    assert home_assistant.call_action_with_response("rest_command", "two")["content"] == {"n": 2}


def test_a_stub_for_a_rest_command_the_project_does_not_define_is_rejected(home_assistant: HomeAssistant) -> None:
    with pytest.raises(HomeAssistantClientError, match=r"rest_command\.missing is not defined"):
        home_assistant.given_a_rest_command_response("rest_command.missing", RestCommandResponse())


def test_time_can_advance_to_a_sun_preset(home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
    time_machine.advance_to_preset("sunrise")

    home_assistant.assert_entity_state("sun.sun", "above_horizon")


@pytest.fixture
def tokyo(config_root: Path) -> None:
    """A project in another time zone, written before ``home_assistant`` starts."""
    (config_root / "configuration.yaml").write_text("homeassistant:\n  time_zone: Asia/Tokyo\n", encoding="utf-8")


@pytest.mark.usefixtures("tokyo")
def test_local_time_follows_the_projects_time_zone(home_assistant: HomeAssistant) -> None:
    assert home_assistant.get_config()["time_zone"] == "Asia/Tokyo"


@pytest.fixture
def us_customary(config_root: Path) -> None:
    """A project that uses US units, written before ``home_assistant`` starts."""
    (config_root / "configuration.yaml").write_text("homeassistant:\n  unit_system: us_customary\n", encoding="utf-8")


@pytest.mark.usefixtures("us_customary")
def test_a_temperature_follows_the_projects_unit_system(home_assistant: HomeAssistant) -> None:
    home_assistant.given_template_entities({"sensor": [{"name": "Water", "state": "20", "device_class": "temperature", "unit_of_measurement": "°C"}]})

    home_assistant.assert_entity_state("sensor.water", "68.0", expected_attributes={"unit_of_measurement": "°F"})
