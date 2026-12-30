"""The in-process replacement for the HTTP and WebSocket connections to Home Assistant.

Home Assistant's event loop runs on its own thread, so it keeps working while the test thread
sleeps between polls, as a container does.
"""

import asyncio
import json
import logging
import threading
from collections.abc import Coroutine
from dataclasses import dataclass
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlparse

import probatio
import requests
import websocket
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound
from homeassistant.helpers.json import json_bytes

from .rig import CommandChannel

logger = logging.getLogger(__name__)

# Seconds past a request's own timeout before the loop thread is taken to be stuck
_LOOP_GRACE = 30

_STATES_PATH = "/api/states/"


class LoopThread:
    """An asyncio event loop running on a background thread until closed."""

    def __init__(self) -> None:
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop
        self._stop: asyncio.Event
        self._thread = threading.Thread(target=self._main, name="ha-unit-environment", daemon=True)
        self._thread.start()
        self._ready.wait()

    def _main(self) -> None:
        with asyncio.Runner() as runner:
            runner.run(self._serve())

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self._ready.set()
        await self._stop.wait()

    def run[T](self, coroutine: Coroutine[Any, Any, T], timeout: float = _LOOP_GRACE) -> T:
        """Run a coroutine on the loop and return its result."""
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(timeout)

    def close(self) -> None:
        """Stop the loop and wait for its thread to end."""
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(_LOOP_GRACE)


@dataclass(frozen=True)
class UnitInstance:
    """One in-process Home Assistant: its core, the thread its event loop runs on and the harness component."""

    hass: HomeAssistant
    loop: LoopThread
    component: ModuleType

    async def settle(self) -> None:
        """Let the effects of what was just done land, without waiting on sleeping automations."""
        await self.component._settle_after_time_change(self.hass)


def _response(url: str, status: int, body: Any) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.url = url
    response._content = body if isinstance(body, bytes) else json_bytes(body)
    return response


class InProcessHttp:
    """The part of the REST API the client uses, with the signatures of ``requests``' functions."""

    def __init__(self, instance: UnitInstance) -> None:
        self._instance = instance
        self._hass = instance.hass
        self._loop = instance.loop

    def get(self, url: str, *, timeout: float = 10, **_kwargs: Any) -> requests.Response:
        return self._loop.run(self._get(url), timeout + _LOOP_GRACE)

    def post(self, url: str, *, json: dict[str, Any] | None = None, timeout: float = 10, **_kwargs: Any) -> requests.Response:
        try:
            return self._loop.run(asyncio.wait_for(self._post(url, json or {}), timeout), timeout + _LOOP_GRACE)
        except TimeoutError as e:
            raise requests.Timeout(f"POST {urlparse(url).path} did not finish within {timeout}s") from e

    def delete(self, url: str, **_kwargs: Any) -> requests.Response:
        return self._loop.run(self._delete(url))

    async def _get(self, url: str) -> requests.Response:
        await asyncio.sleep(0)  # let writes already scheduled on the loop land before reading
        path = urlparse(url).path
        if path == "/api/config":
            return _response(url, 200, self._hass.config.as_dict())
        if path.startswith(_STATES_PATH):
            state = self._hass.states.get(path.removeprefix(_STATES_PATH))
            if state is None:
                return _response(url, 404, {"message": "Entity not found."})
            return _response(url, 200, state.as_dict_json)
        return _response(url, 404, {"message": f"The unit test environment has no GET {path}"})

    async def _post(self, url: str, body: dict[str, Any]) -> requests.Response:
        parsed = urlparse(url)
        if parsed.path.startswith(_STATES_PATH):
            try:
                self._hass.states.async_set(parsed.path.removeprefix(_STATES_PATH), body["state"], body.get("attributes"))
            except HomeAssistantError as e:
                return _response(url, 400, {"message": str(e)})
            await self._instance.settle()
            return _response(url, 200, {})

        domain, action = parsed.path.removeprefix("/api/services/").split("/")
        wants_response = "return_response" in parse_qs(parsed.query, keep_blank_values=True)
        call = self._hass.async_create_task(self._hass.services.async_call(domain, action, body, blocking=True, return_response=wants_response))
        try:
            service_response = await asyncio.shield(call)  # a request that times out leaves the action running, as over HTTP
        except (HomeAssistantError, ServiceNotFound, probatio.Invalid) as e:
            return _response(url, 400, {"message": str(e)})
        await self._instance.settle()
        return _response(url, 200, {"service_response": service_response} if wants_response else [])

    async def _delete(self, url: str) -> requests.Response:
        entity_id = urlparse(url).path.removeprefix(_STATES_PATH)
        if not self._hass.states.async_remove(entity_id):
            return _response(url, 404, {"message": "Entity not found."})
        await self._instance.settle()
        return _response(url, 200, {"message": "Entity removed."})


class _NoSocket:
    def settimeout(self, timeout: float) -> None:
        """Nothing to time out: replies are waited for on the loop."""


class InProcessWebSocket:
    """One WebSocket connection, with the methods of ``websocket.WebSocket`` the client uses."""

    def __init__(self, instance: UnitInstance, channel: CommandChannel) -> None:
        self._instance = instance
        self._loop = instance.loop
        self._channel = channel
        self._inbox: list[dict[str, Any]] = []
        self.sock = _NoSocket()

    def connect(self, *_args: Any, **_kwargs: Any) -> None:
        self._inbox.append({"type": "auth_required"})

    def send(self, payload: str) -> None:
        message: dict[str, Any] = json.loads(payload)
        if message["type"] == "auth":
            self._inbox.append({"type": "auth_ok"})
            return
        try:
            self._inbox.append(self._loop.run(self._command(message), 2 * _LOOP_GRACE))
        except TimeoutError as e:
            raise websocket.WebSocketTimeoutException(f"No reply to {message['type']}") from e

    async def _command(self, message: dict[str, Any]) -> dict[str, Any]:
        fields = {key: value for key, value in message.items() if key not in ("id", "type")}
        reply = await self._channel.command(message["type"], fields)
        await self._instance.settle()
        return reply

    def recv(self) -> str:
        return json.dumps(self._inbox.pop(0))

    def close(self) -> None:
        """Nothing to close."""


def register_action_response(hass: HomeAssistant, domain: str, action: str, response: dict[str, Any]) -> None:
    """Register ``domain.action`` so that it answers every call with ``response``."""

    @callback
    def respond(call: ServiceCall) -> ServiceResponse:
        return json.loads(json.dumps(response)) if call.return_response else None

    hass.services.register(domain, action, respond, supports_response=SupportsResponse.OPTIONAL)
