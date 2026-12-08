"""Checks that FakeDockerCli behaves like ``subprocess.run``, until a module's tests use it."""

import subprocess

import pytest

from tests.fakes import FakeDockerCli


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
