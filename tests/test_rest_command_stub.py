"""Unit tests for the REST command methods of ``HomeAssistant``: validation, the commands they send, asserts and rollback.

The client runs for real against the WebSocket fake, which records the commands the client sends. How a
request matches a stub is decided by the custom component, and tested in ``tests/component``.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant, RestCommandResponse
from ha_integration_test_harness.exceptions import HomeAssistantClientError
from tests.fakes import FakeClock, FakeWebSocketServer, reject_command

STUB = "ha_test_harness/rest_command/stub"
GET = "ha_test_harness/rest_command/get"
RESET = "ha_test_harness/rest_command/reset"

CALL: dict[str, Any] = {
    "action": "rest_command.add_comment",
    "method": "POST",
    "url": "https://api.invalid/issues",
    "headers": {"Authorization": "Bearer s3cret-token", "X-Trace": "s3cret-trace"},
    "body": '{"body": "hello"}',
    "time": "2026-01-01T12:00:05+00:00",
}
OTHER_CALL: dict[str, Any] = {**CALL, "action": "rest_command.list_issues", "method": "GET", "headers": {}, "body": None}


@pytest.fixture(autouse=True)
def component(fake_websocket: FakeWebSocketServer) -> None:
    fake_websocket.on(STUB, lambda _command: {"set": True})
    fake_websocket.on(GET, lambda _command: {"calls": [CALL, OTHER_CALL], "matched": False})
    fake_websocket.on(RESET, lambda _command: {"reset": True})


def sent(fake_websocket: FakeWebSocketServer, command_type: str) -> list[dict[str, Any]]:
    return [{k: v for k, v in c.items() if k != "id"} for c in fake_websocket.commands_of(command_type)]


class TestRestCommandResponse:
    def test_defaults_to_an_empty_200(self) -> None:
        response = RestCommandResponse()

        assert (response.status, response.content, response.headers, response.error) == (200, "", None, None)

    @pytest.mark.parametrize("other", [{"content": None}, {"status": 200}, {"headers": {}}])
    def test_an_error_cannot_be_combined_with_anything_else(self, other: dict[str, Any]) -> None:
        with pytest.raises(ValueError, match="error cannot be combined"):
            RestCommandResponse(error="timeout", **other)

    def test_an_unknown_error_is_refused(self) -> None:
        with pytest.raises(ValueError, match="'boom'"):
            RestCommandResponse(error="boom")


class TestDeclaring:
    def test_sends_each_response_and_only_the_conditions_given(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_a_rest_command_response(
            "rest_command.list_issues",
            RestCommandResponse(content=[]),
            RestCommandResponse(status=500, content="oops", headers={"X-A": "1"}),
            RestCommandResponse(error="connection"),
        )

        assert sent(fake_websocket, STUB) == [
            {
                "type": STUB,
                "action": "rest_command.list_issues",
                "responses": [{"status": 200, "content": []}, {"status": 500, "content": "oops", "headers": {"X-A": "1"}}, {"error": "connection"}],
            }
        ]

    def test_sends_the_conditions(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_a_rest_command_response("rest_command.x", RestCommandResponse(), when_url="https://a/", when_headers={"X-A": "1"}, when_body={"a": 1})

        command = sent(fake_websocket, STUB)[0]
        assert (command["url"], command["headers"], command["body"]) == ("https://a/", {"X-A": "1"}, {"a": 1})

    def test_no_response_raises_before_contacting_home_assistant(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"at least one response.*rest_command\.x"):
            ha_client.given_a_rest_command_response("rest_command.x")

        assert fake_websocket.commands == []

    def test_reports_a_refusal_from_home_assistant(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on(STUB, reject_command)

        with pytest.raises(HomeAssistantClientError, match="rejected"):
            ha_client.given_a_rest_command_response("rest_command.x", RestCommandResponse())


class TestHeaderValues:
    def test_a_value_that_is_not_text_is_refused_by_header_name_alone(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        with pytest.raises(TypeError) as raised:
            ha_client.given_a_rest_command_response("rest_command.x", RestCommandResponse(), when_headers={"X-Key": 90210})

        assert "'X-Key'" in str(raised.value)
        assert "90210" not in str(raised.value)
        with pytest.raises(TypeError, match="'X-Key'"):
            RestCommandResponse(headers={"X-Key": 90210})
        assert fake_websocket.commands == []


class TestReadingCalls:
    def test_returns_the_calls_with_time_as_a_datetime(self, ha_client: HomeAssistant) -> None:
        calls = ha_client.get_rest_command_calls()

        assert calls[0] == {**CALL, "time": datetime(2026, 1, 1, 12, 0, 5, tzinfo=UTC)}
        assert [c["action"] for c in calls] == ["rest_command.add_comment", "rest_command.list_issues"]

    def test_filters_by_action(self, ha_client: HomeAssistant) -> None:
        assert [c["method"] for c in ha_client.get_rest_command_calls("rest_command.list_issues")] == ["GET"]


class TestAssertCalled:
    def test_sends_the_query_and_passes_once_a_call_matches(self, fake_websocket: FakeWebSocketServer, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        answers = iter([False, False, True])
        fake_websocket.on(GET, lambda _command: {"calls": [], "matched": next(answers)})

        ha_client.assert_rest_command_called("rest_command.add_comment", url="https://a/", headers={"X-A": "1"}, body="b")

        assert sent(fake_websocket, GET) == [{"type": GET, "action": "rest_command.add_comment", "url": "https://a/", "headers": {"X-A": "1"}, "body": "b"}] * 3

    def test_failure_describes_the_query_and_lists_every_call_without_header_values(self, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        with pytest.raises(AssertionError) as raised:
            ha_client.assert_rest_command_called("rest_command.add_comment", headers={"Authorization": "Bearer s3cret-query"}, body={"body": "bye"}, timeout=2)

        assert str(raised.value) == (
            "No REST command call to rest_command.add_comment with headers=['Authorization'], body={'body': 'bye'} was made within 2s.\n"
            "The test recorded 2 REST command calls:\n"
            "  1. 12:00:05 rest_command.add_comment POST https://api.invalid/issues headers=['Authorization', 'X-Trace'] body='{\"body\": \"hello\"}'\n"
            "  2. 12:00:05 rest_command.list_issues GET https://api.invalid/issues headers=[] body=None"
        )

    def test_failure_says_when_nothing_was_recorded(self, fake_websocket: FakeWebSocketServer, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_websocket.on(GET, lambda _command: {"calls": [], "matched": False})

        with pytest.raises(AssertionError, match=r"(?s)to rest_command\.x was made.*No REST command calls were recorded in this test\."):
            ha_client.assert_rest_command_called("rest_command.x", timeout=0)


class TestRollback:
    def test_clears_stubs_and_calls_even_when_none_was_declared(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.clean_up_rest_commands()

        assert len(fake_websocket.commands_of(RESET)) == 1

    def test_reports_a_failure_to_clear(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on(RESET, reject_command)

        with pytest.raises(HomeAssistantClientError, match="clear REST command stubs"):
            ha_client.clean_up_rest_commands()
