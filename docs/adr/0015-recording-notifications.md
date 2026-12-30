# 🔔 Recording notifications

> **Status:** Active
> **Issue:** [#224 — Add a public API to assert the notifications (and clears) an automation sent](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/224)
> **Date:** 2026-12

## 🧭 Context

Downstream projects could not assert which notifications their automations sent.
Mobile app `notify` actions (`notify.mobile_app_<device>`) do not exist in the integration test environment.
A direct call to one raises `ServiceNotFound` and aborts the script.
A notify group whose members are missing drops those calls silently.
Consumers worked around this through the private `_ws_send_receive`: they read persistent notifications, or parsed automation traces.

## ✅ Decision

- **Record by listening to `call_service`.** The custom component listens to Home Assistant's `call_service` event and keeps every `notify` call in an in-memory buffer. A new WebSocket command serves the buffer to the client.
  - Rejected: recording inside stub handlers. That only sees stubbed targets, and misses groups and `notify.persistent_notification`.
  - Rejected: wrapping `ServiceRegistry.async_call`. It is a private monkeypatch, and the event already carries what we need.
- **Declare notify stubs per test, not per session.** `given_a_notify_action(action)` keeps the setup next to the test that relies on it, and test rollback removes the stub. It raises when the action is not in the `notify` domain or already exists, so a real handler is never hidden.
- **Make the public API notify only.** `get_notifications`, `assert_notification_sent`, `assert_notification_cleared` and `assert_notification_not_sent`. The buffer could hold any domain, but the stubs and the API cover the `notify` domain alone.
- **Match targets literally.** A group call and the calls it passes on to its members are separate notifications. Nothing is expanded.
- **Assertions look back over the whole test.** Positive asserts pass on any matching notification since the test began, and poll until a timeout. `assert_notification_not_sent` checks only what has been recorded when it runs. All three match a subset of the params.

## 🧱 Platforms and limitations

- **Platform:** the harness's Home Assistant containers only, through the `ha_test_harness` custom component. Nothing is recorded for a Home Assistant the harness did not start.
- **Domain:** `notify` only. Actions in other domains are neither recorded nor stubbed.
- **Storage:** the buffer lives in memory inside Home Assistant, is not capped, and is emptied by test rollback.
- **Params:** recorded params are the raw input, so a call that fails schema validation is still recorded.
- **Stubs:** a stub accepts every notification and returns nothing. It cannot simulate a delivery failure.

## 📌 Consequences

- Tests assert the target, `title`, `message` and `data` of every notification, including clears, through a public API.
- The recorded params are the raw input from before schema validation: what the automation sent, not what the handler received.
- A call to a missing target that has no notify stub still fails loudly. A notify group's missing member is still silent: that is Home Assistant behaviour, and the docs warn about it.
- With notify stubs in place, one send to a group records one notification for the group plus one for each member. Tests filter by `target` when they count.
- A failed assert lists every notification recorded in the test, in the spirit of [ADR 0008](0008-failed-assertion-diagnostics.md). Times come from Home Assistant's clock, so they follow the time machine.
