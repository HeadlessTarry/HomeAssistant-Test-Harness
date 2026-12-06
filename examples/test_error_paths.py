"""Unit tests for the harness's error paths: failures that surface as the harness's own exceptions.

These tests need no Docker containers; they exercise file, subprocess and timezone failures with fakes.
"""

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from ha_integration_test_harness import HomeAssistant
from ha_integration_test_harness import conftest as harness_conftest
from ha_integration_test_harness.docker_manager import DockerComposeManager, DockerContainer
from ha_integration_test_harness.exceptions import DockerError, HomeAssistantTimeoutError, PersistentEntityError, TimeMachineError
from ha_integration_test_harness.time_machine import TimeMachine


def _make_manager() -> DockerComposeManager:
    manager = DockerComposeManager.__new__(DockerComposeManager)
    manager._run_id = "testrun123"
    manager._containers = {
        "homeassistant": DockerContainer(
            service="homeassistant",
            name="test-ha-1",
            container_id="abc123",
            url="http://localhost:8123",
            local_port=8123,
            mapped_port=8123,
            status="running",
            health="healthy",
            exit_code=0,
            std_out="",
            std_err="",
        ),
    }
    return manager


class TestPersistentEntitiesFile:
    def test_unreadable_file_raises_persistent_entity_error(self, tmp_path: Path) -> None:
        manager = _make_manager()
        entities = tmp_path / "entities.yaml"
        entities.write_text("sensor: []\n")
        with patch.object(Path, "open", side_effect=OSError("denied")), pytest.raises(PersistentEntityError, match="Cannot read"):
            manager._validate_persistent_entities_file(str(entities))

    def test_invalid_yaml_raises_persistent_entity_error(self, tmp_path: Path) -> None:
        manager = _make_manager()
        entities = tmp_path / "entities.yaml"
        entities.write_text("key: [unclosed\n")
        with pytest.raises(PersistentEntityError, match="Invalid YAML"):
            manager._validate_persistent_entities_file(str(entities))


class TestStagedConfigurationPatching:
    def test_missing_configuration_yaml_raises(self, tmp_path: Path) -> None:
        manager = _make_manager()
        with pytest.raises(PersistentEntityError, match=r"Failed to patch configuration.yaml"):
            manager._patch_configuration_yaml(tmp_path, "entities.yaml")

    def test_unparseable_configuration_yaml_raises(self, tmp_path: Path) -> None:
        manager = _make_manager()
        (tmp_path / "configuration.yaml").write_text("homeassistant: [unclosed\n")
        with pytest.raises(PersistentEntityError, match=r"Failed to parse configuration.yaml"):
            manager._patch_configuration_yaml(tmp_path, "entities.yaml")

    def test_missing_include_file_raises(self, tmp_path: Path) -> None:
        manager = _make_manager()
        with pytest.raises(PersistentEntityError, match="Failed to patch homeassistant include file"):
            manager._patch_homeassistant_include_file(tmp_path / "missing.yaml", "entities.yaml")

    def test_unparseable_include_file_raises(self, tmp_path: Path) -> None:
        manager = _make_manager()
        include = tmp_path / "homeassistant.yaml"
        include.write_text("packages: [unclosed\n")
        with pytest.raises(PersistentEntityError, match="Failed to parse homeassistant include file"):
            manager._patch_homeassistant_include_file(include, "entities.yaml")

    def test_missing_configuration_yaml_blocks_harness_config_injection(self, tmp_path: Path) -> None:
        manager = _make_manager()
        with pytest.raises(PersistentEntityError, match="Failed to inject ha_test_harness config"):
            manager._inject_ha_test_harness_config(tmp_path)

    def test_copy_failure_blocks_custom_integration_injection(self, tmp_path: Path) -> None:
        manager = _make_manager()
        with (
            patch("ha_integration_test_harness.docker_manager.shutil.copytree", side_effect=OSError("disk full")),
            pytest.raises(PersistentEntityError, match="Failed to inject ha_test_harness custom integration"),
        ):
            manager._inject_custom_integration(tmp_path)


