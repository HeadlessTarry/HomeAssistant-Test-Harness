"""Unit tests for the notification API of ``HomeAssistant``: reading, asserting, notify stubs and rollback.

The client runs for real against the WebSocket fake, which plays the custom component's notify
commands from a list the test fills, and a fake clock, so polling reaches its timeout instantly.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant
from ha_integration_test_harness.exceptions import HomeAssistantClientError
from tests.fakes import FakeClock, FakeCommandError, FakeWebSocketServer

GROUP = "notify.the_grown_ups"
PHONE = "notify.mobile_app_test"


def recorded_notification(action: str, message: str | None = "Hello", title: str | None = None, data: dict[str, Any] | None = None, time: str = "2026-01-01T12:00:00+00:00") -> dict[str, Any]:
    return {"action": action, "message": message, "title": title, "data": data, "time": time}


class FakeComponent:
    """The component's notify commands, serving the notifications the test has recorded."""

    def __init__(self, server: FakeWebSocketServer) -> None:
        self.notifications: list[dict[str, Any]] = []
        self.existing_actions = {"notify.persistent_notification"}
        self.stubs: set[str] = set()
        self.server = server
        server.on("ha_test_harness/notify/get", lambda _command: {"notifications": list(self.notifications)})
        server.on("ha_test_harness/notify/reset", self._reset)
        server.on("ha_test_harness/notify/stub_add", self._stub_add)
        server.on("ha_test_harness/notify/stub_remove", self._stub_remove)

    def _reset(self, _command: dict[str, Any]) -> dict[str, Any]:
        self.notifications.clear()
        return {"reset": True}

    def _stub_add(self, command: dict[str, Any]) -> dict[str, Any]:
        action = command["action"]
        if not action.startswith("notify."):
            raise FakeCommandError(f"{action!r} is not in the notify domain")
        if action in self.existing_actions:
            raise FakeCommandError(f"{action} already exists in Home Assistant")
        self.stubs.add(action)
        return {"action": action}

    def _stub_remove(self, command: dict[str, Any]) -> dict[str, Any]:
        self.stubs.discard(command["action"])
        return {"action": command["action"]}


@pytest.fixture
def component(fake_websocket: FakeWebSocketServer, fake_clock: FakeClock) -> FakeComponent:
    return FakeComponent(fake_websocket)


