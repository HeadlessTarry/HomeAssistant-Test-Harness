"""The sun/override and sun/restore commands."""

import pytest
from homeassistant.core import State
from homeassistant.setup import async_setup_component

from .conftest import ComponentHarness


@pytest.fixture
def sun_component(component: ComponentHarness) -> ComponentHarness:
    """The component with the real ``sun`` integration set up beside it."""
    assert component.run(async_setup_component(component.hass, "sun", {}))
    component.settle()
    return component


def sun_state(component: ComponentHarness) -> State:
    state = component.hass.states.get("sun.sun")
    assert state is not None
    return state


def test_override_to_below_horizon_sets_the_state_and_default_elevation(sun_component: ComponentHarness) -> None:
    reply = sun_component.command("ha_test_harness/sun/override", state="below_horizon")

    assert reply["success"] is True
    assert reply["result"] == {"override": {"is_up": False, "elevation": -5.0}, "state": "below_horizon"}
    state = sun_state(sun_component)
    assert state.state == "below_horizon"
    assert state.attributes["elevation"] == -5.0
    assert state.attributes["azimuth"] == 0.0


def test_override_to_above_horizon_sets_the_state_and_default_elevation(sun_component: ComponentHarness) -> None:
    reply = sun_component.command("ha_test_harness/sun/override", state="above_horizon")

    assert reply["result"]["state"] == "above_horizon"
    state = sun_state(sun_component)
    assert state.attributes["elevation"] == 15.0
    assert state.attributes["azimuth"] == 180.0


@pytest.mark.parametrize(("elevation", "expected_state"), [(30.0, "above_horizon"), (-10.0, "below_horizon")])
def test_override_by_elevation_alone_derives_the_state(sun_component: ComponentHarness, elevation: float, expected_state: str) -> None:
    reply = sun_component.command("ha_test_harness/sun/override", elevation=elevation)

    assert reply["result"]["state"] == expected_state
    assert sun_state(sun_component).attributes["elevation"] == elevation


def test_override_applies_the_azimuth_and_extra_attributes(sun_component: ComponentHarness) -> None:
    sun_component.command("ha_test_harness/sun/override", state="above_horizon", azimuth=95.5, attributes={"note": "custom"})

    state = sun_state(sun_component)
    assert state.attributes["azimuth"] == 95.5
    assert state.attributes["note"] == "custom"


def test_override_rejects_an_unknown_state(sun_component: ComponentHarness) -> None:
    reply = sun_component.command("ha_test_harness/sun/override", state="twilight")

    assert reply["success"] is False
    assert reply["error"]["code"] == "invalid_state"
    assert "twilight" in reply["error"]["message"]
    assert sun_component.data["sun_override"] is None


def test_override_freezes_the_sun_and_restore_unfreezes_it(sun_component: ComponentHarness) -> None:
    sun_component.command("ha_test_harness/sun/override", state="below_horizon")
    assert "sun.sun" in sun_component.data["frozen_entities"]

    reply = sun_component.command("ha_test_harness/sun/restore")

    assert reply["success"] is True
    assert reply["result"] == {"restored": True}
    assert sun_component.data["sun_override"] is None
    assert "sun.sun" not in sun_component.data["frozen_entities"]


def test_restore_without_the_sun_integration_still_succeeds(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/sun/restore")

    assert reply["success"] is True
