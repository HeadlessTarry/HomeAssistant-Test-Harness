"""Read the parts of a project's YAML that a unit test needs, and nothing else.

A file is parsed into nodes first, and a ``!secret`` or ``!include`` is resolved only where a caller asks
for its value. One that cannot be resolved elsewhere in the file therefore has no effect.
"""

import contextlib
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from annotatedyaml import YAMLException
from annotatedyaml.loader import FastSafeLoader, PythonSafeLoader
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.yaml import Secrets, load_yaml

from ..exceptions import HomeAssistantClientError

_CORE_SETTINGS = ("time_zone", "latitude", "longitude", "elevation", "unit_system")


class ProjectSecrets(Secrets):
    """The project's secrets: its ``fakesecrets.yaml`` stands in when its root has no ``secrets.yaml``."""

    def get(self, requester_path: str, secret: str) -> Any:
        try:
            return super().get(requester_path, secret)
        except YAMLException:
            real, fake = self.config_dir / "secrets.yaml", self.config_dir / "fakesecrets.yaml"
            if real.is_file() or not fake.is_file():
                raise
            values = load_yaml(str(fake))
            if not isinstance(values, dict) or secret not in values:
                raise
            return values[secret]


@dataclass(frozen=True)
class _Value:
    """A value in a project's YAML, resolved only when asked for."""

    secrets: Secrets
    loader: FastSafeLoader | PythonSafeLoader | None = None
    node: yaml.Node | None = None
    literal: Any = None  # the value itself, for what has no node of its own

    @classmethod
    def of_file(cls, path: Path, secrets: Secrets) -> _Value:
        loader: FastSafeLoader | PythonSafeLoader
        with path.open(encoding="utf-8") as stream:
            # The loaders Home Assistant tries, in its order: the fast one reads some files the other refuses
            try:
                loader = FastSafeLoader(stream, secrets)
                node = loader.get_single_node()
            except yaml.YAMLError:
                stream.seek(0)
                loader = PythonSafeLoader(stream, secrets)  # words its errors better
                node = loader.get_single_node()
        return cls(secrets, loader, node)

    def resolve(self) -> Any:
        if self.loader is None or self.node is None:
            return self.literal
        return self.loader.construct_document(self.node)

    def members(self) -> dict[str, _Value]:
        """The keys of a mapping, following ``!include``, without resolving their values."""
        if self.loader is not None and self.node is not None:
            if self.node.tag == "!include":
                return self.of_file(Path(self.loader.name).parent / self.node.value, self.secrets).members()
            if self.node.tag == "!include_dir_merge_named":
                return _merged_members(Path(self.loader.name).parent / self.node.value, self.secrets)
            if self.node.tag == "!include_dir_named":
                # One !include for each file, so that only the file that is asked for is opened
                folder = Path(self.loader.name).parent / self.node.value
                return {path.stem: _Value(self.secrets, self.loader, yaml.ScalarNode("!include", str(path), self.node.start_mark)) for path in _yaml_files(folder)}
            if isinstance(self.node, yaml.MappingNode):
                self.loader.flatten_mapping(self.node)  # applies ``<<:`` merge keys
                return {str(self.loader.construct_document(key)): _Value(self.secrets, self.loader, value) for key, value in self.node.value}
        value = self.resolve()
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise HomeAssistantError(f"expected a mapping, got {value!r}")
        return {str(key): _Value(self.secrets, literal=item) for key, item in value.items()}


def _yaml_files(folder: Path) -> Iterator[Path]:
    """The files an ``!include_dir_*`` tag takes from a folder, in the order Home Assistant reads them."""
    for directory, subdirectories, files in os.walk(folder):
        subdirectories[:] = [name for name in subdirectories if not name.startswith(".")]
        for name in sorted(files):
            if name.endswith(".yaml") and not name.startswith(".") and name != "secrets.yaml":
                yield Path(directory) / name


def _merged_members(folder: Path, secrets: Secrets) -> dict[str, _Value]:
    """The members of ``!include_dir_merge_named``, which takes the mappings of a folder's files and skips the rest."""
    members: dict[str, _Value] = {}
    for path in _yaml_files(folder):
        file = _Value.of_file(path, secrets)
        if isinstance(file.node, yaml.MappingNode):
            members.update(file.members())
    return members


@contextlib.contextmanager
def _reading(what: str) -> Iterator[None]:
    try:
        yield
    except RecursionError as e:
        raise HomeAssistantClientError(f"Cannot read {what}: its !include files include each other") from e
    except (OSError, UnicodeDecodeError, yaml.YAMLError, YAMLException, HomeAssistantError) as e:
        raise HomeAssistantClientError(f"Cannot read {what}: {e}") from e


def _configuration(config_root: Path) -> dict[str, _Value]:
    """The top level of the project's ``configuration.yaml``, or nothing when it has none."""
    path = config_root / "configuration.yaml"
    if not path.is_file():
        return {}
    with _reading(str(path)):
        return _Value.of_file(path, ProjectSecrets(config_root)).members()


def core_settings(config_root: Path) -> dict[str, Any]:
    """The ``homeassistant:`` settings of the project's configuration that change what a template renders.

    Raises:
        HomeAssistantClientError: If the configuration, the section or one of these settings cannot be read.
    """
    section = _configuration(config_root).get("homeassistant")
    if section is None:
        return {}
    with _reading(f"the homeassistant: settings of {config_root / 'configuration.yaml'}"):
        members = section.members()
        settings = {key: members[key].resolve() for key in _CORE_SETTINGS if key in members}
    return {key: value for key, value in settings.items() if value is not None}


def rest_command_definition(config_root: Path, name: str) -> Any:
    """The definition of ``rest_command.<name>`` in the project's configuration.

    Raises:
        HomeAssistantClientError: If it is not defined, or cannot be read.
    """
    what = f"rest_command.{name} from {config_root / 'configuration.yaml'}"
    found: _Value | None = None
    unreadable: HomeAssistantClientError | None = None
    for key, section in _configuration(config_root).items():
        if key.split(" ")[0] != "rest_command":
            continue
        try:
            with _reading(what):
                found = section.members().get(name, found)
        except HomeAssistantClientError as e:
            unreadable = e  # matters only if no other section defines the action
    if found is None:
        raise unreadable or HomeAssistantClientError(f"rest_command.{name} is not defined in {config_root / 'configuration.yaml'}")
    with _reading(what):
        return found.resolve()
