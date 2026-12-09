"""Example tests demonstrating retrospective time-window assertions."""

from datetime import timedelta

import pytest

from ha_integration_test_harness import HomeAssistant, TimeMachine


class TestRetrospectiveAssertions:
    """Demonstrate assert_entity_was_in_state usage."""

    an_entity = "sensor.test_entity"

    @pytest.fixture(autouse=True)
    def assign_test_entity(self, home_assistant: HomeAssistant) -> None:
        """Create the virtual entity."""
        home_assistant.given_an_entity(self.an_entity, state="off").with_attributes({"brightness": 0})

    def test_transition_mode_basic(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test transition mode: entity entered expected state during window."""
        # Move time past the entity creation time
        time_machine.fast_forward(timedelta(seconds=5))
        start_of_window = time_machine.get_current_local_time()

        # Change state within the window
        home_assistant.set_state(self.an_entity, "on", {"brightness": 255})

        # Advance time to end of window
        time_machine.fast_forward(timedelta(minutes=5))
        end_of_window = time_machine.get_current_local_time()

        # Verify the entity was "on" at some point during the window
        entries = home_assistant.assert_entity_was_in_state(
            self.an_entity,
            "on",
            between=(start_of_window.time(), end_of_window.time()),
        )

        # Verify we got matching entries
        assert len(entries) > 0
        assert entries[0]["state"] == "on"

    def test_full_duration_mode(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test full-duration mode: entity remained in expected state throughout window."""
        # Entity created in "off" state via pytest fixture

        # Establish the start of window after entity creation
        time_machine.fast_forward(timedelta(minutes=1))
        start_of_window = time_machine.get_current_local_time()

        # Set the same state again
        time_machine.fast_forward(timedelta(minutes=1))
        home_assistant.set_state(self.an_entity, "off")

        # Advance time to end of window
        time_machine.fast_forward(timedelta(minutes=5))
        end_of_window = time_machine.get_current_local_time()

        # Assert entity was "off" throughout the entire window
        # This should pass because the entity was created in "off" state and never changed
        entries = home_assistant.assert_entity_was_in_state(
            self.an_entity,
            "off",
            between=(start_of_window.time(), end_of_window.time()),
            require_full_duration=True,
        )

        assert len(entries) > 0
        assert entries[0]["state"] == "off"
