"""Unit tests for the fluent entity builder, driven through ``HomeAssistant.given_an_entity()``.

The builder and client run for real; the tests check the WebSocket commands and HTTP
requests they send and the errors they raise.
"""

from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError
from tests.fakes import FakeHttp, FakeWebSocketServer, reject_command


@pytest.fixture(autouse=True)
def ha_manages_entities(fake_websocket: FakeWebSocketServer) -> None:
    """Home Assistant accepts entity creation and state updates through the ha_test_harness component."""
    fake_websocket.on("ha_test_harness/entity/create", lambda _command: {})
    fake_websocket.on("ha_test_harness/entity/set_state", lambda _command: {})


def entity_is_in_ha(fake_http: FakeHttp, entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
    fake_http.on("GET", f"/api/states/{entity_id}", {"entity_id": entity_id, "state": state, "attributes": attributes or {}})


def registry_has(fake_websocket: FakeWebSocketServer, *, area_id: str | None = None, labels: list[str] | None = None, areas: list[str] | None = None, label_ids: list[str] | None = None) -> None:
    """Home Assistant's entity, area and label registries, with the entity's current area and labels."""
    fake_websocket.on("config/entity_registry/get", lambda _command: {"area_id": area_id, "labels": labels or []})
    fake_websocket.on("config/entity_registry/update", lambda _command: {})
    fake_websocket.on("config/area_registry/list", lambda _command: [{"area_id": area} for area in areas or []])
    fake_websocket.on("config/area_registry/create", lambda _command: {})
    fake_websocket.on("config/label_registry/list", lambda _command: [{"label_id": label} for label in label_ids or []])
    fake_websocket.on("config/label_registry/create", lambda _command: {})


class TestGivenAnEntity:
    def test_creates_the_entity_in_home_assistant(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "sensor.test_builder", "0")

        ha_client.given_an_entity("sensor.test_builder", "0")

        assert fake_websocket.commands_of("ha_test_harness/entity/create") == [{"id": 1, "type": "ha_test_harness/entity/create", "entity_id": "sensor.test_builder", "state": "0"}]

    def test_reports_an_entity_home_assistant_refuses_to_create(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/entity/create", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to create entity cover.test_blind via ha_test_harness"):
            ha_client.given_an_entity("cover.test_blind", "open")

    def test_asking_again_updates_the_state_in_place_and_returns_a_new_builder(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "sensor.test_reentry", "0")
        first = ha_client.given_an_entity("sensor.test_reentry", "0")

        second = ha_client.given_an_entity("sensor.test_reentry", "1")

        assert second is not first
        assert len(fake_websocket.commands_of("ha_test_harness/entity/create")) == 1
        assert fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]["state"] == "1"

    def test_creates_the_entity_with_its_attributes_in_a_single_write(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_attrs", "on", {"next_trigger": "2026-07-02T08:30:00+00:00"})

        ha_client.given_an_entity("switch.test_attrs", "on", attributes={"next_trigger": "2026-07-02T08:30:00+00:00"})

        assert fake_websocket.commands_of("ha_test_harness/entity/create") == [
            {
                "id": 1,
                "type": "ha_test_harness/entity/create",
                "entity_id": "switch.test_attrs",
                "state": "on",
                "attributes": {"next_trigger": "2026-07-02T08:30:00+00:00"},
            }
        ]
        assert fake_websocket.commands_of("ha_test_harness/entity/set_state") == []

    def test_the_builder_starts_from_the_given_attributes_and_merges_later_ones(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_attrs_merge", "on", {"next_trigger": "soon"})

        ha_client.given_an_entity("switch.test_attrs_merge", "on", attributes={"next_trigger": "soon"}).with_device_class("outlet")

        assert fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]["attributes"] == {"next_trigger": "soon", "device_class": "outlet"}

    def test_asking_again_with_attributes_updates_state_and_attributes_in_one_write(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_reentry_attrs", "off")
        ha_client.given_an_entity("switch.test_reentry_attrs", "off")

        ha_client.given_an_entity("switch.test_reentry_attrs", "on", attributes={"next_trigger": "soon"})

        assert len(fake_websocket.commands_of("ha_test_harness/entity/create")) == 1
        assert fake_websocket.commands_of("ha_test_harness/entity/set_state") == [
            {
                "id": 1,
                "type": "ha_test_harness/entity/set_state",
                "entity_id": "switch.test_reentry_attrs",
                "state": "on",
                "attributes": {"next_trigger": "soon"},
            }
        ]


class TestWithAttributes:
    def test_sets_attributes_while_keeping_the_current_state(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "sensor.test_custom_attrs", "21.5")

        ha_client.given_an_entity("sensor.test_custom_attrs", "21.5").with_attributes({"unit_of_measurement": "°C", "icon": "mdi:thermometer"})

        assert fake_websocket.commands_of("ha_test_harness/entity/set_state") == [
            {
                "id": 1,
                "type": "ha_test_harness/entity/set_state",
                "entity_id": "sensor.test_custom_attrs",
                "state": "21.5",
                "attributes": {"unit_of_measurement": "°C", "icon": "mdi:thermometer"},
            }
        ]

    def test_successive_calls_merge_and_overwrite(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "sensor.test_chain_merge", "21.5")

        ha_client.given_an_entity("sensor.test_chain_merge", "21.5").with_attributes({"unit_of_measurement": "°C", "min": 10}).with_attributes({"icon": "mdi:thermometer", "min": 5})

        last = fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]
        assert last["attributes"] == {"unit_of_measurement": "°C", "icon": "mdi:thermometer", "min": 5}

    def test_keeps_attributes_that_home_assistant_has_but_the_builder_did_not_set(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "sensor.test_remote", "on", {"friendly_name": "Remote"})
        builder = ha_client.given_an_entity("sensor.test_remote", "on")
        entity_is_in_ha(fake_http, "sensor.test_remote", "on", {"friendly_name": "Remote", "changed_elsewhere": True})

        builder.with_attributes({"icon": "mdi:remote"})

        last = fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]
        assert last["attributes"] == {"friendly_name": "Remote", "changed_elsewhere": True, "icon": "mdi:remote"}

    def test_sets_an_empty_state_when_home_assistant_has_lost_the_entity(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.test_missing", {}, status=404)

        ha_client.given_an_entity("sensor.test_missing", "on").with_attributes({"icon": "mdi:ghost"})

        last = fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]
        assert (last["state"], last["attributes"]) == ("", {"icon": "mdi:ghost"})


