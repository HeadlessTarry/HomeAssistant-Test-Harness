"""Unit tests for the pytest plugin's session lifecycle, run as downstream sessions through pytester.

Each test builds a scratch downstream project and runs pytest in-process against it, with the
Docker CLI and Home Assistant's REST API faked. The plugin and the manager run for real, so
these tests see what a downstream user's session would issue to Docker. What genuinely needs
containers is shown by ``examples/test_downstream_sessions.py``.
"""

import tempfile
from pathlib import Path
from typing import Any

import pytest

from ha_integration_test_harness import conftest as plugin
from tests.fakes import FakeDockerCli, FakeHttp
from tests.test_docker_manager import HA_CONTAINER_NAME, compose_calls, compose_ps_line

DOCKER_TEST = "def test_uses_docker(docker):\n    pass\n"


class StagedConfigs:
    """The configuration directories ``docker compose up`` was asked to mount, as they stood at that moment."""

    def __init__(self, fake_docker_cli: FakeDockerCli) -> None:
        self.files: list[set[str]] = []
        fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "up", effect=self._record)

    def _record(self, _args: list[str], kwargs: dict[str, Any]) -> None:
        root = Path(kwargs["env"]["HA_CONFIG_ROOT"])
        self.files.append({path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()})


@pytest.fixture
def downstream(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_docker_cli: FakeDockerCli, fake_http: FakeHttp) -> pytest.Pytester:
    """A downstream project with a Home Assistant configuration, whose Docker CLI brings the compose project up healthy."""
    for var in ("HOME_ASSISTANT_CONFIG_ROOT", "HA_IMAGE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(plugin, "_diagnostics_captured", False)
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(staging))

    config = pytester.path / "home_assistant"
    config.mkdir()
    (config / "configuration.yaml").write_text("default_config:\n")

    fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "up")
    fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "down")
    fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "ps", stdout=compose_ps_line())
    fake_docker_cli.on("docker", "logs", stdout="Home Assistant started")
    fake_docker_cli.on("docker", "inspect", stdout="state")
    fake_docker_cli.on("docker", "inspect", "--format", "{{.State.Health.Status}}", stdout="healthy")
    for path in ("/api/", "/api/states", "/"):
        fake_http.on("GET", path, {})
    fake_docker_cli.on("docker", "stats")
    fake_docker_cli.on("docker", "network")
    fake_docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "cat", "/shared_data/.ha_token", stdout="token")
    fake_docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "sh")
    return pytester


def diagnostics_collected(fake_docker_cli: FakeDockerCli) -> int:
    """How many times the container diagnostics were gathered, each of which asks Docker for stats once."""
    return sum(call[:2] == ["docker", "stats"] for call in fake_docker_cli.calls)


def ini(pytester: pytest.Pytester, **options: str) -> None:
    pytester.makefile(".ini", pytest="[pytest]\n" + "".join(f"{name} = {value}\n" for name, value in options.items()))


