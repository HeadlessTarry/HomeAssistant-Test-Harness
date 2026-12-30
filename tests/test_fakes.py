"""Checks that FakeDockerCli behaves like ``subprocess.run``, until a module's tests use it."""

import json
import subprocess

import pytest
import requests
import websocket

from ha_integration_test_harness import homeassistant_client
from tests.fakes import FakeClock, FakeDockerCli, FakeHttp, FakeWebSocketServer


def test_answers_by_the_longest_matching_prefix(fake_docker_cli: FakeDockerCli) -> None:
    fake_docker_cli.on("docker", stdout="generic")
    fake_docker_cli.on("docker", "ps", stdout="containers")

    result = subprocess.run(["docker", "ps", "-a"], capture_output=True, text=True, check=True)

    assert result.stdout == "containers"
    assert fake_docker_cli.calls == [["docker", "ps", "-a"]]


def test_raises_on_failure_only_when_checked(fake_docker_cli: FakeDockerCli) -> None:
    fake_docker_cli.on("docker", "compose", "up", stderr="no such image", returncode=1)

    assert subprocess.run(["docker", "compose", "up"], check=False).returncode == 1
    with pytest.raises(subprocess.CalledProcessError) as excinfo:
        subprocess.run(["docker", "compose", "up"], check=True)
    assert excinfo.value.stderr == "no such image"


def test_fails_the_test_on_an_unexpected_command(fake_docker_cli: FakeDockerCli) -> None:
    with pytest.raises(AssertionError, match="no answer for"):
        subprocess.run(["docker", "rm", "-f", "everything"], check=False)


def test_records_the_keyword_arguments_of_each_call(fake_docker_cli: FakeDockerCli) -> None:
    fake_docker_cli.on("docker")

    subprocess.run(["docker", "ps"], env={"HA_CONFIG_ROOT": "x"}, check=False)

    assert fake_docker_cli.kwargs == [{"env": {"HA_CONFIG_ROOT": "x"}}]


def test_a_missing_docker_executable_raises_file_not_found(fake_docker_cli: FakeDockerCli) -> None:
    fake_docker_cli.without_docker()

    with pytest.raises(FileNotFoundError):
        subprocess.run(["docker", "ps"], check=False)


def test_any_matches_one_argument_of_a_prefix(fake_docker_cli: FakeDockerCli) -> None:
    fake_docker_cli.on("docker", "compose", "-p", fake_docker_cli.ANY, "up", stdout="up")

    result = subprocess.run(["docker", "compose", "-p", "run42", "up", "-d"], capture_output=True, text=True, check=True)

    assert result.stdout == "up"
    with pytest.raises(AssertionError, match="no answer for"):
        subprocess.run(["docker", "compose", "-p", "run42", "down"], check=False)


def test_runs_an_answer_s_effect_with_the_call(fake_docker_cli: FakeDockerCli) -> None:
    seen: list[tuple[list[str], dict[str, str]]] = []
    fake_docker_cli.on("docker", "compose", effect=lambda args, kwargs: seen.append((args, kwargs["env"])))

    subprocess.run(["docker", "compose", "up"], env={"HA_CONFIG_ROOT": "/staged"}, check=False)

    assert seen == [(["docker", "compose", "up"], {"HA_CONFIG_ROOT": "/staged"})]


def test_http_sequence_answers_in_turn_then_repeats_the_last(fake_http: FakeHttp) -> None:
    fake_http.on_sequence("GET", "/api/states/sensor.x", [{"state": "a"}, {"state": "b"}])

    answers = [requests.get("http://ha.test/api/states/sensor.x", timeout=1).json()["state"] for _ in range(3)]

    assert answers == ["a", "b", "b"]


def test_http_error_raises_the_given_exception(fake_http: FakeHttp) -> None:
    fake_http.on_error("GET", "/api/config", requests.ConnectionError("refused"))

    with pytest.raises(requests.ConnectionError, match="refused"):
        requests.get("http://ha.test/api/config", timeout=1)
    assert [request.path for request in fake_http.requests] == ["/api/config"]


def test_websocket_connection_failure_raises_the_given_exception(fake_websocket: FakeWebSocketServer) -> None:
    fake_websocket.fail_connection(websocket.WebSocketTimeoutException("timed out"))

    connection = websocket.WebSocket()

    with pytest.raises(websocket.WebSocketTimeoutException, match="timed out"):
        connection.connect("ws://ha.test/api/websocket")  # type: ignore[no-untyped-call]


def test_websocket_rejected_auth_answers_auth_invalid(fake_websocket: FakeWebSocketServer) -> None:
    fake_websocket.reject_auth()
    connection = websocket.WebSocket()
    connection.connect("ws://ha.test/api/websocket")  # type: ignore[no-untyped-call]
    connection.recv()

    connection.send(json.dumps({"type": "auth", "access_token": "bad"}))

    assert json.loads(connection.recv()) == {"type": "auth_invalid"}


def test_clock_sleep_advances_time_without_waiting(fake_clock: FakeClock) -> None:
    started = homeassistant_client.time.monotonic()

    homeassistant_client.time.sleep(2.5)

    assert homeassistant_client.time.monotonic() - started == 2.5
    assert fake_clock.sleeps == [2.5]
