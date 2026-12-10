"""Example test demonstrating the fluent EntityBuilder API."""

from ha_integration_test_harness import HomeAssistant


class TestEntityBuilder:
    """Demonstrate configuring an entity with a chain of builder calls."""

    def test_full_chain(self, home_assistant: HomeAssistant) -> None:
        """Test a full chain with all builder methods."""
        home_assistant.given_an_entity("binary_sensor.test_full_chain", "off").with_device_class("occupancy").in_area("study").with_labels(["presence", "security"]).with_attributes(
            {"custom_attr": "value"}
        )

        state = home_assistant.get_state("binary_sensor.test_full_chain")
        assert state is not None
        assert state.get("state") == "off"
        assert state.get("attributes", {}).get("device_class") == "occupancy"
        assert state.get("attributes", {}).get("custom_attr") == "value"

        config = home_assistant._get_entity_config("binary_sensor.test_full_chain")
        assert config["area_id"] == "study"
        assert "presence" in config["labels"]
        assert "security" in config["labels"]
