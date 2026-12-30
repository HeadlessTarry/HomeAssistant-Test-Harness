#!/usr/bin/env bash
# Scaffold a throwaway downstream project at .verify/projects/<name>/.
# Usage: .agents/skills/verify/scripts/new.sh <name>
set -euo pipefail

name="${1:?usage: new.sh <name>}"
root="$(git rev-parse --show-toplevel)"
proj="$root/.verify/projects/$name"

if [[ -e "$proj" ]]; then
    echo "already exists: $proj" >&2
    exit 1
fi

mkdir -p "$proj/home_assistant"

cat >"$proj/pytest.ini" <<'EOF'
[pytest]
# Plugin options go here: ha_version, ha_exclude_files, ha_persistent_entities_path
EOF

cat >"$proj/home_assistant/configuration.yaml" <<'EOF'
default_config:
EOF

cat >"$proj/test_experiment.py" <<'EOF'
"""Scratch experiment. Replace the smoke test with the behavior under verification."""

from ha_integration_test_harness import HomeAssistant


def test_smoke(home_assistant: HomeAssistant) -> None:
    config = home_assistant.get_config()
    print(f"HA version {config['version']}, time zone {config['time_zone']}")
    home_assistant.assert_entity_state("sun.sun", lambda s: s in ("above_horizon", "below_horizon"))
EOF

echo "$proj"
