"""Unit tests for ``get_ai_task_calls()`` and ``assert_ai_task_called()``, and the AI task cleanup that discards the calls.

The client runs for real against the WebSocket fake, which plays the component's ai_task commands
from a list the test fills, and a fake clock, so polling reaches its timeout instantly.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant
from ha_integration_test_harness.exceptions import HomeAssistantClientError
from tests.fakes import FakeClock, FakeCommandError, FakeWebSocketServer

GET = "ha_test_harness/ai_task/get"
RESET = "ha_test_harness/ai_task/reset"


def recorded_call(
    task_name: str | None = "Greeting",
    instructions: str | None = "Say hello",
    entity_id: str | None = None,
    structure: dict[str, Any] | None = None,
    attachments: list[Any] | None = None,
    time: str = "2026-01-01T12:00:00+00:00",
) -> dict[str, Any]:
    return {"task_name": task_name, "instructions": instructions, "entity_id": entity_id, "structure": structure, "attachments": attachments, "time": time}


class FakeComponent:
    """The component's ai_task commands, serving the calls the test has recorded."""

    def __init__(self, server: FakeWebSocketServer) -> None:
        self.calls: list[dict[str, Any]] = []
        server.on(GET, lambda _command: {"calls": list(self.calls)})
        server.on(RESET, self._reset)

    def _reset(self, _command: dict[str, Any]) -> dict[str, Any]:
        self.calls.clear()
        return {"reset": True}


@pytest.fixture
def component(fake_websocket: FakeWebSocketServer, fake_clock: FakeClock) -> FakeComponent:
    return FakeComponent(fake_websocket)


