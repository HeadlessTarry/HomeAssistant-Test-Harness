"""Fixtures for the unit test environment: a Home Assistant running inside the test process.

A test folder opts in with one import in its ``conftest.py``::

    from ha_integration_test_harness.unit import home_assistant, time_machine

Nothing here imports ``homeassistant`` until a test uses one of these fixtures.
"""

import importlib.util
from collections.abc import Generator

import pytest

from ..homeassistant_client import HomeAssistant
from ..time_machine import TimeMachine, create_time_machine

__all__ = ["home_assistant", "time_machine"]

_NOT_INSTALLED = 'The unit test environment needs the "homeassistant" package. Install the harness with its "unit" extra: pip install "ha_integration_test_harness[unit]"'


@pytest.fixture
def home_assistant() -> Generator[HomeAssistant]:
    """A fresh in-process Home Assistant for this test, with its own empty configuration directory."""
    if importlib.util.find_spec("homeassistant") is None:
        pytest.fail(_NOT_INSTALLED, pytrace=False)

    from .client import running_home_assistant

    with running_home_assistant() as client:
        yield client


@pytest.fixture
def time_machine(home_assistant: HomeAssistant) -> TimeMachine:
    """Time control for this test's Home Assistant. Time moves forward only."""
    return create_time_machine(home_assistant)
