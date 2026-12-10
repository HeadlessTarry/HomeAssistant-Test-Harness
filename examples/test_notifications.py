"""Examples of asserting on the notifications an automation sends.

Mobile app notify actions do not exist in the test environment, so a test declares each one it needs
with ``given_a_notify_action()``. Every call to a ``notify`` action is then recorded, and the
``assert_notification_*`` methods and ``get_notifications()`` read the record.
"""

from datetime import timedelta

import pytest

from ha_integration_test_harness import HomeAssistant, TimeMachine

ALICE = "notify.mobile_app_alice"
BOB = "notify.mobile_app_bob"
GROUP = "notify.example_household"


def run_script(home_assistant: HomeAssistant, script: str) -> None:
    home_assistant.call_action("script", script)


class TestNotificationsToAMobileApp:
    def test_asserts_the_params_of_a_notification(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)

        run_script(home_assistant, "example_notification_send")

        home_assistant.assert_notification_sent(
            ALICE,
            message="The garage door is open",
            title="Garage",
            data={"tag": "garage_door", "actions": [{"action": "CLOSE_GARAGE", "title": "Close it"}]},
        )

    def test_checks_only_the_params_it_is_given(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)

        run_script(home_assistant, "example_notification_send")

        home_assistant.assert_notification_sent(ALICE, data={"tag": "garage_door"})
        home_assistant.assert_notification_not_sent(ALICE, message="The garage door is closed")

    def test_reads_the_recorded_notifications_for_custom_assertions(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)

        run_script(home_assistant, "example_notification_send")
        home_assistant.assert_notification_sent(ALICE)

        [notification] = home_assistant.get_notifications(target=ALICE, tag="garage_door")
        assert notification["title"] == "Garage"
        assert notification["data"]["actions"][0]["action"] == "CLOSE_GARAGE"

    def test_asserts_that_a_notification_was_cleared(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)

        run_script(home_assistant, "example_notification_clear")

        home_assistant.assert_notification_cleared(ALICE, "garage_door")

    def test_a_failed_assert_lists_what_was_recorded(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)
        run_script(home_assistant, "example_notification_send")
        home_assistant.assert_notification_sent(ALICE)

        with pytest.raises(AssertionError, match="The garage door is open"):
            home_assistant.assert_notification_sent(ALICE, message="Something else", timeout=1)

    def test_the_time_of_a_notification_follows_the_time_machine(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        home_assistant.given_a_notify_action(ALICE)
        time_machine.fast_forward(timedelta(hours=2))

        run_script(home_assistant, "example_notification_send")
        home_assistant.assert_notification_sent(ALICE)

        [notification] = home_assistant.get_notifications(target=ALICE)
        assert abs(notification["time"] - time_machine.get_current_local_time()) < timedelta(minutes=1)


class TestNotificationsToAGroup:
    def test_a_group_and_its_members_are_separate_notifications(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)
        home_assistant.given_a_notify_action(BOB)

        run_script(home_assistant, "example_notification_group")

        home_assistant.assert_notification_sent(BOB, message="Dinner is ready")
        assert [n["action"] for n in home_assistant.get_notifications()] == [GROUP, ALICE, BOB]

    def test_a_member_without_a_stub_is_dropped_silently(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)

        run_script(home_assistant, "example_notification_group")

        home_assistant.assert_notification_sent(GROUP)
        home_assistant.assert_notification_sent(ALICE)
        home_assistant.assert_notification_not_sent(BOB)


class TestPersistentNotifications:
    def test_a_persistent_notification_is_recorded(self, home_assistant: HomeAssistant) -> None:
        run_script(home_assistant, "example_notification_persistent")

        home_assistant.assert_notification_sent("notify.persistent_notification", title="Boiler", message="Check the boiler pressure")


class TestNotifyStubs:
    def test_rejects_an_action_outside_the_notify_domain(self, home_assistant: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"light\.turn_on"):
            home_assistant.given_a_notify_action("light.turn_on")

    def test_rejects_an_action_that_already_exists(self, home_assistant: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"notify\.persistent_notification"):
            home_assistant.given_a_notify_action("notify.persistent_notification")

        with pytest.raises(ValueError, match=GROUP):
            home_assistant.given_a_notify_action(GROUP)


class TestRollback:
    """The two tests run in order: the second sees nothing of the first."""

    def test_first_sends_a_notification_and_declares_a_stub(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_a_notify_action(ALICE)
        run_script(home_assistant, "example_notification_send")
        run_script(home_assistant, "example_notification_persistent")
        home_assistant.assert_notification_sent(ALICE)
        home_assistant.assert_notification_sent("notify.persistent_notification")

    def test_second_starts_clean(self, home_assistant: HomeAssistant) -> None:
        assert home_assistant.get_notifications() == []
        notifications = home_assistant._ws_send_receive({"id": 1, "type": "persistent_notification/get"})
        assert notifications["result"] == []
        # The stub is gone, so the stub can be declared again
        home_assistant.given_a_notify_action(ALICE)
