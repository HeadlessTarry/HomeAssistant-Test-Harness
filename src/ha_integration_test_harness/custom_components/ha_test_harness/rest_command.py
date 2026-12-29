"""REST command stubs and the record of every REST command call.

The real ``rest_command`` handler runs, against a fake HTTP exchange (ADR 0018). Each ``rest_command``
action is registered again with a thin wrapper that sets a ``ContextVar`` and calls the original handler.
The shared HTTP sessions ``rest_command`` uses have their ``_request`` method replaced: while the variable
is set, a request is recorded and then answered from a matching stub, or sent on when the action has no
stubs. Every other request on those sessions is sent on untouched.

The wrapper is applied whenever a ``rest_command`` action is registered, so it survives
``rest_command.reload``.

Error messages and logs written here name headers and never show their values.

WebSocket commands exposed:
  ha_test_harness/rest_command/stub   - Declare a REST command stub for one action.
  ha_test_harness/rest_command/get    - Return the calls recorded since the last reset, and whether one matches a query.
  ha_test_harness/rest_command/reset  - Remove every stub and discard the recorded calls.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, cast

import aiohttp
import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.const import EVENT_SERVICE_REGISTERED, SERVICE_RELOAD
from homeassistant.core import Event, HomeAssistant, ServiceCall, ServiceResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util
from homeassistant.util.ssl import SSLCipherList
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

DOMAIN = "ha_test_harness"
REST_COMMAND = "rest_command"

_LOGGER = logging.getLogger(__name__)

# The action whose handler is running in this task, so only its requests are recorded and stubbed.
_ACTION: ContextVar[str | None] = ContextVar("ha_test_harness_rest_command", default=None)
_WRAPPER_MARK = "_ha_test_harness_wrapper"


@dataclass
class Conditions:
    """What a request must look like. Every condition that is given (not None) has to hold."""

    url: str | None = None
    headers: dict[str, str] | None = None
    body: dict[str, Any] | str | None = None

    def mismatches(self, request: dict[str, Any]) -> list[str]:
        """Return why ``request`` does not match, naming headers only; empty when it matches."""
        reasons = []
        # A request holds the URL as it is sent, percent-encoded, which can differ from how the command rendered it.
        if self.url is not None and request["url"] not in (self.url, str(URL(self.url))):
            reasons.append("the URL differs")
        if self.headers is not None:
            actual = CIMultiDict(request["headers"])
            reasons += [f"header {name!r} {'differs' if name in actual else 'is missing'}" for name, value in self.headers.items() if actual.get(name) != value]
        if self.body is not None and not _body_matches(self.body, request["body"]):
            reasons.append("the body differs")
        return reasons

    def key(self) -> str:
        """Identify these conditions, so declaring them again replaces the earlier stub."""
        headers = None if self.headers is None else {name.lower(): value for name, value in self.headers.items()}
        return json.dumps([self.url, headers, self.body], sort_keys=True)

    def __str__(self) -> str:
        given = []
        if self.url is not None:
            given.append(f"when_url={self.url!r}")
        if self.headers is not None:
            given.append(f"when_headers={list(self.headers)}")
        if self.body is not None:
            given.append(f"when_body={self.body!r}")
        return ", ".join(given) or "no conditions"


@dataclass
class Stub:
    """The responses for requests that meet ``conditions``, used in order with the last one repeating."""

    conditions: Conditions
    responses: list[dict[str, Any]]
    used: int = 0

    def next_response(self) -> dict[str, Any]:
        response = self.responses[min(self.used, len(self.responses) - 1)]
        self.used += 1
        return response


@dataclass
class RestCommandState:
    """Each action's stubs, oldest first, and every call recorded since the last reset."""

    stubs: dict[str, list[Stub]] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)