class TestGetNotifications:
    def test_returns_the_recorded_notifications_in_order(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [recorded_notification(PHONE, "first"), recorded_notification(GROUP, "second")]

        notifications = ha_client.get_notifications()

        assert [(n["action"], n["message"]) for n in notifications] == [(PHONE, "first"), (GROUP, "second")]

    def test_each_notification_carries_the_action_message_title_data_and_time(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open", "Garage", {"tag": "garage"}, "2026-01-01T13:00:00+00:00"))

        [notification] = ha_client.get_notifications()

        assert notification == {
            "action": PHONE,
            "message": "Door open",
            "title": "Garage",
            "data": {"tag": "garage"},
            "time": datetime(2026, 1, 1, 13, 0, tzinfo=UTC),
        }

    def test_filters_by_target(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [recorded_notification(PHONE, "a"), recorded_notification(GROUP, "b"), recorded_notification(PHONE, "c")]

        assert [n["message"] for n in ha_client.get_notifications(target=PHONE)] == ["a", "c"]

    def test_filters_by_tag(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [
            recorded_notification(PHONE, "a", data={"tag": "garage"}),
            recorded_notification(PHONE, "b", data={"tag": "bins"}),
            recorded_notification(PHONE, "c"),
        ]

        assert [n["message"] for n in ha_client.get_notifications(tag="garage")] == ["a"]

    def test_filters_by_target_and_tag_together(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [recorded_notification(PHONE, "a", data={"tag": "x"}), recorded_notification(GROUP, "b", data={"tag": "x"})]

        assert [n["message"] for n in ha_client.get_notifications(target=GROUP, tag="x")] == ["b"]

    def test_raises_when_the_command_fails(self, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/notify/get", lambda _command: (_ for _ in ()).throw(FakeCommandError("boom")))

        with pytest.raises(HomeAssistantClientError, match="boom"):
            ha_client.get_notifications()


class TestAssertNotificationSent:
    def test_passes_when_a_notification_to_the_target_was_sent(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE))

        ha_client.assert_notification_sent(PHONE)

    def test_fails_when_nothing_was_sent_to_the_target(self, component: FakeComponent, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(GROUP))

        with pytest.raises(AssertionError, match=PHONE):
            ha_client.assert_notification_sent(PHONE, timeout=2)

    def test_targets_match_literally(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification("notify.mobile_app_test_2"))

        with pytest.raises(AssertionError):
            ha_client.assert_notification_sent(PHONE, timeout=0)

    def test_checks_only_the_params_it_is_given(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open", "Garage", {"tag": "garage"}))

        ha_client.assert_notification_sent(PHONE, message="Door open")
        ha_client.assert_notification_sent(PHONE, title="Garage")
        ha_client.assert_notification_sent(PHONE, message="Door open", title="Garage", data={"tag": "garage"})

    @pytest.mark.parametrize("params", [{"message": "other"}, {"title": "other"}, {"data": {"tag": "other"}}])
    def test_fails_when_a_given_param_differs(self, component: FakeComponent, ha_client: HomeAssistant, params: dict[str, Any]) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open", "Garage", {"tag": "garage"}))

        with pytest.raises(AssertionError):
            ha_client.assert_notification_sent(PHONE, timeout=0, **params)

    def test_data_is_a_recursive_subset_match(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, data={"tag": "garage", "push": {"sound": "alarm", "level": 2}, "ttl": 0}))

        ha_client.assert_notification_sent(PHONE, data={"push": {"sound": "alarm"}})

    def test_data_lists_are_compared_exactly(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        actions = [{"action": "CLOSE", "title": "Close"}, {"action": "IGNORE", "title": "Ignore"}]
        component.notifications.append(recorded_notification(PHONE, data={"actions": actions}))

        ha_client.assert_notification_sent(PHONE, data={"actions": actions})
        with pytest.raises(AssertionError):
            ha_client.assert_notification_sent(PHONE, timeout=0, data={"actions": actions[:1]})
        with pytest.raises(AssertionError):
            ha_client.assert_notification_sent(PHONE, timeout=0, data={"actions": [{"action": "CLOSE"}]})

    def test_a_notification_without_data_does_not_match_expected_data(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, data=None))

        with pytest.raises(AssertionError):
            ha_client.assert_notification_sent(PHONE, timeout=0, data={"tag": "x"})

    def test_passes_when_any_notification_since_the_test_began_matches(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [recorded_notification(PHONE, "first"), recorded_notification(PHONE, "second")]

        ha_client.assert_notification_sent(PHONE, message="first")

    def test_passes_for_a_notification_sent_within_the_timeout(self, component: FakeComponent, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        def send_on_second_poll(_command: dict[str, Any]) -> dict[str, Any]:
            if len(fake_clock.sleeps) >= 2:
                component.notifications.append(recorded_notification(PHONE, "late"))
            return {"notifications": list(component.notifications)}

        component.server.on("ha_test_harness/notify/get", send_on_second_poll)

        ha_client.assert_notification_sent(PHONE, message="late", timeout=5)

        assert fake_clock.sleeps == [1, 1]

    def test_fails_when_the_notification_arrives_after_the_timeout(self, component: FakeComponent, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        def send_late(_command: dict[str, Any]) -> dict[str, Any]:
            if len(fake_clock.sleeps) >= 4:
                component.notifications.append(recorded_notification(PHONE))
            return {"notifications": list(component.notifications)}

        component.server.on("ha_test_harness/notify/get", send_late)

        with pytest.raises(AssertionError, match="within 2s"):
            ha_client.assert_notification_sent(PHONE, timeout=2)

    def test_the_failure_lists_every_recorded_notification(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [recorded_notification(GROUP, "Dinner", "Food", {"tag": "dinner"}), recorded_notification("notify.alice", "Dinner")]

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_notification_sent(PHONE, message="Hi", timeout=0)

        text = str(failure.value)
        assert PHONE in text
        assert "message='Hi'" in text
        assert "recorded 2 notifications" in text
        assert GROUP in text
        assert "notify.alice" in text
        assert "'Dinner'" in text
        assert "dinner" in text

    def test_the_failure_says_when_nothing_was_recorded(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        with pytest.raises(AssertionError, match="No notifications were recorded"):
            ha_client.assert_notification_sent(PHONE, timeout=0)


class TestAssertNotificationCleared:
    def test_passes_for_a_clear_with_the_tag(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "clear_notification", data={"tag": "garage"}))

        ha_client.assert_notification_cleared(PHONE, "garage")

    def test_fails_for_a_clear_with_another_tag(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "clear_notification", data={"tag": "bins"}))

        with pytest.raises(AssertionError):
            ha_client.assert_notification_cleared(PHONE, "garage", timeout=0)

    def test_fails_for_a_notification_with_the_tag_that_is_not_a_clear(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open", data={"tag": "garage"}))

        with pytest.raises(AssertionError):
            ha_client.assert_notification_cleared(PHONE, "garage", timeout=0)

    def test_fails_for_a_clear_sent_to_another_target(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(GROUP, "clear_notification", data={"tag": "garage"}))

        with pytest.raises(AssertionError):
            ha_client.assert_notification_cleared(PHONE, "garage", timeout=0)

    def test_passes_for_a_clear_sent_within_the_timeout(self, component: FakeComponent, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        def send_on_second_poll(_command: dict[str, Any]) -> dict[str, Any]:
            if fake_clock.sleeps:
                component.notifications.append(recorded_notification(PHONE, "clear_notification", data={"tag": "garage"}))
            return {"notifications": list(component.notifications)}

        component.server.on("ha_test_harness/notify/get", send_on_second_poll)

        ha_client.assert_notification_cleared(PHONE, "garage")

    def test_the_failure_lists_every_recorded_notification(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open", data={"tag": "garage"}))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_notification_cleared(PHONE, "garage", timeout=0)

        assert "clear_notification" in str(failure.value)
        assert "Door open" in str(failure.value)


class TestAssertNotificationNotSent:
    def test_passes_when_nothing_matches(self, component: FakeComponent, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(GROUP))

        ha_client.assert_notification_not_sent(PHONE)

        assert fake_clock.sleeps == []

    def test_fails_when_a_notification_matches(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open", data={"tag": "garage"}))

        with pytest.raises(AssertionError, match="was sent"):
            ha_client.assert_notification_not_sent(PHONE, message="Door open", data={"tag": "garage"})

    def test_passes_when_the_target_matches_but_a_given_param_does_not(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE, "Door open"))

        ha_client.assert_notification_not_sent(PHONE, message="Door closed")

    def test_the_failure_lists_every_recorded_notification(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications += [recorded_notification(PHONE, "Door open"), recorded_notification(GROUP, "Dinner")]

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_notification_not_sent(PHONE)

        assert "recorded 2 notifications" in str(failure.value)
        assert GROUP in str(failure.value)


class TestGivenANotifyAction:
    def test_declares_the_stub_in_home_assistant(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        ha_client.given_a_notify_action(PHONE)

        assert component.stubs == {PHONE}

    def test_raises_for_an_action_outside_the_notify_domain_without_asking_home_assistant(self, component: FakeComponent, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"light\.turn_on"):
            ha_client.given_a_notify_action("light.turn_on")

        assert fake_websocket.commands == []

    @pytest.mark.parametrize("action", ["notify", "notify.", "mobile_app_test"])
    def test_raises_for_a_malformed_action(self, component: FakeComponent, ha_client: HomeAssistant, action: str) -> None:
        with pytest.raises(ValueError, match="notify"):
            ha_client.given_a_notify_action(action)

    def test_raises_for_an_action_that_already_exists(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"notify\.persistent_notification"):
            ha_client.given_a_notify_action("notify.persistent_notification")

        assert component.stubs == set()


class TestRollback:
    def test_discards_the_recorded_notifications(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        component.notifications.append(recorded_notification(PHONE))

        ha_client.clean_up_notifications()

        assert component.notifications == []
        assert ha_client.get_notifications() == []

    def test_removes_the_notify_stubs_the_test_declared(self, component: FakeComponent, ha_client: HomeAssistant) -> None:
        ha_client.given_a_notify_action(PHONE)
        ha_client.given_a_notify_action(GROUP)

        ha_client.clean_up_notifications()

        assert component.stubs == set()

    def test_forgets_the_stubs_once_removed(self, component: FakeComponent, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_a_notify_action(PHONE)
        ha_client.clean_up_notifications()
        fake_websocket.commands.clear()

        ha_client.clean_up_notifications()

        assert fake_websocket.commands_of("ha_test_harness/notify/stub_remove") == []

    def test_still_discards_the_notifications_when_a_stub_cannot_be_removed(self, component: FakeComponent, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        ha_client.given_a_notify_action(PHONE)
        component.notifications.append(recorded_notification(PHONE))
        fake_websocket.on("ha_test_harness/notify/stub_remove", lambda _command: (_ for _ in ()).throw(FakeCommandError("stuck")))

        with pytest.raises(HomeAssistantClientError, match="stuck"):
            ha_client.clean_up_notifications()

        assert component.notifications == []
