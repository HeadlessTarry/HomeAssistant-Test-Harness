"""Example tests demonstrating automatic rollback of set_state() after each test.

This file demonstrates that state changes made via set_state() are automatically
rolled back after each test, preventing state leakage between tests.

Two scenarios are covered:

1. Modifying existing entities:
   - Entities defined in persistent_entities.yaml or created via given_an_entity()
   - Their state is snapshot before the first set_state() call
   - Restored to pre-test state after the test completes

2. Creating new entities via set_state():
   - Entities that don't exist before set_state() is called
   - Automatically removed after the test completes
"""

from ha_integration_test_harness import HomeAssistant


class TestSetStateRollbackForExistingEntities:
    """Tests for rollback of state changes to existing entities."""

    def test_set_state_modifies_persistent_entity(self, home_assistant: HomeAssistant) -> None:
        """Test that set_state() can modify a persistent entity's state."""
        # This entity is defined in persistent_entities.yaml with initial state "off"
        entity_id = "light.living_room_lamp"

        # Verify initial state
        home_assistant.assert_entity_state(entity_id, "off")

        # Modify the state
        home_assistant.set_state(entity_id, "on", {"brightness": 255})

        # Verify the state was modified
        home_assistant.assert_entity_state(entity_id, "on", {"brightness": 255})

    def test_persistent_entity_state_is_restored_after_modification(self, home_assistant: HomeAssistant) -> None:
        """Test that persistent entity state is restored after the previous test."""
        # This test runs after test_set_state_modifies_persistent_entity
        # The entity should be back to its original state
        entity_id = "light.living_room_lamp"

        # Verify the entity is back to its original state (not "on" with brightness 255)
        home_assistant.assert_entity_state(entity_id, "off")


class TestSetStateRollbackForNewEntities:
    """Tests for rollback of entities created via set_state()."""

    def test_set_state_creates_new_entity(self, home_assistant: HomeAssistant) -> None:
        """Test that set_state() can create a new entity that didn't exist before."""
        entity_id = "sensor.test_temperature"

        # Verify entity doesn't exist
        assert home_assistant.get_state(entity_id) is None

        # Create it via set_state
        home_assistant.set_state(entity_id, "22.5", {"unit_of_measurement": "°C"})

        # Verify it exists now
        home_assistant.assert_entity_state(entity_id, "22.5", {"unit_of_measurement": "°C"})

    def test_new_entity_removed_after_test(self, home_assistant: HomeAssistant) -> None:
        """Test that entities created via set_state() are removed after the test."""
        entity_id = "sensor.test_temperature"

        # Entity should be gone after the previous test
        assert home_assistant.get_state(entity_id) is None
