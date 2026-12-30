"""Fixtures that load the ha_test_harness custom component into a real, in-process Home Assistant.

The rig is the unit test environment's own (``ha_integration_test_harness.unit.rig``). These tests
drive its event loop themselves, so they can send the component's commands one at a time.
"""

import asyncio
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.core import HomeAssistant

from ha_integration_test_harness.unit.rig import CommandChannel, load_hass_wrapper, patched_globals, set_up_component, start_home_assistant

INITIAL_FAKE_TIME = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


class ComponentHarness:
    """A running Home Assistant with the custom component set up, driven by its WebSocket commands."""

    def __init__(self, runner: asyncio.Runner, hass: HomeAssistant, hass_wrapper: ModuleType, component: ModuleType) -> None:
        self.hass = hass
        self.hass_wrapper = hass_wrapper
        self.component = component
        self._runner = runner
        self.channel = CommandChannel(hass)

    @property
    def connection(self) -> ActiveConnection:
        """The connection the commands are sent over."""
        connection: ActiveConnection = self.channel.connection
        return connection

    def run[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        """Run a coroutine on Home Assistant's event loop and return its result."""
        return self._runner.run(coroutine)

    def command(self, command_type: str, **fields: Any) -> dict[str, Any]:
        """Send a WebSocket command through Home Assistant's real dispatch and return the reply message."""
        return self.run(self.channel.command(command_type, fields))

    def settle(self) -> None:
        """Let every task Home Assistant has scheduled finish."""
        self.run(self.hass.async_block_till_done())

    @property
    def data(self) -> dict[str, Any]:
        """The component's own state, ``hass.data["ha_test_harness"]``."""
        data: dict[str, Any] = self.hass.data["ha_test_harness"]
        return data


@pytest.fixture
def component(tmp_path: Path) -> Iterator[ComponentHarness]:
    """The ha_test_harness component, loaded from ``src/`` into a real in-process Home Assistant."""
    with patched_globals():
        hass_wrapper = load_hass_wrapper(INITIAL_FAKE_TIME.timestamp())
        with asyncio.Runner() as runner:
            hass = runner.run(start_home_assistant(tmp_path))
            module = runner.run(set_up_component(hass))
            harness = ComponentHarness(runner, hass, hass_wrapper, module)
            runner.run(harness.channel.connect())
            yield harness
            runner.run(hass.async_stop(force=True))
