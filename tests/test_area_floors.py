"""Unit tests for placing an area on a floor with ``given_an_entity().in_area(area, floor=...)``.

The builder and client run for real against a fake area and floor registry; the tests check
the WebSocket commands they send, the registry state they leave behind, and the errors they raise.
"""

from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError
from tests.fakes import FakeHttp, FakeWebSocketServer, reject_command


class FakeRegistries:
    """Home Assistant's area and floor registries, as far as floors are concerned."""

    def __init__(self, areas: dict[str, str | None] | None = None, floors: list[str] | None = None) -> None:
        self.area_floors: dict[str, str | None] = dict(areas or {})
        self.floors: list[str] = list(floors or [])

    def install(self, fake_websocket: FakeWebSocketServer) -> None:
        fake_websocket.on("config/area_registry/list", lambda _command: [{"area_id": area, "floor_id": floor} for area, floor in self.area_floors.items()])
        fake_websocket.on("config/area_registry/create", self._create_area)
        fake_websocket.on("config/area_registry/update", self.update_area)
        fake_websocket.on("config/floor_registry/list", lambda _command: [{"floor_id": floor} for floor in self.floors])
        fake_websocket.on("config/floor_registry/create", self._create_floor)

    def _create_area(self, command: dict[str, Any]) -> dict[str, Any]:
        self.area_floors[command["name"]] = None
        return {}

    def update_area(self, command: dict[str, Any]) -> dict[str, Any]:
        self.area_floors[command["area_id"]] = command["floor_id"]
        return {}

    def _create_floor(self, command: dict[str, Any]) -> dict[str, Any]:
        self.floors.append(command["name"])
        return {}


@pytest.fixture(autouse=True)
def ha_manages_entities(fake_websocket: FakeWebSocketServer) -> None:
    fake_websocket.on("ha_test_harness/entity/create", lambda _command: {})
    fake_websocket.on("ha_test_harness/entity/set_state", lambda _command: {})
    fake_websocket.on("config/entity_registry/get", lambda _command: {"area_id": None, "labels": []})
    fake_websocket.on("config/entity_registry/update", lambda _command: {})


def light_exists(fake_http: FakeHttp, entity_id: str) -> None:
    fake_http.on("GET", f"/api/states/{entity_id}", {"entity_id": entity_id, "state": "off", "attributes": {}})


