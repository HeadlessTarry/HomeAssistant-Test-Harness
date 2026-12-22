"""Unit tests for DockerComposeManager, run for real against the Docker CLI fake.

The manager stages a real Home Assistant config directory under ``tmp_path`` and issues its
Docker commands through ``subprocess.run``, which ``FakeDockerCli`` answers.
"""

import logging
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pytest
import requests
import yaml

from ha_integration_test_harness.docker_manager import DockerComposeManager
from ha_integration_test_harness.exceptions import DockerError, PersistentEntityError
from tests.fakes import HA_CONTAINER_ID, HA_CONTAINER_NAME, FakeDockerCli, compose_ps_line, proxy_ps_line


@pytest.fixture
def ha_config_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A downstream project's Home Assistant configuration, found through HOME_ASSISTANT_CONFIG_ROOT."""
    root = tmp_path / "project" / "home_assistant"
    root.mkdir(parents=True)
    (root / "configuration.yaml").write_text("homeassistant:\n  name: My Home\n")
    monkeypatch.setenv("HOME_ASSISTANT_CONFIG_ROOT", str(root))
    return root


@pytest.fixture
def staging_area(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The directory the manager stages configuration into, so tests can see what is left behind."""
    area = tmp_path / "staging"
    area.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(area))
    return area


@pytest.fixture
def broken_docker_cli(docker_cli: FakeDockerCli) -> FakeDockerCli:
    """A Docker CLI whose ``compose up --wait`` fails, with everything else reporting an unhappy daemon."""
    docker_cli.on("docker", returncode=1, stderr="daemon unhappy")
    docker_cli.on_compose("down")
    docker_cli.on_compose("ps", stdout=compose_ps_line(Status="Up 2 minutes (unhealthy)", Health="unhealthy", Ports=""))
    docker_cli.on("docker", "logs", stdout="Home Assistant is stuck")
    docker_cli.on_compose("up", stderr="container run-homeassistant-1 is unhealthy", returncode=1)
    return docker_cli


class _ConfigLoader(yaml.SafeLoader):
    """Loads Home Assistant YAML, keeping each tagged value such as !include as a (tag, value) pair."""


_ConfigLoader.add_multi_constructor("!", lambda loader, suffix, node: (f"!{suffix}", node.value))


def parse_config(text: str) -> Any:
    return yaml.load(text, Loader=_ConfigLoader)  # noqa: S506  # a SafeLoader subclass


def with_harness_package(homeassistant: dict[str, Any], entities_filename: str) -> dict[str, Any]:
    """The ``homeassistant:`` block as it should be once the persistent entities package is added."""
    packages = {**(homeassistant.get("packages") or {}), "test_harness": ("!include", entities_filename)}
    return {**homeassistant, "packages": packages}


class TestStart:
    def test_brings_the_compose_project_up_and_waits_for_it_to_be_healthy(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager()

        manager.start()

        assert docker_cli.compose_calls()[0] == ["docker", "compose", "up", "-d", "--wait"]
        assert manager.get_home_assistant_url() == "http://localhost:49153"

    def test_the_home_assistant_url_is_the_port_published_by_the_proxy_not_by_home_assistant(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        docker_cli.on_compose("ps", stdout=compose_ps_line(Ports="0.0.0.0:1111->8123/tcp") + proxy_ps_line(Ports="0.0.0.0:2222->8123/tcp"))
        manager = DockerComposeManager()

        manager.start()

        assert manager.get_home_assistant_url() == "http://localhost:2222"

    def test_a_project_without_the_proxy_has_no_home_assistant_url(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        docker_cli.on_compose("ps", stdout=compose_ps_line())
        manager = DockerComposeManager()
        manager.start()

        with pytest.raises(DockerError, match="Home Assistant container not found"):
            manager.get_home_assistant_url()

    def test_mounts_a_staged_copy_of_the_configuration_with_the_harness_component(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        (ha_config_root / "automations.yaml").write_text("[]\n")
        manager = DockerComposeManager()

        manager.start()

        mounted = Path(docker_cli.kwargs[0]["env"]["HA_CONFIG_ROOT"])
        assert mounted.parent == staging_area
        assert (mounted / "automations.yaml").read_text() == "[]\n"
        assert (mounted / "custom_components" / "ha_test_harness" / "manifest.json").is_file()
        assert "ha_test_harness:" in (mounted / "configuration.yaml").read_text()
        assert "ha_test_harness" not in (ha_config_root / "configuration.yaml").read_text()

    def test_runs_the_bundled_compose_file_in_a_project_of_its_own(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        first, second = DockerComposeManager(), DockerComposeManager()

        first.start()
        second.start()

        projects = {call[3] for call in docker_cli.calls if call[:3] == ["docker", "compose", "-p"]}
        assert len(projects) == 2
        assert Path(docker_cli.kwargs[0]["cwd"], "docker-compose.yaml").is_file()

    def test_without_an_image_override_leaves_the_compose_default_image(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HA_IMAGE", raising=False)
        manager = DockerComposeManager()

        manager.start()

        assert "HA_IMAGE" not in docker_cli.kwargs[0]["env"]

    def test_an_image_override_is_what_compose_is_asked_to_run(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager(ha_image="homeassistant/home-assistant:2026.7")

        manager.start()

        assert docker_cli.kwargs[0]["env"]["HA_IMAGE"] == "homeassistant/home-assistant:2026.7"

    def test_reads_each_container_s_logs_for_diagnostics(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager()

        manager.start()

        assert ["docker", "logs", "--tail=200", HA_CONTAINER_ID] in docker_cli.calls
        assert "Home Assistant started" in manager.get_container_diagnostics()

    def test_a_missing_configuration_yaml_fails_before_any_docker_call(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_docker_cli: FakeDockerCli) -> None:
        monkeypatch.setenv("HOME_ASSISTANT_CONFIG_ROOT", str(tmp_path / "nowhere"))

        with pytest.raises(DockerError, match=r"configuration\.yaml not found at"):
            DockerComposeManager()

        assert fake_docker_cli.calls == []

    def test_without_the_config_root_variable_looks_in_home_assistant_under_the_working_directory(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_docker_cli: FakeDockerCli) -> None:
        monkeypatch.delenv("HOME_ASSISTANT_CONFIG_ROOT", raising=False)
        monkeypatch.chdir(tmp_path)

        with pytest.raises(DockerError, match=r"configuration\.yaml not found") as excinfo:
            DockerComposeManager()
        assert str(tmp_path / "home_assistant") in str(excinfo.value)

        (tmp_path / "home_assistant").mkdir()
        (tmp_path / "home_assistant" / "configuration.yaml").write_text("default_config:\n")
        DockerComposeManager()

    def test_without_docker_installed_says_so(self, ha_config_root: Path, staging_area: Path, fake_docker_cli: FakeDockerCli) -> None:
        fake_docker_cli.without_docker()
        manager = DockerComposeManager()

        with pytest.raises(DockerError, match="'docker' command not found"):
            manager.start()


class TestStartupFailure:
    def test_reports_why_compose_failed_and_what_the_containers_were_doing(self, ha_config_root: Path, staging_area: Path, broken_docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager()

        with pytest.raises(DockerError) as excinfo:
            manager.start()

        message = str(excinfo.value)
        assert "Failed to start docker-compose environment" in message
        assert "container run-homeassistant-1 is unhealthy" in message
        assert "Status: Up 2 minutes (unhealthy)" in message
        assert "Home Assistant is stuck" in message

    def test_a_health_wait_timeout_surfaces_the_compose_output(self, ha_config_root: Path, staging_area: Path, broken_docker_cli: FakeDockerCli) -> None:
        broken_docker_cli.on_compose("up", stdout="Container run-homeassistant-1 Waiting", stderr="timeout waiting for container to become healthy", returncode=1)
        manager = DockerComposeManager()

        with pytest.raises(DockerError) as excinfo:
            manager.start()

        assert "timeout waiting for container to become healthy" in str(excinfo.value)
        assert "Container run-homeassistant-1 Waiting" in str(excinfo.value)

    def test_the_failed_project_can_still_be_torn_down(self, ha_config_root: Path, staging_area: Path, broken_docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager()
        with pytest.raises(DockerError):
            manager.start()

        manager.stop()

        assert broken_docker_cli.compose_calls()[-1] == ["docker", "compose", "down", "-v"]
        assert list(staging_area.iterdir()) == []

    def test_a_failure_to_stage_the_configuration_starts_nothing_and_leaves_no_staging_behind(
        self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (ha_config_root / "configuration.yaml").write_text("homeassistant:\n  packages: [not, a, mapping]\n")
        entities = ha_config_root.parent / "entities.yaml"
        entities.write_text("input_boolean:\n  flag:\n")
        manager = DockerComposeManager(persistent_entities_path=str(entities))

        with pytest.raises(PersistentEntityError, match="not a block mapping"):
            manager.start()

        assert docker_cli.calls == []
        assert list(staging_area.iterdir()) == []


class TestStop:
    def test_removes_the_containers_and_volumes_and_the_staged_configuration(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager()
        manager.start()
        assert len(list(staging_area.iterdir())) == 1

        manager.stop()

        assert docker_cli.compose_calls()[-1] == ["docker", "compose", "down", "-v"]
        assert list(staging_area.iterdir()) == []

    def test_a_second_stop_does_nothing(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> None:
        manager = DockerComposeManager()
        manager.start()
        manager.stop()
        calls_after_first_stop = len(docker_cli.calls)

        manager.stop()

        assert len(docker_cli.calls) == calls_after_first_stop

    def test_a_failing_compose_down_is_logged_and_the_staging_is_still_removed(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli, caplog: pytest.LogCaptureFixture) -> None:
        docker_cli.on_compose("down", stderr="network in use", returncode=1)
        manager = DockerComposeManager()
        manager.start()

        with caplog.at_level(logging.WARNING):
            manager.stop()

        assert "Failed to stop docker-compose environment" in caplog.text
        assert "network in use" in caplog.text
        assert list(staging_area.iterdir()) == []

    def test_without_docker_installed_teardown_still_cleans_up(self, ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli, caplog: pytest.LogCaptureFixture) -> None:
        manager = DockerComposeManager()
        manager.start()
        docker_cli.without_docker()

        with caplog.at_level(logging.WARNING):
            manager.stop()

        assert "'docker' command not found" in caplog.text
        assert list(staging_area.iterdir()) == []

    def test_before_start_there_is_nothing_to_stop(self, ha_config_root: Path, fake_docker_cli: FakeDockerCli) -> None:
        DockerComposeManager().stop()

        assert fake_docker_cli.calls == []


class TestStagedConfiguration:
    def stage(self, **options: Any) -> Path:
        manager = DockerComposeManager(**options)
        staged: Path = manager._stage_ha_config_with_entities()
        return staged

    def test_skips_storage_and_pycache(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / ".storage").mkdir()
        (ha_config_root / ".storage" / "auth").write_text("secret")
        (ha_config_root / "__pycache__").mkdir()

        staged = self.stage()

        assert not (staged / ".storage").exists()
        assert not (staged / "__pycache__").exists()

    @pytest.mark.parametrize(
        ("patterns", "emptied", "left_out", "kept"),
        [
            (["automations/test_automation.yaml"], ["automations/test_automation.yaml"], [], ["automations/keep_automation.yaml"]),
            (["automations/*.yaml"], ["automations/test_automation.yaml", "automations/keep_automation.yaml"], [], ["automations/notes.txt"]),
            (["automations/test_automation.yaml", "automations/notes.txt"], ["automations/test_automation.yaml"], ["automations/notes.txt"], ["automations/keep_automation.yaml"]),
            (["automations/notes.txt"], [], ["automations/notes.txt"], ["automations/test_automation.yaml"]),
            (["secrets.yaml"], ["secrets.yaml"], [], ["automations/keep_automation.yaml"]),
            (["nonexistent/path.yaml"], [], ["nonexistent/path.yaml"], ["automations/test_automation.yaml", "secrets.yaml"]),
            ([], [], [], ["automations/test_automation.yaml", "secrets.yaml"]),
        ],
        ids=["exact path", "glob", "several patterns", "non-YAML file", "top-level file", "pattern matching nothing", "no patterns"],
    )
    def test_stages_excluded_yaml_files_as_empty_files_and_leaves_out_other_exclusions(
        self, ha_config_root: Path, staging_area: Path, patterns: list[str], emptied: list[str], left_out: list[str], kept: list[str]
    ) -> None:
        (ha_config_root / "secrets.yaml").write_text("token: x\n")
        (ha_config_root / "automations").mkdir()
        for name in ("test_automation.yaml", "keep_automation.yaml", "notes.txt"):
            (ha_config_root / "automations" / name).write_text("content")

        staged = self.stage(exclude_files=patterns)

        for path in emptied:
            assert (staged / path).read_bytes() == b"", path
        for path in left_out:
            assert not (staged / path).exists(), path
        for path in kept:
            assert (staged / path).read_bytes() == (ha_config_root / path).read_bytes(), path

    def test_an_excluded_folder_is_left_out_with_the_yaml_files_inside_it(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "packages" / "nested").mkdir(parents=True)
        (ha_config_root / "packages" / "a.yaml").write_text("a: 1\n")
        (ha_config_root / "packages" / "nested" / "b.yaml").write_text("b: 1\n")

        staged = self.stage(exclude_files=["packages"])

        assert not (staged / "packages").exists()

    def test_an_excluded_yaml_file_inside_an_included_folder_is_emptied_in_place(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "packages" / "nested").mkdir(parents=True)
        (ha_config_root / "packages" / "nested" / "b.yaml").write_text("b: 1\n")
        (ha_config_root / "packages" / "nested" / "c.yaml").write_text("c: 1\n")

        staged = self.stage(exclude_files=["packages/nested/b.yaml"])

        assert (staged / "packages" / "nested" / "b.yaml").read_bytes() == b""
        assert (staged / "packages" / "nested" / "c.yaml").read_text() == "c: 1\n"

    def test_an_emptied_yaml_file_leaves_the_consumers_config_unchanged(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "excluded.yaml").write_text("a: 1\n")

        self.stage(exclude_files=["excluded.yaml"])

        assert (ha_config_root / "excluded.yaml").read_text() == "a: 1\n"

    def test_fake_secrets_become_the_staged_secrets_when_there_are_no_real_ones(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "fakesecrets.yaml").write_bytes(b"token: fake\r\n")

        staged = self.stage()

        assert (staged / "secrets.yaml").read_bytes() == b"token: fake\r\n"
        assert (staged / "fakesecrets.yaml").read_bytes() == b"token: fake\r\n"
        assert not (ha_config_root / "secrets.yaml").exists()

    def test_real_secrets_win_over_fake_secrets(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "secrets.yaml").write_text("token: real\n")
        (ha_config_root / "fakesecrets.yaml").write_text("token: fake\n")

        staged = self.stage()

        assert (staged / "secrets.yaml").read_text() == "token: real\n"
        assert (ha_config_root / "secrets.yaml").read_text() == "token: real\n"

    def test_excluded_real_secrets_are_replaced_by_fake_secrets(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "secrets.yaml").write_text("token: real\n")
        (ha_config_root / "fakesecrets.yaml").write_text("token: fake\n")

        staged = self.stage(exclude_files=["secrets.yaml"])

        assert (staged / "secrets.yaml").read_text() == "token: fake\n"
        assert (ha_config_root / "secrets.yaml").read_text() == "token: real\n"

    def test_a_glob_can_exclude_the_real_secrets(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "secrets.yaml").write_text("token: real\n")
        (ha_config_root / "fakesecrets.yaml").write_text("token: fake\n")

        staged = self.stage(exclude_files=["secrets.*"])

        assert (staged / "secrets.yaml").read_text() == "token: fake\n"

    def test_excluded_fake_secrets_are_not_substituted(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "fakesecrets.yaml").write_text("token: fake\n")

        staged = self.stage(exclude_files=["fakesecrets.yaml"])

        assert not (staged / "secrets.yaml").exists()
        assert (staged / "fakesecrets.yaml").read_bytes() == b""
        assert not (ha_config_root / "secrets.yaml").exists()
        assert (ha_config_root / "fakesecrets.yaml").read_text() == "token: fake\n"

    def test_no_secrets_are_created_when_there_is_no_fake_secrets_file(self, ha_config_root: Path, staging_area: Path) -> None:
        staged = self.stage()

        assert not (staged / "secrets.yaml").exists()
        assert not (ha_config_root / "secrets.yaml").exists()

    def test_fake_secrets_in_a_subdirectory_are_left_where_they_are(self, ha_config_root: Path, staging_area: Path) -> None:
        (ha_config_root / "packages").mkdir()
        (ha_config_root / "packages" / "fakesecrets.yaml").write_text("token: fake\n")

        staged = self.stage()

        assert not (staged / "secrets.yaml").exists()
        assert (staged / "packages" / "fakesecrets.yaml").read_text() == "token: fake\n"
        assert not (staged / "packages" / "secrets.yaml").exists()
        assert sorted(p.name for p in ha_config_root.iterdir()) == ["configuration.yaml", "packages"]
        assert [p.name for p in (ha_config_root / "packages").iterdir()] == ["fakesecrets.yaml"]

    @pytest.mark.parametrize(
        ("real", "fake", "excluded", "expected"),
        [
            (False, True, [], "from fakesecrets.yaml"),
            (True, True, [], "own secrets.yaml"),
            (True, True, ["secrets.yaml"], "from fakesecrets.yaml"),
            (False, False, [], "none"),
            (False, True, ["fakesecrets.yaml"], "none"),
        ],
        ids=["fake only", "real wins", "real excluded", "neither", "fake excluded"],
    )
    def test_logs_where_the_staged_secrets_came_from(
        self, ha_config_root: Path, staging_area: Path, caplog: pytest.LogCaptureFixture, real: bool, fake: bool, excluded: list[str], expected: str
    ) -> None:
        if real:
            (ha_config_root / "secrets.yaml").write_text("token: real\n")
        if fake:
            (ha_config_root / "fakesecrets.yaml").write_text("token: fake\n")

        with caplog.at_level(logging.DEBUG):
            self.stage(exclude_files=excluded)

        messages = [r.getMessage() for r in caplog.records if "Staged secrets" in r.getMessage()]
        assert len(messages) == 1
        assert expected in messages[0]

    def test_a_failure_to_copy_fake_secrets_is_a_staging_error_and_cleans_up(self, ha_config_root: Path, staging_area: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        (ha_config_root / "fakesecrets.yaml").write_text("token: fake\n")
        real_copy2 = shutil.copy2

        def failing_copy2(src: Any, dst: Any, **kwargs: Any) -> Any:
            if Path(dst).name == "secrets.yaml":
                raise OSError("disk full")
            return real_copy2(src, dst, **kwargs)

        monkeypatch.setattr(shutil, "copy2", failing_copy2)

        with pytest.raises(PersistentEntityError, match="Failed to stage Home Assistant configuration"):
            self.stage()

        assert list(staging_area.iterdir()) == []

    def test_persistent_entities_are_included_by_the_staged_configuration(self, ha_config_root: Path, staging_area: Path) -> None:
        entities = ha_config_root.parent / "entities.yaml"
        entities.write_text("input_boolean:\n  flag:\n")

        staged = self.stage(persistent_entities_path=str(entities))

        included = list(staged.glob("_harness_persistent_entities_*.yaml"))
        assert len(included) == 1
        assert included[0].read_text() == "input_boolean:\n  flag:\n"
        assert f"test_harness: !include {included[0].name}" in (staged / "configuration.yaml").read_text()

    @pytest.mark.parametrize(
        "after_packages",
        [
            "  country: GB\n",
            "  allowlist_external_dirs:\n    - /config\n",
            "  customize:\n    light.porch:\n      friendly_name: Porch\n",
            "\n  # Location\n\n  country: GB\n",
        ],
        ids=["scalar", "list", "mapping", "scalar after comments and blank lines"],
    )
    def test_persistent_entities_join_packages_that_another_key_follows(self, ha_config_root: Path, staging_area: Path, after_packages: str) -> None:
        original = f"homeassistant:\n  packages:\n    heating: !include heating.yaml\n{after_packages}"

        self.assert_only_the_harness_package_is_added(ha_config_root, original)

    @pytest.mark.parametrize(
        "original",
        [
            "homeassistant:\n  packages:\n    heating: !include heating.yaml\n",
            "homeassistant:\n  packages:\n    heating: !include heating.yaml\nlogger:\n  default: info\n",
            "homeassistant:\n  packages:\n  country: GB\n",
            "homeassistant:\n  packages: {heating: !include heating.yaml}\n  country: GB\n",
            "homeassistant:\n  country: GB\nlogger:\n  default: info\n",
            "homeassistant:\n  packages:\n    heating: !include heating.yaml",
            "homeassistant:\n  packages: ~\n  country: GB\n",
            "homeassistant:\n  packages: null  # none yet\n",
            "homeassistant:\n  packages:\n    ~\n  country: GB\n",
            "homeassistant: ~\nlogger:\n  default: info\n",
        ],
        ids=[
            "last key",
            "before a top-level key",
            "empty before a key",
            "flow style before a key",
            "missing",
            "last key without a newline",
            "tilde before a key",
            "null with a comment",
            "tilde on its own line",
            "homeassistant tilde",
        ],
    )
    def test_persistent_entities_join_packages_of_every_other_shape(self, ha_config_root: Path, staging_area: Path, original: str) -> None:
        self.assert_only_the_harness_package_is_added(ha_config_root, original)

    @pytest.mark.parametrize(
        "original",
        [
            "packages:\n  heating: !include heating.yaml\ncountry: GB\n",
            "packages:\n  heating: !include heating.yaml\n",
            "packages:\n  heating: !include heating.yaml",
            "country: GB\n",
            "country: GB",
        ],
        ids=["before a key", "last key", "last key without a newline", "missing", "missing without a newline"],
    )
    def test_persistent_entities_join_packages_in_an_included_homeassistant_file(self, ha_config_root: Path, staging_area: Path, original: str) -> None:
        (ha_config_root / "configuration.yaml").write_text("homeassistant: !include core.yaml\n")
        (ha_config_root / "core.yaml").write_text(original)

        staged, entities_filename = self.stage_with_entities(ha_config_root)

        assert parse_config((staged / "core.yaml").read_text()) == with_harness_package(parse_config(original), entities_filename)

    def stage_with_entities(self, ha_config_root: Path) -> tuple[Path, str]:
        """Stage with a persistent entities file, returning the staged directory and the file's name there."""
        entities = ha_config_root.parent / "entities.yaml"
        entities.write_text("input_boolean:\n  flag:\n")

        staged = self.stage(persistent_entities_path=str(entities))

        [included] = staged.glob("_harness_persistent_entities_*.yaml")
        return staged, included.name

    def assert_only_the_harness_package_is_added(self, ha_config_root: Path, original: str) -> None:
        (ha_config_root / "configuration.yaml").write_text(original)

        staged, entities_filename = self.stage_with_entities(ha_config_root)

        expected = parse_config(original)
        expected["homeassistant"] = with_harness_package(expected["homeassistant"] or {}, entities_filename)
        expected["ha_test_harness"] = None
        assert parse_config((staged / "configuration.yaml").read_text()) == expected

    def test_an_existing_harness_component_is_replaced_with_a_warning(self, ha_config_root: Path, staging_area: Path, caplog: pytest.LogCaptureFixture) -> None:
        stale = ha_config_root / "custom_components" / "ha_test_harness"
        stale.mkdir(parents=True)
        (stale / "stale.txt").write_text("old")

        with caplog.at_level(logging.WARNING):
            staged = self.stage()

        assert "will be overwritten" in caplog.text
        assert (staged / "custom_components" / "ha_test_harness" / "manifest.json").is_file()


class TestPersistentEntitiesFile:
    @pytest.mark.parametrize(
        ("content", "message"),
        [(None, "not found"), ("key: [unclosed\n", "Invalid YAML"), ("", "non-empty YAML mapping"), ("- a\n- b\n", "non-empty YAML mapping")],
        ids=["missing", "invalid YAML", "empty", "a list"],
    )
    def test_a_bad_file_is_rejected_before_anything_starts(self, ha_config_root: Path, content: str | None, message: str, fake_docker_cli: FakeDockerCli) -> None:
        entities = ha_config_root.parent / "entities.yaml"
        if content is not None:
            entities.write_text(content)

        with pytest.raises(PersistentEntityError, match=message):
            DockerComposeManager(persistent_entities_path=str(entities))

        assert fake_docker_cli.calls == []

    def test_a_directory_is_rejected(self, ha_config_root: Path) -> None:
        with pytest.raises(PersistentEntityError, match="not a file"):
            DockerComposeManager(persistent_entities_path=str(ha_config_root))


@pytest.fixture
def started(ha_config_root: Path, staging_area: Path, docker_cli: FakeDockerCli) -> DockerComposeManager:
    manager = DockerComposeManager()
    manager.start()
    return manager


class TestContainerFiles:
    def test_reads_a_file_from_the_container(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "cat", "/shared_data/.ha_token", stdout="the-token\n")

        assert started.read_container_file("homeassistant", "/shared_data/.ha_token") == "the-token"

    def test_reading_an_empty_file_is_an_error(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "cat", stdout="")

        with pytest.raises(DockerError, match="is empty"):
            started.read_container_file("homeassistant", "/shared_data/.ha_token")

    def test_a_failed_read_carries_docker_s_stderr(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", HA_CONTAINER_NAME, "cat", stderr="cat: no such file", returncode=1)

        with pytest.raises(DockerError, match="no such file"):
            started.read_container_file("homeassistant", "/missing")

    def test_reading_from_an_unknown_service_is_an_error(self, started: DockerComposeManager) -> None:
        with pytest.raises(DockerError, match="No container found for service mqtt"):
            started.read_container_file("mqtt", "/x")

    def test_reading_without_docker_installed_says_so(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.without_docker()

        with pytest.raises(DockerError, match="'docker' command not found"):
            started.read_container_file("homeassistant", "/x")

    def test_writes_a_file_atomically_through_stdin(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", "-i")

        started.write_container_file("homeassistant", "/config/it's here.yaml", "content")

        call = docker_cli.calls[-1]
        assert call[:5] == ["docker", "exec", "-i", HA_CONTAINER_NAME, "sh"]
        assert call[-1] == "cat > '/config/it'\"'\"'s here.yaml.tmp' && mv '/config/it'\"'\"'s here.yaml.tmp' '/config/it'\"'\"'s here.yaml'"
        assert docker_cli.kwargs[-1]["input"] == "content"

    def test_a_failed_write_carries_docker_s_stderr(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", "-i", stderr="read-only file system", returncode=1)

        with pytest.raises(DockerError, match="read-only file system"):
            started.write_container_file("homeassistant", "/config/x", "content")

    def test_writing_without_docker_installed_says_so(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.without_docker()

        with pytest.raises(DockerError, match="'docker' command not found"):
            started.write_container_file("homeassistant", "/config/x", "content")

    def test_writing_when_nothing_is_running_does_nothing(self, ha_config_root: Path, fake_docker_cli: FakeDockerCli) -> None:
        DockerComposeManager().write_container_file("homeassistant", "/config/x", "content")

        assert fake_docker_cli.calls == []


class TestContainersHealthy:
    def test_is_false_before_start(self, ha_config_root: Path, fake_docker_cli: FakeDockerCli) -> None:
        assert DockerComposeManager().containers_healthy() is False

    def test_is_true_when_every_container_is_running_and_healthy(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on_compose("ps", stdout=compose_ps_line(State="running", Health="healthy"))

        assert started.containers_healthy() is True

    @pytest.mark.parametrize(
        ("state", "health"),
        [("exited", "healthy"), ("running", "unhealthy"), ("running", "starting")],
    )
    def test_is_false_when_a_container_has_stopped_or_is_not_healthy(self, started: DockerComposeManager, docker_cli: FakeDockerCli, state: str, health: str) -> None:
        docker_cli.on_compose("ps", stdout=compose_ps_line(State=state, Health=health))

        assert started.containers_healthy() is False

    def test_is_false_when_compose_cannot_be_asked(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on_compose("ps", returncode=1)

        assert started.containers_healthy() is False


class TestDiagnostics:
    def test_collects_every_diagnostic_section_and_the_test_that_triggered_it(self, started: DockerComposeManager) -> None:
        diagnostics = started.get_container_diagnostics(test_name="tests/test_x.py::test_y", test_duration=1.5)

        for expected in (
            "Test: tests/test_x.py::test_y",
            "Duration: 1.50s",
            "CPU",
            "OOMKilled=false",
            "run_default",
            "LISTEN 8123",
            "Home Assistant API reachable: HTTP 200",
            "/api/states: HTTP 200",
            "Docker health and API reachability agree (both healthy/reachable)",
            "Home Assistant started",
            "END DIAGNOSTICS",
        ):
            assert expected in diagnostics

    def test_a_daemon_that_answers_nothing_still_yields_a_report(self, ha_config_root: Path, fake_docker_cli: FakeDockerCli) -> None:
        fake_docker_cli.on("docker", returncode=1, stderr="daemon down")

        diagnostics = DockerComposeManager().get_container_diagnostics()

        assert "Failed to get docker stats" in diagnostics
        assert "HA container not found" in diagnostics
        assert diagnostics.endswith("END DIAGNOSTICS ==========")

    def test_flags_a_health_check_that_disagrees_with_the_api(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "inspect", "--format", "{{.State.Health.Status}}", stdout="unhealthy\n")

        diagnostics = started.get_container_diagnostics()

        assert "Docker reports unhealthy but API is reachable" in diagnostics

    def test_an_unreachable_api_is_reported_without_raising(self, started: DockerComposeManager, docker_cli: FakeDockerCli, monkeypatch: pytest.MonkeyPatch) -> None:
        def refuse_connection(_url: str, **_kwargs: Any) -> None:
            raise requests.ConnectionError

        monkeypatch.setattr(requests, "get", refuse_connection)

        diagnostics = started.get_container_diagnostics()

        assert "Home Assistant API UNREACHABLE: Connection refused" in diagnostics
        assert "/api/states: CONNECTION REFUSED" in diagnostics
        assert "API Reachable: no" in diagnostics

    def test_reads_from_a_stopped_container_s_logs(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on_compose("ps", stdout=compose_ps_line(Status="Exited (1) 3 seconds ago", ExitCode=1, Ports=""))
        docker_cli.on("docker", "logs", stdout="", stderr="Traceback: boom")

        diagnostics = started.get_container_diagnostics()

        assert "Exit Code: 1" in diagnostics
        assert "Traceback: boom" in diagnostics


class TestDiagnosticsCollectors:
    """Each diagnostic section, observed through ``get_container_diagnostics`` with only Docker and HTTP faked."""

    def test_inspects_every_network_the_compose_project_uses(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        project = next(call[3] for call in docker_cli.calls if call[:3] == ["docker", "compose", "-p"])

        diagnostics = started.get_container_diagnostics()

        assert ["docker", "network", "ls", "--filter", f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"] in docker_cli.calls
        assert ["docker", "network", "inspect", "run_default"] in docker_cli.calls
        assert ["docker", "network", "inspect", "run_isolated"] in docker_cli.calls
        assert "DOCKER NETWORK STATE" in diagnostics
        assert "run_default" in diagnostics

    def test_a_project_without_networks_is_reported(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "network", "ls", stdout="\n")

        assert "No Docker networks found for the compose project" in started.get_container_diagnostics()

    def test_a_failing_network_listing_is_reported(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "network", "ls", stderr="daemon unhappy", returncode=1)

        assert "Failed to inspect Docker network: daemon unhappy" in started.get_container_diagnostics()

    def test_a_failing_network_inspect_is_reported(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "network", "inspect", stderr="network not found", returncode=1)

        assert "Failed to inspect Docker network: network not found" in started.get_container_diagnostics()

    def test_runs_the_in_container_commands_in_the_home_assistant_container(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", stdout="PID COMMAND\n1 python3 -m homeassistant")

        diagnostics = started.get_container_diagnostics()

        exec_calls = [call for call in docker_cli.calls if call[:2] == ["docker", "exec"]]
        assert len(exec_calls) == 2
        assert all(call[2] == HA_CONTAINER_NAME for call in exec_calls)
        assert "TCP CONNECTION STATE" in diagnostics
        assert "HA PROCESS STATE" in diagnostics
        assert "python3 -m homeassistant" in diagnostics

    def test_a_failing_in_container_command_reports_its_stderr(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "exec", stderr="exec failed", returncode=1)

        assert "exec failed" in started.get_container_diagnostics()

    def test_probes_each_endpoint_and_reports_its_response_time(self, started: DockerComposeManager) -> None:
        diagnostics = started.get_container_diagnostics()

        assert re.findall(r"^(/\S*): HTTP 200 \(\d+\.\d\ds\)$", diagnostics, re.MULTILINE) == ["/api/", "/api/states", "/"]

    def test_a_timing_out_api_is_reported_and_contradicts_a_healthy_container(self, started: DockerComposeManager, monkeypatch: pytest.MonkeyPatch) -> None:
        def time_out(_url: str, **_kwargs: Any) -> None:
            raise requests.Timeout

        monkeypatch.setattr(requests, "get", time_out)

        diagnostics = started.get_container_diagnostics()

        assert "Request timed out after 10s" in diagnostics
        assert "/api/states: TIMEOUT" in diagnostics
        assert "Docker reports healthy but API is unreachable" in diagnostics

    def test_a_failing_health_inspect_is_reported(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "inspect", "--format", "{{.State.Health.Status}}", stderr="no such container", returncode=1)

        assert "Failed to get Docker health status: no such container" in started.get_container_diagnostics()

    def test_reads_the_extended_logs_of_the_home_assistant_container(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "logs", "--tail=500", HA_CONTAINER_ID, stdout="recent lines")
        docker_cli.on("docker", "logs", "--since=2m", HA_CONTAINER_ID, stdout="last two minutes")

        diagnostics = started.get_container_diagnostics()

        assert "--- Last 500 lines ---\nrecent lines" in diagnostics
        assert "--- Last 2 minutes ---\nlast two minutes" in diagnostics

    def test_empty_extended_logs_say_so(self, started: DockerComposeManager, docker_cli: FakeDockerCli) -> None:
        docker_cli.on("docker", "logs")

        diagnostics = started.get_container_diagnostics()

        assert "--- Last 500 lines ---" not in diagnostics
        assert "EXTENDED HA LOGS (LAST 500 LINES + LAST 2 MINUTES) ==========" + chr(10) + "<<empty>>" in diagnostics

    @pytest.mark.parametrize("purpose", ["TCP state collection", "API probing", "health check correlation", "extended logs", "process state collection"])
    def test_a_missing_home_assistant_container_is_reported_by_each_section(self, started: DockerComposeManager, docker_cli: FakeDockerCli, purpose: str) -> None:
        docker_cli.on_compose("ps")

        assert f"HA container not found for {purpose}" in started.get_container_diagnostics()
