"""Recording of ``notify`` calls and per-test notify stubs.

The component listens to Home Assistant's ``call_service`` event and keeps every call in the ``notify``
domain in an in-memory buffer, with the params the caller passed (before schema validation). A notify
stub is a ``notify`` action registered for the duration of a test, so that calls to a target that does
not exist in the test environment (such as ``notify.mobile_app_<device>``) succeed and are recorded.

WebSocket commands exposed:
  ha_test_harness/notify/get         - Read the notifications recorded so far, in call order.
  ha_test_harness/notify/reset       - Discard recorded notifications and dismiss persistent notifications.
  ha_test_harness/notify/stub_add    - Register a notify stub.
  ha_test_harness/notify/stub_remove - Remove a notify stub.
"""

from __future__ import annotations

import logging
from typing import Any

import probatio as vol
from homeassistant.components import persistent_notification, websocket_api
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.util import dt as dt_util

DOMAIN = "ha_test_harness"
NOTIFY_DOMAIN = "notify"

_LOGGER = logging.getLogger(__name__)


def async_setup_notifications(hass: HomeAssistant) -> None:
    """Start recording ``notify`` calls and register the notification WebSocket commands."""
    notifications: list[dict[str, Any]] = []
    hass.data[DOMAIN]["notifications"] = notifications
    hass.data[DOMAIN]["notify_stubs"] = set()

    @callback
    def record_call(event: Event) -> None:
        if event.data.get("domain") != NOTIFY_DOMAIN:
            return
        service_data = event.data.get("service_data") or {}
        notifications.append(
            {
                "action": f"{NOTIFY_DOMAIN}.{event.data['service']}",
                "message": service_data.get("message"),
                "title": service_data.get("title"),
                "data": service_data.get("data"),
                "time": dt_util.utcnow().isoformat(),
            }
        )

    hass.bus.async_listen(EVENT_CALL_SERVICE, record_call)

    websocket_api.async_register_command(hass, ws_notify_get)
    websocket_api.async_register_command(hass, ws_notify_reset)
    websocket_api.async_register_command(hass, ws_notify_stub_add)
    websocket_api.async_register_command(hass, ws_notify_stub_remove)


def _handle_stub_call(call: ServiceCall) -> None:
    """Accept a notification sent to a notify stub; the recording listener has already seen it."""
    _LOGGER.info("[ha_test_harness] notify stub %s.%s called", call.domain, call.service)


def _split_notify_action(action: str) -> str | None:
    """Return the name part of a ``notify.<name>`` action, or None when ``action`` is not one."""
    domain, separator, name = action.partition(".")
    if domain != NOTIFY_DOMAIN or not separator or not name:
        return None
    return name


@websocket_command({vol.Required("type"): "ha_test_harness/notify/get"})
@async_response
async def ws_notify_get(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/notify/get: return every notification recorded so far, in call order."""
    connection.send_result(msg["id"], {"notifications": list(hass.data[DOMAIN]["notifications"])})


@websocket_command({vol.Required("type"): "ha_test_harness/notify/reset"})
@async_response
async def ws_notify_reset(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/notify/reset: discard recorded notifications and dismiss persistent notifications."""
    persistent_notification.async_dismiss_all(hass)  # no async_block_till_done: it would wait for automations sitting in a long delay
    hass.data[DOMAIN]["notifications"].clear()
    connection.send_result(msg["id"], {"reset": True})


@websocket_command({vol.Required("type"): "ha_test_harness/notify/stub_add", vol.Required("action"): str})
@async_response
async def ws_notify_stub_add(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/notify/stub_add: register a notify stub, refusing to shadow an existing action."""
    action: str = msg["action"]
    name = _split_notify_action(action)
    if name is None:
        connection.send_error(msg["id"], "invalid_action", f"{action!r} is not in the notify domain; a notify stub must be named notify.<name>")
        return

    stubs: set[str] = hass.data[DOMAIN]["notify_stubs"]
    if name not in stubs:
        if hass.services.has_service(NOTIFY_DOMAIN, name):
            connection.send_error(msg["id"], "action_exists", f"{action} already exists in Home Assistant, so it cannot be declared as a notify stub")
            return
        hass.services.async_register(NOTIFY_DOMAIN, name, _handle_stub_call, schema=vol.Schema({}, extra=vol.ALLOW_EXTRA))
        stubs.add(name)

    connection.send_result(msg["id"], {"action": action})


@websocket_command({vol.Required("type"): "ha_test_harness/notify/stub_remove", vol.Required("action"): str})
@async_response
async def ws_notify_stub_remove(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/notify/stub_remove: remove a notify stub; any other action is left alone."""
    name = _split_notify_action(msg["action"])
    stubs: set[str] = hass.data[DOMAIN]["notify_stubs"]
    if name is not None and name in stubs:
        hass.services.async_remove(NOTIFY_DOMAIN, name)
        stubs.discard(name)
    connection.send_result(msg["id"], {"action": msg["action"]})
