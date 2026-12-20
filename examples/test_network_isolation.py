"""Example of the network isolation: Home Assistant has no route to the internet.

An outbound call from the configuration under test, such as a ``rest_command``, fails locally
instead of reaching the real service, and Home Assistant logs the cause.
"""

import time

import pytest

from ha_integration_test_harness import HomeAssistant
from ha_integration_test_harness.docker_manager import DockerComposeManager
from ha_integration_test_harness.exceptions import DockerError, HomeAssistantClientError

HOME_ASSISTANT_LOG = "/config/home-assistant.log"
LOG_WAIT_SECONDS = 15


def _home_assistant_log(docker: DockerComposeManager) -> str:
    try:
        log: str = docker.read_container_file("homeassistant", HOME_ASSISTANT_LOG)
        return log
    except DockerError:
        return ""


def test_an_outbound_call_to_a_public_host_fails_instead_of_reaching_it(home_assistant: HomeAssistant, docker: DockerComposeManager) -> None:
    with pytest.raises(HomeAssistantClientError):
        home_assistant.call_action("rest_command", "example_outbound_call")

    deadline = time.monotonic() + LOG_WAIT_SECONDS
    log = _home_assistant_log(docker)
    while "api.github.com" not in log and time.monotonic() < deadline:
        time.sleep(0.5)
        log = _home_assistant_log(docker)
    assert "Cannot connect to host api.github.com:443" in log
