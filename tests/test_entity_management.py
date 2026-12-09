"""Unit tests for the client's entity management: reading, injecting and removing state, and test rollback.

The client runs for real against the HTTP and WebSocket fakes, so the tests check the
traffic it sends, the results it returns and the errors it raises.
"""

from typing import Any

import pytest
import requests

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError, HomeAssistantTimeoutError
from tests.fakes import FakeHttp, FakeWebSocketServer, reject_command


def state_of(entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"entity_id": entity_id, "state": state, "attributes": attributes or {}}


@pytest.fixture(autouse=True)
def ha_manages_entities(fake_websocket: FakeWebSocketServer) -> None:
    """Home Assistant accepts every command the ha_test_harness component understands."""
    for command_type in (
        "entity/create",
        "entity/set_state",
        "entity/delete",
        "entity/freeze",
        "entity/unfreeze",
    ):
        fake_websocket.on(f"ha_test_harness/{command_type}", lambda _command: {})
    fake_websocket.on("ha_test_harness/sun/override", lambda _command: {"override": True, "state": "below_horizon"})
    fake_websocket.on("ha_test_harness/sun/restore", lambda _command: {"restored": True})


class TestGetState:
    def test_returns_the_state_with_the_access_token(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.temp", state_of("sensor.temp", "21", {"unit_of_measurement": "°C"}))

        state = ha_client.get_state("sensor.temp")

        assert state == state_of("sensor.temp", "21", {"unit_of_measurement": "°C"})
        assert fake_http.requests[0].headers == {"Authorization": "Bearer token"}

    def test_returns_none_for_an_entity_that_does_not_exist(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.missing", {"message": "Entity not found."}, status=404)

        assert ha_client.get_state("sensor.missing") is None

    def test_reports_an_error_response(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.temp", {"message": "boom"}, status=500)

        with pytest.raises(HomeAssistantClientError, match=r"GET http://ha.test:8123/api/states/sensor.temp: 500"):
            ha_client.get_state("sensor.temp")

    def test_reports_a_timeout_as_a_timeout_error(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on_error("GET", "/api/states/sensor.temp", requests.Timeout("read timed out"))

        with pytest.raises(HomeAssistantTimeoutError, match=r"GET http://ha.test:8123/api/states/sensor.temp: timed out: read timed out"):
            ha_client.get_state("sensor.temp")

    def test_reports_a_refused_connection(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on_error("GET", "/api/states/sensor.temp", requests.ConnectionError("refused"))

        with pytest.raises(HomeAssistantClientError, match=r"GET http://ha.test:8123/api/states/sensor.temp: connection failed: refused"):
            ha_client.get_state("sensor.temp")


class TestGetConfig:
    def test_returns_the_configuration(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {"time_zone": "Europe/London", "latitude": 51.5})

        assert ha_client.get_config() == {"time_zone": "Europe/London", "latitude": 51.5}

    def test_reports_an_error_response(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {}, status=401)

        with pytest.raises(HomeAssistantClientError, match=r"GET http://ha.test:8123/api/config: 401"):
            ha_client.get_config()

    def test_reports_a_timeout_as_a_timeout_error(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on_error("GET", "/api/config", requests.Timeout("slow"))

        with pytest.raises(HomeAssistantTimeoutError, match="timed out"):
            ha_client.get_config()


class TestSetStateOnAnEntityNotCreatedByTheBuilder:
    def test_snapshots_then_posts_the_state_then_freezes_the_entity(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.lamp", state_of("light.lamp", "off"))
        fake_http.on("POST", "/api/states/light.lamp", {})

        ha_client.set_state("light.lamp", "on", {"brightness": 255})

        assert [(request.method, request.path) for request in fake_http.requests] == [("GET", "/api/states/light.lamp"), ("POST", "/api/states/light.lamp")]
        assert fake_http.requests[1].json == {"state": "on", "attributes": {"brightness": 255}}
        assert fake_http.requests[1].headers == {"Authorization": "Bearer token"}
        assert fake_websocket.commands_of("ha_test_harness/entity/freeze") == [{"id": 1, "type": "ha_test_harness/entity/freeze", "entity_id": "light.lamp"}]

    def test_leaves_the_attributes_out_of_the_request_when_none_are_given(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/switch.garage", state_of("switch.garage", "off"))
        fake_http.on("POST", "/api/states/switch.garage", {})

        ha_client.set_state("switch.garage", "on")

        assert fake_http.requests[1].json == {"state": "on"}

    def test_snapshots_the_original_state_only_on_the_first_call(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/switch.garage", state_of("switch.garage", "off"))
        fake_http.on("POST", "/api/states/switch.garage", {})

        ha_client.set_state("switch.garage", "on")
        ha_client.set_state("switch.garage", "on", {"power": 100})

        assert [request.method for request in fake_http.requests] == ["GET", "POST", "POST"]

    def test_reports_a_rejected_post(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.lamp", state_of("light.lamp", "off"))
        fake_http.on("POST", "/api/states/light.lamp", {}, status=400)

        with pytest.raises(HomeAssistantClientError, match=r"POST http://ha.test:8123/api/states/light.lamp: 400"):
            ha_client.set_state("light.lamp", "on")

    def test_reports_a_freeze_that_home_assistant_refuses(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.lamp", state_of("light.lamp", "off"))
        fake_http.on("POST", "/api/states/light.lamp", {})
        fake_websocket.on("ha_test_harness/entity/freeze", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to freeze entity light.lamp"):
            ha_client.set_state("light.lamp", "on")


class TestSetStateOnABuilderEntity:
    def test_sends_the_state_through_the_harness_component_instead_of_the_rest_api(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.built", state_of("sensor.built", "0"))
        ha_client.given_an_entity("sensor.built", "0")
        fake_http.requests.clear()

        ha_client.set_state("sensor.built", "5", {"unit": "W"})

        assert [request.method for request in fake_http.requests] == ["GET"]
        assert fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1] == {
            "id": 1,
            "type": "ha_test_harness/entity/set_state",
            "entity_id": "sensor.built",
            "state": "5",
            "attributes": {"unit": "W"},
        }
        assert fake_websocket.commands_of("ha_test_harness/entity/freeze") == []

    def test_leaves_the_attributes_out_when_none_are_given(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.built", state_of("sensor.built", "0"))
        ha_client.given_an_entity("sensor.built", "0")

        ha_client.set_state("sensor.built", "5")

        assert "attributes" not in fake_websocket.commands_of("ha_test_harness/entity/set_state")[-1]

    def test_reports_a_rejected_update(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.built", state_of("sensor.built", "0"))
        ha_client.given_an_entity("sensor.built", "0")
        fake_websocket.on("ha_test_harness/entity/set_state", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to set state for entity sensor.built via ha_test_harness"):
            ha_client.set_state("sensor.built", "5")


class TestSetStateOnTheSun:
    def test_routes_through_the_sun_override_with_every_attribute(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sun.sun", state_of("sun.sun", "above_horizon"))

        ha_client.set_state("sun.sun", "below_horizon", {"elevation": -12.5, "azimuth": 270.0, "friendly_name": "Sun"})

        assert fake_websocket.commands_of("ha_test_harness/sun/override") == [
            {
                "id": 1,
                "type": "ha_test_harness/sun/override",
                "state": "below_horizon",
                "elevation": -12.5,
                "azimuth": 270.0,
                "attributes": {"elevation": -12.5, "azimuth": 270.0, "friendly_name": "Sun"},
            }
        ]
        assert [request.method for request in fake_http.requests] == ["GET"]

    def test_overrides_with_the_state_alone_when_no_attributes_are_given(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sun.sun", state_of("sun.sun", "above_horizon"))

        ha_client.set_state("sun.sun", "below_horizon")

        assert fake_websocket.commands_of("ha_test_harness/sun/override") == [{"id": 1, "type": "ha_test_harness/sun/override", "state": "below_horizon"}]

    def test_reports_an_override_home_assistant_refuses(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sun.sun", state_of("sun.sun", "above_horizon"))
        fake_websocket.on("ha_test_harness/sun/override", reject_command)

        with pytest.raises(HomeAssistantClientError, match="Failed to override sun via WebSocket"):
            ha_client.set_state("sun.sun", "below_horizon")


class TestRemoveEntity:
    def test_deletes_an_injected_entity_through_the_rest_api(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("DELETE", "/api/states/sensor.injected", {})

        ha_client.remove_entity("sensor.injected")

        assert [(request.method, request.path) for request in fake_http.requests] == [("DELETE", "/api/states/sensor.injected")]

    def test_accepts_an_entity_that_is_already_gone(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("DELETE", "/api/states/sensor.gone", {}, status=404)

        ha_client.remove_entity("sensor.gone")

    def test_reports_an_error_response(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("DELETE", "/api/states/sensor.stuck", {}, status=500)

        with pytest.raises(HomeAssistantClientError, match=r"DELETE http://ha.test:8123/api/states/sensor.stuck: 500"):
            ha_client.remove_entity("sensor.stuck")

    def test_deletes_a_builder_entity_through_the_harness_component(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.built", state_of("sensor.built", "0"))
        ha_client.given_an_entity("sensor.built", "0")
        fake_http.requests.clear()

        ha_client.remove_entity("sensor.built")

        assert fake_websocket.commands_of("ha_test_harness/entity/delete") == [{"id": 1, "type": "ha_test_harness/entity/delete", "entity_id": "sensor.built"}]
        assert fake_http.requests == []

    def test_reports_a_builder_entity_home_assistant_refuses_to_delete(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.built", state_of("sensor.built", "0"))
        ha_client.given_an_entity("sensor.built", "0")
        fake_websocket.on("ha_test_harness/entity/delete", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to remove entity sensor.built via ha_test_harness"):
            ha_client.remove_entity("sensor.built")

    def test_a_removed_entity_is_not_restored_at_teardown(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        """Regression for issue #165: create, modify, then remove must not fail rollback with "entity not found"."""
        fake_http.on("GET", "/api/states/switch.temp", state_of("switch.temp", "off"))
        ha_client.given_an_entity("switch.temp", "off")
        ha_client.set_state("switch.temp", "on", {"foo": "baz"})
        ha_client.remove_entity("switch.temp")
        fake_websocket.commands.clear()
        fake_http.requests.clear()

        ha_client.restore_entity_states()
        ha_client.clean_up_test_entities()

        assert fake_websocket.commands == []
        assert fake_http.requests == []


class TestRestoreEntityStates:
    def test_puts_back_the_original_state_and_attributes_not_an_intermediate_one(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/input_boolean.guest_mode", state_of("input_boolean.guest_mode", "off", {"icon": "mdi:account-group"}))
        fake_http.on("POST", "/api/states/input_boolean.guest_mode", {})
        ha_client.set_state("input_boolean.guest_mode", "on", {"icon": "mdi:account-check"})
        ha_client.set_state("input_boolean.guest_mode", "on", {"icon": "mdi:other"})
        fake_http.requests.clear()
        fake_websocket.commands.clear()

        ha_client.restore_entity_states()

        assert [(request.method, request.json) for request in fake_http.requests] == [("POST", {"state": "off", "attributes": {"icon": "mdi:account-group"}})]

    def test_unfreezes_the_entities_it_froze_before_restoring_them(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.lamp", state_of("light.lamp", "off"))
        fake_http.on("POST", "/api/states/light.lamp", {})
        ha_client.set_state("light.lamp", "on")
        fake_websocket.commands.clear()

        ha_client.restore_entity_states()

        assert [command["type"] for command in fake_websocket.commands] == ["ha_test_harness/entity/unfreeze"]
        assert fake_http.requests[-1].method == "POST"

    def test_reports_an_unfreeze_that_home_assistant_refuses(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.lamp", state_of("light.lamp", "off"))
        fake_http.on("POST", "/api/states/light.lamp", {})
        ha_client.set_state("light.lamp", "on")
        fake_websocket.on("ha_test_harness/entity/unfreeze", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to unfreeze entity light.lamp"):
            ha_client.restore_entity_states()

    def test_removes_an_entity_that_did_not_exist_before_the_test(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.new", {}, status=404)
        fake_http.on("POST", "/api/states/sensor.new", {})
        fake_http.on("DELETE", "/api/states/sensor.new", {})
        ha_client.set_state("sensor.new", "22.5")
        fake_http.requests.clear()

        ha_client.restore_entity_states()

        assert [(request.method, request.path) for request in fake_http.requests] == [("DELETE", "/api/states/sensor.new")]

    def test_restores_both_existing_and_new_entities_in_one_pass(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/counter.doorbell", state_of("counter.doorbell", "0"))
        fake_http.on("GET", "/api/states/sensor.mixed", {}, status=404)
        for path in ("/api/states/counter.doorbell", "/api/states/sensor.mixed"):
            fake_http.on("POST", path, {})
        fake_http.on("DELETE", "/api/states/sensor.mixed", {})
        ha_client.set_state("counter.doorbell", "5")
        ha_client.set_state("sensor.mixed", "100")
        fake_http.requests.clear()

        ha_client.restore_entity_states()

        assert sorted((request.method, request.path) for request in fake_http.requests) == [("DELETE", "/api/states/sensor.mixed"), ("POST", "/api/states/counter.doorbell")]

    def test_restores_the_sun_through_the_sun_restore_command(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sun.sun", state_of("sun.sun", "above_horizon"))
        ha_client.set_state("sun.sun", "below_horizon")
        fake_websocket.commands.clear()
        fake_http.requests.clear()

        ha_client.restore_entity_states()

        assert [command["type"] for command in fake_websocket.commands] == ["ha_test_harness/sun/restore"]
        assert fake_http.requests == []

    def test_keeps_restoring_after_a_failure_and_reports_each_one(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.one", state_of("light.one", "off"))
        fake_http.on("GET", "/api/states/light.two", state_of("light.two", "off"))
        fake_http.on("POST", "/api/states/light.one", {})
        fake_http.on("POST", "/api/states/light.two", {})
        ha_client.set_state("light.one", "on")
        ha_client.set_state("light.two", "on")
        fake_http.on("POST", "/api/states/light.one", {}, status=500)

        with pytest.raises(HomeAssistantClientError, match=r"Failed to restore state for 1 entities:\nPOST http://ha.test:8123/api/states/light.one: 500"):
            ha_client.restore_entity_states()

        assert [request.path for request in fake_http.requests if request.method == "POST"][-2:] == ["/api/states/light.one", "/api/states/light.two"]

    def test_a_second_restore_has_nothing_left_to_do(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/light.lamp", state_of("light.lamp", "off"))
        fake_http.on("POST", "/api/states/light.lamp", {})
        ha_client.set_state("light.lamp", "on")
        ha_client.restore_entity_states()
        fake_http.requests.clear()

        ha_client.restore_entity_states()

        assert fake_http.requests == []


class TestRestore:
    def test_unfreezes_a_frozen_entity_so_it_resumes_updating_itself(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sensor.template", state_of("sensor.template", "1"))
        fake_http.on("POST", "/api/states/sensor.template", {})
        ha_client.set_state("sensor.template", "99")
        fake_websocket.commands.clear()

        ha_client.restore("sensor.template")

        assert fake_websocket.commands_of("ha_test_harness/entity/unfreeze") == [{"id": 1, "type": "ha_test_harness/entity/unfreeze", "entity_id": "sensor.template"}]

    def test_does_nothing_for_an_entity_that_is_not_frozen(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.restore("sensor.template")

        assert fake_websocket.commands == []

    def test_restores_the_sun_through_the_sun_restore_command(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.restore("sun.sun")

        assert [command["type"] for command in fake_websocket.commands] == ["ha_test_harness/sun/restore"]


class TestCleanUpTestEntities:
    def test_removes_every_entity_the_builder_created(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        for entity_id in ("sensor.a", "switch.b"):
            fake_http.on("GET", f"/api/states/{entity_id}", state_of(entity_id, "off"))
            ha_client.given_an_entity(entity_id, "off")

        ha_client.clean_up_test_entities()

        assert sorted(command["entity_id"] for command in fake_websocket.commands_of("ha_test_harness/entity/delete")) == ["sensor.a", "switch.b"]

    def test_reports_failures_and_keeps_tracking_the_entities_that_failed(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        for entity_id in ("sensor.a", "switch.b"):
            fake_http.on("GET", f"/api/states/{entity_id}", state_of(entity_id, "off"))
            ha_client.given_an_entity(entity_id, "off")
        fake_websocket.on("ha_test_harness/entity/delete", lambda command: reject_command(command) if command["entity_id"] == "switch.b" else {})

        with pytest.raises(HomeAssistantClientError, match=r"Failed to clean up 1 test entities:\nFailed to remove entity switch.b"):
            ha_client.clean_up_test_entities()

        fake_websocket.commands.clear()
        with pytest.raises(HomeAssistantClientError, match="Failed to clean up 1 test entities"):
            ha_client.clean_up_test_entities()
        assert [command["entity_id"] for command in fake_websocket.commands] == ["switch.b"]
