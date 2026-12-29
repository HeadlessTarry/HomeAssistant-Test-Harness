"""REST command stubs, REST command calls and the rest_command WebSocket commands.

Home Assistant's real ``rest_command`` integration runs here. Its public host names use the reserved
``.invalid`` domain, so a request the harness lets through fails without leaving the machine.
"""

from datetime import datetime, timedelta
from typing import Any

import aiohttp
import pytest
from homeassistant.components.rest_command import CONFIG_SCHEMA
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component

from .conftest import INITIAL_FAKE_TIME, ComponentHarness

STUB = "ha_test_harness/rest_command/stub"

ISSUES_URL = "https://api.invalid/repos/o/r/issues"

COMMANDS: dict[str, Any] = {
    "list_issues": {"url": ISSUES_URL},
    "get_issue": {"url": "https://api.invalid/repos/o/r/issues/{{ number }}"},
    "add_comment": {
        "url": ISSUES_URL,
        "method": "post",
        "headers": {"Authorization": "Bearer {{ token }}", "X-Trace": "{{ trace }}"},
        "payload": '{"body": "{{ text }}", "labels": ["bug", "ui"], "meta": {"source": "ha", "attempt": 1}}',
        "content_type": "application/json",
    },
    "unverified": {"url": "https://unverified.invalid/", "verify_ssl": False},
    "old_cipher": {"url": "https://old-cipher.invalid/", "insecure_cipher": True},
    "broken_template": {"url": "https://api.invalid/{{ nope.nothing }}"},
    "search": {"url": "https://API.invalid:443/café?q=a b"},
    "pre_encoded": {"url": "https://api.invalid/search?q=a%2Fb", "skip_url_encoding": True},
}

ADD_COMMENT = {"token": "s3cret-token", "trace": "abc", "text": "hello"}


@pytest.fixture
def rest(component: ComponentHarness) -> ComponentHarness:
    """The component beside a configuration that declares the ``COMMANDS`` above."""
    assert component.run(async_setup_component(component.hass, "network", {}))  # the shared HTTP sessions resolve names through it
    assert component.run(async_setup_component(component.hass, "rest_command", {"rest_command": COMMANDS}))
    component.settle()
    return component


def stub(component: ComponentHarness, action: str, *responses: dict[str, Any], **conditions: Any) -> dict[str, Any]:
    return component.command(STUB, action=action, responses=list(responses), **conditions)


def call(component: ComponentHarness, name: str, **data: Any) -> dict[str, Any]:
    response: Any = component.run(component.hass.services.async_call("rest_command", name, data, blocking=True, return_response=True))
    return dict(response)


