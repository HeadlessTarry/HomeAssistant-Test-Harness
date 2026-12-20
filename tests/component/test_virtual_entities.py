"""The entity/create, entity/set_state and entity/delete commands, for every supported domain."""

from typing import Any

import pytest
from homeassistant.helpers import entity_registry as er

from .conftest import ComponentHarness

# domain -> (initial state, initial attributes, updated state, updated attributes, attribute that must reach the state machine)
DOMAIN_CASES: dict[str, tuple[str, dict[str, Any], str, dict[str, Any], tuple[str, Any]]] = {
    "sensor": ("21.5", {"unit_of_measurement": "°C"}, "22.5", {"unit_of_measurement": "°C", "note": "warmer"}, ("note", "warmer")),
    "binary_sensor": ("off", {"device_class": "motion"}, "on", {"device_class": "motion", "note": "moving"}, ("note", "moving")),
    "switch": ("off", {}, "on", {"note": "flipped"}, ("note", "flipped")),
    "light": ("off", {}, "on", {"brightness": 200, "note": "bright"}, ("brightness", 200)),
    "media_player": ("idle", {}, "playing", {"volume_level": 0.5}, ("volume_level", 0.5)),
    "select": ("a", {"options": ["a", "b"]}, "b", {"options": ["a", "b"]}, ("options", ["a", "b"])),
    "cover": ("closed", {"device_class": "window"}, "open", {"device_class": "window", "note": "aired"}, ("note", "aired")),
    "alarm_control_panel": ("disarmed", {"note": "idle"}, "armed_away", {"note": "away"}, ("note", "away")),
    "person": ("home", {"note": "in"}, "not_home", {"note": "out"}, ("note", "out")),
}


@pytest.mark.parametrize("domain", DOMAIN_CASES)
def test_create_registers_a_virtual_entity_in_the_entity_registry(component: ComponentHarness, domain: str) -> None:
    initial_state, attributes, *_ = DOMAIN_CASES[domain]
    entity_id = f"{domain}.virtual_thing"

    reply = component.command("ha_test_harness/entity/create", entity_id=entity_id, state=initial_state, attributes=attributes)

    assert reply["success"] is True
    assert reply["result"] == {"entity_id": entity_id, "unique_id": f"ha_test_harness_{domain}_virtual_thing"}
    state = component.hass.states.get(entity_id)
    assert state is not None
    assert state.state == initial_state
    registry_entry = er.async_get(component.hass).async_get(entity_id)
    assert registry_entry is not None
    assert registry_entry.platform == "ha_test_harness"


@pytest.mark.parametrize("domain", DOMAIN_CASES)
def test_set_state_updates_the_state_and_attributes(component: ComponentHarness, domain: str) -> None:
    initial_state, attributes, new_state, new_attributes, (attribute, expected) = DOMAIN_CASES[domain]
    entity_id = f"{domain}.virtual_thing"
    component.command("ha_test_harness/entity/create", entity_id=entity_id, state=initial_state, attributes=attributes)

    reply = component.command("ha_test_harness/entity/set_state", entity_id=entity_id, state=new_state, attributes=new_attributes)

    assert reply["success"] is True
    assert reply["result"] == {"entity_id": entity_id, "state": new_state}
    state = component.hass.states.get(entity_id)
    assert state is not None
    assert state.state == new_state
    assert state.attributes[attribute] == expected


@pytest.mark.parametrize("domain", DOMAIN_CASES)
def test_delete_removes_the_entity_from_the_state_machine_and_registry(component: ComponentHarness, domain: str) -> None:
    initial_state, attributes, *_ = DOMAIN_CASES[domain]
    entity_id = f"{domain}.virtual_thing"
    component.command("ha_test_harness/entity/create", entity_id=entity_id, state=initial_state, attributes=attributes)

    reply = component.command("ha_test_harness/entity/delete", entity_id=entity_id)

    assert reply["success"] is True
    assert reply["result"] == {"entity_id": entity_id}
    assert component.hass.states.get(entity_id) is None
    assert er.async_get(component.hass).async_get(entity_id) is None
    assert entity_id not in component.data["entities"]


def test_a_deleted_entity_id_can_be_created_again(component: ComponentHarness) -> None:
    component.command("ha_test_harness/entity/create", entity_id="sensor.reused", state="1")
    component.command("ha_test_harness/entity/delete", entity_id="sensor.reused")

    reply = component.command("ha_test_harness/entity/create", entity_id="sensor.reused", state="2")

    assert reply["success"] is True
    state = component.hass.states.get("sensor.reused")
    assert state is not None
    assert state.state == "2"


def test_delete_of_an_unknown_entity_succeeds(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/delete", entity_id="sensor.never_created")

    assert reply["success"] is True
    assert reply["result"] == {"entity_id": "sensor.never_created"}


@pytest.mark.parametrize("entity_id", ["no_dot", ".missing_domain", "sensor."])
def test_create_rejects_a_malformed_entity_id(component: ComponentHarness, entity_id: str) -> None:
    reply = component.command("ha_test_harness/entity/create", entity_id=entity_id, state="1")

    assert reply["success"] is False
    assert reply["error"]["code"] == "invalid_format"


def test_create_rejects_an_unsupported_domain(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/create", entity_id="climate.heater", state="heat")

    assert reply["success"] is False
    assert reply["error"]["code"] == "unsupported_domain"
    assert "climate" in reply["error"]["message"]


def test_create_rejects_an_entity_id_the_harness_already_manages(component: ComponentHarness) -> None:
    component.command("ha_test_harness/entity/create", entity_id="sensor.twice", state="1")

    reply = component.command("ha_test_harness/entity/create", entity_id="sensor.twice", state="2")

    assert reply["success"] is False
    assert reply["error"]["code"] == "already_exists"
    state = component.hass.states.get("sensor.twice")
    assert state is not None
    assert state.state == "1"


def test_create_rejects_an_entity_id_that_another_integration_holds(component: ComponentHarness) -> None:
    er.async_get(component.hass).async_get_or_create("sensor", "other_integration", "other_unique_id", suggested_object_id="taken")

    reply = component.command("ha_test_harness/entity/create", entity_id="sensor.taken", state="1")

    assert reply["success"] is False
    assert reply["error"]["code"] == "entity_id_conflict"
    assert "sensor.taken_2" in reply["error"]["message"]
    assert component.hass.states.get("sensor.taken_2") is None
    assert "sensor.taken" not in component.data["entities"]


def test_create_reports_a_platform_that_never_becomes_ready(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(component.component, "_PLATFORM_READY_TIMEOUT", 0.05)
    component.data["platform_ready"]["sensor"].clear()

    reply = component.command("ha_test_harness/entity/create", entity_id="sensor.late", state="1")

    assert reply["success"] is False
    assert reply["error"]["code"] == "platform_timeout"


def test_set_state_rejects_an_unknown_entity(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/set_state", entity_id="sensor.never_created", state="1")

    assert reply["success"] is False
    assert reply["error"]["code"] == "not_found"


def test_set_state_without_attributes_keeps_the_existing_attributes(component: ComponentHarness) -> None:
    component.command("ha_test_harness/entity/create", entity_id="sensor.keeps", state="1", attributes={"note": "kept"})

    component.command("ha_test_harness/entity/set_state", entity_id="sensor.keeps", state="2")

    state = component.hass.states.get("sensor.keeps")
    assert state is not None
    assert state.state == "2"
    assert state.attributes["note"] == "kept"


def test_a_malformed_command_is_rejected_by_its_schema(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/entity/create", entity_id="sensor.no_state")

    assert reply["success"] is False
    assert reply["error"]["code"] == "invalid_format"