class TestGetAiTaskCalls:
    def test_returns_the_recorded_calls_in_order(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls += [recorded_call("first"), recorded_call("second")]

        assert [c["task_name"] for c in ha_client.get_ai_task_calls()] == ["first", "second"]

    def test_each_call_carries_the_five_fields_and_a_datetime(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call(entity_id="ai_task.helper", structure={"a": {}}, attachments=[1], time="2026-01-01T13:00:00+00:00"))

        [call] = ha_client.get_ai_task_calls()

        assert call == {
            "task_name": "Greeting",
            "instructions": "Say hello",
            "entity_id": "ai_task.helper",
            "structure": {"a": {}},
            "attachments": [1],
            "time": datetime(2026, 1, 1, 13, 0, tzinfo=UTC),
        }

    def test_a_field_the_caller_left_out_is_none(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call())

        [call] = ha_client.get_ai_task_calls()

        assert call["entity_id"] is None
        assert call["structure"] is None
        assert call["attachments"] is None

    def test_filters_by_exact_task_name(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls += [recorded_call("X", "a"), recorded_call("XY", "b"), recorded_call("X", "c")]

        assert [c["instructions"] for c in ha_client.get_ai_task_calls(task_name="X")] == ["a", "c"]

    def test_returns_an_empty_list_when_nothing_was_recorded(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        assert ha_client.get_ai_task_calls() == []

    def test_raises_when_the_command_fails(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on(GET, lambda _command: (_ for _ in ()).throw(FakeCommandError("boom")))

        with pytest.raises(HomeAssistantClientError, match="boom"):
            ha_client.get_ai_task_calls()


class TestAssertAiTaskCalled:
    def test_with_no_params_passes_when_any_call_was_recorded(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call())

        ha_client.assert_ai_task_called()

    def test_with_no_params_fails_when_nothing_was_recorded(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        with pytest.raises(AssertionError, match="No AI task calls were recorded"):
            ha_client.assert_ai_task_called(timeout=2)

    @pytest.mark.parametrize(
        "params",
        [{"task_name": "Greeting"}, {"instructions": "Say hello"}, {"entity_id": "ai_task.helper"}, {"task_name": "Greeting", "instructions": "Say hello", "entity_id": "ai_task.helper"}],
    )
    def test_exact_params_pass_when_they_match(self, component: FakeComponent, ha_client: HomeAssistant, params: dict[str, Any]) -> None:
        component.calls.append(recorded_call(entity_id="ai_task.helper"))

        ha_client.assert_ai_task_called(**params)

    @pytest.mark.parametrize("params", [{"task_name": "Greet"}, {"instructions": "Say hell"}, {"instructions": "say hello"}, {"entity_id": "ai_task.other"}])
    def test_exact_params_fail_when_they_differ(self, component: FakeComponent, ha_client: HomeAssistant, params: dict[str, Any]) -> None:
        component.calls.append(recorded_call(entity_id="ai_task.helper"))

        with pytest.raises(AssertionError):
            ha_client.assert_ai_task_called(timeout=0, **params)

    def test_every_param_must_hold_for_the_same_call(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls += [recorded_call("A", "one"), recorded_call("B", "two")]

        with pytest.raises(AssertionError):
            ha_client.assert_ai_task_called(task_name="A", instructions="two", timeout=0)

    def test_instructions_containing_a_string_is_a_substring_match(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call(instructions="Write a message with a hint"))

        ha_client.assert_ai_task_called(instructions_containing="message")

    def test_instructions_containing_a_sequence_needs_every_fragment_in_one_call(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call(instructions="Write a message with a hint"))

        ha_client.assert_ai_task_called(instructions_containing=["message", "hint"])

    def test_instructions_containing_fails_when_fragments_are_split_across_calls(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls += [recorded_call(instructions="a message"), recorded_call(instructions="a hint")]

        with pytest.raises(AssertionError):
            ha_client.assert_ai_task_called(instructions_containing=["message", "hint"], timeout=0)

    def test_instructions_containing_fails_when_the_call_has_no_instructions(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call(instructions=None))

        with pytest.raises(AssertionError):
            ha_client.assert_ai_task_called(instructions_containing="x", timeout=0)

    def test_structure_is_a_recursive_subset_match(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call(structure={"greeting": {"selector": {"text": None}, "required": True}, "other": {}}))

        ha_client.assert_ai_task_called(structure={"greeting": {"required": True}})

    def test_structure_lists_are_compared_exactly(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call(structure={"x": [1, 2]}))

        with pytest.raises(AssertionError):
            ha_client.assert_ai_task_called(structure={"x": [1]}, timeout=0)

    def test_structure_fails_when_the_call_has_none(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call())

        with pytest.raises(AssertionError):
            ha_client.assert_ai_task_called(structure={"x": 1}, timeout=0)

    def test_passes_when_a_matching_call_arrives_within_the_timeout(self, component: FakeComponent, fake_websocket: FakeWebSocketServer, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        reads = 0

        def get(_command: dict[str, Any]) -> dict[str, Any]:
            nonlocal reads
            reads += 1
            if reads == 3:
                component.calls.append(recorded_call("Late"))
            return {"calls": list(component.calls)}

        fake_websocket.on(GET, get)

        ha_client.assert_ai_task_called(task_name="Late", timeout=5)

        assert fake_clock.sleeps == [1, 1]

    def test_the_failure_message_describes_the_query_and_lists_every_recorded_call(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.calls += [recorded_call("A", "first"), recorded_call("B", "second", entity_id="ai_task.helper")]

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_ai_task_called(task_name="C", instructions_containing=["x", "y"], timeout=0)

        message = str(failure.value)
        assert "task_name='C'" in message
        assert "instructions_containing=['x', 'y']" in message
        assert "2 AI task calls" in message
        assert "'first'" in message
        assert "'second'" in message
        assert "ai_task.helper" in message


class TestRollback:
    def test_discards_the_recorded_calls_even_when_no_stub_was_declared(self, component: FakeComponent, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        component.calls.append(recorded_call())

        ha_client.clean_up_ai_task()

        assert len(fake_websocket.commands_of(RESET)) == 1
        assert ha_client.get_ai_task_calls() == []
