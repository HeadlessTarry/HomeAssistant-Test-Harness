"""Home Assistant Integration Test Harness.

A pytest plugin providing fixtures and utilities for integration testing
Home Assistant configurations in Docker containers.

Public Classes:
    DockerComposeManager: Manages Docker container lifecycle and file I/O.
    HomeAssistant: Client for Home Assistant API interactions.
    TimeMachine: Manages time manipulation for deterministic testing.
    RestCommandResponse: One response of a REST command stub.
    ContainerInfo: Information about a running Docker container.

Exceptions:
    IntegrationTestError: Base exception for all harness errors.
    DockerError: Docker operation failures.
    HomeAssistantError: Home Assistant operations and API call failures.
    TimeChangeError: Time manipulation failures.

Pytest Fixtures (auto-registered):
    docker: DockerComposeManager for container lifecycle (session scope)
    home_assistant: HomeAssistant API client (session scope)
    time_machine: TimeMachine for time manipulation (session scope)

The unit test environment's fixtures are imported from ``ha_integration_test_harness.unit``.
"""

from .docker_manager import DockerComposeManager, DockerContainer
from .entity_builder import EntityBuilder
from .exceptions import (
    DockerError,
    HomeAssistantClientError,
    HomeAssistantTimeoutError,
    IntegrationTestError,
    TimeMachineError,
)
from .homeassistant_client import HomeAssistant
from .rest_command import RestCommandResponse
from .time_machine import TimeMachine

try:
    from importlib.metadata import version
except ImportError:
    # Python < 3.8
    from importlib_metadata import version  # type: ignore

__version__ = version("ha_integration_test_harness")

__all__ = [
    "DockerComposeManager",
    "DockerContainer",
    "DockerError",
    "EntityBuilder",
    "HomeAssistant",
    "HomeAssistantClientError",
    "HomeAssistantTimeoutError",
    "IntegrationTestError",
    "RestCommandResponse",
    "TimeMachine",
    "TimeMachineError",
]