class TestPlacingAnAreaOnAFloor:
    def test_creates_a_missing_floor_and_assigns_the_area_to_it(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_landing_lamp")
        registries = FakeRegistries(areas={"test_landing": None})
        registries.install(fake_websocket)

        ha_client.given_an_entity("light.test_landing_lamp", "off").in_area("test_landing", floor="test_upstairs")

        assert [command["name"] for command in fake_websocket.commands_of("config/floor_registry/create")] == ["test_upstairs"]
        assert fake_websocket.commands_of("config/area_registry/update") == [{"id": 1, "type": "config/area_registry/update", "area_id": "test_landing", "floor_id": "test_upstairs"}]
        assert registries.area_floors["test_landing"] == "test_upstairs"

    def test_creates_a_missing_area_on_the_floor(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_new_area_lamp")
        registries = FakeRegistries(floors=["test_upstairs"])
        registries.install(fake_websocket)

        ha_client.given_an_entity("light.test_new_area_lamp", "off").in_area("test_attic", floor="test_upstairs")

        assert fake_websocket.commands_of("config/floor_registry/create") == []
        assert registries.area_floors["test_attic"] == "test_upstairs"

    def test_does_not_list_the_floors_again_once_they_are_cached(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_one")
        light_exists(fake_http, "light.test_two")
        FakeRegistries(areas={"test_hall": None, "test_study": None}).install(fake_websocket)

        ha_client.given_an_entity("light.test_one", "off").in_area("test_hall", floor="test_upstairs")
        ha_client.given_an_entity("light.test_two", "off").in_area("test_study", floor="test_upstairs")

        assert len(fake_websocket.commands_of("config/floor_registry/list")) == 1
        assert len(fake_websocket.commands_of("config/floor_registry/create")) == 1

    def test_leaves_the_floor_alone_when_none_is_given(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_no_floor")
        registries = FakeRegistries(areas={"test_hall": "ground"}, floors=["ground"])
        registries.install(fake_websocket)

        ha_client.given_an_entity("light.test_no_floor", "off").in_area("test_hall")

        assert fake_websocket.commands_of("config/area_registry/update") == []
        assert fake_websocket.commands_of("config/floor_registry/list") == []
        assert registries.area_floors["test_hall"] == "ground"

    def test_reports_a_floor_that_cannot_be_created(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_bad_floor")
        FakeRegistries(areas={"test_hall": None}).install(fake_websocket)
        fake_websocket.on("config/floor_registry/create", reject_command)
        entity = ha_client.given_an_entity("light.test_bad_floor", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to create floor 'test_upstairs'"):
            entity.in_area("test_hall", floor="test_upstairs")

    def test_reports_a_floor_registry_that_cannot_be_listed(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_unlisted_floors")
        FakeRegistries(areas={"test_hall": None}).install(fake_websocket)
        fake_websocket.on("config/floor_registry/list", reject_command)
        entity = ha_client.given_an_entity("light.test_unlisted_floors", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to list floor registry"):
            entity.in_area("test_hall", floor="test_upstairs")

    def test_reports_an_area_that_cannot_be_moved_to_the_floor(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_unmovable")
        FakeRegistries(areas={"test_hall": None}).install(fake_websocket)
        fake_websocket.on("config/area_registry/update", reject_command)
        entity = ha_client.given_an_entity("light.test_unmovable", "off")

        with pytest.raises(HomeAssistantClientError, match="Failed to move area 'test_hall' to floor 'test_upstairs'"):
            entity.in_area("test_hall", floor="test_upstairs")


class TestConflictingFloors:
    def test_two_different_floors_for_one_area_in_one_test_raise(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_first")
        light_exists(fake_http, "light.test_second")
        FakeRegistries(areas={"test_hall": None}).install(fake_websocket)
        ha_client.given_an_entity("light.test_first", "off").in_area("test_hall", floor="test_upstairs")
        second = ha_client.given_an_entity("light.test_second", "off")

        with pytest.raises(HomeAssistantClientError, match=r"test_hall.*test_upstairs.*test_downstairs|test_hall.*test_downstairs.*test_upstairs"):
            second.in_area("test_hall", floor="test_downstairs")

    def test_the_same_floor_twice_is_a_no_op(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_first")
        light_exists(fake_http, "light.test_second")
        FakeRegistries(areas={"test_hall": None}).install(fake_websocket)

        ha_client.given_an_entity("light.test_first", "off").in_area("test_hall", floor="test_upstairs")
        ha_client.given_an_entity("light.test_second", "off").in_area("test_hall", floor="test_upstairs")

        assert len(fake_websocket.commands_of("config/area_registry/update")) == 1

    def test_the_pre_test_floor_is_a_baseline_and_not_a_conflict(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_baseline")
        registries = FakeRegistries(areas={"test_hall": "ground"}, floors=["ground"])
        registries.install(fake_websocket)

        ha_client.given_an_entity("light.test_baseline", "off").in_area("test_hall", floor="test_upstairs")

        assert registries.area_floors["test_hall"] == "test_upstairs"

    def test_a_new_test_may_choose_another_floor_once_the_rollback_ran(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_next_test")
        FakeRegistries(areas={"test_hall": None}).install(fake_websocket)
        ha_client.given_an_entity("light.test_next_test", "off").in_area("test_hall", floor="test_upstairs")
        ha_client.restore_entity_config()

        ha_client.given_an_entity("light.test_next_test", "off").in_area("test_hall", floor="test_downstairs")

        assert fake_websocket.commands_of("config/area_registry/update")[-1]["floor_id"] == "test_downstairs"


class TestFloorRollback:
    @pytest.mark.parametrize("original_floor", ["ground", None])
    def test_restore_puts_back_the_original_floor(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant, original_floor: str | None) -> None:
        light_exists(fake_http, "light.test_rollback")
        registries = FakeRegistries(areas={"test_hall": original_floor}, floors=["ground"])
        registries.install(fake_websocket)
        ha_client.given_an_entity("light.test_rollback", "off").in_area("test_hall", floor="test_upstairs")

        ha_client.restore_entity_config()

        assert registries.area_floors["test_hall"] == original_floor

    def test_a_second_restore_has_nothing_left_to_do(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_moved_twice")
        registries = FakeRegistries(areas={"test_hall": "ground"}, floors=["ground"])
        registries.install(fake_websocket)
        ha_client.given_an_entity("light.test_moved_twice", "off").in_area("test_hall", floor="test_upstairs")

        ha_client.restore_entity_config()
        ha_client.restore_entity_config()

        assert registries.area_floors["test_hall"] == "ground"
        assert len(fake_websocket.commands_of("config/area_registry/update")) == 2

    def test_restore_does_not_delete_the_floors_or_areas_the_harness_created(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_keeps_registry")
        registries = FakeRegistries()
        registries.install(fake_websocket)
        ha_client.given_an_entity("light.test_keeps_registry", "off").in_area("test_attic", floor="test_upstairs")

        ha_client.restore_entity_config()

        assert registries.floors == ["test_upstairs"]
        assert "test_attic" in registries.area_floors

    def test_restore_leaves_an_area_alone_when_no_floor_was_given(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_no_floor_rollback")
        FakeRegistries(areas={"test_hall": "ground"}, floors=["ground"]).install(fake_websocket)
        ha_client.given_an_entity("light.test_no_floor_rollback", "off").in_area("test_hall")
        fake_websocket.commands.clear()

        ha_client.restore_entity_config()

        assert fake_websocket.commands_of("config/area_registry/update") == []

    def test_reports_an_area_whose_floor_could_not_be_restored_and_keeps_tracking_it(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_floor_restore_fails")
        registries = FakeRegistries(areas={"test_hall": "ground"}, floors=["ground"])
        registries.install(fake_websocket)
        ha_client.given_an_entity("light.test_floor_restore_fails", "off").in_area("test_hall", floor="test_upstairs")
        fake_websocket.on("config/area_registry/update", reject_command)

        with pytest.raises(HomeAssistantClientError, match="Failed to restore floor of 1 areas"):
            ha_client.restore_entity_config()

        fake_websocket.on("config/area_registry/update", registries.update_area)
        ha_client.restore_entity_config()
        assert registries.area_floors["test_hall"] == "ground"

    def test_restores_the_area_floors_even_when_an_entity_could_not_be_restored(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        light_exists(fake_http, "light.test_entity_restore_fails")
        registries = FakeRegistries(areas={"test_hall": "ground"}, floors=["ground"])
        registries.install(fake_websocket)
        ha_client.given_an_entity("light.test_entity_restore_fails", "off").in_area("test_hall", floor="test_upstairs")
        fake_websocket.on("config/entity_registry/update", reject_command)

        with pytest.raises(HomeAssistantClientError, match="Failed to restore config for 1 entities"):
            ha_client.restore_entity_config()

        assert registries.area_floors["test_hall"] == "ground"
