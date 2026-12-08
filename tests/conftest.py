"""Fixtures that install the I/O boundary fakes for unit tests."""

import pytest

from tests.fakes import FakeDockerCli, FakeHttp, FakeWebSocketServer


@pytest.fixture
def fake_http(monkeypatch: pytest.MonkeyPatch) -> FakeHttp:
    """Answer HTTP requests to the Home Assistant REST API from routes the test registers."""
    fake = FakeHttp()
    fake.install(monkeypatch)
    return fake


@pytest.fixture
def fake_websocket(monkeypatch: pytest.MonkeyPatch) -> FakeWebSocketServer:
    """Answer Home Assistant WebSocket commands from handlers the test registers."""
    fake = FakeWebSocketServer()
    fake.install(monkeypatch)
    return fake


@pytest.fixture
def fake_docker_cli(monkeypatch: pytest.MonkeyPatch) -> FakeDockerCli:
    """Answer ``subprocess.run`` calls to the Docker CLI from answers the test registers."""
    fake = FakeDockerCli()
    fake.install(monkeypatch)
    return fake
