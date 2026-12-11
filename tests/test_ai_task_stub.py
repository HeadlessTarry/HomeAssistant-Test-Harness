"""Unit tests for ``HomeAssistant.given_an_ai_task_response()``: argument validation, the command it sends and rollback.

The client runs for real against the WebSocket fake, which records the commands the client sends.
"""

from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant
from ha_integration_test_harness.exceptions import HomeAssistantClientError
from tests.fakes import FakeCommandError, FakeWebSocketServer

SET = "ha_test_harness/ai_task/set"
RESET = "ha_test_harness/ai_task/reset"


@pytest.fixture(autouse=True)
def component(fake_websocket: FakeWebSocketServer) -> None:
    fake_websocket.on(SET, lambda _command: {"set": True})
    fake_websocket.on(RESET, lambda _command: {"reset": True})


def sent(fake_websocket: FakeWebSocketServer) -> list[dict[str, Any]]:
    return [{k: v for k, v in c.items() if k != "id"} for c in fake_websocket.commands_of(SET)]


class TestValidation:
    def test_data_and_error_together_raise_before_contacting_home_assistant(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"data.*error"):
            ha_client.given_an_ai_task_response(data="x", error="y")

        assert fake_websocket.commands == []

    def test_data_of_none_and_error_together_also_raise(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"data.*error"):
            ha_client.given_an_ai_task_response(data=None, error="y")

        assert fake_websocket.commands == []

    def test_a_negative_delay_raises_before_contacting_home_assistant(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match="delay_seconds"):
            ha_client.given_an_ai_task_response(delay_seconds=-0.5)

        assert fake_websocket.commands == []


class TestDeclaring:
    def test_no_arguments_declares_the_default_response(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_an_ai_task_response()

        assert sent(fake_websocket) == [{"type": SET, "delay_seconds": 0}]

    @pytest.mark.parametrize("data", ["Hello", {"a": 1}, None])
    def test_sends_the_data_unchanged(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant, data: Any) -> None:
        ha_client.given_an_ai_task_response(data=data)

        assert sent(fake_websocket) == [{"type": SET, "data": data, "delay_seconds": 0}]

    def test_sends_the_error_and_delay(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_an_ai_task_response(error="boom", delay_seconds=2)

        assert sent(fake_websocket) == [{"type": SET, "error": "boom", "delay_seconds": 2}]

    def test_reports_a_refusal_from_home_assistant(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on(SET, lambda _command: (_ for _ in ()).throw(FakeCommandError("nope")))

        with pytest.raises(HomeAssistantClientError, match="nope"):
            ha_client.given_an_ai_task_response(data="x")


class TestRollback:
    def test_clears_a_declared_stub(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_an_ai_task_response(data="x")

        ha_client.clean_up_ai_task()

        assert len(fake_websocket.commands_of(RESET)) == 1

    def test_does_nothing_when_no_stub_was_declared(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.clean_up_ai_task()

        assert fake_websocket.commands == []

    def test_clears_only_once_per_declaration(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_an_ai_task_response(data="x")

        ha_client.clean_up_ai_task()
        ha_client.clean_up_ai_task()

        assert len(fake_websocket.commands_of(RESET)) == 1

    def test_a_failed_clear_raises_and_is_retried_next_time(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_an_ai_task_response(data="x")
        fake_websocket.on(RESET, lambda _command: (_ for _ in ()).throw(FakeCommandError("stuck")))

        with pytest.raises(HomeAssistantClientError, match="stuck"):
            ha_client.clean_up_ai_task()
        fake_websocket.on(RESET, lambda _command: {"reset": True})
        ha_client.clean_up_ai_task()

        assert len(fake_websocket.commands_of(RESET)) == 2