class TestSessionsThatNeedNoContainers:
    def test_a_session_requesting_no_harness_fixture_never_calls_docker(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makepyfile(test_plain="def test_plain():\n    assert True\n")

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert fake_docker_cli.calls == []


class TestStartup:
    def test_one_session_starts_one_compose_project_for_all_its_tests_and_tears_it_down(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makepyfile(test_two="def test_one(docker):\n    pass\n\ndef test_two(docker):\n    pass\n")

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=2)
        commands = compose_calls(fake_docker_cli)
        assert commands.count(["docker", "compose", "up", "-d", "--wait"]) == 1
        assert commands[-1] == ["docker", "compose", "down", "-v"]

    def test_a_missing_configuration_yaml_errors_clearly_and_starts_nothing(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        (downstream.path / "home_assistant" / "configuration.yaml").unlink()
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(errors=1)
        result.stdout.fnmatch_lines(["*configuration.yaml not found at*"])
        assert fake_docker_cli.calls == []

    def test_the_config_root_variable_points_the_session_at_a_configuration_elsewhere(
        self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "configuration.yaml").write_text("sensor: []\n")
        (elsewhere / "marker.yaml").write_text("{}\n")
        monkeypatch.setenv("HOME_ASSISTANT_CONFIG_ROOT", str(elsewhere))
        staged = StagedConfigs(fake_docker_cli)
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert "marker.yaml" in staged.files[0]


class TestIniOptions:
    def test_a_missing_persistent_entities_file_errors_before_any_container_starts(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        ini(downstream, ha_persistent_entities_path="missing.yaml")
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(errors=1)
        result.stdout.fnmatch_lines(["*Persistent entities file not found*missing.yaml*"])
        assert compose_calls(fake_docker_cli) == []

    def test_a_relative_persistent_entities_path_is_resolved_against_the_ini_file(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        (downstream.path / "entities").mkdir()
        (downstream.path / "entities" / "flags.yaml").write_text("input_boolean:\n  flag:\n")
        ini(downstream, ha_persistent_entities_path="entities/flags.yaml")
        staged = StagedConfigs(fake_docker_cli)
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert any(name.startswith("_harness_persistent_entities_") for name in staged.files[0])

    def test_exclusions_keep_the_named_files_out_of_the_deployed_configuration(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        packages = downstream.path / "home_assistant" / "packages"
        packages.mkdir()
        (packages / "kept.yaml").write_text("{}\n")
        (packages / "excluded.yaml").write_text("{}\n")
        ini(downstream, ha_exclude_files="packages/excluded.yaml")
        staged = StagedConfigs(fake_docker_cli)
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert "packages/kept.yaml" in staged.files[0]
        assert "packages/excluded.yaml" not in staged.files[0]


class TestImageOverride:
    def image_compose_runs(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> str | None:
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)
        result = downstream.runpytest_inprocess()
        result.assert_outcomes(passed=1)
        up = next(kwargs for call, kwargs in zip(fake_docker_cli.calls, fake_docker_cli.kwargs, strict=True) if call[4:] == ["up", "-d", "--wait"])
        image: str | None = up["env"].get("HA_IMAGE")
        return image

    def test_defaults_to_the_image_in_the_compose_file(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        assert self.image_compose_runs(downstream, fake_docker_cli) is None

    def test_the_ini_option_sets_the_image(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        ini(downstream, ha_image="homeassistant/home-assistant:2026.7")

        assert self.image_compose_runs(downstream, fake_docker_cli) == "homeassistant/home-assistant:2026.7"

    def test_the_environment_variable_beats_the_ini_option(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch) -> None:
        ini(downstream, ha_image="homeassistant/home-assistant:2026.7")
        monkeypatch.setenv("HA_IMAGE", "homeassistant/home-assistant:beta")

        assert self.image_compose_runs(downstream, fake_docker_cli) == "homeassistant/home-assistant:beta"

    def test_a_downstream_conftest_can_override_the_image_fixture(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makeconftest("import pytest\n\n@pytest.fixture(scope='session')\ndef ha_image():\n    return 'registry.test/ha:custom'\n")

        assert self.image_compose_runs(downstream, fake_docker_cli) == "registry.test/ha:custom"


class TestStartupFailure:
    @pytest.fixture
    def failing_startup(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> pytest.Pytester:
        fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "up", stderr="container run-homeassistant-1 is unhealthy", returncode=1)
        fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "ps", stdout=compose_ps_line(Health="unhealthy", Ports=""))
        downstream.makepyfile(test_needs_docker="def test_one(docker):\n    pass\n\ndef test_two(docker):\n    pass\n")
        return downstream

    def test_the_user_sees_why_startup_failed_and_what_the_containers_were_doing(self, failing_startup: pytest.Pytester) -> None:
        result = failing_startup.runpytest_inprocess()

        result.assert_outcomes(errors=2)
        result.stdout.fnmatch_lines(["*Failed to start docker-compose environment*", "*container run-homeassistant-1 is unhealthy*"])
        assert "CONTAINER DIAGNOSTICS" in result.stdout.str()

    def test_the_failed_project_is_still_torn_down(self, failing_startup: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        failing_startup.runpytest_inprocess()

        assert compose_calls(fake_docker_cli)[-1] == ["docker", "compose", "down", "-v"]

    def test_the_staged_configuration_does_not_outlive_the_session(self, failing_startup: pytest.Pytester) -> None:
        failing_startup.runpytest_inprocess()

        assert list(Path(tempfile.gettempdir()).iterdir()) == []


class TestTeardown:
    def test_a_failing_test_does_not_prevent_teardown(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makepyfile(test_fails="def test_fails(docker):\n    assert False, 'deliberate failure'\n\ndef test_passes(docker):\n    pass\n")

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1, failed=1)
        assert compose_calls(fake_docker_cli)[-1] == ["docker", "compose", "down", "-v"]

    def test_diagnostics_are_logged_once_when_tests_fail(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makepyfile(test_fails="def test_fails(docker):\n    assert False\n")

        downstream.runpytest_inprocess()

        assert diagnostics_collected(fake_docker_cli) == 1

    def test_an_unhealthy_container_at_the_end_logs_diagnostics_before_teardown(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        fake_docker_cli.on("docker", "compose", "-p", FakeDockerCli.ANY, "ps", stdout=compose_ps_line(State="exited", Health="unhealthy", Ports=""))
        downstream.makepyfile(test_passes=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert diagnostics_collected(fake_docker_cli) == 1
        assert compose_calls(fake_docker_cli)[-1] == ["docker", "compose", "down", "-v"]
