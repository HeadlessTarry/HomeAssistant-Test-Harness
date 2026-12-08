"""Fake for the WebSocket connection to Home Assistant."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import websocket

CommandHandler = Callable[[dict[str, Any]], dict[str, Any]]


class FakeCommandError(Exception):
    """Raise from a command handler to answer the command with ``success: false``."""


class FakeWebSocketServer:
    """Stands in for Home Assistant's WebSocket API, behind ``websocket.WebSocket``.

    Each connection runs the real handshake (``auth_required``, ``auth``, ``auth_ok``)
    and then answers commands by their ``type`` from the registered handlers. A
    handler returns the command's ``result``; raising ``FakeCommandError`` answers
    with ``success: false``. A command with no handler fails the test.
    """

    def __init__(self) -> None:
        self.commands: list[dict[str, Any]] = []
        self._handlers: dict[str, CommandHandler] = {}

    def on(self, command_type: str, handler: CommandHandler) -> None:
        """Answer every command of ``command_type`` with ``handler``'s result."""
        self._handlers[command_type] = handler

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make ``websocket.WebSocket()`` open connections to this fake."""
        monkeypatch.setattr(websocket, "WebSocket", lambda: _FakeConnection(self))

    def answer(self, message: dict[str, Any]) -> dict[str, Any]:
        """Return Home Assistant's reply to one message sent after the handshake."""
        self.commands.append(message)
        handler = self._handlers.get(message["type"])
        if handler is None:
            raise AssertionError(f"FakeWebSocketServer has no handler for {message['type']}")
        try:
            result = handler(message)
        except FakeCommandError as e:
            return {"id": message["id"], "type": "result", "success": False, "error": {"code": "fake_error", "message": str(e)}}
        return {"id": message["id"], "type": "result", "success": True, "result": result}


class _FakeSocket:
    def settimeout(self, timeout: float) -> None:
        pass


class _FakeConnection:
    def __init__(self, server: FakeWebSocketServer) -> None:
        self._server = server
        self._outbox: list[dict[str, Any]] = []
        self.sock = _FakeSocket()

    def connect(self, url: str, timeout: float | None = None) -> None:
        self._outbox.append({"type": "auth_required"})

    def send(self, payload: str) -> None:
        message = json.loads(payload)
        if message.get("type") == "auth":
            self._outbox.append({"type": "auth_ok"})
        else:
            self._outbox.append(self._server.answer(message))

    def recv(self) -> str:
        return json.dumps(self._outbox.pop(0))

    def close(self) -> None:
        pass
