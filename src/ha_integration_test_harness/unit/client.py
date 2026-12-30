"""The ``HomeAssistant`` client of the unit test environment, and the instance behind it."""

import contextlib
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from datetime import time as dt_time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import probatio
from homeassistant.components import rest_command
from homeassistant.core import HomeAssistant as HassCore
from homeassistant.helpers.template import async_load_custom_templates
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import get_unit_system

from ..docker_manager import detect_ha_config_root
from ..exceptions import HomeAssistantClientError
from ..homeassistant_client import HomeAssistant
from ..rest_command import RestCommandResponse
from . import templates
from .connection import InProcessHttp, InProcessWebSocket, LoopThread, UnitInstance, register_action_response
from .project import core_settings, rest_command_definition
from .rig import CommandChannel, load_hass_wrapper, patched_globals, set_up_component, start_home_assistant

_BASE_URL = "https://unit.invalid"


class UnitHomeAssistant(HomeAssistant):
    """The harness's client, connected to a Home Assistant inside this process."""

    def __init__(self, instance: UnitInstance, websockets: SimpleNamespace, config_root: Path) -> None:
        super().__init__(_BASE_URL, "unit")
        self._http = InProcessHttp(instance)
        self._websocket = websockets
        self._instance = instance
        self._config_root = config_root

    def given_template_entities(self, *definitions: str | Path | dict[str, Any]) -> None:
        items = templates.read_definitions(definitions, self._config_root)
        self._instance.loop.run(templates.load_template_entities(self._instance, items))

    def given_an_action_response(self, action: str, response: dict[str, Any]) -> None:
        domain, _, name = action.partition(".")
        if not domain or not name:
            raise ValueError(f"{action!r} is not an action name; use <domain>.<action>")
        register_action_response(self._instance.hass, domain, name, response)

    def given_a_rest_command_response(
        self,
        action: str,
        *responses: RestCommandResponse,
        when_url: str | None = None,
        when_headers: dict[str, str] | None = None,
        when_body: dict[str, Any] | str | None = None,
    ) -> None:
        # Only a stubbed action is registered, so no call in a unit test can reach the network
        domain, _, name = action.partition(".")
        if domain == "rest_command" and not self._instance.hass.services.has_service(domain, name):
            self._instance.loop.run(_register_rest_command(self._instance, self._config_root, name))
        super().given_a_rest_command_response(action, *responses, when_url=when_url, when_headers=when_headers, when_body=when_body)

    def assert_entity_was_in_state(
        self,
        entity_id: str,
        expected_state: str | Callable[[str], bool] | None = None,
        between: tuple[dt_time, dt_time] | None = None,
        expected_attributes: dict[str, Any] | None = None,
        require_full_duration: bool = False,
    ) -> NoReturn:
        raise HomeAssistantClientError("The unit test environment does not support assert_entity_was_in_state(): it records no history. Use an integration test for it.")

    def _build_assertion_diagnostics(self, entity_id: str) -> str:
        return ""  # the diagnostics are a state change history, which is not recorded here


async def _register_rest_command(instance: UnitInstance, config_root: Path, name: str) -> None:
    """Register one ``rest_command`` action of the project's configuration with Home Assistant's own integration."""
    definition = rest_command_definition(config_root, name)
    if not await async_setup_component(instance.hass, "network", {}):  # the HTTP session rest_command uses needs it
        raise RuntimeError("Home Assistant's network integration failed to set up")
    try:
        config = rest_command.CONFIG_SCHEMA({"rest_command": {name: definition}})
    except probatio.Invalid as e:
        raise HomeAssistantClientError(f"rest_command.{name} in {config_root / 'configuration.yaml'} is invalid: {e}") from e
    await rest_command.async_setup(instance.hass, config)
    await instance.settle()


async def _set_up(hass: HassCore, settings: dict[str, Any]) -> None:
    if "time_zone" in settings:
        await hass.config.async_set_time_zone(str(settings["time_zone"]))
    for key, convert in (("latitude", float), ("longitude", float), ("elevation", int)):
        if key in settings:
            setattr(hass.config, key, convert(settings[key]))
    if "unit_system" in settings:
        hass.config.units = get_unit_system(str(settings["unit_system"]))
    for domain in ("homeassistant", "config", "sun", "template"):
        if not await async_setup_component(hass, domain, {}):
            raise RuntimeError(f"Home Assistant's {domain} integration failed to set up")
    await async_load_custom_templates(hass)


@contextlib.contextmanager
def running_home_assistant() -> Iterator[UnitHomeAssistant]:
    """Start a Home Assistant in this process, yield a client for it, then stop it and restore real time."""
    config_root = detect_ha_config_root().resolve()
    settings = core_settings(config_root)  # fails before anything starts
    with patched_globals(), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as config_dir:
        custom_templates = config_root / "custom_templates"
        if custom_templates.is_dir():
            shutil.copytree(custom_templates, Path(config_dir) / "custom_templates")
        # The clock starts frozen at the current second, as a container's does
        load_hass_wrapper(float(int(time.time())))
        loop = LoopThread()
        try:
            hass = loop.run(start_home_assistant(Path(config_dir)))
            try:
                loop.run(_set_up(hass, settings))
                component = loop.run(set_up_component(hass))
                channel = CommandChannel(hass)
                loop.run(channel.connect())
                instance = UnitInstance(hass, loop, component)
                client = UnitHomeAssistant(instance, SimpleNamespace(WebSocket=lambda: InProcessWebSocket(instance, channel)), config_root)
                client.set_timezone(client.get_config().get("time_zone"))
                client._test_start_time = datetime.now()
                yield client
            finally:
                loop.run(hass.async_stop(force=True))
        finally:
            loop.close()
