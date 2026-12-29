"""Unit tests of a precedence-chain template sensor, one for each layer of the chain."""

from pathlib import Path

import pytest

from ha_integration_test_harness import HomeAssistant, TimeMachine

HEATING_CONTROLLER = Path(__file__).parent / "heating_controller.yaml"


@pytest.mark.parametrize(
    ("states", "hour", "reason"),
    [
        ({"sensor.unit_indoor_temperature": "4", "binary_sensor.unit_window": "on"}, 12, "frost_floor"),
        ({"binary_sensor.unit_window": "on", "input_boolean.unit_override": "on"}, 12, "window_open"),
        ({"input_boolean.unit_override": "on", "input_boolean.unit_house_empty": "on"}, 12, "manual_override"),
        ({"input_boolean.unit_house_empty": "on"}, 12, "house_empty"),
        ({}, 12, "scheduled_on"),
        ({}, 23, "scheduled_off"),
    ],
)
def test_the_first_layer_that_applies_gives_the_reason(home_assistant: HomeAssistant, time_machine: TimeMachine, states: dict[str, str], hour: int, reason: str) -> None:
    time_machine.jump_to_next(hour=hour, minute=0, second=0)
    for entity_id, state in states.items():
        home_assistant.set_state(entity_id, state)

    home_assistant.given_template_entities(HEATING_CONTROLLER)

    home_assistant.assert_entity_state("sensor.unit_heating_reason", reason)
