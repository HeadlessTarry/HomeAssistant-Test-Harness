"""The ai_task.generate_data action, the AI task stub and the ai_task WebSocket commands."""

import asyncio
import uuid
from typing import Any

import pytest
from homeassistant.exceptions import HomeAssistantError

from .conftest import ComponentHarness

CALL = {"task_name": "Greeting", "instructions": "Say hello"}


def start_call(component: ComponentHarness) -> asyncio.Task[Any]:
    """Start an ai_task.generate_data call without waiting for its response."""

    async def start() -> asyncio.Task[Any]:
        return component.hass.async_create_task(component.hass.services.async_call("ai_task", "generate_data", CALL, blocking=True, return_response=True))

    return component.run(start())


def finish(component: ComponentHarness, task: asyncio.Task[Any], timeout: float = 5) -> Any:
    return component.run(asyncio.wait_for(task, timeout))


def call(component: ComponentHarness) -> dict[str, Any]:
    response: dict[str, Any] = finish(component, start_call(component))
    return response


def declare(component: ComponentHarness, **fields: Any) -> dict[str, Any]:
    return component.command("ha_test_harness/ai_task/set", **fields)


def advance(component: ComponentHarness, seconds: float) -> None:
    assert component.command("ha_test_harness/time/advance", seconds=seconds)["success"] is True


def is_pending(component: ComponentHarness, task: asyncio.Task[Any]) -> bool:
    component.run(asyncio.sleep(0.05))
    return not task.done()


class TestDefault:
    def test_returns_the_mock_response_with_a_fresh_conversation_id_at_once(self, component: ComponentHarness) -> None:
        first, second = call(component), call(component)

        assert first["data"] == second["data"] == "Mock AI response"
        assert uuid.UUID(first["conversation_id"]) != uuid.UUID(second["conversation_id"])


class TestData:
    @pytest.mark.parametrize("data", ["Hello", {"a": 1}, [1, 2], 3, None, ""])
    def test_returns_the_declared_data_unchanged(self, component: ComponentHarness, data: Any) -> None:
        assert declare(component, data=data)["success"] is True

        response = call(component)

        assert response["data"] == data
        assert uuid.UUID(response["conversation_id"])

    def test_applies_to_every_call_whatever_it_asks_for(self, component: ComponentHarness) -> None:
        declare(component, data="Hello")

        first = finish(
            component,
            component.hass.async_create_task(
                component.hass.services.async_call("ai_task", "generate_data", {"task_name": "a", "instructions": "x", "entity_id": "ai_task.one"}, blocking=True, return_response=True)
            ),
        )
        second = call(component)

        assert first["data"] == second["data"] == "Hello"

    def test_a_second_declaration_replaces_the_first(self, component: ComponentHarness) -> None:
        declare(component, data="first", delay_seconds=100)
        declare(component, data="second")

        assert call(component)["data"] == "second"


class TestError:
    def test_raises_home_assistant_error_with_the_message(self, component: ComponentHarness) -> None:
        declare(component, error="boom")

        with pytest.raises(HomeAssistantError, match="boom"):
            call(component)

    def test_data_and_error_together_are_refused(self, component: ComponentHarness) -> None:
        reply = declare(component, data="x", error="y")

        assert reply["success"] is False
        assert call(component)["data"] == "Mock AI response"


class TestDelay:
    def test_waits_until_time_advances_past_the_delay(self, component: ComponentHarness) -> None:
        declare(component, data="late", delay_seconds=60)
        task = start_call(component)

        assert is_pending(component, task)
        advance(component, 16)
        assert is_pending(component, task)
        advance(component, 45)

        assert finish(component, task)["data"] == "late"

    def test_waits_in_real_seconds_without_time_advance(self, component: ComponentHarness) -> None:
        declare(component, data="late", delay_seconds=0.3)
        task = start_call(component)

        assert is_pending(component, task)
        assert finish(component, task)["data"] == "late"

    def test_an_error_is_raised_after_the_delay(self, component: ComponentHarness) -> None:
        declare(component, error="boom", delay_seconds=60)
        task = start_call(component)

        assert is_pending(component, task)
        advance(component, 61)

        with pytest.raises(HomeAssistantError, match="boom"):
            finish(component, task)

    def test_a_negative_delay_is_refused(self, component: ComponentHarness) -> None:
        assert declare(component, delay_seconds=-1)["success"] is False


class TestReset:
    def test_restores_the_default(self, component: ComponentHarness) -> None:
        declare(component, error="boom")

        assert component.command("ha_test_harness/ai_task/reset")["success"] is True

        assert call(component)["data"] == "Mock AI response"

    def test_ends_pending_calls_with_an_error_at_once(self, component: ComponentHarness) -> None:
        declare(component, data="stale", delay_seconds=3600)
        task = start_call(component)
        assert is_pending(component, task)

        assert component.command("ha_test_harness/ai_task/reset")["success"] is True

        with pytest.raises(HomeAssistantError, match="AI task stub cleared by test rollback"):
            finish(component, task)

    def test_a_stale_call_cannot_respond_after_a_new_declaration(self, component: ComponentHarness) -> None:
        declare(component, data="stale", delay_seconds=60)
        task = start_call(component)
        component.command("ha_test_harness/ai_task/reset")
        with pytest.raises(HomeAssistantError):
            finish(component, task)
        declare(component, data="fresh")
        advance(component, 120)

        assert call(component)["data"] == "fresh"
