"""The virtual person: it counts in ``zone.home`` the way a real Home Assistant person does."""

from typing import Any

import pytest
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component

from .conftest import ComponentHarness

PERSON = "person.alex"
HOME_ZONE = "zone.home"


@pytest.fixture
def home_zone(component: ComponentHarness) -> ComponentHarness:
    """The component, with Home Assistant's zone integration set up so ``zone.home`` exists."""
    assert component.run(async_setup_component(component.hass, "zone", {}))
    component.settle()
    return component


def create_person(component: ComponentHarness, state: str, **attributes: Any) -> dict[str, Any]:
    reply = component.command("ha_test_harness/entity/create", entity_id=PERSON, state=state, attributes=attributes)
    component.settle()
    return reply


def set_person_state(component: ComponentHarness, state: str, **attributes: Any) -> None:
    fields: dict[str, Any] = {"entity_id": PERSON, "state": state}
    if attributes:
        fields["attributes"] = attributes
    component.command("ha_test_harness/entity/set_state", **fields)
    component.settle()


def person_attribute(component: ComponentHarness, name: str) -> Any:
    state = component.hass.states.get(PERSON)
    assert state is not None
    return state.attributes.get(name)


def home_zone_count(component: ComponentHarness) -> tuple[str, list[str]]:
    zone = component.hass.states.get(HOME_ZONE)
    assert zone is not None
    return zone.state, zone.attributes["persons"]


def test_a_person_is_listed_with_the_person_domain(component: ComponentHarness) -> None:
    create_person(component, "home")

    assert PERSON in [state.entity_id for state in component.hass.states.async_all("person")]


def test_a_person_at_home_with_no_in_zones_counts_in_the_home_zone(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "home")

    assert person_attribute(home_zone, "in_zones") == [HOME_ZONE]
    assert home_zone_count(home_zone) == ("1", [PERSON])


def test_a_person_away_with_no_in_zones_does_not_count_in_the_home_zone(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "not_home")

    assert person_attribute(home_zone, "in_zones") == []
    assert home_zone_count(home_zone) == ("0", [])


def test_set_state_moves_the_person_out_of_and_back_into_the_home_zone(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "home")

    set_person_state(home_zone, "not_home")
    assert person_attribute(home_zone, "in_zones") == []
    assert home_zone_count(home_zone) == ("0", [])

    set_person_state(home_zone, "home")
    assert person_attribute(home_zone, "in_zones") == [HOME_ZONE]
    assert home_zone_count(home_zone) == ("1", [PERSON])


def test_set_state_with_other_attributes_still_applies_the_zone_rule(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "not_home", note="out")

    set_person_state(home_zone, "home", note="back")

    assert person_attribute(home_zone, "note") == "back"
    assert home_zone_count(home_zone) == ("1", [PERSON])


def test_an_in_zones_given_at_create_wins_over_the_rule(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "home", in_zones=["zone.work"])

    assert person_attribute(home_zone, "in_zones") == ["zone.work"]
    assert home_zone_count(home_zone) == ("0", [])


def test_an_in_zones_given_at_set_state_wins_over_the_rule(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "not_home")

    set_person_state(home_zone, "not_home", in_zones=[HOME_ZONE])

    assert person_attribute(home_zone, "in_zones") == [HOME_ZONE]
    assert home_zone_count(home_zone) == ("1", [PERSON])


def test_set_state_without_attributes_keeps_a_given_in_zones(home_zone: ComponentHarness) -> None:
    create_person(home_zone, "home", in_zones=["zone.work"])

    set_person_state(home_zone, "not_home")

    assert person_attribute(home_zone, "in_zones") == ["zone.work"]


def test_a_person_can_be_given_an_area_and_a_label(component: ComponentHarness) -> None:
    create_person(component, "home")
    area = ar.async_get(component.hass).async_create("Hall")
    label = lr.async_get(component.hass).async_create("Resident")

    er.async_get(component.hass).async_update_entity(PERSON, area_id=area.id, labels={label.label_id})

    entry = er.async_get(component.hass).async_get(PERSON)
    assert entry is not None
    assert entry.area_id == area.id
    assert entry.labels == {label.label_id}


def test_a_failing_person_setup_is_logged_and_leaves_the_person_platform_unready(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    async def fail(*_: Any) -> None:
        raise RuntimeError("person setup failed")

    monkeypatch.setattr(component.component, "_prepare_person_component", fail)
    component.data["platform_ready"]["person"].clear()

    component.run(component.component._load_platform(component.hass, "person", {}))

    assert "Could not load the person platform" in caplog.text
    assert not component.data["platform_ready"]["person"].is_set()


def test_a_person_component_that_cannot_set_up_is_reported(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(*_: Any) -> bool:
        return False

    monkeypatch.setattr(component.component, "async_setup_component", refuse)

    preparation = component.component._prepare_person_component(component.hass, {})

    with pytest.raises(RuntimeError, match="failed to set up"):
        component.run(preparation)
