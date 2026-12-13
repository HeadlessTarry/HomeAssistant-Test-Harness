"""Fixtures that load the ha_test_harness custom component into a real, in-process Home Assistant.

Home Assistant itself runs for real: its event loop, state machine, registries, entity platforms and
WebSocket command dispatch. Only the HTTP server and the network are absent. The tests need no
container and no extra dependency; they use the ``homeassistant`` package from the dev dependency group.
"""

import asyncio
import importlib.util
import json
import logging
import sys
import time
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock

import astral.sun
import pytest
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

PACKAGE_DIR = Path(__file__).resolve().parents[2] / "src" / "ha_integration_test_harness"
HASS_WRAPPER_PATH = PACKAGE_DIR / "containers" / "homeassistant" / "hass_wrapper.py"
COMPONENT_MODULE = "custom_components.ha_test_harness"
COMMAND_TIMEOUT = 10  # seconds a command may take before the test gives up on a reply

# Everything the component's async_setup replaces process-wide. Each is snapshotted before setup and restored after the test.
_PATCHED_ATTRIBUTES: list[tuple[Any, str]] = [
    (time, "time"),
    (entity_helpers, "timer"),
    (dt_util, "utcnow"),
    (dt_util, "now"),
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

INITIAL_FAKE_TIME = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


class ComponentHarness:
    """A running Home Assistant with the custom component set up, driven by its WebSocket commands."""

    def __init__(self, runner: asyncio.Runner, hass: HomeAssistant, hass_wrapper: ModuleType, component: ModuleType) -> None:
        self.hass = hass
        self.hass_wrapper = hass_wrapper
        self.component = component
        self._runner = runner
        self._replies: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self.connection: ActiveConnection

    def run[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        """Run a coroutine on Home Assistant's event loop and return its result."""
        return self._runner.run(coroutine)

    def command(self, command_type: str, **fields: Any) -> dict[str, Any]:
        """Send a WebSocket command through Home Assistant's real dispatch and return the reply message."""
        return self.run(self._command(command_type, fields))

    def settle(self) -> None:
        """Let every task Home Assistant has scheduled finish."""
        self.run(self.hass.async_block_till_done())

    @property
    def data(self) -> dict[str, Any]:
        """The component's own state, ``hass.data["ha_test_harness"]``."""
        data: dict[str, Any] = self.hass.data["ha_test_harness"]
        return data

    async def _command(self, command_type: str, fields: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        message_id = self._next_id
        reply: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._replies[message_id] = reply
        self.connection.async_handle({"id": message_id, "type": command_type, **fields})
        return await asyncio.wait_for(reply, COMMAND_TIMEOUT)

    def _receive(self, raw: bytes | str | dict[str, Any]) -> None:
        message: dict[str, Any] = raw if isinstance(raw, dict) else json.loads(raw)
        self._replies.pop(message["id"]).set_result(message)

    async def _connect(self) -> None:
        user = await self.hass.auth.async_create_user("harness test", group_ids=["system-admin"])
        logger = WebSocketAdapter(logging.getLogger(__name__), {"connid": 1})
        self.connection = ActiveConnection(logger, self.hass, self._receive, user, None, "127.0.0.1")


_hass_wrapper_module: ModuleType | None = None


def _load_hass_wrapper(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Return the container's hass_wrapper module, registered where the component looks for it.

    The component binds the module on its first import and keeps it, so every test shares one copy and
    only resets its fake clock. Loading it patches ``time.time`` for the whole process, which is undone here.
    """
    global _hass_wrapper_module  # noqa: PLW0603 - one module object for the whole session, as the component keeps the first one it imports
    if _hass_wrapper_module is None:
        real_time = time.time
        spec = importlib.util.spec_from_file_location("hass_wrapper", HASS_WRAPPER_PATH)
        assert spec is not None
        assert spec.loader is not None
        _hass_wrapper_module = importlib.util.module_from_spec(spec)
        sys.modules["hass_wrapper"] = _hass_wrapper_module  # the module looks itself up in sys.modules while it loads
        try:
            spec.loader.exec_module(_hass_wrapper_module)
        finally:
            time.time = real_time
    monkeypatch.setitem(sys.modules, "hass_wrapper", _hass_wrapper_module)
    _hass_wrapper_module.set_fake_time(INITIAL_FAKE_TIME.timestamp())
    return _hass_wrapper_module


async def _start_home_assistant(config_dir: Path) -> HomeAssistant:
    hass = HomeAssistant(str(config_dir))
    hass.config.location_name = "Component unit tests"
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.async_start()
    loader.async_setup(hass)
    await bootstrap.async_load_base_functionality(hass)
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    hass.config.components.add("http")  # the media_player platform depends on the HTTP component...
    hass.http = MagicMock()  # ...which would bind a real port, so its server is the one thing faked
    return hass


@pytest.fixture
def component(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ComponentHarness]:
    """The ha_test_harness component, loaded from ``src/`` into a real in-process Home Assistant."""
    for owner, name in _PATCHED_ATTRIBUTES:
        if hasattr(owner, name):  # the component patches the sun condition's aliases only where they exist
            monkeypatch.setattr(owner, name, getattr(owner, name))
    hass_wrapper = _load_hass_wrapper(monkeypatch)
    monkeypatch.syspath_prepend(str(PACKAGE_DIR))  # makes src/.../custom_components the ``custom_components`` package HA scans

    with asyncio.Runner() as runner:
        hass = runner.run(_start_home_assistant(tmp_path))
        assert runner.run(async_setup_component(hass, "ha_test_harness", {}))
        runner.run(hass.async_block_till_done())
        harness = ComponentHarness(runner, hass, hass_wrapper, sys.modules[COMPONENT_MODULE])
        runner.run(harness._connect())
        yield harness
        runner.run(hass.async_stop(force=True))
