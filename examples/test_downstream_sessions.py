"""End-to-end test of session-level behaviour, run as a separate downstream pytest session via pytester.

The test builds a scratch downstream project (pytest.ini, home_assistant/) and runs pytest in a subprocess
against it, with real containers. This covers what a single examples session cannot: config auto-discovery from
the working directory, ini options reaching Home Assistant, and container teardown after a failing test.
What the session issues to Docker, startup failures and image overrides are unit-tested in
tests/test_plugin_lifecycle.py.
"""

import json
import subprocess
import threading
from pathlib import Path

import pytest

CONFIG_ROOT_ENV_VARS = ("HOME_ASSISTANT_CONFIG_ROOT", "HA_IMAGE")
TEMP_ENV_VARS = ("TMPDIR", "TEMP", "TMP")


def _containers_mounting(temp_dir: Path) -> set[str]:
    """Names of harness Home Assistant containers whose staged /config mount lives under ``temp_dir``."""
    ids = subprocess.run(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.service=homeassistant"], check=False, capture_output=True, text=True).stdout.split()
    if not ids:
        return set()
    inspected = json.loads(subprocess.run(["docker", "inspect", *ids], check=False, capture_output=True, text=True).stdout or "[]")
    target = str(temp_dir).replace("\\", "/").lower() + "/"
    return {c["Name"] for c in inspected for m in c["Mounts"] if m["Destination"] == "/config" and m["Source"].replace("\\", "/").lower().startswith(target)}


def _run_downstream_session(pytester: pytest.Pytester) -> tuple[pytest.RunResult, set[str]]:
    """Run pytest in the scratch project, returning the result and every container it was seen to start."""
    temp_dir = pytester.path / "tmp"
    seen: set[str] = set()
    done = threading.Event()

    def watch() -> None:
        while not done.wait(2):
            seen.update(_containers_mounting(temp_dir))

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        result = pytester.runpytest_subprocess("-p", "no:cacheprovider", timeout=600)
    finally:
        done.set()
        watcher.join()
    return result, seen


@pytest.fixture
def downstream(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    """A scratch downstream project with no config-root env vars, so the harness must auto-discover it.

    Its temp dir is redirected into the project, so the staged HA config each session mounts identifies
    that session's containers.
    """
    for var in CONFIG_ROOT_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    temp_dir = pytester.path / "tmp"
    temp_dir.mkdir()
    for var in TEMP_ENV_VARS:
        monkeypatch.setenv(var, str(temp_dir))
    return pytester


def _write_ha_config(project: Path, configuration_yaml: str, files: dict[str, str] | None = None) -> None:
    ha_root = project / "home_assistant"
    for rel, content in {"configuration.yaml": configuration_yaml, **(files or {})}.items():
        (ha_root / rel).parent.mkdir(parents=True, exist_ok=True)
        (ha_root / rel).write_text(content)


def test_downstream_session_discovers_config_honours_exclusions_and_tears_down(downstream: pytest.Pytester) -> None:
    """A downstream project's config is found from the working directory, excluded files are not deployed,
    and containers are removed at session end even when a test fails."""
    _write_ha_config(
        downstream.path,
        "default_config:\n\nhomeassistant:\n  packages: !include_dir_named packages\n",
        {
            "packages/kept.yaml": "input_boolean:\n  kept:\n    initial: false\n",
            "packages/excluded.yaml": "input_boolean:\n  excluded:\n    initial: false\n",
        },
    )
    downstream.makefile(".ini", pytest="[pytest]\nha_exclude_files = packages/excluded.yaml\n")
    downstream.makepyfile(
        test_downstream="""
        def test_config_deployed_without_excluded_file(home_assistant):
            home_assistant.assert_entity_state("input_boolean.kept", "off")
            assert home_assistant.get_state("input_boolean.excluded") is None

        def test_failing_test(home_assistant):
            assert False, "deliberate failure"
        """
    )

    result, seen = _run_downstream_session(downstream)

    result.assert_outcomes(passed=1, failed=1)
    assert len(seen) == 1, f"expected one Home Assistant container for this session, saw {seen}"
    assert _containers_mounting(downstream.path / "tmp") == set(), "containers were not torn down"


def test_explicit_include_of_an_excluded_yaml_file_boots_with_the_file_empty(downstream: pytest.Pytester) -> None:
    """An excluded ``.yaml`` file is staged empty, so ``!include`` of it still resolves and defines nothing."""
    _write_ha_config(
        downstream.path,
        "default_config:\n\nhomeassistant:\n  packages:\n    kept: !include packages/kept.yaml\n",
        {
            "packages/kept.yaml": "input_boolean:\n  kept:\n    initial: false\nautomation: !include excluded_automation.yaml\n",
            "packages/excluded_automation.yaml": ("- id: excluded_automation\n  alias: Excluded automation\n  triggers:\n    - trigger: homeassistant\n      event: start\n  actions: []\n"),
        },
    )
    downstream.makefile(".ini", pytest="[pytest]\nha_exclude_files = packages/excluded_automation.yaml\n")
    downstream.makepyfile(
        test_downstream="""
        def test_config_boots_and_the_excluded_automation_does_not_exist(home_assistant):
            home_assistant.assert_entity_state("input_boolean.kept", "off")
            assert home_assistant.get_state("automation.excluded_automation") is None
        """
    )

    result, _ = _run_downstream_session(downstream)

    result.assert_outcomes(passed=1)


def test_directory_includes_over_a_folder_with_an_excluded_yaml_file_still_boot(downstream: pytest.Pytester) -> None:
    """``!include_dir_list`` and ``!include_dir_merge_named`` cope with the empty file an excluded ``.yaml`` file becomes."""
    _write_ha_config(
        downstream.path,
        "default_config:\n\nautomation: !include_dir_list automations\ninput_boolean: !include_dir_merge_named helpers\n",
        {
            "automations/kept.yaml": "id: kept_automation\nalias: Kept automation\ntriggers:\n  - trigger: homeassistant\n    event: start\nactions: []\n",
            "automations/excluded.yaml": "id: excluded_automation\nalias: Excluded automation\ntriggers:\n  - trigger: homeassistant\n    event: start\nactions: []\n",
            "helpers/kept.yaml": "kept:\n  initial: false\n",
            "helpers/excluded.yaml": "excluded:\n  initial: false\n",
        },
    )
    downstream.makefile(".ini", pytest="[pytest]\nha_exclude_files =\n    automations/excluded.yaml\n    helpers/excluded.yaml\n")
    downstream.makepyfile(
        test_downstream="""
        def test_kept_entities_exist_and_excluded_ones_do_not(home_assistant):
            home_assistant.assert_entity_state("input_boolean.kept", "off")
            assert home_assistant.get_state("input_boolean.excluded") is None
            assert home_assistant.get_state("automation.kept_automation") is not None
            assert home_assistant.get_state("automation.excluded_automation") is None
        """
    )

    result, _ = _run_downstream_session(downstream)

    result.assert_outcomes(passed=1)
