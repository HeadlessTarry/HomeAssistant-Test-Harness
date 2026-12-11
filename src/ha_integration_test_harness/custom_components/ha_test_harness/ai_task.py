"""The ``ai_task.generate_data`` action and the AI task stub that decides its outcome.

The component registers its own response-only ``ai_task.generate_data`` action. By default it returns a
fixed mock response at once. A test declares an AI task stub to choose the data it returns, an error it
raises, and how long it waits first. One stub applies to every call until test rollback.

WebSocket commands exposed:
  ha_test_harness/ai_task/set   - Declare the AI task stub, replacing any earlier one.
  ha_test_harness/ai_task/reset  - Clear the stub and end calls still waiting on its delay with an error.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

DOMAIN = "ha_test_harness"
DEFAULT_DATA = "Mock AI response"
ROLLBACK_MESSAGE = "AI task stub cleared by test rollback"

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AiTaskStub:
    """What ``ai_task.generate_data`` does: respond with ``data`` or raise ``error``, after ``delay_seconds``."""

    data: Any = DEFAULT_DATA
    error: str | None = None
    delay_seconds: float = 0


@dataclass
class AiTaskState:
    """The current stub, and the calls waiting on a delay."""

    stub: AiTaskStub
    waiting: set[asyncio.Future[None]]


def async_setup_ai_task(hass: HomeAssistant) -> None:
    """Register ``ai_task.generate_data`` and the AI task WebSocket commands."""
    hass.data[DOMAIN]["ai_task"] = AiTaskState(stub=AiTaskStub(), waiting=set())

    async def generate_data(call: ServiceCall) -> ServiceResponse:
        return await _generate_data(hass, call)

    hass.services.async_register(
        "ai_task",
        "generate_data",
        generate_data,
        schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
        supports_response=SupportsResponse.ONLY,
    )
    websocket_api.async_register_command(hass, ws_ai_task_set)
    websocket_api.async_register_command(hass, ws_ai_task_reset)


async def _generate_data(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Handle ai_task.generate_data: wait, then respond or raise as the stub says."""
    state: AiTaskState = hass.data[DOMAIN]["ai_task"]
    stub = state.stub
    _LOGGER.info("[ha_test_harness] ai_task.generate_data called with data: %s", call.data)
    if stub.delay_seconds > 0:
        await _wait(hass, state, stub.delay_seconds)
    if stub.error is not None:
        raise HomeAssistantError(stub.error)
    return {"conversation_id": str(uuid.uuid4()), "data": stub.data}


async def _wait(hass: HomeAssistant, state: AiTaskState, seconds: float) -> None:
    """Wait on Home Assistant's own timer, so time advance moves it like a script ``delay``; rollback ends it early."""
    waiter: asyncio.Future[None] = hass.loop.create_future()

    def release(_now: Any) -> None:
        if not waiter.done():
            waiter.set_result(None)

    cancel_timer = async_call_later(hass, seconds, release)
    state.waiting.add(waiter)
    try:
        await waiter
    finally:
        cancel_timer()
        state.waiting.discard(waiter)


@websocket_command(
    {
        vol.Required("type"): "ha_test_harness/ai_task/set",
        vol.Optional("data"): object,
        vol.Optional("error"): str,
        vol.Optional("delay_seconds", default=0): vol.All(vol.Coerce(float), vol.Range(min=0)),
    }
)
@async_response
async def ws_ai_task_set(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/ai_task/set: declare the AI task stub; ``data`` and ``error`` cannot be combined."""
    if "data" in msg and "error" in msg:
        connection.send_error(msg["id"], "invalid_stub", "An AI task stub cannot have both data and error")
        return
    stub = AiTaskStub(error=msg.get("error"), delay_seconds=msg["delay_seconds"], **({"data": msg["data"]} if "data" in msg else {}))
    hass.data[DOMAIN]["ai_task"].stub = stub
    connection.send_result(msg["id"], {"set": True})


@websocket_command({vol.Required("type"): "ha_test_harness/ai_task/reset"})
@async_response
async def ws_ai_task_reset(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/ai_task/reset: clear the stub and end waiting calls with an error, without waiting on anything."""
    state: AiTaskState = hass.data[DOMAIN]["ai_task"]
    state.stub = AiTaskStub()
    for waiter in list(state.waiting):
        if not waiter.done():
            waiter.set_exception(HomeAssistantError(ROLLBACK_MESSAGE))
    connection.send_result(msg["id"], {"reset": True})