class TestConfigRootDetection:
    def test_defaults_to_home_assistant_folder_in_working_directory(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        manager = _make_manager()
        monkeypatch.delenv("HOME_ASSISTANT_CONFIG_ROOT", raising=False)
        monkeypatch.chdir(tmp_path)
        assert manager._detect_ha_config_root() == tmp_path / "home_assistant"


class TestContainerFileTransfer:
    def test_read_failure_raises_docker_error_with_stderr(self) -> None:
        manager = _make_manager()
        failure = subprocess.CalledProcessError(1, "docker", stderr="no such file")
        with patch("ha_integration_test_harness.docker_manager.subprocess.run", side_effect=failure), pytest.raises(DockerError, match="no such file"):
            manager.read_container_file("homeassistant", "/config/x")

    def test_read_without_docker_raises_docker_error(self) -> None:
        manager = _make_manager()
        with patch("ha_integration_test_harness.docker_manager.subprocess.run", side_effect=FileNotFoundError), pytest.raises(DockerError, match="'docker' command not found"):
            manager.read_container_file("homeassistant", "/config/x")

    def test_write_failure_raises_docker_error_with_stderr(self) -> None:
        manager = _make_manager()
        failure = subprocess.CalledProcessError(1, "docker", stderr="read-only")
        with patch("ha_integration_test_harness.docker_manager.subprocess.run", side_effect=failure), pytest.raises(DockerError, match="read-only"):
            manager.write_container_file("homeassistant", "/config/x", "content")

    def test_write_without_docker_raises_docker_error(self) -> None:
        manager = _make_manager()
        with patch("ha_integration_test_harness.docker_manager.subprocess.run", side_effect=FileNotFoundError), pytest.raises(DockerError, match="'docker' command not found"):
            manager.write_container_file("homeassistant", "/config/x", "content")


class TestTimeMachineErrors:
    def test_invalid_timezone_raises_value_error(self) -> None:
        apply_time_change, advance_time, get_current_time_ws = MagicMock(), MagicMock(), MagicMock()
        with pytest.raises(ValueError, match="Invalid timezone"):
            TimeMachine(apply_time_change=apply_time_change, advance_time=advance_time, get_current_time_ws=get_current_time_ws, timezone="Not/AZone")

    def test_fast_forward_failure_raises_time_machine_error(self) -> None:
        advance = MagicMock(side_effect=RuntimeError("websocket closed"))
        machine = TimeMachine(apply_time_change=MagicMock(), advance_time=advance, get_current_time_ws=MagicMock(return_value=datetime(2026, 1, 1)))
        with pytest.raises(TimeMachineError, match="websocket closed"):
            machine.fast_forward(timedelta(hours=1))


class TestHomeAssistantClientFallbacks:
    @staticmethod
    def _client() -> HomeAssistant:
        return HomeAssistant.__new__(HomeAssistant)

    def test_reference_date_falls_back_to_real_utc_date_when_fake_clock_is_unavailable(self) -> None:
        client = self._client()
        with patch.object(client, "ws_time_get", side_effect=RuntimeError("no websocket")):
            assert client._get_reference_date() == datetime.now(UTC).date()

    def test_local_timezone_falls_back_to_utc_when_config_is_unavailable(self) -> None:
        client = self._client()
        with patch.object(client, "get_config", side_effect=RuntimeError("no config")):
            assert client._get_local_timezone() == UTC

    def test_naive_history_timestamp_is_read_as_utc(self) -> None:
        parsed = self._client()._parse_history_timestamp({"last_changed": "2026-01-01T10:00:00"})
        assert parsed == datetime(2026, 1, 1, 10, 0, tzinfo=UTC)


class TestSunPresetErrors:
    def test_unparseable_sun_time_raises_time_machine_error(self) -> None:
        machine = TimeMachine(
            apply_time_change=MagicMock(),
            advance_time=MagicMock(),
            get_current_time_ws=MagicMock(return_value=datetime(2026, 1, 1, tzinfo=UTC)),
            get_entity_state=MagicMock(return_value={"attributes": {"next_rising": "not-a-time"}}),
        )
        with pytest.raises(TimeMachineError, match="Failed to parse sunrise time"):
            machine.advance_to_preset("sunrise")


class TestStartAndStagingErrors:
    def test_missing_config_root_raises_persistent_entity_error(self, tmp_path: Path) -> None:
        manager = _make_manager()
        manager._ha_config_root = tmp_path / "missing"
        with pytest.raises(PersistentEntityError, match="Failed to stage Home Assistant configuration"):
            manager._stage_ha_config_with_entities()

    def test_start_without_docker_raises_docker_error(self, tmp_path: Path) -> None:
        manager = _make_manager()
        manager._ha_image = None
        manager._containers_dir = str(tmp_path)
        with (
            patch.object(manager, "_stage_ha_config_with_entities", return_value=tmp_path),
            patch("ha_integration_test_harness.docker_manager.subprocess.run", side_effect=FileNotFoundError),
            pytest.raises(DockerError, match="'docker' command not found"),
        ):
            manager.start()


class TestIncludeFilePatching:
    def test_packages_mapping_gains_the_test_harness_entry(self, tmp_path: Path) -> None:
        manager = _make_manager()
        include = tmp_path / "homeassistant.yaml"
        include.write_text("packages:\n  other: !include other.yaml\n")
        manager._patch_homeassistant_include_file(include, "entities.yaml")
        assert "test_harness: !include entities.yaml" in include.read_text()

    def test_write_failure_raises_persistent_entity_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        manager = _make_manager()
        include = tmp_path / "homeassistant.yaml"
        include.write_text("packages:\n  other: !include other.yaml\n")
        real_open = Path.open

        def open_read_only(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            if "w" in mode:
                raise OSError("read-only file system")
            return real_open(self, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", open_read_only)
        with pytest.raises(PersistentEntityError, match="Failed to patch homeassistant include file"):
            manager._patch_homeassistant_include_file(include, "entities.yaml")


class TestTimeoutDiagnostics:
    @staticmethod
    def _item(home_assistant: MagicMock | None, docker_manager: MagicMock | None) -> MagicMock:
        item = MagicMock()
        item.nodeid = "examples/test_x.py::test_y"
        item.session.stash = {harness_conftest._home_assistant_key: home_assistant, harness_conftest._docker_manager_key: docker_manager}
        return item

    def test_unreachable_home_assistant_logs_container_diagnostics_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(harness_conftest, "_diagnostics_captured", False)
        home_assistant = MagicMock()
        home_assistant.check_health.return_value = False
        docker_manager = MagicMock()
        item = self._item(home_assistant, docker_manager)
        call = MagicMock(duration=1.5)

        harness_conftest._capture_timeout_diagnostics(item, call)
        harness_conftest._capture_timeout_diagnostics(item, call)

        docker_manager.get_container_diagnostics.assert_called_once_with(test_name="examples/test_x.py::test_y", test_duration=1.5)
        assert harness_conftest._diagnostics_captured is True

    def test_healthy_home_assistant_logs_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(harness_conftest, "_diagnostics_captured", False)
        home_assistant = MagicMock()
        home_assistant.check_health.return_value = True
        docker_manager = MagicMock()

        harness_conftest._capture_timeout_diagnostics(self._item(home_assistant, docker_manager), MagicMock())

        docker_manager.get_container_diagnostics.assert_not_called()

    def test_timeout_failure_marks_the_session_as_failed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(harness_conftest, "_diagnostics_captured", True)
        item = self._item(None, None)
        call = MagicMock(when="call")
        call.excinfo.value = HomeAssistantTimeoutError("timed out")

        harness_conftest.pytest_runtest_makereport(item, call)

        assert item.session.stash[harness_conftest._failure_key] is True
