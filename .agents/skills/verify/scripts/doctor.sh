#!/usr/bin/env bash
# Read-only check that this checkout is ready to drive. Exits non-zero on the first failed check.
# Usage: .agents/skills/verify/scripts/doctor.sh
set -uo pipefail

to_posix() { cygpath -u "$1" 2>/dev/null || echo "$1"; }
root="$(to_posix "$(git rev-parse --show-toplevel)")"
fail() {
    echo "FAIL: $*" >&2
    exit 1
}

plugin="$(cd "$root" && uv run python -c "import ha_integration_test_harness as h; print(h.__file__)" 2>/dev/null)" ||
    fail "plugin not importable; run ./setup_dev_env.sh --skip-checks"
plugin_posix="$(to_posix "$plugin")"
[[ "$plugin_posix" == "$root/src/"* ]] || fail "plugin loads from $plugin, outside $root/src/"
echo "ok: plugin loads from this checkout ($plugin)"

docker_version="$(docker info --format '{{.ServerVersion}}' 2>/dev/null)" || fail "Docker daemon unreachable"
echo "ok: Docker server $docker_version"

# Harness containers whose /config mount sits under this checkout's .verify/ were left by an interrupted run.
ids="$(docker ps -aq --filter label=com.docker.compose.service=homeassistant)"
stranded=0
if [[ -n "$ids" ]]; then
    # shellcheck disable=SC2086
    while read -r project mount; do
        mount_posix="$(to_posix "$mount")"
        if [[ "$mount_posix" == "$root/.verify/"* ]]; then
            echo "stranded: compose project $project (mount $mount)"
            stranded=1
        fi
    done < <(docker inspect $ids --format '{{index .Config.Labels "com.docker.compose.project"}} {{range .Mounts}}{{if eq .Destination "/config"}}{{.Source}}{{end}}{{end}}')
fi
[[ "$stranded" == 0 ]] || fail "stranded containers from this checkout; see Cleanup in SKILL.md"
echo "ok: no stranded harness containers from this checkout"
