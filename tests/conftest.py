"""Fixtures that install the I/O boundary fakes for unit tests."""

import pytest

from ha_integration_test_harness import HomeAssistant
from tests.fakes import FakeClock, FakeDockerCli, FakeHttp, FakeWebSocketServer, compose_ps_lines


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


@pytest.fixture
def ha_api(fake_http: FakeHttp) -> FakeHttp:
    """Home Assistant's REST API answering the diagnostics' probes, so no test makes a real request."""
    for path in ("/api/", "/api/states", "/"):
        fake_http.on("GET", path, {})
    return fake_http


@pytest.fixture
def docker_cli(fake_docker_cli: FakeDockerCli, ha_api: FakeHttp) -> FakeDockerCli:
    """A Docker CLI whose compose project comes up healthy, with the diagnostics' commands answered."""
    fake_docker_cli.on("docker", "stats", stdout="NAME  CPU\nrun-homeassistant-1  3%")
    fake_docker_cli.on("docker", "inspect", stdout="/run-homeassistant-1: State=running, Restarts=0, ExitCode=0, OOMKilled=false")
    fake_docker_cli.on("docker", "inspect", "--format", "{{.State.Health.Status}}", stdout="healthy\n")
    fake_docker_cli.on("docker", "network", "ls", stdout="run_default\nrun_isolated\n")
    fake_docker_cli.on("docker", "network", "inspect", stdout='[{"Name": "run_default"}]')
    fake_docker_cli.on("docker", "exec", stdout="LISTEN 8123")
    fake_docker_cli.on("docker", "logs", stdout="Home Assistant started")
    fake_docker_cli.on_compose("up")
    fake_docker_cli.on_compose("down")
    fake_docker_cli.on_compose("ps", stdout=compose_ps_lines())
    return fake_docker_cli


@pytest.fixture
def fake_clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """Let the client's polling and retry loops sleep without waiting."""
    fake = FakeClock()
    fake.install(monkeypatch)
    return fake


@pytest.fixture
def ha_client() -> HomeAssistant:
    """A real client for a Home Assistant that exists only as the I/O fakes."""
    return HomeAssistant("http://ha.test:8123", "token")
