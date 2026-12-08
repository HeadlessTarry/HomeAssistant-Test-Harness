#!/usr/bin/env bash
# Read-only check that this checkout is ready to drive. Exits non-zero on the first failed check.
# Usage: .agents/skills/verify/scripts/doctor.sh [name]
# With <name>, only containers of .verify/projects/<name>/ count as stranded; without it, any project under .verify/.
set -uo pipefail

to_posix() { cygpath -u "$1" 2>/dev/null || echo "$1"; }
root="$(to_posix "$(git rev-parse --show-toplevel)")"
scope="$root/.verify/${1:+projects/$1/}"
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

# Harness containers whose /config mount sits under the scope were left by an interrupted run, or belong to a live one.
ids="$(docker ps -aq --filter label=com.docker.compose.service=homeassistant)"
stranded=0
if [[ -n "$ids" ]]; then
    # A container can finish between `ps` and `inspect`; its error is noise.
    # shellcheck disable=SC2086
    while read -r project mount; do
        mount_posix="$(to_posix "$mount")"
        if [[ "$mount_posix" == "$scope"* ]]; then
            echo "stranded: compose project $project (mount $mount)"
            stranded=1
        fi
    done < <(docker inspect $ids --format '{{index .Config.Labels "com.docker.compose.project"}} {{range .Mounts}}{{if eq .Destination "/config"}}{{.Source}}{{end}}{{end}}' 2>/dev/null)
fi
[[ "$stranded" == 0 ]] || fail "stranded containers under $scope; see Cleanup in SKILL.md"
echo "ok: no stranded harness containers under $scope"
