"""Matching and reporting for the notifications the test harness records.

A notification is a dict with ``action`` (the notification target, e.g. ``notify.the_grown_ups``),
``message``, ``title``, ``data`` and ``time``. These helpers hold the pure logic behind
``HomeAssistant.assert_notification_sent()`` and its relatives, so the client only does I/O.
"""

from typing import Any

CLEAR_MESSAGE = "clear_notification"


def data_is_subset(expected: Any, actual: Any) -> bool:
    """Return whether ``actual`` contains ``expected``.

    Dicts are compared as a recursive subset: every key in ``expected`` must be in ``actual`` with a
    matching value, and extra keys in ``actual`` are ignored. Lists and every other value are compared exactly.
    """
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(key in actual and data_is_subset(value, actual[key]) for key, value in expected.items())
    return bool(expected == actual)


def matches(notification: dict[str, Any], target: str, message: str | None = None, title: str | None = None, data: dict[str, Any] | None = None) -> bool:
    """Return whether ``notification`` was sent to ``target`` and carries every param that is given (not None)."""
    if notification["action"] != target:
        return False
    if message is not None and notification["message"] != message:
        return False
    if title is not None and notification["title"] != title:
        return False
    return data is None or data_is_subset(data, notification["data"])


def tag_of(notification: dict[str, Any]) -> Any:
    """Return the notification's ``data.tag``, or None when it has none."""
    data = notification["data"]
    return data.get("tag") if isinstance(data, dict) else None


def describe_query(target: str, message: str | None, title: str | None, data: dict[str, Any] | None) -> str:
    """Describe what an assert looked for, listing only the params it was given."""
    given = [f"{name}={value!r}" for name, value in (("message", message), ("title", title), ("data", data)) if value is not None]
    return f"{target}" + (f" with {', '.join(given)}" if given else "")


def describe_recorded(notifications: list[dict[str, Any]]) -> str:
    """List every recorded notification, one per line, for a failing assert's message."""
    if not notifications:
        return "No notifications were recorded in this test."
    noun = "notification" if len(notifications) == 1 else "notifications"
    lines = [f"The test recorded {len(notifications)} {noun}:"]
    for index, notification in enumerate(notifications, start=1):
        lines.append(f"  {index}. {notification['time']:%H:%M:%S} {notification['action']} message={notification['message']!r} title={notification['title']!r} data={notification['data']!r}")
    return "\n".join(lines)
