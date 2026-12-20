"""The bundled Compose file keeps Home Assistant off any network that routes to the internet."""

from pathlib import Path
from typing import Any

import pytest
import yaml

import ha_integration_test_harness

COMPOSE_FILE = Path(ha_integration_test_harness.__file__).parent / "containers" / "docker-compose.yaml"


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    return loaded


def test_home_assistant_joins_only_internal_networks(compose: dict[str, Any]) -> None:
    attached = compose["services"]["homeassistant"]["networks"]

    assert attached
    assert all(compose["networks"][name].get("internal") is True for name in attached)


def test_home_assistant_publishes_no_port_itself(compose: dict[str, Any]) -> None:
    assert "ports" not in compose["services"]["homeassistant"]


def test_the_proxy_publishes_an_ephemeral_port_and_bridges_the_internal_network_to_the_default_one(compose: dict[str, Any]) -> None:
    proxy = compose["services"]["ha-proxy"]
    internal = {name for name, spec in compose["networks"].items() if spec.get("internal") is True}

    assert proxy["ports"] == ["8123"]
    assert internal & set(proxy["networks"])
    assert set(proxy["networks"]) - internal
