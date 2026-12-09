"""Fake for HTTP requests to the Home Assistant REST API."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import pytest
import requests


@dataclass
class RecordedRequest:
    """One HTTP request the code under test made."""

    method: str
    path: str
    json: Any = None
    params: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)


class FakeHttp:
    """Stands in for ``requests.get``/``post``/``delete`` with routes keyed by method and path.

    Each route answers with a status code and a JSON body, returned as a real
    ``requests.Response`` so ``raise_for_status()`` and ``json()`` behave as they do
    against Home Assistant. A request with no route fails the test.
    """

    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self._routes: dict[tuple[str, str], Callable[[], tuple[int, Any]]] = {}

    def on(self, method: str, path: str, body: Any = None, status: int = 200) -> None:
        """Answer every ``method`` request to ``path`` with ``status`` and the JSON ``body``."""
        self._routes[(method.upper(), path)] = lambda: (status, body)

    def on_sequence(self, method: str, path: str, bodies: list[Any], status: int = 200) -> None:
        """Answer successive ``method`` requests to ``path`` with each of ``bodies`` in turn, then the last one for every later request."""
        remaining = list(bodies)

        def next_answer() -> tuple[int, Any]:
            return status, remaining.pop(0) if len(remaining) > 1 else remaining[0]

        self._routes[(method.upper(), path)] = next_answer

    def on_error(self, method: str, path: str, error: Exception) -> None:
        """Make every ``method`` request to ``path`` raise ``error``, such as ``requests.ConnectionError`` or ``requests.Timeout``."""

        def fail() -> tuple[int, Any]:
            raise error

        self._routes[(method.upper(), path)] = fail

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Route ``requests``' module-level request functions to this fake."""
        for method in ("get", "post", "delete"):
            monkeypatch.setattr(requests, method, self._sender(method.upper()))

    def _sender(self, method: str) -> Callable[..., requests.Response]:
        def send(url: str, **kwargs: Any) -> requests.Response:
            request = RecordedRequest(method, urlparse(url).path, kwargs.get("json"), kwargs.get("params"), kwargs.get("headers") or {})
            self.requests.append(request)
            route = self._routes.get((method, request.path))
            if route is None:
                raise AssertionError(f"FakeHttp has no route for {method} {request.path}")
            status, body = route()
            response = requests.Response()
            response.status_code = status
            response.url = url
            response._content = json.dumps(body).encode("utf-8")
            return response

        return send
