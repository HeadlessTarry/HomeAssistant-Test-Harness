"""This folder opts into the unit test environment, as a downstream project's folder would."""

from pathlib import Path

import pytest

from ha_integration_test_harness.unit import home_assistant, time_machine

__all__ = ["home_assistant", "time_machine"]


@pytest.fixture(autouse=True)
def config_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A downstream project's configuration root, with one shared macro."""
    (tmp_path / "custom_templates").mkdir()
    (tmp_path / "custom_templates" / "greet.jinja").write_text("{% macro greet(name) %}hello {{ name }}{% endmacro %}", encoding="utf-8")
    (tmp_path / "configuration.yaml").write_text("default_config:\n", encoding="utf-8")
    monkeypatch.setenv("HOME_ASSISTANT_CONFIG_ROOT", str(tmp_path))
    return tmp_path
