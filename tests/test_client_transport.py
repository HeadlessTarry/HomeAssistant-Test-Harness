"""Unit tests for the client's Home Assistant calls: actions, health checks and the WebSocket commands.

The client runs for real against the HTTP, WebSocket and clock fakes, so the tests check
the requests and commands it sends, the results it returns and the errors it raises.
"""

from typing import Any

import pytest
import requests
import websocket

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError, HomeAssistantTimeoutError
from tests.fakes import FakeClock, FakeHttp, FakeWebSocketServer, reject_command


class TestCallAction:
    def test_posts_the_action_data_with_the_access_token(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("POST", "/api/services/light/turn_on", [])

        ha_client.call_action("light", "turn_on", {"entity_id": "light.living_room", "brightness": 255})

        assert [(request.method, request.path, request.json, request.headers) for request in fake_http.requests] == [
            ("POST", "/api/services/light/turn_on", {"entity_id": "light.living_room", "brightness": 255}, {"Authorization": "Bearer token"})
        ]

    def test_sends_an_empty_object_when_no_data_is_given(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("POST", "/api/services/homeassistant/restart", [])

        ha_client.call_action("homeassistant", "restart")

        assert fake_http.requests[0].json == {}

    def test_reports_an_error_response(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("POST", "/api/services/light/turn_on", {"message": "no such service"}, status=400)

        with pytest.raises(HomeAssistantClientError, match=r"POST http://ha.test:8123/api/services/light/turn_on: 400"):
            ha_client.call_action("light", "turn_on")

    def test_reports_a_timeout_as_a_timeout_error(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on_error("POST", "/api/services/light/turn_on", requests.Timeout("slow"))

        with pytest.raises(HomeAssistantTimeoutError, match=r"POST http://ha.test:8123/api/services/light/turn_on: timed out: slow"):
            ha_client.call_action("light", "turn_on")


class TestCallActionWithResponse:
    def test_returns_the_service_response(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("POST", "/api/services/ai_task/generate_data", {"changed_states": [], "service_response": {"data": "hello"}})

        response = ha_client.call_action_with_response("ai_task", "generate_data", {"task_name": "greet"})

        assert response == {"data": "hello"}
        assert fake_http.requests[0].json == {"task_name": "greet"}

    def test_returns_the_whole_body_when_it_has_no_service_response_key(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("POST", "/api/services/weather/get_forecasts", {"weather.home": {"forecast": []}})

        assert ha_client.call_action_with_response("weather", "get_forecasts") == {"weather.home": {"forecast": []}}

    def test_an_error_response_reports_the_status_and_the_body(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("POST", "/api/services/ai_task/generate_data", {"message": "task failed"}, status=400)

        with pytest.raises(HomeAssistantClientError) as failure:
            ha_client.call_action_with_response("ai_task", "generate_data")

        assert str(failure.value).startswith("Failed to call action ai_task.generate_data at http://ha.test:8123/api/services/ai_task/generate_data?return_response: 400")
        assert str(failure.value).endswith('Response body: {"message": "task failed"}')

    def test_reports_a_refused_connection(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on_error("POST", "/api/services/ai_task/generate_data", requests.ConnectionError("refused"))

        with pytest.raises(HomeAssistantClientError, match="connection failed: refused"):
            ha_client.call_action_with_response("ai_task", "generate_data")


class TestCheckHealth:
    def test_is_healthy_when_the_api_answers(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {"version": "2026.1"})

        assert ha_client.check_health() is True
        assert ha_client.is_unresponsive is False
        assert fake_clock.sleeps == []

    def test_a_rejected_token_still_proves_home_assistant_is_up(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {}, status=401)

        assert ha_client.check_health() is True

    def test_backs_off_then_gives_up_and_marks_home_assistant_unresponsive(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on_error("GET", "/api/config", requests.ConnectionError("refused"))

        assert ha_client.check_health() is False

        assert ha_client.is_unresponsive is True
        assert fake_clock.sleeps[:5] == [0.1, 0.2, 0.4, 0.8, 1.0]
        assert max(fake_clock.sleeps) == 1.0
        assert sum(fake_clock.sleeps) >= 10

    def test_keeps_polling_through_server_errors(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {}, status=503)

        assert ha_client.check_health() is False

        assert len(fake_http.requests) > 5

    def test_never_raises_on_a_timeout(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on_error("GET", "/api/config", requests.Timeout("slow"))

        assert ha_client.check_health() is False


class TestWebSocketTransport:
    def test_reports_a_timeout_as_a_timeout_error(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.fail_connection(websocket.WebSocketTimeoutException("timed out"))

        with pytest.raises(HomeAssistantTimeoutError, match=r"Home Assistant request timed out: WebSocket error communicating with Home Assistant at ws://ha.test:8123/api/websocket: timed out"):
            ha_client.ws_time_get()

    def test_reports_a_connection_error(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.fail_connection(websocket.WebSocketConnectionClosedException("closed"))

        with pytest.raises(HomeAssistantClientError, match=r"^WebSocket error communicating with Home Assistant at ws://ha.test:8123/api/websocket: closed$"):
            ha_client.ws_time_get()

    def test_connects_with_a_secure_websocket_to_an_https_instance(self, fake_websocket: FakeWebSocketServer) -> None:
        fake_websocket.fail_connection(websocket.WebSocketConnectionClosedException("closed"))
        secure_client = HomeAssistant("https://ha.test:8123", "token")

        with pytest.raises(HomeAssistantClientError, match=r"at wss://ha.test:8123/api/websocket"):
            secure_client.ws_time_get()

    def test_reports_a_rejected_access_token(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.reject_auth()

        with pytest.raises(HomeAssistantClientError, match=r"WebSocket authentication failed: \{'type': 'auth_invalid'\}"):
            ha_client.ws_time_get()

        assert fake_websocket.commands == []


class TestTimeCommands:
    def test_set_sends_the_timestamp_and_returns_the_result(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/time/set", lambda command: {"timestamp": command["timestamp"], "offset_seconds": 3600.0})

        result = ha_client.ws_time_set("2027-01-13T12:00:00+00:00")

        assert result == {"timestamp": "2027-01-13T12:00:00+00:00", "offset_seconds": 3600.0}
        assert fake_websocket.commands == [{"id": 1, "type": "ha_test_harness/time/set", "timestamp": "2027-01-13T12:00:00+00:00"}]

    def test_advance_sends_the_seconds_and_returns_the_result(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/time/advance", lambda _command: {"timestamp": "2027-01-13T12:00:30+00:00", "offset_seconds": 30.0})

        assert ha_client.ws_time_advance(30) == {"timestamp": "2027-01-13T12:00:30+00:00", "offset_seconds": 30.0}
        assert fake_websocket.commands == [{"id": 1, "type": "ha_test_harness/time/advance", "seconds": 30}]

    def test_get_returns_the_result(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/time/get", lambda _command: {"timestamp": "2027-01-13T12:00:00+00:00", "offset_seconds": 0.0})

        assert ha_client.ws_time_get()["timestamp"] == "2027-01-13T12:00:00+00:00"

    @pytest.mark.parametrize(
        ("call", "description"),
        [
            (lambda client: client.ws_time_set("2027-01-13T12:00:00+00:00"), "set time"),
            (lambda client: client.ws_time_advance(1), "advance time"),
            (lambda client: client.ws_time_get(), "get time"),
        ],
    )
    def test_reports_a_command_home_assistant_rejects(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant, call: Any, description: str) -> None:
        for command_type in ("set", "advance", "get"):
            fake_websocket.on(f"ha_test_harness/time/{command_type}", reject_command)

        with pytest.raises(HomeAssistantClientError, match=f"^Failed to {description} via WebSocket: "):
            call(ha_client)


class TestSunCommands:
    def test_override_sends_only_the_values_given(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sun.sun", {"entity_id": "sun.sun", "state": "above_horizon", "attributes": {}})
        fake_websocket.on("ha_test_harness/sun/override", lambda _command: {"override": True, "state": "below_horizon"})

        result = ha_client.ws_sun_override(elevation=-5.0)

        assert result == {"override": True, "state": "below_horizon"}
        assert fake_websocket.commands == [{"id": 1, "type": "ha_test_harness/sun/override", "elevation": -5.0}]

    def test_override_snapshots_the_sun_once_so_it_can_be_restored(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/states/sun.sun", {"entity_id": "sun.sun", "state": "above_horizon", "attributes": {}})
        fake_websocket.on("ha_test_harness/sun/override", lambda _command: {})
        fake_websocket.on("ha_test_harness/sun/restore", lambda _command: {"restored": True})

        ha_client.ws_sun_override(state="below_horizon")
        ha_client.ws_sun_override(azimuth=90.0)
        ha_client.restore_entity_states()

        assert [request.method for request in fake_http.requests] == ["GET"]
        assert [command["type"] for command in fake_websocket.commands] == ["ha_test_harness/sun/override", "ha_test_harness/sun/override", "ha_test_harness/sun/restore"]

    def test_restore_returns_the_result(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/sun/restore", lambda _command: {"restored": True})

        assert ha_client.ws_sun_restore() == {"restored": True}

    def test_reports_a_restore_home_assistant_rejects(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/sun/restore", reject_command)

        with pytest.raises(HomeAssistantClientError, match=r"^Failed to restore sun via WebSocket: "):
            ha_client.ws_sun_restore()