class TestStubbedResponse:
    def test_the_caller_sees_the_declared_status_content_and_headers(self, rest: ComponentHarness) -> None:
        assert stub(rest, "rest_command.list_issues", {"status": 503, "content": "oops", "headers": {"X-Rate": "0"}})["success"] is True

        response = call(rest, "list_issues")

        assert response["status"] == 503
        assert response["content"] == "oops"
        assert response["headers"]["X-Rate"] == "0"

    @pytest.mark.parametrize("content", [[{"number": 12}], {"number": 12}, [], 3, None])
    def test_content_that_is_not_text_arrives_as_parsed_json(self, rest: ComponentHarness, content: Any) -> None:
        stub(rest, "rest_command.list_issues", {"content": content})

        assert call(rest, "list_issues")["content"] == content

    def test_text_that_looks_like_json_stays_text(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.list_issues", {"content": '{"a": 1}'})

        assert call(rest, "list_issues")["content"] == '{"a": 1}'

    def test_a_call_that_asks_for_no_response_succeeds(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.list_issues", {"content": "x" * 5000})

        rest.run(rest.hass.services.async_call("rest_command", "list_issues", {}, blocking=True))

    @pytest.mark.parametrize("name", ["unverified", "old_cipher"])
    def test_a_command_on_another_shared_session_can_be_stubbed(self, rest: ComponentHarness, name: str) -> None:
        stub(rest, f"rest_command.{name}", {"content": name})

        assert call(rest, name)["content"] == name


def recorded(component: ComponentHarness, **query: Any) -> dict[str, Any]:
    result: dict[str, Any] = component.command("ha_test_harness/rest_command/get", **query)["result"]
    return result


def reload(component: ComponentHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    validated = CONFIG_SCHEMA({"rest_command": COMMANDS})

    async def config(_hass: Any, _domain: str) -> Any:
        return validated

    monkeypatch.setattr("homeassistant.components.rest_command.services.async_integration_yaml_config", config)
    component.run(component.hass.services.async_call("rest_command", "reload", blocking=True))
    component.settle()


class TestSequences:
    def test_responses_are_used_in_order_and_the_last_one_repeats(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.list_issues", {"content": "first"}, {"content": "second"})

        assert [call(rest, "list_issues")["content"] for _ in range(3)] == ["first", "second", "second"]

    @pytest.mark.parametrize(("error", "key"), [("timeout", "timeout"), ("connection", "client_error")])
    def test_an_error_raises_home_assistants_own_error_then_the_sequence_goes_on(self, rest: ComponentHarness, error: str, key: str) -> None:
        stub(rest, "rest_command.list_issues", {"error": error}, {"content": "works"})

        with pytest.raises(HomeAssistantError) as raised:
            call(rest, "list_issues")

        assert raised.value.translation_domain == "rest_command"
        assert raised.value.translation_key == key
        assert call(rest, "list_issues")["content"] == "works"

    def test_declaring_the_same_conditions_again_replaces_the_stub_and_restarts_it(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.add_comment", {"content": "old"}, headers={"X-Trace": "abc"})
        call(rest, "add_comment", **ADD_COMMENT)

        stub(rest, "rest_command.add_comment", {"content": "new"}, {"content": "later"}, headers={"x-trace": "abc"})

        assert call(rest, "add_comment", **ADD_COMMENT)["content"] == "new"
        assert len(rest.data["rest_command"].stubs["rest_command.add_comment"]) == 1


class TestDeclaring:
    @pytest.mark.parametrize("action", ["rest_command.missing", "light.turn_on", "rest_command.reload", "rest_command"])
    def test_an_action_that_cannot_be_stubbed_is_refused_by_name(self, rest: ComponentHarness, action: str) -> None:
        reply = stub(rest, action, {})

        assert reply["success"] is False
        assert action in reply["error"]["message"]

    @pytest.mark.parametrize("responses", [[], [{"error": "boom"}]])
    def test_an_invalid_stub_is_refused(self, rest: ComponentHarness, responses: list[dict[str, Any]]) -> None:
        assert stub(rest, "rest_command.list_issues", *responses)["success"] is False


class TestConditions:
    @pytest.mark.parametrize(
        "conditions",
        [
            {"url": ISSUES_URL},
            {"headers": {"authorization": "Bearer s3cret-token"}},
            {"headers": {"Authorization": "Bearer s3cret-token", "X-Trace": "abc"}},
            {"body": {"body": "hello"}},
            {"body": {"meta": {"source": "ha"}, "labels": ["bug", "ui"]}},
            {"body": '{"body": "hello", "labels": ["bug", "ui"], "meta": {"source": "ha", "attempt": 1}}'},
            {"url": ISSUES_URL, "headers": {"X-Trace": "abc"}, "body": {"body": "hello"}},
        ],
    )
    def test_a_stub_whose_conditions_all_match_answers(self, rest: ComponentHarness, conditions: dict[str, Any]) -> None:
        stub(rest, "rest_command.add_comment", {"content": "matched"}, **conditions)

        assert call(rest, "add_comment", **ADD_COMMENT)["content"] == "matched"
        assert recorded(rest, **conditions)["matched"] is True

    @pytest.mark.parametrize(
        ("conditions", "reason"),
        [
            ({"url": ISSUES_URL + "?page=2"}, "the URL differs"),
            ({"headers": {"X-Trace": "ABC"}}, "header 'X-Trace' differs"),
            ({"headers": {"X-Other": "s3cret-other"}}, "header 'X-Other' is missing"),
            ({"body": {"labels": ["bug"]}}, "the body differs"),
            ({"body": {"meta": {"source": "other"}}}, "the body differs"),
            ({"body": "hello"}, "the body differs"),
            ({"url": ISSUES_URL, "body": {"body": "bye"}}, "the body differs"),
        ],
    )
    def test_a_request_no_stub_matches_raises_and_logs_what_was_tried_without_header_values(
        self, rest: ComponentHarness, caplog: pytest.LogCaptureFixture, conditions: dict[str, Any], reason: str
    ) -> None:
        stub(rest, "rest_command.add_comment", {}, **conditions)

        with pytest.raises(HomeAssistantError) as raised:
            call(rest, "add_comment", **ADD_COMMENT)

        message = str(raised.value)
        assert f"No REST command stub for rest_command.add_comment matches the request.\nRequest: POST {ISSUES_URL}" in message
        assert "headers=['Authorization', 'X-Trace', 'Content-Type']" in message
        assert reason in message
        assert message in caplog.text
        assert "s3cret" not in message
        assert recorded(rest, **conditions)["matched"] is False

    def test_the_most_recently_declared_match_wins_and_each_stub_keeps_its_place(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.get_issue", {"content": "general 1"}, {"content": "general 2"})
        stub(rest, "rest_command.get_issue", {"status": 500, "content": "oops"}, url=ISSUES_URL + "/12")

        answers = [call(rest, "get_issue", number=number)["content"] for number in (1, 12, 2, 12)]

        assert answers == ["general 1", "oops", "general 2", "oops"]


class TestUrlForms:
    @pytest.mark.parametrize(
        ("name", "url"),
        [
            ("search", "https://API.invalid:443/café?q=a b"),
            ("search", "https://api.invalid/caf%C3%A9?q=a+b"),
            ("pre_encoded", "https://api.invalid/search?q=a%2Fb"),
        ],
    )
    def test_a_url_matches_as_the_command_rendered_it_or_as_it_is_sent(self, rest: ComponentHarness, name: str, url: str) -> None:
        stub(rest, f"rest_command.{name}", {"content": "matched"}, url=url)

        assert call(rest, name)["content"] == "matched"
        assert recorded(rest, url=url)["matched"] is True


class TestRecording:
    def test_records_each_request_as_rendered_in_call_order(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.add_comment", {})
        stub(rest, "rest_command.get_issue", {})

        call(rest, "add_comment", **ADD_COMMENT)
        rest.command("ha_test_harness/time/advance", seconds=60)
        call(rest, "get_issue", number=7)

        first, second = recorded(rest)["calls"]
        assert first == {
            "action": "rest_command.add_comment",
            "method": "POST",
            "url": ISSUES_URL,
            "headers": {"Authorization": "Bearer s3cret-token", "X-Trace": "abc", "Content-Type": "application/json"},
            "body": '{"body": "hello", "labels": ["bug", "ui"], "meta": {"source": "ha", "attempt": 1}}',
            "time": INITIAL_FAKE_TIME.isoformat(),
        }
        assert (second["method"], second["url"], second["headers"], second["body"]) == ("GET", ISSUES_URL + "/7", {}, None)
        assert datetime.fromisoformat(second["time"]) == INITIAL_FAKE_TIME + timedelta(seconds=60)

    def test_an_action_without_stubs_still_reaches_for_the_network_and_is_recorded(self, rest: ComponentHarness) -> None:
        with pytest.raises(HomeAssistantError) as raised:
            call(rest, "list_issues")

        assert raised.value.translation_key == "client_error"
        assert [made["url"] for made in recorded(rest)["calls"]] == [ISSUES_URL]

    def test_a_template_that_fails_to_render_makes_no_request(self, rest: ComponentHarness) -> None:
        with pytest.raises(HomeAssistantError):
            call(rest, "broken_template")

        assert recorded(rest)["calls"] == []

    def test_other_users_of_the_shared_sessions_are_left_alone(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.list_issues", {})

        async def fetch() -> None:
            await async_get_clientsession(rest.hass).get(ISSUES_URL)

        request = fetch()
        with pytest.raises(aiohttp.ClientError):
            rest.run(request)

        assert recorded(rest)["calls"] == []

    def test_a_query_matches_on_the_action_as_well(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.list_issues", {})
        call(rest, "list_issues")

        assert recorded(rest, action="rest_command.list_issues", url=ISSUES_URL)["matched"] is True
        assert recorded(rest, action="rest_command.get_issue", url=ISSUES_URL)["matched"] is False


class TestReloadAndReset:
    def test_stubs_and_recording_survive_a_reload(self, rest: ComponentHarness, monkeypatch: pytest.MonkeyPatch) -> None:
        stub(rest, "rest_command.list_issues", {"content": "stubbed"})
        call(rest, "list_issues")

        reload(rest, monkeypatch)

        assert call(rest, "list_issues")["content"] == "stubbed"
        assert len(recorded(rest)["calls"]) == 2

    def test_reset_removes_every_stub_and_recorded_call(self, rest: ComponentHarness) -> None:
        stub(rest, "rest_command.list_issues", {})
        call(rest, "list_issues")

        assert rest.command("ha_test_harness/rest_command/reset")["success"] is True

        assert recorded(rest)["calls"] == []
        with pytest.raises(HomeAssistantError):
            call(rest, "list_issues")

    def test_actions_that_exist_before_the_component_are_wrapped_too(self, rest: ComponentHarness) -> None:
        rest.component.async_setup_rest_command(rest.hass)

        stub(rest, "rest_command.list_issues", {"content": "once"}, {"content": "twice"})

        assert call(rest, "list_issues")["content"] == "once"
