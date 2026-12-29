"""Examples of testing automations that depend on what a ``rest_command`` returns.

A test declares a REST command stub with ``given_a_rest_command_response()``. The real ``rest_command``
handler runs, so URL, header and payload templates render, but the stub answers and nothing leaves
Home Assistant. Every request is recorded, and test rollback removes both stubs and records.
"""

from datetime import timedelta
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant, RestCommandResponse, TimeMachine
from ha_integration_test_harness.exceptions import HomeAssistantClientError

LIST = "rest_command.example_list_issues"
GET = "rest_command.example_get_issue"
COMMENT = "rest_command.example_add_comment"
RESULT = "input_text.rest_find_result"
ISSUES_URL = "https://api.github.com/repos/example/repo/issues"
BEARER = "abc"


def call(home_assistant: HomeAssistant, action: str, **data: object) -> dict[str, Any]:
    domain, name = action.split(".")
    response: dict[str, Any] = home_assistant.call_action_with_response(domain, name, data)
    return response


class TestStubbedResponse:
    def test_the_caller_sees_the_status_content_and_headers(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_rest_command_response(LIST, RestCommandResponse(status=404, content={"message": "Not Found"}, headers={"X-Page": "1"}))

        response = call(home_assistant, LIST)

        assert response["status"] == 404
        assert response["content"] == {"message": "Not Found"}
        assert response["headers"]["X-Page"] == "1"

    @pytest.mark.parametrize("error", ["timeout", "connection"])
    def test_an_error_then_a_response_fails_once_and_then_works(self, home_assistant: HomeAssistant, error: str) -> None:
        home_assistant.given_a_rest_command_response(LIST, RestCommandResponse(error=error), RestCommandResponse(content="ok"))

        with pytest.raises(HomeAssistantClientError):
            call(home_assistant, LIST)

        assert call(home_assistant, LIST)["content"] == "ok"

    def test_an_action_that_does_not_exist_is_refused_by_name(self, home_assistant: HomeAssistant) -> None:
        with pytest.raises(HomeAssistantClientError, match=r"rest_command\.missing"):
            home_assistant.given_a_rest_command_response("rest_command.missing", RestCommandResponse())

    @pytest.mark.parametrize("action", ["rest_command.example_unverified_call", "rest_command.example_old_cipher_call"])
    def test_commands_with_other_tls_settings_can_be_stubbed(self, home_assistant: HomeAssistant, action: str) -> None:
        home_assistant.given_a_rest_command_response(action, RestCommandResponse(content=action))

        assert call(home_assistant, action)["content"] == action

    def test_a_stub_still_applies_after_a_reload(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_rest_command_response(LIST, RestCommandResponse(content="stubbed"))

        home_assistant.call_action("rest_command", "reload")

        assert call(home_assistant, LIST)["content"] == "stubbed"


class TestDelayedListing:
    def test_an_issue_missing_at_first_is_found_on_the_second_read(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        home_assistant.given_a_rest_command_response(
            LIST,
            RestCommandResponse(content=[]),
            RestCommandResponse(content=[{"number": 12, "title": "Found"}], headers={"X-Page": "2"}),
        )
        home_assistant.call_action("script", "turn_on", {"entity_id": "script.example_rest_find_issue"})
        home_assistant.assert_rest_command_called(LIST)
        home_assistant.assert_entity_state(RESULT, "searching")

        time_machine.fast_forward(timedelta(minutes=5, seconds=1))

        home_assistant.assert_entity_state(RESULT, "200 2 Found")
        first, second = home_assistant.get_rest_command_calls(LIST)
        assert second["time"] - first["time"] >= timedelta(minutes=5)


class TestConditions:
    def test_each_condition_picks_the_request_a_stub_answers(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_rest_command_response(GET, RestCommandResponse(content="any issue"))
        home_assistant.given_a_rest_command_response(GET, RestCommandResponse(status=500, content="oops"), when_url=f"{ISSUES_URL}/12")
        home_assistant.given_a_rest_command_response(
            COMMENT,
            RestCommandResponse(content="ours"),
            when_headers={"authorization": f"Bearer {BEARER}"},
            when_body={"body": "hello"},
        )

        assert call(home_assistant, GET, number=12)["content"] == "oops"
        assert call(home_assistant, GET, number=13)["content"] == "any issue"
        assert call(home_assistant, COMMENT, number=12, token=BEARER, text="hello")["content"] == "ours"
        with pytest.raises(HomeAssistantClientError):
            call(home_assistant, COMMENT, number=12, token=BEARER, text="goodbye")


class TestRecordedCalls:
    def test_an_unstubbed_call_fails_as_before_and_is_recorded(self, home_assistant: HomeAssistant) -> None:
        with pytest.raises(HomeAssistantClientError):
            call(home_assistant, LIST)

        [made] = home_assistant.get_rest_command_calls()
        assert (made["action"], made["method"], made["url"], made["headers"], made["body"]) == (LIST, "GET", ISSUES_URL, {}, None)

    def test_asserts_on_the_rendered_request(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_rest_command_response(COMMENT, RestCommandResponse())

        call(home_assistant, COMMENT, number=12, token=BEARER, text="hello")

        home_assistant.assert_rest_command_called(COMMENT, url=f"{ISSUES_URL}/12/comments", headers={"Authorization": f"Bearer {BEARER}"}, body={"body": "hello"})
        with pytest.raises(AssertionError) as raised:
            home_assistant.assert_rest_command_called(COMMENT, body={"body": "goodbye"}, timeout=1)
        assert "headers=['Authorization', 'Content-Type']" in str(raised.value)
        assert BEARER not in str(raised.value)


class TestRollback:
    def test_leaves_a_stub_and_a_call(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_rest_command_response(LIST, RestCommandResponse(content="stale"))

        call(home_assistant, LIST)

    def test_the_next_test_has_no_stubs_and_no_calls(self, home_assistant: HomeAssistant) -> None:
        assert home_assistant.get_rest_command_calls() == []
        with pytest.raises(HomeAssistantClientError):
            call(home_assistant, LIST)
