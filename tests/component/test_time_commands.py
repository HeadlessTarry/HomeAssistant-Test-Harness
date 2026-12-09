"""The time/get, time/set and time/advance commands, and how the fake clock reaches Home Assistant's timers."""

import asyncio
import functools
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .conftest import INITIAL_FAKE_TIME, ComponentHarness


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def test_time_get_returns_the_fake_clock(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/get")

    assert reply["success"] is True
    assert reply["result"] == {"timestamp": INITIAL_FAKE_TIME.isoformat(), "offset_seconds": 0.0}


def test_time_set_moves_the_fake_clock_to_an_absolute_time(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/set", timestamp="2026-03-01T08:30:00+00:00")

    assert reply["success"] is True
    assert reply["result"] == {"timestamp": utc(2026, 3, 1, 8, 30).isoformat(), "offset_seconds": 0.0}
    assert component.command("ha_test_harness/time/get")["result"]["timestamp"] == utc(2026, 3, 1, 8, 30).isoformat()


def test_time_set_reads_a_timestamp_without_an_offset_as_utc(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/set", timestamp="2026-03-01T08:30:00")

    assert reply["result"]["timestamp"] == utc(2026, 3, 1, 8, 30).isoformat()


def test_time_set_converts_a_timestamp_with_an_offset_to_utc(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/set", timestamp=datetime(2026, 3, 1, 10, 30, tzinfo=timezone(timedelta(hours=2))).isoformat())

    assert reply["result"]["timestamp"] == utc(2026, 3, 1, 8, 30).isoformat()


def test_time_set_rejects_an_invalid_timestamp(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/set", timestamp="next tuesday")

    assert reply["success"] is False
    assert reply["error"]["code"] == "invalid_timestamp"
    assert component.command("ha_test_harness/time/get")["result"]["timestamp"] == INITIAL_FAKE_TIME.isoformat()


def test_time_advance_adds_seconds_to_the_fake_clock(component: ComponentHarness) -> None:
    first = component.command("ha_test_harness/time/advance", seconds=90)
    second = component.command("ha_test_harness/time/advance", seconds=30.5)

    assert first["result"]["timestamp"] == (INITIAL_FAKE_TIME + timedelta(seconds=90)).isoformat()
    assert second["result"]["timestamp"] == (INITIAL_FAKE_TIME + timedelta(seconds=120.5)).isoformat()


def test_time_advance_rejects_a_non_numeric_amount(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/advance", seconds="soon")

    assert reply["success"] is False
    assert reply["error"]["code"] == "invalid_format"


def test_home_assistant_reads_the_fake_clock_everywhere(component: ComponentHarness) -> None:
    component.command("ha_test_harness/time/set", timestamp="2026-06-15T09:00:00+00:00")

    component.command("ha_test_harness/entity/create", entity_id="sensor.stamped", state="1")

    state = component.hass.states.get("sensor.stamped")
    assert state is not None
    assert dt_util.utcnow() == utc(2026, 6, 15, 9)
    assert dt_util.now().astimezone(UTC) == utc(2026, 6, 15, 9)
    assert state.last_changed == utc(2026, 6, 15, 9)


def test_advancing_time_fires_home_assistant_timers_that_fall_due(component: ComponentHarness) -> None:
    fired: list[datetime] = []

    async def schedule() -> None:
        async_call_later(component.hass, 3600, fired.append)

    component.run(schedule())

    component.command("ha_test_harness/time/advance", seconds=3599)
    component.settle()
    assert fired == []
    component.command("ha_test_harness/time/advance", seconds=1)
    component.settle()  # the event loop runs a timer that is due on its next pass, after the reply
    assert len(fired) == 1


def test_setting_time_forward_fires_home_assistant_timers_that_fall_due(component: ComponentHarness) -> None:
    fired: list[datetime] = []

    async def schedule() -> None:
        async_call_later(component.hass, 7200, fired.append)

    component.run(schedule())

    component.command("ha_test_harness/time/set", timestamp=(INITIAL_FAKE_TIME + timedelta(hours=2)).isoformat())
    component.settle()  # the event loop runs a timer that is due on its next pass, after the reply

    assert len(fired) == 1


def test_setting_time_backwards_leaves_timers_where_they_are(component: ComponentHarness) -> None:
    fired: list[datetime] = []

    async def schedule() -> asyncio.TimerHandle:
        async_call_later(component.hass, 3600, fired.append)
        handles = [h for h in component.hass.loop._scheduled if isinstance(h, asyncio.TimerHandle) and not h.cancelled()]  # type: ignore[attr-defined]
        return max(handles, key=lambda h: h.when())  # the newest timer is the one just scheduled

    handle = component.run(schedule())
    deadline = handle.when()

    component.command("ha_test_harness/time/set", timestamp=(INITIAL_FAKE_TIME - timedelta(hours=5)).isoformat())

    assert handle.when() == deadline
    assert fired == []


def test_advancing_time_leaves_timers_outside_home_assistant_alone(component: ComponentHarness) -> None:
    ticks: list[str] = []

    async def schedule() -> asyncio.TimerHandle:
        return component.hass.loop.call_later(3600, lambda: ticks.append("transport timer"))

    handle = component.run(schedule())
    deadline = handle.when()

    component.command("ha_test_harness/time/advance", seconds=3600)

    assert handle.when() == deadline
    assert ticks == []
    handle.cancel()


def test_a_sleeping_task_does_not_hold_up_the_reply(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(component.component, "_SETTLE_TIMEOUT", 0.05)

    async def start_sleeping_task() -> asyncio.Task[Any]:
        task = component.hass.async_create_task(asyncio.sleep(60))
        await asyncio.sleep(0)
        return task

    sleeper = component.run(start_sleeping_task())

    reply = component.command("ha_test_harness/time/advance", seconds=10)

    assert reply["success"] is True
    assert not sleeper.done()
    sleeper.cancel()
    component.settle()


def test_advance_scheduled_timers_without_a_scheduler_heap_moves_nothing(component: ComponentHarness) -> None:
    hass_without_heap = SimpleNamespace(loop=SimpleNamespace())

    assert component.component._advance_scheduled_timers(hass_without_heap, 60.0) == 0


def test_advance_scheduled_timers_counts_only_home_assistant_timers(component: ComponentHarness) -> None:
    async def schedule() -> list[asyncio.TimerHandle]:
        loop = component.hass.loop
        home_assistant = loop.call_later(100, functools.partial(dt_util.parse_datetime, "2026-01-01"))
        other = loop.call_later(100, functools.partial(len, "transport"))
        return [home_assistant, other]

    handles = component.run(schedule())

    moved = component.component._advance_scheduled_timers(component.hass, 50.0)

    assert moved >= 1
    assert handles[0].when() < handles[1].when()
    for handle in handles:
        handle.cancel()


def test_time_advance_accepts_a_negative_amount(component: ComponentHarness) -> None:
    reply = component.command("ha_test_harness/time/advance", seconds=-3600)

    assert reply["result"]["timestamp"] == (INITIAL_FAKE_TIME - timedelta(hours=1)).isoformat()


def test_time_advance_carries_the_date_across_a_month_boundary(component: ComponentHarness) -> None:
    component.command("ha_test_harness/time/set", timestamp="2027-01-31T23:00:00+00:00")

    reply = component.command("ha_test_harness/time/advance", seconds=timedelta(days=2).total_seconds())

    assert reply["result"]["timestamp"] == utc(2027, 2, 2, 23).isoformat()


def test_home_assistant_keeps_answering_commands_after_rapid_and_large_time_jumps(component: ComponentHarness) -> None:
    for _ in range(5):
        component.command("ha_test_harness/time/advance", seconds=3600)
    component.command("ha_test_harness/time/advance", seconds=timedelta(days=30).total_seconds())

    reply = component.command("ha_test_harness/entity/create", entity_id="sensor.after_jumps", state="ok")

    assert reply["success"] is True
    state = component.hass.states.get("sensor.after_jumps")
    assert state is not None
    assert state.state == "ok"
