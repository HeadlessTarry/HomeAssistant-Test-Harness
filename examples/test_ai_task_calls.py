"""Examples of asserting what a configuration asked an AI task for.

Every ``ai_task.generate_data`` call is recorded in call order, whatever the AI task stub answers.
``get_ai_task_calls()`` returns the recorded calls and ``assert_ai_task_called()`` waits for a matching one.
Test rollback discards the recorded calls.
"""

import pytest

from ha_integration_test_harness import HomeAssistant


class TestRecordingFromTheConfiguration:
    def test_an_automation_call_is_recorded_with_its_params(self, home_assistant: HomeAssistant) -> None:
        home_assistant.call_action("input_button", "press", {"entity_id": "input_button.ai_calls_trigger"})

        home_assistant.assert_ai_task_called(task_name="Doorbell greeting", instructions="Greet the visitor at the door")

        [call] = home_assistant.get_ai_task_calls()
        assert call["task_name"] == "Doorbell greeting"
        assert call["entity_id"] is None
        assert call["structure"] is None

    def test_a_script_call_is_recorded_with_its_structure(self, home_assistant: HomeAssistant) -> None:
        home_assistant.call_action("script", "turn_on", {"entity_id": "script.example_ai_task_structured_call"})

        home_assistant.assert_ai_task_called(task_name="Weather summary", structure={"summary": {"required": True}})

    def test_instructions_containing_needs_every_fragment_in_the_same_call(self, home_assistant: HomeAssistant) -> None:
        home_assistant.call_action("script", "turn_on", {"entity_id": "script.example_ai_task_structured_call"})

        home_assistant.assert_ai_task_called(instructions_containing=["message", "umbrella"])
        with pytest.raises(AssertionError, match="Weather summary"):
            home_assistant.assert_ai_task_called(instructions_containing=["message", "snow"], timeout=1)


class TestGetAiTaskCalls:
    def test_returns_the_calls_in_order_and_filters_by_task_name(self, home_assistant: HomeAssistant) -> None:
        home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "First", "instructions": "a"})
        home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "Second", "instructions": "b", "entity_id": "ai_task.helper"})

        assert [c["task_name"] for c in home_assistant.get_ai_task_calls()] == ["First", "Second"]
        assert [c["instructions"] for c in home_assistant.get_ai_task_calls(task_name="Second")] == ["b"]

    def test_a_call_that_ends_in_the_stub_error_is_recorded(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(error="boom")
        home_assistant.call_action("script", "turn_on", {"entity_id": "script.example_ai_task_structured_call"})

        home_assistant.assert_ai_task_called(task_name="Weather summary")


class TestRollback:
    def test_records_a_call(self, home_assistant: HomeAssistant) -> None:
        home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "Stale", "instructions": "x"})

        assert len(home_assistant.get_ai_task_calls()) == 1

    def test_the_next_test_starts_with_no_calls(self, home_assistant: HomeAssistant) -> None:
        assert home_assistant.get_ai_task_calls() == []
