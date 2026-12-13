"""The sun/override and sun/restore commands."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.core import State
from homeassistant.helpers import sun as sun_helpers
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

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


UPCOMING_AFTER_NOW = timedelta(hours=6)
FOLLOWING_AFTER_NOW = timedelta(hours=18)
POINT_IN_TIME = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def overridden_event(component: ComponentHarness, *, is_up: bool, event: str, offset: timedelta | None = None) -> datetime:
    compute: Callable[..., datetime] = component.component._compute_overridden_astral_event
    return compute({"is_up": is_up}, event, POINT_IN_TIME, offset)


@pytest.mark.parametrize("is_up", [True, False])
@pytest.mark.parametrize("event", ["sunrise", "sunset"])
def test_overridden_astral_event_is_always_in_the_future(component: ComponentHarness, event: str, is_up: bool) -> None:
    assert overridden_event(component, is_up=is_up, event=event) > POINT_IN_TIME


@pytest.mark.parametrize(
    ("is_up", "upcoming", "following"),
    [(True, "sunset", "sunrise"), (False, "sunrise", "sunset")],
)
def test_overridden_upcoming_event_is_six_hours_out_and_the_other_eighteen(component: ComponentHarness, is_up: bool, upcoming: str, following: str) -> None:
    assert overridden_event(component, is_up=is_up, event=upcoming) == POINT_IN_TIME + UPCOMING_AFTER_NOW
    assert overridden_event(component, is_up=is_up, event=following) == POINT_IN_TIME + FOLLOWING_AFTER_NOW


@pytest.mark.parametrize("offset", [timedelta(minutes=30), timedelta(minutes=-30)])
@pytest.mark.parametrize("is_up", [True, False])
@pytest.mark.parametrize("event", ["sunrise", "sunset"])
def test_overridden_astral_event_shifts_by_the_offset(component: ComponentHarness, event: str, is_up: bool, offset: timedelta) -> None:
    unshifted = overridden_event(component, is_up=is_up, event=event)

    assert overridden_event(component, is_up=is_up, event=event, offset=offset) == unshifted + offset


@pytest.mark.parametrize("first", ["below_horizon", "above_horizon"])
def test_override_leaves_both_next_events_in_the_future(sun_component: ComponentHarness, first: str) -> None:
    second = "above_horizon" if first == "below_horizon" else "below_horizon"
    for state in (first, second):
        sun_component.command("ha_test_harness/sun/override", state=state)
        attributes = sun_state(sun_component).attributes
        now = dt_util.utcnow()

        assert datetime.fromisoformat(attributes["next_rising"]) > now
        assert datetime.fromisoformat(attributes["next_setting"]) > now


def test_patched_get_astral_event_next_passes_the_offset_through_while_overridden(sun_component: ComponentHarness) -> None:
    sun_component.command("ha_test_harness/sun/override", state="above_horizon")
    offset = timedelta(minutes=15)

    shifted = sun_helpers.get_astral_event_next(sun_component.hass, "sunset", POINT_IN_TIME, offset)

    assert shifted == POINT_IN_TIME + UPCOMING_AFTER_NOW + offset
