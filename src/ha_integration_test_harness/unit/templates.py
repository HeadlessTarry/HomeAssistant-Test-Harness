"""Load template entity definitions into Home Assistant's real ``template`` integration."""

import asyncio
import contextlib
import copy
import logging
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import probatio
from homeassistant.components import template as template_integration
from homeassistant.components.template import helpers as template_helpers
from homeassistant.components.template.config import async_validate_config_section
from homeassistant.components.template.const import PLATFORMS
from homeassistant.config import format_schema_error
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.helpers.script import async_validate_actions_config
from homeassistant.util.yaml import load_yaml

from ..exceptions import HomeAssistantClientError
from .connection import UnitInstance
from .project import ProjectSecrets

# Home Assistant keeps these in the template integration's helpers; older releases keep them in the package itself
_loading: Any = template_helpers if hasattr(template_helpers, "process_config") else template_integration
_process_config = getattr(_loading, "process_config", None) or _loading._process_config
_DATA_COORDINATORS: Any = _loading.DATA_COORDINATORS

Definition = str | Path | dict[str, Any]


class _ErrorCollector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@contextlib.contextmanager
def _collected_errors() -> Iterator[list[str]]:
    collector = _ErrorCollector()
    homeassistant_logger = logging.getLogger("homeassistant")
    homeassistant_logger.addHandler(collector)
    try:
        yield collector.messages
    finally:
        homeassistant_logger.removeHandler(collector)


def read_definitions(definitions: Sequence[Definition], config_root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Return each definition with a label naming where it came from, reading the YAML files.

    A relative path is resolved against the Home Assistant configuration root. A file may hold one
    item of Home Assistant's ``template:`` list, or a list of them.

    Raises:
        HomeAssistantClientError: If a file cannot be read or does not hold template definitions.
    """
    items: list[tuple[str, dict[str, Any]]] = []
    for position, definition in enumerate(definitions, start=1):
        if isinstance(definition, dict):
            items.append((f"definition {position}", copy.deepcopy(definition)))
            continue
        path = config_root / definition
        try:
            loaded = load_yaml(str(path), ProjectSecrets(config_root))
        except (OSError, HomeAssistantError) as e:
            raise HomeAssistantClientError(f"Cannot read template definition {path}: {e}") from e
        for item in loaded if isinstance(loaded, list) else [loaded]:
            if not isinstance(item, dict):
                raise HomeAssistantClientError(f"{path} does not hold a template definition: expected a mapping, got {item!r}")
            items.append((str(path), item))
    return items


def _added_entities(hass: HomeAssistant) -> int:
    return sum(len(platform.entities) for platform in async_get_platforms(hass, "template"))


def _take_coordinators(hass: HomeAssistant) -> list[Any]:
    """Remove and return the trigger coordinators the template integration holds."""
    held = hass.data.get(_DATA_COORDINATORS)
    coordinators: list[Any] = list(held or [])
    if _DATA_COORDINATORS in hass.data:
        del hass.data[_DATA_COORDINATORS]
    return coordinators


async def load_template_entities(instance: UnitInstance, items: list[tuple[str, dict[str, Any]]]) -> None:
    """Validate and load the definitions.

    Home Assistant logs an invalid definition, drops it and reports success, so each one is validated
    first and the entities that arrive are counted against the entities that were defined.

    Raises:
        HomeAssistantClientError: With Home Assistant's own message, if a definition does not load.
    """
    hass = instance.hass
    sections = []
    for label, item in items:
        try:
            section = await async_validate_config_section(hass, item)
            if "actions" in section:
                await async_validate_actions_config(hass, list(section["actions"]))
        except probatio.Invalid as e:
            raise HomeAssistantClientError(f"Invalid template {label}: {format_schema_error(hass, e, 'template', item)}") from e
        except HomeAssistantError as e:
            raise HomeAssistantClientError(f"Invalid template {label}: {e}") from e
        sections.append(section)

    expected = sum(len(section[platform]) for section in sections for platform in PLATFORMS if platform in section)
    before = _added_entities(hass)
    # process_config shuts down the coordinators it finds, so keep those of earlier loads out of its way
    earlier = _take_coordinators(hass)
    with _collected_errors() as errors:
        try:
            await _process_config(hass, {"template": sections})
            await instance.settle()
            async with asyncio.timeout(5):
                while _added_entities(hass) - before < expected:
                    await asyncio.sleep(0.01)
        except TimeoutError:
            pass
        finally:
            hass.data[_DATA_COORDINATORS] = earlier + _take_coordinators(hass)

        added = _added_entities(hass) - before
        if added < expected:
            details = "\n".join(errors) or "Home Assistant logged no error."
            raise HomeAssistantClientError(f"Only {added} of {expected} template entities loaded:\n{details}")
