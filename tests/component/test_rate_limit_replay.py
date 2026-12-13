"""A template that iterates a domain keeps re-rendering after its rate-limited replay fires while the fake clock is frozen."""

import asyncio

from homeassistant.setup import async_setup_component

from .conftest import ComponentHarness

AUTOMATION_ID = "automation.doorbell_chime"
AUTOMATION_CONFIG = {
    "automation": [
        {
            "id": "doorbell_chime",
            "alias": "Doorbell chime",
            "triggers": [{"trigger": "template", "value_template": "{{ states.binary_sensor | selectattr('state', 'eq', 'on') | list | count > 0 }}"}],
            "actions": [],
        }
    ]
}
REPLAY_DELAY = 1.1  # real seconds: Home Assistant replays a rate-limited render after 1 s on the event loop's clock


def last_triggered(component: ComponentHarness) -> object:
    state = component.hass.states.get(AUTOMATION_ID)
    assert state is not None
    return state.attributes.get("last_triggered")


def test_a_domain_template_trigger_fires_after_its_replay_ran_while_the_clock_was_frozen(component: ComponentHarness) -> None:
    assert component.run(async_setup_component(component.hass, "automation", AUTOMATION_CONFIG))
    component.settle()
    # Two writes at one frozen instant: the second hits the 1-per-second rate limit and defers a replay
    component.command("ha_test_harness/entity/create", entity_id="binary_sensor.hallway_motion", state="off")
    component.command("ha_test_harness/entity/create", entity_id="binary_sensor.landing_motion", state="off")
    component.run(asyncio.sleep(REPLAY_DELAY))
    component.settle()

    component.command("ha_test_harness/entity/create", entity_id="binary_sensor.doorbell", state="on")
    component.command("ha_test_harness/time/advance", seconds=15)

    assert last_triggered(component) is not None
