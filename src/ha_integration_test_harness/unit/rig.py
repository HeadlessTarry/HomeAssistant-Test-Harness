"""Run the bundled ha_test_harness custom component in a real, in-process Home Assistant.

Home Assistant runs for real: its event loop, state machine, registries, entity platforms and
WebSocket command dispatch. Only the HTTP server and the network are absent. The unit test
environment and the harness's own component tests share this module.
"""

import asyncio
import contextlib
import importlib.util
import json
import logging
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock

import astral.sun
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.components.sun import condition as sun_condition
from homeassistant.components.sun.entity import Sun
from homeassistant.components.template.template_entity import TemplateEntity
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.http import WebSocketAdapter
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity as entity_helpers
from homeassistant.helpers import event as event_helpers
from homeassistant.helpers import sun as sun_helpers
from homeassistant.helpers.ratelimit import KeyedRateLimit
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

PACKAGE_DIR = Path(__file__).resolve().parents[1]
HASS_WRAPPER_PATH = PACKAGE_DIR / "containers" / "homeassistant" / "hass_wrapper.py"
COMPONENT_MODULE = "custom_components.ha_test_harness"
COMMAND_TIMEOUT = 10  # seconds a command may take before the caller gives up on a reply

# Everything the component's async_setup, or Home Assistant's core config, replaces process-wide.
_PATCHED_ATTRIBUTES: list[tuple[Any, str]] = [
    (time, "time"),
    (entity_helpers, "timer"),
    (dt_util, "utcnow"),
    (dt_util, "now"),
    (dt_util, "DEFAULT_TIME_ZONE"),
    (event_helpers, "time_tracker_utcnow"),
    (event_helpers, "time_tracker_timestamp"),
    (TemplateEntity, "_handle_results"),
    (KeyedRateLimit, "async_schedule_action"),
    (Sun, "_async_write_ha_state"),
    (sun_helpers, "is_up"),
    (sun_helpers, "get_astral_event_next"),
    (astral.sun, "elevation"),
    (sun_condition, "is_up"),
    (sun_condition, "get_astral_event_next"),
]

_hass_wrapper_module: ModuleType | None = None


@contextlib.contextmanager
def patched_globals() -> Iterator[None]:
    """Undo, on exit, everything that running the component changes process-wide, so later code sees real time."""
    # The component patches the sun condition's aliases only where they exist
    originals = [(owner, name, getattr(owner, name)) for owner, name in _PATCHED_ATTRIBUTES if hasattr(owner, name)]
    original_path = list(sys.path)
    original_wrapper = sys.modules.get("hass_wrapper")
    try:
        sys.path.insert(0, str(PACKAGE_DIR))  # makes .../custom_components the ``custom_components`` package HA scans
        yield
    finally:
        for owner, name, value in originals:
            setattr(owner, name, value)
        sys.path[:] = original_path
        if original_wrapper is None:
            sys.modules.pop("hass_wrapper", None)
        else:
            sys.modules["hass_wrapper"] = original_wrapper


def load_hass_wrapper(timestamp: float) -> ModuleType:
    """Return the container's hass_wrapper module, registered where the component looks for it, with its clock at ``timestamp``.

    The component binds the module on its first import and keeps it, so every instance shares one copy and
    only resets its fake clock. Loading it patches ``time.time`` for the whole process, which is undone here.
    """
    # One module object for the whole process, as the component keeps the first one it imports
    global _hass_wrapper_module  # noqa: PLW0603
    component = sys.modules.get(COMPONENT_MODULE)
    if component is not None:
        _hass_wrapper_module = component.hass_wrapper  # this module may have been imported afresh since the component was
    if _hass_wrapper_module is None:
        real_time = time.time
        spec = importlib.util.spec_from_file_location("hass_wrapper", HASS_WRAPPER_PATH)
        assert spec is not None  # noqa: S101 - the file ships with the package
        assert spec.loader is not None  # noqa: S101
        module = importlib.util.module_from_spec(spec)
        sys.modules["hass_wrapper"] = module  # the module looks itself up in sys.modules while it loads
        try:
            spec.loader.exec_module(module)
        finally:
            time.time = real_time
        _hass_wrapper_module = module
    sys.modules["hass_wrapper"] = _hass_wrapper_module
    _hass_wrapper_module.set_fake_time(timestamp)
    return _hass_wrapper_module


async def start_home_assistant(config_dir: Path) -> HomeAssistant:
    """Start a Home Assistant on the running event loop, with the base registries loaded and no HTTP server."""
    hass = HomeAssistant(str(config_dir))
    hass.config.location_name = "Test Harness"
    hass.config.skip_pip = True
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.async_start()
    loader.async_setup(hass)
    await bootstrap.async_load_base_functionality(hass)
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    hass.config.components.add("http")  # the media_player platform depends on the HTTP component...
    hass.http = MagicMock()  # ...which would bind a real port, so its server is the one thing faked
    return hass


async def set_up_component(hass: HomeAssistant) -> ModuleType:
    """Set up the ha_test_harness component and return its module."""
    if not await async_setup_component(hass, "ha_test_harness", {}):
        raise RuntimeError("The ha_test_harness component failed to set up")
    await hass.async_block_till_done()
    return sys.modules[COMPONENT_MODULE]


class CommandChannel:
    """Sends WebSocket commands through Home Assistant's real dispatch, as an authenticated admin."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._replies: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self.connection: ActiveConnection

    async def connect(self) -> None:
        """Create the user the commands run as."""
        user = await self._hass.auth.async_create_user("harness test", group_ids=["system-admin"])
        logger = WebSocketAdapter(logging.getLogger(__name__), {"connid": 1})
        self.connection = ActiveConnection(logger, self._hass, self._receive, user, None, "127.0.0.1")

    async def command(self, command_type: str, fields: dict[str, Any]) -> dict[str, Any]:
        """Send one command and return the reply message."""
        self._next_id += 1
        message_id = self._next_id
        reply: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._replies[message_id] = reply
        self.connection.async_handle({"id": message_id, "type": command_type, **fields})
        return await asyncio.wait_for(reply, COMMAND_TIMEOUT)

    def _receive(self, raw: bytes | str | dict[str, Any]) -> None:
        message: dict[str, Any] = raw if isinstance(raw, dict) else json.loads(raw)
        self._replies.pop(message["id"]).set_result(message)