class TestWithDeviceClass:
    def test_sets_the_device_class_attribute(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "binary_sensor.test_motion", "off")

        ha_client.given_an_entity("binary_sensor.test_motion", "off").with_device_class("motion")

        last = fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]
        assert (last["state"], last["attributes"]) == ("off", {"device_class": "motion"})


class TestInArea:
    def test_assigns_the_area_after_saving_the_original_config(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_area_light", "off")
        registry_has(fake_websocket, areas=["test_room"])

        ha_client.given_an_entity("light.test_area_light", "off").in_area("test_room")

        registry_traffic = [command["type"] for command in fake_websocket.commands if command["type"].startswith("config/")]
        assert registry_traffic == ["config/entity_registry/get", "config/area_registry/list", "config/entity_registry/update"]
        assert fake_websocket.commands_of("config/entity_registry/update") == [{"id": 1, "type": "config/entity_registry/update", "entity_id": "light.test_area_light", "area_id": "test_room"}]

    def test_creates_an_area_that_does_not_exist_yet(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_new_area", "off")
        registry_has(fake_websocket, areas=["kitchen"])

        ha_client.given_an_entity("light.test_new_area", "off").in_area("study")

        assert [command["name"] for command in fake_websocket.commands_of("config/area_registry/create")] == ["study"]

    def test_lists_the_known_areas_only_once_per_session(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.one", "off")
        entity_is_in_ha(fake_http, "light.two", "off")
        registry_has(fake_websocket)

        ha_client.given_an_entity("light.one", "off").in_area("study")
        ha_client.given_an_entity("light.two", "off").in_area("study")

        assert len(fake_websocket.commands_of("config/area_registry/list")) == 1
        assert len(fake_websocket.commands_of("config/area_registry/create")) == 1

    def test_reports_an_area_that_cannot_be_created(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_bad_area", "off")
        registry_has(fake_websocket)
        fake_websocket.on("config/area_registry/create", reject_command)

        entity = ha_client.given_an_entity("light.test_bad_area", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to create area 'study'"):
            entity.in_area("study")

    def test_reports_an_area_registry_that_cannot_be_listed(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_no_registry", "off")
        registry_has(fake_websocket)
        fake_websocket.on("config/area_registry/list", reject_command)

        entity = ha_client.given_an_entity("light.test_no_registry", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to list area registry"):
            entity.in_area("study")

    def test_reports_an_entity_whose_registry_config_cannot_be_read(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_unregistered", "off")
        registry_has(fake_websocket)
        fake_websocket.on("config/entity_registry/get", reject_command)

        entity = ha_client.given_an_entity("light.test_unregistered", "off")

        with pytest.raises(HomeAssistantClientError, match=r"Failed to get entity registry config for light.test_unregistered"):
            entity.in_area("study")

    def test_reports_an_entity_registry_update_that_fails(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_update_fails", "off")
        registry_has(fake_websocket, areas=["study"])
        fake_websocket.on("config/entity_registry/update", reject_command)

        entity = ha_client.given_an_entity("light.test_update_fails", "off")

        with pytest.raises(HomeAssistantClientError, match=r"Failed to update entity registry for light.test_update_fails"):
            entity.in_area("study")


class TestWithLabels:
    def test_assigns_the_labels_after_saving_the_original_config(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_labeled", "off")
        registry_has(fake_websocket, label_ids=["night_mode", "security"])

        ha_client.given_an_entity("switch.test_labeled", "off").with_labels(["night_mode", "security"])

        registry_traffic = [command["type"] for command in fake_websocket.commands if command["type"].startswith("config/")]
        assert registry_traffic == ["config/entity_registry/get", "config/label_registry/list", "config/entity_registry/update"]
        assert fake_websocket.commands_of("config/entity_registry/update")[0]["labels"] == ["night_mode", "security"]

    def test_creates_each_missing_label_once(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_new_labels", "off")
        registry_has(fake_websocket, label_ids=["security"])

        ha_client.given_an_entity("switch.test_new_labels", "off").with_labels(["security", "presence", "presence"])

        assert [command["name"] for command in fake_websocket.commands_of("config/label_registry/create")] == ["presence"]

    def test_an_empty_list_clears_the_labels_without_touching_the_label_registry(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_clear_labels", "off")
        registry_has(fake_websocket, labels=["presence"])

        ha_client.given_an_entity("switch.test_clear_labels", "off").with_labels([])

        assert fake_websocket.commands_of("config/label_registry/list") == []
        assert fake_websocket.commands_of("config/entity_registry/update")[0]["labels"] == []

    def test_reports_a_label_that_cannot_be_created(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_bad_label", "off")
        registry_has(fake_websocket)
        fake_websocket.on("config/label_registry/create", reject_command)

        entity = ha_client.given_an_entity("switch.test_bad_label", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to create label 'presence'"):
            entity.with_labels(["presence"])

    def test_reports_a_label_registry_that_cannot_be_listed(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "switch.test_no_label_registry", "off")
        registry_has(fake_websocket)
        fake_websocket.on("config/label_registry/list", reject_command)

        entity = ha_client.given_an_entity("switch.test_no_label_registry", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to list label registry"):
            entity.with_labels(["presence"])


class TestChaining:
    def test_a_full_chain_applies_every_setting(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "binary_sensor.test_full_chain", "off")
        registry_has(fake_websocket)

        ha_client.given_an_entity("binary_sensor.test_full_chain", "off").with_device_class("occupancy").in_area("study").with_labels(["presence", "security"]).with_attributes(
            {"custom_attr": "value"}
        )

        assert fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]["attributes"] == {"device_class": "occupancy", "custom_attr": "value"}
        updates = fake_websocket.commands_of("config/entity_registry/update")
        assert [(update.get("area_id"), update.get("labels")) for update in updates] == [("study", None), (None, ["presence", "security"])]

    def test_the_original_registry_config_is_saved_once_across_area_and_label_changes(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_chain_labels", "off")
        registry_has(fake_websocket)

        ha_client.given_an_entity("light.test_chain_labels", "off").in_area("study").with_labels(["presence"])

        assert len(fake_websocket.commands_of("config/entity_registry/get")) == 1


class TestRollback:
    def test_restore_puts_back_the_original_area_and_labels(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_rollback", "off")
        registry_has(fake_websocket, area_id="hall", labels=["old_label"], areas=["hall"], label_ids=["old_label"])
        ha_client.given_an_entity("light.test_rollback", "off").in_area("study").with_labels(["presence"])
        fake_websocket.commands.clear()

        ha_client.restore_entity_config()

        assert fake_websocket.commands_of("config/entity_registry/update") == [
            {"id": 1, "type": "config/entity_registry/update", "entity_id": "light.test_rollback", "area_id": "hall", "labels": ["old_label"]}
        ]

    def test_a_second_restore_has_nothing_left_to_do(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_rollback_twice", "off")
        registry_has(fake_websocket)
        ha_client.given_an_entity("light.test_rollback_twice", "off").in_area("study")
        ha_client.restore_entity_config()
        fake_websocket.commands.clear()

        ha_client.restore_entity_config()

        assert fake_websocket.commands == []

    def test_reports_every_entity_that_could_not_be_restored_and_keeps_tracking_it(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        entity_is_in_ha(fake_http, "light.test_restore_fails", "off")
        registry_has(fake_websocket)
        ha_client.given_an_entity("light.test_restore_fails", "off").in_area("study")
        fake_websocket.on("config/entity_registry/update", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to restore config for 1 entities:\nFailed to update entity registry for light.test_restore_fails"):
            ha_client.restore_entity_config()

        fake_websocket.on("config/entity_registry/update", lambda _command: {})
        ha_client.restore_entity_config()
        assert fake_websocket.commands_of("config/entity_registry/update")[-1]["area_id"] is None
