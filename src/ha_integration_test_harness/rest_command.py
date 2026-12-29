"""REST command stub responses, and reporting for the REST command calls the test harness records.

A REST command call is a dict with ``action``, ``method``, ``url``, ``headers``, ``body`` and ``time``.
The custom component decides whether a request matches; these helpers hold the client's pure logic.
Messages built here name headers and never show their values.
"""

from dataclasses import dataclass
from typing import Any, Literal

_ERRORS = ("timeout", "connection")


def check_header_values(headers: dict[str, str] | None) -> None:
    """Refuse a value that is not a string here, because Home Assistant's own refusal would show it."""
    for name, value in (headers or {}).items():
        if not isinstance(value, str):
            raise TypeError(f"Header {name!r} must have a string value")


class _Unset:
    """Mark ``content`` as not given, because ``None`` is a JSON value a response can carry."""


_UNSET = _Unset()


@dataclass(frozen=True)
class RestCommandResponse:
    """One response of a REST command stub: either a ``status``, ``content`` and ``headers``, or an ``error``.

    Attributes:
        content: A dict, list or other JSON value arrives in the automation as parsed JSON; a string
            arrives as text. Defaults to ``""``.
        status: The HTTP status. Defaults to 200. A non-200 status is a normal response, not an error.
        headers: Response headers.
        error: ``"timeout"`` or ``"connection"``: the request fails, and Home Assistant raises its own
            ``rest_command`` error. Cannot be combined with the other attributes.

    Raises:
        ValueError: If ``error`` is combined with anything else, or is unknown.
    """

    content: Any = _UNSET
    status: int | None = None
    headers: dict[str, str] | None = None
    error: Literal["timeout", "connection"] | None = None

    def __post_init__(self) -> None:
        check_header_values(self.headers)
        if self.error is not None:
            if self.error not in _ERRORS:
                raise ValueError(f"Unknown error {self.error!r}; use one of {', '.join(map(repr, _ERRORS))}")
            if self.content is not _UNSET or self.status is not None or self.headers is not None:
                raise ValueError("error cannot be combined with content, status or headers")
        # Frozen, so the defaults are filled in the way dataclasses itself assigns fields.
        if self.content is _UNSET:
            object.__setattr__(self, "content", "")
        if self.status is None:
            object.__setattr__(self, "status", 200)

    def to_wire(self) -> dict[str, Any]:
        """Return the response as the stub WebSocket command takes it."""
        if self.error is not None:
            return {"error": self.error}
        wire = {"status": self.status, "content": self.content}
        if self.headers is not None:
            wire["headers"] = self.headers
        return wire


def conditions_to_wire(url: str | None, headers: dict[str, str] | None, body: dict[str, Any] | str | None) -> dict[str, Any]:
    """Return the conditions that are given, as the stub and get WebSocket commands take them."""
    check_header_values(headers)
    return {name: value for name, value in (("url", url), ("headers", headers), ("body", body)) if value is not None}


def describe_query(action: str, url: str | None, headers: dict[str, str] | None, body: dict[str, Any] | str | None) -> str:
    """Describe what an assert looked for, listing only the params it was given."""
    given = []
    if url is not None:
        given.append(f"url={url!r}")
    if headers is not None:
        given.append(f"headers={list(headers)}")
    if body is not None:
        given.append(f"body={body!r}")
    return action + (f" with {', '.join(given)}" if given else "")


def describe_recorded(calls: list[dict[str, Any]]) -> str:
    """List every recorded call, one per line, for a failing assert's message."""
    if not calls:
        return "No REST command calls were recorded in this test."
    noun = "REST command call" if len(calls) == 1 else "REST command calls"
    lines = [f"The test recorded {len(calls)} {noun}:"]
    for index, call in enumerate(calls, start=1):
        lines.append(f"  {index}. {call['time']:%H:%M:%S} {call['action']} {call['method']} {call['url']} headers={list(call['headers'])} body={call['body']!r}")
    return "\n".join(lines)
