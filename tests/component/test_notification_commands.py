"""Recording of notify calls, notify stubs, and the notification WebSocket commands."""

from typing import Any

import pytest
from homeassistant.exceptions import ServiceNotFound
from homeassistant.setup import async_setup_component

from .conftest import INITIAL_FAKE_TIME, ComponentHarness


def call_notify(component: ComponentHarness, service: str, **data: Any) -> None:
    component.run(component.hass.services.async_call("notify", service, data, blocking=True))


def add_stub(component: ComponentHarness, action: str) -> dict[str, Any]:
    return component.command("ha_test_harness/notify/stub_add", action=action)


def recorded(component: ComponentHarness) -> list[dict[str, Any]]:
    reply = component.command("ha_test_harness/notify/get")
    assert reply["success"] is True
    notifications: list[dict[str, Any]] = reply["result"]["notifications"]
    return notifications


class TestRecording:
    def test_records_a_call_to_a_stub_with_its_raw_params(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.mobile_app_test")

        call_notify(component, "mobile_app_test", message="Door open", title="Garage", data={"tag": "garage", "actions": [{"action": "CLOSE"}]})

        assert recorded(component) == [
            {
                "action": "notify.mobile_app_test",
                "message": "Door open",
                "title": "Garage",
                "data": {"tag": "garage", "actions": [{"action": "CLOSE"}]},
                "time": INITIAL_FAKE_TIME.isoformat(),
            }
        ]

    def test_a_param_the_caller_left_out_is_recorded_as_none(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.mobile_app_test")

        call_notify(component, "mobile_app_test", message="Hi")

        [notification] = recorded(component)
        assert notification["title"] is None
        assert notification["data"] is None

    def test_records_calls_in_order(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.one")
        add_stub(component, "notify.two")

        call_notify(component, "one", message="first")
        call_notify(component, "two", message="second")
        call_notify(component, "one", message="third")

        assert [(n["action"], n["message"]) for n in recorded(component)] == [("notify.one", "first"), ("notify.two", "second"), ("notify.one", "third")]

    def test_the_time_follows_the_fake_clock(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.one")
        component.command("ha_test_harness/time/advance", seconds=3600)

        call_notify(component, "one", message="later")

        [notification] = recorded(component)
        assert notification["time"] == "2026-01-01T13:00:00+00:00"

    def test_records_a_persistent_notification(self, component: ComponentHarness) -> None:
        component.run(_load_notify(component))
        component.run(component.hass.services.async_call("notify", "persistent_notification", {"message": "Check the boiler"}, blocking=True))

        assert [(n["action"], n["message"]) for n in recorded(component)] == [("notify.persistent_notification", "Check the boiler")]

    def test_ignores_calls_outside_the_notify_domain(self, component: ComponentHarness) -> None:
        component.hass.services.async_register("other", "ping", lambda call: None)

        component.run(component.hass.services.async_call("other", "ping", {"message": "hi"}, blocking=True))

        assert recorded(component) == []

    def test_records_a_clear_like_any_other_notification(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.mobile_app_test")

        call_notify(component, "mobile_app_test", message="clear_notification", data={"tag": "garage"})

        [notification] = recorded(component)
        assert notification["message"] == "clear_notification"
        assert notification["data"] == {"tag": "garage"}


class TestGroups:
    def test_a_group_and_its_stubbed_members_are_separate_notifications(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.alice")
        add_stub(component, "notify.bob")
        component.run(_load_group(component, "the_grown_ups", ["alice", "bob"]))

        call_notify(component, "the_grown_ups", message="Dinner")
        component.settle()

        assert [n["action"] for n in recorded(component)] == ["notify.the_grown_ups", "notify.alice", "notify.bob"]

    def test_a_missing_member_is_dropped_silently(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.alice")
        component.run(_load_group(component, "the_grown_ups", ["alice", "bob"]))

        call_notify(component, "the_grown_ups", message="Dinner")
        component.settle()

        assert [n["action"] for n in recorded(component)] == ["notify.the_grown_ups", "notify.alice"]


async def _load_notify(component: ComponentHarness) -> None:
    assert await async_setup_component(component.hass, "persistent_notification", {})
    assert await async_setup_component(component.hass, "notify", {})
    await component.hass.async_block_till_done()


async def _load_group(component: ComponentHarness, name: str, members: list[str]) -> None:
    assert await async_setup_component(component.hass, "notify", {"notify": [{"platform": "group", "name": name, "services": [{"service": m} for m in members]}]})
    await component.hass.async_block_till_done()


class TestNotifyStubs:
    def test_a_stub_accepts_calls(self, component: ComponentHarness) -> None:
        reply = add_stub(component, "notify.mobile_app_test")

        assert reply["success"] is True
        call_notify(component, "mobile_app_test", message="hi")

    def test_a_call_to_a_missing_action_still_fails(self, component: ComponentHarness) -> None:
        with pytest.raises(ServiceNotFound):
            call_notify(component, "mobile_app_missing", message="hi")

        assert recorded(component) == []

    def test_rejects_an_action_outside_the_notify_domain(self, component: ComponentHarness) -> None:
        reply = add_stub(component, "light.turn_on")

        assert reply["success"] is False
        assert reply["error"]["code"] == "invalid_action"
        assert "light.turn_on" in reply["error"]["message"]

    def test_rejects_an_action_that_already_exists(self, component: ComponentHarness) -> None:
        component.run(_load_notify(component))
        reply = add_stub(component, "notify.persistent_notification")

        assert reply["success"] is False
        assert reply["error"]["code"] == "action_exists"
        assert "notify.persistent_notification" in reply["error"]["message"]

    def test_rejects_a_stub_that_was_already_declared(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.mobile_app_test")

        reply = add_stub(component, "notify.mobile_app_test")

        assert reply["success"] is False
        assert reply["error"]["code"] == "action_exists"

    def test_removing_a_stub_makes_the_action_missing_again(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.mobile_app_test")

        reply = component.command("ha_test_harness/notify/stub_remove", action="notify.mobile_app_test")

        assert reply["success"] is True
        with pytest.raises(ServiceNotFound):
            call_notify(component, "mobile_app_test", message="hi")

    def test_removing_an_action_that_is_not_a_stub_leaves_it_alone(self, component: ComponentHarness) -> None:
        component.run(_load_notify(component))
        reply = component.command("ha_test_harness/notify/stub_remove", action="notify.persistent_notification")

        assert reply["success"] is True
        assert component.hass.services.has_service("notify", "persistent_notification")


class TestReset:
    def test_discards_the_recorded_notifications(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.one")
        call_notify(component, "one", message="hi")

        assert component.command("ha_test_harness/notify/reset")["success"] is True

        assert recorded(component) == []

    def test_dismisses_persistent_notifications(self, component: ComponentHarness) -> None:
        component.run(_load_notify(component))
        component.run(component.hass.services.async_call("notify", "persistent_notification", {"message": "hi"}, blocking=True))
        component.settle()
        assert len(_persistent(component)) == 1

        component.command("ha_test_harness/notify/reset")
        component.settle()

        assert _persistent(component) == []

    def test_does_not_record_its_own_dismissal(self, component: ComponentHarness) -> None:
        component.command("ha_test_harness/notify/reset")
        component.settle()

        assert recorded(component) == []

    def test_keeps_the_stubs(self, component: ComponentHarness) -> None:
        add_stub(component, "notify.one")

        component.command("ha_test_harness/notify/reset")

        call_notify(component, "one", message="hi")
        assert len(recorded(component)) == 1


def _persistent(component: ComponentHarness) -> Any:
    reply = component.command("persistent_notification/get")
    assert reply["success"] is True
    return reply["result"]
