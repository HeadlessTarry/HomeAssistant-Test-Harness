"""Unit tests for the pytest plugin's session lifecycle, run as downstream sessions through pytester.

Each test builds a scratch downstream project and runs pytest in-process against it, with the
Docker CLI and Home Assistant's REST API faked. The plugin and the manager run for real, so
these tests see what a downstream user's session would issue to Docker. What genuinely needs
containers is shown by ``examples/test_downstream_sessions.py``.
"""

import importlib.metadata
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from ha_integration_test_harness import conftest as plugin
from tests.fakes import HA_CONTAINER_NAME, FakeDockerCli, FakeWebSocketServer, compose_ps_line

DOCKER_TEST = "def test_uses_docker(docker):\n    pass\n"


class StagedConfigs:
    """The configuration directories ``docker compose up`` was asked to mount, as they stood at that moment."""

    def __init__(self, fake_docker_cli: FakeDockerCli) -> None:
        self.files: list[set[str]] = []
        fake_docker_cli.on_compose("up", effect=self._record)

    def _record(self, _args: list[str], kwargs: dict[str, Any]) -> None:
        root = Path(kwargs["env"]["HA_CONFIG_ROOT"])
        self.files.append({path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()})


@pytest.fixture
def downstream(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, docker_cli: FakeDockerCli) -> pytest.Pytester:
    """A downstream project with a Home Assistant configuration, whose Docker CLI brings the compose project up healthy."""
    monkeypatch.delenv("HOME_ASSISTANT_CONFIG_ROOT", raising=False)
    monkeypatch.setattr(plugin, "_diagnostics_captured", False)
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(staging))

    config = pytester.path / "home_assistant"
    config.mkdir()
    (config / "configuration.yaml").write_text("default_config:\n")

    docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "cat", "/shared_data/.ha_token", stdout="token")
    docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "sh")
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
        commands = fake_docker_cli.compose_calls()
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
        assert fake_docker_cli.compose_calls() == []

    def test_a_relative_persistent_entities_path_is_resolved_against_the_ini_file(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        (downstream.path / "entities").mkdir()
        (downstream.path / "entities" / "flags.yaml").write_text("input_boolean:\n  flag:\n")
        ini(downstream, ha_persistent_entities_path="entities/flags.yaml")
        staged = StagedConfigs(fake_docker_cli)
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert any(name.startswith("_harness_persistent_entities_") for name in staged.files[0])

    def test_exclusions_deploy_the_named_yaml_files_as_empty_files(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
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
        assert "packages/excluded.yaml" in staged.files[0]


def installed_homeassistant(monkeypatch: pytest.MonkeyPatch, version: str | None) -> None:
    """Make the ``homeassistant`` package look installed at ``version``, or not installed when ``None``."""
    real_version = importlib.metadata.version

    def fake_version(name: str) -> str:
        if name != "homeassistant":
            return real_version(name)
        if version is None:
            raise importlib.metadata.PackageNotFoundError(name)
        return version

    monkeypatch.setattr(importlib.metadata, "version", fake_version)


class TestHomeAssistantVersion:
    @pytest.mark.parametrize(
        ("configured", "installed", "expected"),
        [
            ("2026.12.2", "2026.12.2", "2026.12.2"),
            ("2026.12.2", None, "2026.12.2"),
            (None, "2026.11.3", "2026.11.3"),
            (None, None, "stable"),
        ],
        ids=["set-and-installed-same", "set-not-installed", "unset-installed", "unset-not-installed"],
    )
    def test_the_container_runs_one_home_assistant_version(
        self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch, configured: str | None, installed: str | None, expected: str
    ) -> None:
        installed_homeassistant(monkeypatch, installed)
        monkeypatch.setenv("HA_VERSION", "left-over-from-the-shell")
        if configured:
            ini(downstream, ha_version=configured)
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        up = next(kwargs for call, kwargs in zip(fake_docker_cli.calls, fake_docker_cli.kwargs, strict=True) if call[:2] == ["docker", "compose"] and call[4:] == ["up", "-d", "--wait"])
        assert up["env"]["HA_VERSION"] == expected

    def test_a_version_other_than_the_installed_one_fails_the_run_naming_both(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch) -> None:
        installed_homeassistant(monkeypatch, "2026.12.1")
        ini(downstream, ha_version="2026.12.2")
        downstream.makepyfile(test_needs_docker=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        assert result.ret == pytest.ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(["*ha_version is 2026.12.2*homeassistant*2026.12.1*"])
        assert fake_docker_cli.calls == []


UNIT_CONFTEST = "from ha_integration_test_harness.unit import home_assistant, time_machine\n"
UNIT_TEST = """
def test_unit(home_assistant, time_machine):
    home_assistant.given_template_entities({"sensor": [{"name": "One", "state": "1"}]})
    home_assistant.assert_entity_state("sensor.one", "1")
"""


def make_folder(pytester: pytest.Pytester, name: str, conftest: str, test: str) -> None:
    folder = pytester.mkpydir(name)
    (folder / "conftest.py").write_text(conftest, encoding="utf-8")
    (folder / f"test_{name}.py").write_text(test, encoding="utf-8")


class TestUnitTestEnvironment:
    def test_a_run_with_only_unit_tests_never_calls_docker(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        make_folder(downstream, "unit", UNIT_CONFTEST, UNIT_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert fake_docker_cli.calls == []

    @pytest.mark.parametrize("order", [("unit", "integration"), ("integration", "unit")], ids=["unit-first", "integration-first"])
    def test_both_environments_run_in_one_session(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli, fake_websocket: FakeWebSocketServer, order: tuple[str, str]) -> None:
        for command in ("notify", "ai_task", "rest_command"):
            fake_websocket.on(f"ha_test_harness/{command}/reset", lambda _command: {})
        make_folder(downstream, "unit", UNIT_CONFTEST, UNIT_TEST)
        make_folder(downstream, "integration", "", "def test_container(home_assistant):\n    assert type(home_assistant).__name__ == 'HomeAssistant'\n")

        result = downstream.runpytest_inprocess(*order)

        result.assert_outcomes(passed=2)
        assert fake_docker_cli.compose_calls().count(["docker", "compose", "up", "-d", "--wait"]) == 1

    def test_without_homeassistant_the_plugin_loads_and_the_unit_fixtures_say_how_to_install_it(self, downstream: pytest.Pytester) -> None:
        make_folder(downstream, "unit", UNIT_CONFTEST, "def test_unit(home_assistant):\n    pass\n")
        make_folder(downstream, "plain", "", "import sys\n\ndef test_plain():\n    assert sys.modules['homeassistant'] is None\n")
        # A None entry makes every import of the package fail, as when it is not installed
        script = downstream.makepyfile(run_without_homeassistant="import sys\nsys.modules['homeassistant'] = None\nimport pytest\nsys.exit(pytest.main(['unit', 'plain']))\n")

        result = downstream.runpython(script)

        result.stdout.fnmatch_lines(['*pip install "ha_integration_test_harness?unit?"*', "*1 passed, 1 error*"])

    def test_without_homeassistant_integration_tests_work(self, downstream: pytest.Pytester, fake_websocket: FakeWebSocketServer, monkeypatch: pytest.MonkeyPatch) -> None:
        installed_homeassistant(monkeypatch, None)
        # A None entry makes every import of the package fail, as when it is not installed
        monkeypatch.setitem(sys.modules, "homeassistant", None)
        for command in ("notify", "ai_task", "rest_command"):
            fake_websocket.on(f"ha_test_harness/{command}/reset", lambda _command: {})
        downstream.makepyfile(test_container="def test_container(home_assistant):\n    pass\n")

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)


class TestStartupFailure:
    @pytest.fixture
    def failing_startup(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> pytest.Pytester:
        fake_docker_cli.on_compose("up", stderr="container run-homeassistant-1 is unhealthy", returncode=1)
        fake_docker_cli.on_compose("ps", stdout=compose_ps_line(Health="unhealthy", Ports=""))
        downstream.makepyfile(test_needs_docker="def test_one(docker):\n    pass\n\ndef test_two(docker):\n    pass\n")
        return downstream

    def test_the_user_sees_why_startup_failed_and_what_the_containers_were_doing(self, failing_startup: pytest.Pytester) -> None:
        result = failing_startup.runpytest_inprocess()

        result.assert_outcomes(errors=2)
        result.stdout.fnmatch_lines(["*Failed to start docker-compose environment*", "*container run-homeassistant-1 is unhealthy*"])
        assert "CONTAINER DIAGNOSTICS" in result.stdout.str()

    def test_the_failed_project_is_still_torn_down(self, failing_startup: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        failing_startup.runpytest_inprocess()

        assert fake_docker_cli.compose_calls()[-1] == ["docker", "compose", "down", "-v"]

    def test_the_staged_configuration_does_not_outlive_the_session(self, failing_startup: pytest.Pytester) -> None:
        failing_startup.runpytest_inprocess()

        assert list(Path(tempfile.gettempdir()).iterdir()) == []


class TestTeardown:
    def test_a_failing_test_does_not_prevent_teardown(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makepyfile(test_fails="def test_fails(docker):\n    assert False, 'deliberate failure'\n\ndef test_passes(docker):\n    pass\n")

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1, failed=1)
        assert fake_docker_cli.compose_calls()[-1] == ["docker", "compose", "down", "-v"]

    def test_diagnostics_are_logged_once_when_tests_fail(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        downstream.makepyfile(test_fails="def test_fails(docker):\n    assert False\n")

        downstream.runpytest_inprocess()

        assert diagnostics_collected(fake_docker_cli) == 1

    def test_an_unhealthy_container_at_the_end_logs_diagnostics_before_teardown(self, downstream: pytest.Pytester, fake_docker_cli: FakeDockerCli) -> None:
        fake_docker_cli.on_compose("ps", stdout=compose_ps_line(State="exited", Health="unhealthy", Ports=""))
        downstream.makepyfile(test_passes=DOCKER_TEST)

        result = downstream.runpytest_inprocess()

        result.assert_outcomes(passed=1)
        assert diagnostics_collected(fake_docker_cli) == 1
        assert fake_docker_cli.compose_calls()[-1] == ["docker", "compose", "down", "-v"]
