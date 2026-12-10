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

    def test_a_area_gets_its_floor(self, home_assistant: HomeAssistant) -> None:
        """Put an area on a floor; the floor is created along with the area."""
        home_assistant.given_an_entity("light.test_floor_lamp", "off").in_area("test_floor_area", floor="test_floor")

        assert _floor_of_area(home_assistant, "test_floor_area") == "test_floor"

    def test_b_area_has_its_original_floor_back(self, home_assistant: HomeAssistant) -> None:
        """The previous test's floor assignment was rolled back. Pytest runs tests in file order."""
        assert _floor_of_area(home_assistant, "test_floor_area") is None


def _floor_of_area(home_assistant: HomeAssistant, area_id: str) -> str | None:
    response = home_assistant._ws_send_receive({"id": 1, "type": "config/area_registry/list"})
    floors: dict[str, str | None] = {area["area_id"]: area.get("floor_id") for area in response["result"]}
    assert area_id in floors
    return floors[area_id]