def _subset(expected: Any, actual: Any) -> bool:
    """Return whether ``actual`` contains ``expected``: dicts recursively, everything else exactly."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and _subset(value, actual[key]) for key, value in expected.items())
    return bool(expected == actual)


def _body_matches(expected: dict[str, Any] | str, body: str | None) -> bool:
    if isinstance(expected, str):
        return body == expected
    if body is None:
        return False
    try:
        return _subset(expected, json.loads(body))
    except ValueError:
        return False


class _FakeContent:
    def __init__(self, body: bytes) -> None:
        self._body = body

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        for start in range(0, len(self._body), size):
            yield self._body[start : start + size]


class _FakeResponse:
    """The parts of ``aiohttp.ClientResponse`` that the ``rest_command`` handler reads."""

    def __init__(self, url: str, response: dict[str, Any]) -> None:
        content = response["content"]
        is_text = isinstance(content, str)
        self._text = content if is_text else json.dumps(content)
        self.url = url
        self.status: int = response["status"]
        self.content_type = "text/plain" if is_text else "application/json"
        headers = CIMultiDict(response["headers"])
        headers.setdefault("Content-Type", self.content_type)
        self.headers = CIMultiDictProxy(headers)
        self.content = _FakeContent(self._text.encode())

    async def text(self) -> str:
        return self._text

    async def json(self) -> Any:
        return json.loads(self._text)

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *_: object) -> None:
        """Nothing to release: there is no connection."""


def _answer(state: RestCommandState, action: str, request: dict[str, Any]) -> _FakeResponse | None:
    """Return the stubbed response to ``request``, or None when the action has no stubs.

    Raises:
        HomeAssistantError: If the action has stubs and none matches.
        TimeoutError: If the stubbed response is the ``timeout`` error.
        aiohttp.ClientConnectionError: If the stubbed response is the ``connection`` error.
    """
    stubs = state.stubs.get(action)
    if not stubs:
        return None
    tried = []
    for stub in reversed(stubs):
        reasons = stub.conditions.mismatches(request)
        if not reasons:
            response = stub.next_response()
            if response.get("error") == "timeout":
                raise TimeoutError
            if response.get("error") == "connection":
                raise aiohttp.ClientConnectionError("Connection failed, as the REST command stub says")
            return _FakeResponse(request["url"], response)
        tried.append(f"  - {stub.conditions}: {', '.join(reasons)}")
    message = "\n".join(
        [
            f"No REST command stub for {action} matches the request.",
            f"Request: {request['method']} {request['url']} headers={list(request['headers'])} body={request['body']!r}",
            "Conditions tried, most recently declared first:",
            *tried,
        ]
    )
    _LOGGER.error("[ha_test_harness] %s", message)
    raise HomeAssistantError(message)


def _patch_session(hass: HomeAssistant, session: aiohttp.ClientSession) -> None:
    """Replace ``session._request``, once, to record and stub the requests of ``rest_command`` actions."""
    original: Callable[..., Awaitable[Any]] = session._request
    if getattr(original, _WRAPPER_MARK, False):
        return

    async def request(method: str, str_or_url: Any, **kwargs: Any) -> Any:
        action = _ACTION.get()
        if action is not None:
            state: RestCommandState = hass.data[DOMAIN][REST_COMMAND]
            data = kwargs.get("data")
            made = {
                "action": action,
                "method": method,
                "url": str(str_or_url),
                "headers": dict(kwargs.get("headers") or {}),
                "body": None if data is None else data.decode(),
                "time": dt_util.utcnow().isoformat(),
            }
            state.calls.append(made)
            response = _answer(state, action, made)
            if response is not None:
                return response
        return await original(method, str_or_url, **kwargs)

    setattr(request, _WRAPPER_MARK, True)
    session._request = request  # type: ignore[method-assign]


@callback
def _wrap_action(hass: HomeAssistant, name: str) -> None:
    """Register ``rest_command.<name>`` again, with a handler that says which action is running."""
    service = hass.services.async_services_for_domain(REST_COMMAND).get(name)
    if service is None or name == SERVICE_RELOAD:
        return
    original = cast("Callable[[ServiceCall], Awaitable[ServiceResponse]]", service.job.target)
    if getattr(original, _WRAPPER_MARK, False):
        return

    # ``rest_command`` picks one of these four shared sessions from verify_ssl and insecure_cipher.
    for verify_ssl in (True, False):
        for cipher in (SSLCipherList.PYTHON_DEFAULT, SSLCipherList.INSECURE):
            _patch_session(hass, async_get_clientsession(hass, verify_ssl, ssl_cipher=cipher))

    async def handler(call: ServiceCall) -> ServiceResponse:
        token = _ACTION.set(f"{REST_COMMAND}.{name}")
        try:
            return await original(call)
        finally:
            _ACTION.reset(token)

    setattr(handler, _WRAPPER_MARK, True)
    hass.services.async_register(REST_COMMAND, name, handler, schema=service.schema, supports_response=service.supports_response)


@callback
def async_setup_rest_command(hass: HomeAssistant) -> None:
    """Wrap every ``rest_command`` action, now and as it is registered, and register the WebSocket commands."""
    hass.data[DOMAIN][REST_COMMAND] = RestCommandState()

    @callback
    def registered(event: Event[Any]) -> None:
        if event.data["domain"] == REST_COMMAND:
            _wrap_action(hass, event.data["service"])

    hass.bus.async_listen(EVENT_SERVICE_REGISTERED, registered)
    for name in list(hass.services.async_services_for_domain(REST_COMMAND)):
        _wrap_action(hass, name)

    websocket_api.async_register_command(hass, ws_rest_command_stub)
    websocket_api.async_register_command(hass, ws_rest_command_get)
    websocket_api.async_register_command(hass, ws_rest_command_reset)


_RESPONSE_SCHEMA = vol.Schema(
    {
        vol.Optional("error"): vol.In(["timeout", "connection"]),
        vol.Optional("status", default=200): int,
        vol.Optional("content", default=""): object,
        vol.Optional("headers", default=dict): {str: str},
    }
)
_CONDITION_SCHEMA: dict[Any, Any] = {
    vol.Optional("url"): str,
    vol.Optional("headers"): {str: str},
    vol.Optional("body"): vol.Any(dict, str),
}


def _conditions(msg: dict[str, Any]) -> Conditions:
    return Conditions(msg.get("url"), msg.get("headers"), msg.get("body"))


@websocket_command(
    {
        vol.Required("type"): "ha_test_harness/rest_command/stub",
        vol.Required("action"): str,
        vol.Required("responses"): vol.All([_RESPONSE_SCHEMA], vol.Length(min=1)),
        **_CONDITION_SCHEMA,
    }
)
@async_response
async def ws_rest_command_stub(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/rest_command/stub: declare a stub, replacing one with the same conditions."""
    action: str = msg["action"]
    domain, _, name = action.partition(".")
    if domain != REST_COMMAND or name == SERVICE_RELOAD or not hass.services.has_service(domain, name):
        connection.send_error(msg["id"], "unknown_action", f"Cannot stub {action}: it is not a rest_command action of the configuration under test")
        return

    conditions = _conditions(msg)
    state: RestCommandState = hass.data[DOMAIN][REST_COMMAND]
    action = f"{domain}.{name.lower()}"
    earlier = [stub for stub in state.stubs.get(action, []) if stub.conditions.key() != conditions.key()]
    state.stubs[action] = [*earlier, Stub(conditions, msg["responses"])]
    connection.send_result(msg["id"], {"set": True})


@websocket_command(
    {
        vol.Required("type"): "ha_test_harness/rest_command/get",
        vol.Optional("action"): str,
        **_CONDITION_SCHEMA,
    }
)
@async_response
async def ws_rest_command_get(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/rest_command/get: return the recorded calls in call order.

    ``matched`` says whether one call meets the ``action`` and conditions passed, by the rules stubs use.
    """
    state: RestCommandState = hass.data[DOMAIN][REST_COMMAND]
    action = msg.get("action")
    conditions = _conditions(msg)
    matched = any((action is None or call["action"] == action) and not conditions.mismatches(call) for call in state.calls)
    connection.send_result(msg["id"], {"calls": list(state.calls), "matched": matched})


@websocket_command({vol.Required("type"): "ha_test_harness/rest_command/reset"})
@async_response
async def ws_rest_command_reset(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Handle ha_test_harness/rest_command/reset: remove every stub and discard the recorded calls."""
    state: RestCommandState = hass.data[DOMAIN][REST_COMMAND]
    state.stubs.clear()
    state.calls.clear()
    connection.send_result(msg["id"], {"reset": True})
