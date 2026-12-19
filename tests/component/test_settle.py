"""How long a time command waits for its effects to land before it replies."""

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Coroutine
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.setup import async_setup_component

from .conftest import ComponentHarness


def advance_and_time_the_reply(component: ComponentHarness) -> float:
    """Advance the fake clock and return the real seconds the reply took."""
    started = time.monotonic()  # time.time is frozen by the component
    reply = component.command("ha_test_harness/time/advance", seconds=10)
    elapsed = time.monotonic() - started
    assert reply["success"] is True
    return elapsed


def test_a_script_asleep_in_a_delay_does_not_hold_up_the_reply(component: ComponentHarness) -> None:
    async def start_script() -> None:
        config = {"script": {"sleeper": {"sequence": [{"delay": "00:30:00"}]}}}
        assert await async_setup_component(component.hass, "script", config)
        await component.hass.services.async_call("script", "turn_on", {"entity_id": "script.sleeper"})

    component.run(start_script())

    elapsed = advance_and_time_the_reply(component)

    assert elapsed < 1
    script = component.hass.states.get("script.sleeper")
    assert script is not None
    assert script.state == "on"


@pytest.mark.parametrize("yields_first", [False, True], ids=["in the first step", "after yielding"])
def test_an_executor_job_finishes_before_the_reply(component: ComponentHarness, yields_first: bool) -> None:
    finished: list[bool] = []

    def job() -> None:
        time.sleep(0.4)
        finished.append(True)

    async def work() -> None:
        if yields_first:
            await asyncio.sleep(0)
        await component.hass.async_add_executor_job(job)

    async def start() -> None:
        component.hass.async_create_task(work())

    component.run(start())

    advance_and_time_the_reply(component)

    assert finished == [True]


def test_an_executor_job_started_outside_a_task_finishes_before_the_reply(component: ComponentHarness) -> None:
    finished: list[bool] = []

    def job() -> None:
        time.sleep(0.4)
        finished.append(True)

    async def start() -> None:
        component.hass.loop.call_soon(component.hass.async_add_executor_job, job)
        await asyncio.sleep(0)

    component.run(start())

    advance_and_time_the_reply(component)

    assert finished == [True]


def hass_stub(block_till_done: Callable[[], Coroutine[Any, Any, None]]) -> SimpleNamespace:
    """The parts of Home Assistant the settle reads, with nothing pending."""
    return SimpleNamespace(_tasks=set(), _background_tasks=set(), loop=SimpleNamespace(_ready=[]), async_block_till_done=block_till_done)


def test_with_nothing_pending_the_settle_still_drains(component: ComponentHarness) -> None:
    drained: list[bool] = []

    async def block_till_done() -> None:
        drained.append(True)

    component.run(component.component._settle_after_time_change(hass_stub(block_till_done)))

    assert drained == [True]


def test_the_wait_without_the_idle_check_is_bounded(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(component.component, "_SETTLE_TIMEOUT", 0.05)

    async def never_done() -> None:
        await asyncio.Event().wait()

    hass = hass_stub(never_done)
    del hass.loop._ready

    component.run(asyncio.wait_for(component.component._settle_after_time_change(hass), 1))


@pytest.mark.parametrize("missing", ["_tasks", "_background_tasks", "_ready"])
def test_without_a_private_attribute_the_settle_warns_and_waits_for_all_tasks(component: ComponentHarness, caplog: pytest.LogCaptureFixture, missing: str) -> None:
    drained: list[bool] = []

    async def block_till_done() -> None:
        drained.append(True)

    hass = hass_stub(block_till_done)
    delattr(hass.loop if missing == "_ready" else hass, missing)

    component.run(component.component._settle_after_time_change(hass))

    assert drained == [True]
    assert [record.levelno for record in caplog.records if "Cannot check for idle work" in record.getMessage()] == [logging.WARNING]


@pytest.mark.parametrize("kind", ["executor job", "callbacks always ready"])
def test_work_still_busy_at_the_ceiling_does_not_block_the_reply(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, kind: str) -> None:
    monkeypatch.setattr(component.component, "_SETTLE_TIMEOUT", 0.3)
    caplog.set_level(logging.DEBUG, logger=component.component.__name__)
    release = threading.Event()

    async def spin() -> None:
        while not release.is_set():
            await asyncio.sleep(0)

    async def work() -> None:
        if kind == "executor job":
            await component.hass.async_add_executor_job(release.wait)
        else:
            await spin()

    async def start() -> asyncio.Task[None]:
        return component.hass.async_create_task(work())

    task = component.run(start())

    elapsed = advance_and_time_the_reply(component)
    release.set()
    component.settle()

    assert 0.3 <= elapsed < 1.5
    assert task.done()
    assert "replying anyway" in caplog.text


def test_a_chain_of_follow_on_tasks_finishes_before_the_reply(component: ComponentHarness) -> None:
    finished: list[int] = []

    async def link(number: int) -> None:
        for _ in range(3):
            await asyncio.sleep(0)
        finished.append(number)
        if number < 500:  # long enough to outlast several polls
            component.hass.async_create_task(link(number + 1))

    async def start() -> None:
        component.hass.async_create_task(link(1))

    component.run(start())

    advance_and_time_the_reply(component)

    assert finished == list(range(1, 501))
