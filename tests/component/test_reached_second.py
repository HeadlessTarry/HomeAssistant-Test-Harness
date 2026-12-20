"""Reaching a second on the fake clock reaches everything Home Assistant scheduled within that second."""

import math
from datetime import UTC, datetime, timedelta

from homeassistant.core import Event
from homeassistant.helpers import event as event_helpers
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import INITIAL_FAKE_TIME, ComponentHarness

FIRED_EVENT = "reached_second_test_fired"


def listen_for_fired_events(component: ComponentHarness) -> list[Event]:
    fired: list[Event] = []
    component.hass.bus.async_listen(FIRED_EVENT, fired.append)
    return fired


def set_up_time_trigger_automation(component: ComponentHarness, at: str) -> None:
    config = {"automation": [{"alias": "reached second", "trigger": {"platform": "time", "at": at}, "action": {"event": FIRED_EVENT}}]}
    assert component.run(async_setup_component(component.hass, "automation", config))
    component.settle()


def test_a_time_command_landing_exactly_on_a_time_trigger_second_fires_it_before_the_reply(component: ComponentHarness) -> None:
    fired = listen_for_fired_events(component)
    set_up_time_trigger_automation(component, "12:00:30")

    component.command("ha_test_harness/time/set", timestamp=(INITIAL_FAKE_TIME + timedelta(seconds=30)).isoformat())

    assert len(fired) == 1


def test_advancing_exactly_onto_a_time_trigger_second_fires_it_before_the_reply(component: ComponentHarness) -> None:
    fired = listen_for_fired_events(component)
    set_up_time_trigger_automation(component, "12:00:30")

    component.command("ha_test_harness/time/advance", seconds=30)

    assert len(fired) == 1


def test_a_deadline_at_the_start_of_the_next_second_waits_for_that_second(component: ComponentHarness) -> None:
    fired: list[datetime] = []
    deadline = INITIAL_FAKE_TIME + timedelta(seconds=31)

    async def schedule() -> None:
        async_track_point_in_utc_time(component.hass, fired.append, deadline)

    component.run(schedule())

    component.command("ha_test_harness/time/set", timestamp=(INITIAL_FAKE_TIME + timedelta(seconds=30)).isoformat())
    assert fired == []

    component.command("ha_test_harness/time/advance", seconds=1)
    assert len(fired) == 1


def test_a_deadline_mid_second_fires_when_the_clock_sits_mid_second(component: ComponentHarness) -> None:
    fired: list[datetime] = []

    async def schedule() -> None:
        async_track_point_in_utc_time(component.hass, fired.append, INITIAL_FAKE_TIME + timedelta(seconds=10.7))

    component.run(schedule())

    component.command("ha_test_harness/time/advance", seconds=10.25)

    assert len(fired) == 1


def test_only_the_early_fire_check_sees_the_end_of_the_second(component: ComponentHarness) -> None:
    component.command("ha_test_harness/time/set", timestamp=(INITIAL_FAKE_TIME + timedelta(seconds=5.25)).isoformat())

    tracker_timestamp = event_helpers.time_tracker_timestamp()
    assert tracker_timestamp == math.nextafter(INITIAL_FAKE_TIME.timestamp() + 6, -math.inf)
    assert component.command("ha_test_harness/time/get")["result"]["timestamp"] == (INITIAL_FAKE_TIME + timedelta(seconds=5.25)).isoformat()
    assert dt_util.utcnow().astimezone(UTC) == INITIAL_FAKE_TIME + timedelta(seconds=5.25)


def test_landing_on_the_truncated_second_of_a_sun_event_fires_the_sun_trigger(component: ComponentHarness) -> None:
    fired = listen_for_fired_events(component)
    assert component.run(async_setup_component(component.hass, "sun", {}))
    config = {"automation": [{"alias": "sunrise", "trigger": {"platform": "sun", "event": "sunrise"}, "action": {"event": FIRED_EVENT}}]}
    assert component.run(async_setup_component(component.hass, "automation", config))
    component.settle()
    sun = component.hass.states.get("sun.sun")
    assert sun is not None
    next_rising = datetime.fromisoformat(sun.attributes["next_rising"])
    assert next_rising.microsecond != 0, "the sun event carries a fraction, which is what the preset truncates"

    component.command("ha_test_harness/time/set", timestamp=next_rising.replace(microsecond=0).isoformat())

    assert len(fired) == 1


def test_a_deadline_in_the_last_instants_of_the_second_is_not_brought_forward(component: ComponentHarness) -> None:
    fired: list[datetime] = []

    async def schedule() -> None:
        async_track_point_in_utc_time(component.hass, fired.append, INITIAL_FAKE_TIME + timedelta(seconds=30.99))

    component.run(schedule())

    component.command("ha_test_harness/time/set", timestamp=(INITIAL_FAKE_TIME + timedelta(seconds=30)).isoformat())

    assert fired == []
