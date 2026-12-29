"""The ``HomeAssistant`` client of the unit test environment, and the instance behind it."""

import contextlib
import logging
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from datetime import time as dt_time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

from homeassistant.core import HomeAssistant as HassCore
from homeassistant.helpers.template import async_load_custom_templates
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import get_unit_system
from homeassistant.util.yaml import Secrets, load_yaml

from ..docker_manager import detect_ha_config_root
from ..exceptions import HomeAssistantClientError
from ..homeassistant_client import HomeAssistant
from . import templates
from .connection import InProcessHttp, InProcessWebSocket, LoopThread, register_action_response
from .rig import CommandChannel, load_hass_wrapper, patched_globals, set_up_component, start_home_assistant

logger = logging.getLogger(__name__)

_BASE_URL = "http://unit.invalid"


class UnitHomeAssistant(HomeAssistant):
    """The harness's client, connected to a Home Assistant inside this process."""

    def __init__(self, hass: HassCore, loop: LoopThread, http: InProcessHttp, websockets: SimpleNamespace, config_root: Path) -> None:
        super().__init__(_BASE_URL, "unit")
        self._http = http
        self._websocket = websockets
        self._hass = hass
        self._loop = loop
        self._component = http._component
        self._config_root = config_root

    def given_template_entities(self, *definitions: str | Path | dict[str, Any]) -> None:
        items = templates.read_definitions(definitions, self._config_root)
        self._loop.run(templates.load_template_entities(self._hass, self._component, items))

    def given_an_action_response(self, action: str, response: dict[str, Any]) -> None:
        domain, _, name = action.partition(".")
        if not domain or not name:
            raise ValueError(f"{action!r} is not an action name; use <domain>.<action>")
        self._loop.run(register_action_response(self._hass, domain, name, response))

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


def _core_settings(config_root: Path) -> dict[str, Any]:
    """The ``homeassistant:`` settings of the project's configuration that change what a template renders."""
    configuration = config_root / "configuration.yaml"
    if not configuration.is_file():
        return {}
    try:
        loaded = load_yaml(str(configuration), Secrets(config_root))
        core = loaded.get("homeassistant") if isinstance(loaded, dict) else None
    except Exception as e:
        logger.warning(f"Could not read {configuration}; using Home Assistant's default time zone, location and units: {e}")
        return {}
    keys = ("time_zone", "latitude", "longitude", "elevation", "unit_system")
    return {key: core[key] for key in keys if isinstance(core, dict) and core.get(key) is not None}


async def _set_up(hass: HassCore, settings: dict[str, Any]) -> None:
    if "time_zone" in settings:
        await hass.config.async_set_time_zone(str(settings["time_zone"]))
    for key, convert in (("latitude", float), ("longitude", float), ("elevation", int)):
        if key in settings:
            setattr(hass.config, key, convert(settings[key]))
    if "unit_system" in settings:
        hass.config.units = get_unit_system(str(settings["unit_system"]))
    for domain in ("homeassistant", "config", "template"):
        if not await async_setup_component(hass, domain, {}):
            raise RuntimeError(f"Home Assistant's {domain} integration failed to set up")
    await async_load_custom_templates(hass)


@contextlib.contextmanager
def running_home_assistant() -> Iterator[UnitHomeAssistant]:
    """Start a Home Assistant in this process, yield a client for it, then stop it and restore real time."""
    config_root = detect_ha_config_root().resolve()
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
                loop.run(_set_up(hass, _core_settings(config_root)))
                component = loop.run(set_up_component(hass))
                channel = CommandChannel(hass)
                loop.run(channel.connect())
                client = UnitHomeAssistant(
                    hass,
                    loop,
                    InProcessHttp(hass, loop, component),
                    SimpleNamespace(WebSocket=lambda: InProcessWebSocket(hass, loop, component, channel)),
                    config_root,
                )
                client.set_timezone(client.get_config().get("time_zone"))
                client._test_start_time = datetime.now()
                yield client
            finally:
                loop.run(hass.async_stop(force=True))
        finally:
            loop.close()
