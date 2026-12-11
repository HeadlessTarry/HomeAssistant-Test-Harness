"""Why ``given_an_entity()`` takes its attributes up front: a template that raises is rate-limited to one render per 60 s of fake-clock time."""

from homeassistant.setup import async_setup_component

from .conftest import ComponentHarness

NEXT_ALARM_CONFIG = {
    "template": [
        {
            "sensor": [
                {
                    "name": "Next Alarm",
                    "state": "{{ as_datetime(states.switch | selectattr('object_id', 'match', 'schedule_') | map(attribute='attributes.next_trigger') | list | first) }}",
                }
            ]
        }
    ]
}
SWITCH_ID = "switch.schedule_morning_alarm_foo"
NEXT_TRIGGER = "2026-07-02T08:30:00+00:00"


def set_up_next_alarm_sensor(component: ComponentHarness) -> None:
    """Load the template sensor, then let the rate limit from its first render (no switch yet, so it raises) lapse."""
    assert component.run(async_setup_component(component.hass, "template", NEXT_ALARM_CONFIG))
    component.settle()
    component.command("ha_test_harness/time/advance", seconds=61)
    component.settle()


def next_alarm_state(component: ComponentHarness) -> str:
    state = component.hass.states.get("sensor.next_alarm")
    assert state is not None
    return state.state


def test_a_switch_created_with_its_attribute_is_read_by_the_template_after_five_seconds(component: ComponentHarness) -> None:
    set_up_next_alarm_sensor(component)

    component.command("ha_test_harness/entity/create", entity_id=SWITCH_ID, state="on", attributes={"next_trigger": NEXT_TRIGGER})
    component.command("ha_test_harness/time/advance", seconds=5)
    component.settle()

    assert next_alarm_state(component) == "2026-07-02 08:30:00+00:00"


def test_a_switch_created_bare_and_given_its_attribute_by_a_second_write_stays_unavailable_after_five_seconds(component: ComponentHarness) -> None:
    set_up_next_alarm_sensor(component)

    component.command("ha_test_harness/entity/create", entity_id=SWITCH_ID, state="on")
    component.settle()
    component.command("ha_test_harness/entity/set_state", entity_id=SWITCH_ID, state="on", attributes={"next_trigger": NEXT_TRIGGER})
    component.command("ha_test_harness/time/advance", seconds=5)
    component.settle()

    assert next_alarm_state(component) == "unavailable"
