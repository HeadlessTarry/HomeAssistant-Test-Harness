#!/usr/bin/env bash
# Run pytest in .verify/projects/<name>/ against live containers and keep the evidence.
# Usage: .agents/skills/verify/scripts/run.sh <name> [extra pytest args...]
# Evidence: .verify/evidence/<name>/<stamp>.log (full output), .xml (JUnit), .exit (exit code).
set -uo pipefail

name="${1:?usage: run.sh <name> [pytest args...]}"
shift
root="$(git rev-parse --show-toplevel)"
proj="$root/.verify/projects/$name"
evidence="$root/.verify/evidence/$name"

if [[ ! -f "$proj/pytest.ini" ]]; then
    echo "missing $proj/pytest.ini (scaffold with new.sh $name)" >&2
    exit 2
fi

mkdir -p "$evidence" "$proj/tmp"
stamp="$(date +%Y%m%dT%H%M%S)"

cd "$proj" || exit 2
env -u HOME_ASSISTANT_CONFIG_ROOT TMPDIR="$proj/tmp" \
    uv run pytest -p no:cacheprovider --log-cli-level=INFO -s \
    --junitxml="$evidence/$stamp.xml" "$@" 2>&1 | tee "$evidence/$stamp.log"
rc="${PIPESTATUS[0]}"

echo "$rc" >"$evidence/$stamp.exit"
echo "evidence: $evidence/$stamp.{log,xml,exit} (pytest exit $rc)"
exit "$rc"
