"""Examples of testing how a configuration copes with a failing or slow ``ai_task.generate_data``.

A test declares an AI task stub with ``given_an_ai_task_response()``. Until test rollback, every
``ai_task.generate_data`` call returns the stub's data, raises its error, or waits its delay first. The
delay runs on Home Assistant's own timers, so the time machine moves it forward like a script's ``delay``.
"""

from datetime import timedelta

import pytest

from ha_integration_test_harness import HomeAssistant, TimeMachine
from ha_integration_test_harness.exceptions import HomeAssistantClientError

RESPONSE = "input_text.ai_race_response"
OUTCOME = "input_text.ai_race_outcome"


def race(home_assistant: HomeAssistant, timeout_seconds: int) -> None:
    home_assistant.call_action("script", "turn_on", {"entity_id": "script.example_ai_task_race", "variables": {"timeout_seconds": timeout_seconds}})
    home_assistant.assert_entity_state(OUTCOME, "waiting")


class TestStubbedResponse:
    def test_returns_the_declared_data(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(data="Hello")

        response = home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "Greeting", "instructions": "Say hello"})

        assert response["data"] == "Hello"

    def test_returns_a_dict_unchanged(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(data={"a": 1})

        response = home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "Greeting", "instructions": "Say hello"})

        assert response["data"] == {"a": 1}

    def test_an_automation_sees_the_declared_data(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        home_assistant.given_an_ai_task_response(data="Hello")
        time_machine.fast_forward(timedelta(seconds=1))  # an input_button's state is its press time, so a press at an unchanged time is no state change

        home_assistant.call_action("input_button", "press", {"entity_id": "input_button.ai_task_trigger"})

        home_assistant.assert_entity_state("input_text.ai_greeting_result", "Hello")


class TestFailingAiTask:
    def test_a_direct_call_fails(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(error="boom")

        # Home Assistant's REST API reports a HomeAssistantError as a bare 500, without the message.
        with pytest.raises(HomeAssistantClientError, match="500"):
            home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "Greeting", "instructions": "Say hello"})

    def test_a_script_step_with_continue_on_error_carries_on(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(error="boom")

        home_assistant.call_action("script", "example_ai_task_call")

        home_assistant.assert_entity_state(RESPONSE, "ai failed")

    def test_data_and_error_cannot_be_combined(self, home_assistant: HomeAssistant) -> None:
        with pytest.raises(ValueError, match="data"):
            home_assistant.given_an_ai_task_response(data="x", error="y")


class TestSlowAiTask:
    def test_the_timeout_wins_in_real_time(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(data="too late", delay_seconds=2)

        race(home_assistant, timeout_seconds=1)

        home_assistant.assert_entity_state(OUTCOME, "timeout")

    def test_the_response_wins_when_it_is_quicker_than_the_timeout(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(data="in time", delay_seconds=1)

        race(home_assistant, timeout_seconds=15)

        home_assistant.assert_entity_state(OUTCOME, "in time")

    def test_the_time_machine_moves_the_delay_forward(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        home_assistant.given_an_ai_task_response(data="finally", delay_seconds=60)
        race(home_assistant, timeout_seconds=15)

        time_machine.fast_forward(timedelta(seconds=16))
        home_assistant.assert_entity_state(OUTCOME, "timeout")
        home_assistant.assert_entity_state(RESPONSE, "waiting")

        time_machine.fast_forward(timedelta(seconds=60))
        home_assistant.assert_entity_state(RESPONSE, "finally")


class TestRollback:
    def test_leaves_a_call_waiting_on_a_long_delay(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_ai_task_response(data="stale", delay_seconds=3600)
        home_assistant.call_action("input_text", "set_value", {"entity_id": RESPONSE, "value": "waiting"})

        home_assistant.call_action("script", "turn_on", {"entity_id": "script.example_ai_task_call"})

    def test_rollback_ended_the_pending_call_with_an_error(self, home_assistant: HomeAssistant) -> None:
        home_assistant.assert_entity_state(RESPONSE, "ai failed")

    def test_the_next_test_gets_the_default_response(self, home_assistant: HomeAssistant) -> None:
        response = home_assistant.call_action_with_response("ai_task", "generate_data", {"task_name": "Greeting", "instructions": "Say hello"})

        assert response["data"] == "Mock AI response"
