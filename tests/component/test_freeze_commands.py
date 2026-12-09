"""The entity/freeze and entity/unfreeze commands, which stop self-updating entities from overwriting a set state."""

from typing import Any

from homeassistant.setup import async_setup_component

from .conftest import ComponentHarness

TEMPLATE_CONFIG = {"template": [{"sensor": [{"name": "Mirror", "state": "{{ states('sensor.source') }}"}]}]}


def set_state(component: ComponentHarness, entity_id: str, state: str) -> None:
    component.hass.states.async_set(entity_id, state)
    component.settle()


def sun_entity(component: ComponentHarness) -> Any:
    entries = component.hass.config_entries.async_entries("sun")
    assert entries
    return entries[0].runtime_data


def test_freeze_marks_the_entity_frozen(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/freeze", entity_id="sensor.mirror")

    assert reply["success"] is True
    assert reply["result"] == {"entity_id": "sensor.mirror"}
    assert component.data["frozen_entities"] == {"sensor.mirror"}


def test_freeze_twice_is_the_same_as_freezing_once(component: ComponentHarness) -> None:
    component.command("ha_test_harness/entity/freeze", entity_id="sensor.mirror")

    reply = component.command("ha_test_harness/entity/freeze", entity_id="sensor.mirror")

    assert reply["success"] is True
    assert component.data["frozen_entities"] == {"sensor.mirror"}


def test_unfreeze_clears_the_frozen_mark(component: ComponentHarness) -> None:
    component.command("ha_test_harness/entity/freeze", entity_id="sensor.mirror")

    reply = component.command("ha_test_harness/entity/unfreeze", entity_id="sensor.mirror")

    assert reply["success"] is True
    assert reply["result"] == {"entity_id": "sensor.mirror"}
    assert component.data["frozen_entities"] == set()


def test_unfreeze_of_an_entity_that_is_not_frozen_succeeds(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/unfreeze", entity_id="sensor.never_frozen")

    assert reply["success"] is True


def test_a_frozen_template_entity_keeps_the_state_that_was_set_on_it(component: ComponentHarness) -> None:
    assert component.run(async_setup_component(component.hass, "template", TEMPLATE_CONFIG))
    component.command("ha_test_harness/entity/create", entity_id="sensor.source", state="1")
    component.settle()
    mirror = component.hass.states.get("sensor.mirror")
    assert mirror is not None
    assert mirror.state == "1"

    component.command("ha_test_harness/entity/freeze", entity_id="sensor.mirror")
    component.command("ha_test_harness/entity/set_state", entity_id="sensor.source", state="2")
    component.settle()

    mirror = component.hass.states.get("sensor.mirror")
    assert mirror is not None
    assert mirror.state == "1"


def test_an_unfrozen_template_entity_follows_its_source_again(component: ComponentHarness) -> None:
    assert component.run(async_setup_component(component.hass, "template", TEMPLATE_CONFIG))
    component.command("ha_test_harness/entity/create", entity_id="sensor.source", state="1")
    component.command("ha_test_harness/entity/freeze", entity_id="sensor.mirror")
    component.command("ha_test_harness/entity/set_state", entity_id="sensor.source", state="2")
    component.settle()

    component.command("ha_test_harness/entity/unfreeze", entity_id="sensor.mirror")
    component.command("ha_test_harness/entity/set_state", entity_id="sensor.source", state="3")
    component.settle()

    mirror = component.hass.states.get("sensor.mirror")
    assert mirror is not None
    assert mirror.state == "3"


def test_freezing_the_sun_cancels_its_timers_and_blocks_its_state_writes(component: ComponentHarness) -> None:
    assert component.run(async_setup_component(component.hass, "sun", {}))
    component.settle()
    sun = sun_entity(component)
    assert sun._update_events_listener is not None

    component.command("ha_test_harness/entity/freeze", entity_id="sun.sun")
    component.hass.states.async_set("sun.sun", "overridden")
    sun.async_write_ha_state()
    component.settle()

    assert sun._update_sun_position_listener is None
    assert sun._update_events_listener is None
    state = component.hass.states.get("sun.sun")
    assert state is not None
    assert state.state == "overridden"


def test_unfreezing_the_sun_restarts_its_timers_and_recalculates_its_state(component: ComponentHarness) -> None:
    assert component.run(async_setup_component(component.hass, "sun", {}))
    component.settle()
    component.command("ha_test_harness/entity/freeze", entity_id="sun.sun")
    component.hass.states.async_set("sun.sun", "overridden")

    component.command("ha_test_harness/entity/unfreeze", entity_id="sun.sun")
    component.settle()

    assert sun_entity(component)._update_events_listener is not None
    state = component.hass.states.get("sun.sun")
    assert state is not None
    assert state.state in ("above_horizon", "below_horizon")


def test_freezing_the_sun_when_it_is_not_set_up_still_succeeds(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/freeze", entity_id="sun.sun")

    assert reply["success"] is True
