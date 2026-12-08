#!/usr/bin/env bash
# Stop the processes of an interrupted run.sh <name>, found by the evidence path that only that run's command lines carry.
# Usage: .agents/skills/verify/scripts/stop.sh <name>
set -uo pipefail

name="${1:?usage: stop.sh <name>}"
pattern="--junitxml=*.verify/evidence/$name/*"

if command -v powershell >/dev/null 2>&1; then
    # Windows: killing the shell leaves pytest running. Matching only run.sh's own executables spares any shell whose command line holds the pattern.
    powershell -NoProfile -Command "
    \$procs = Get-CimInstance Win32_Process | Where-Object { \$_.Name -in 'uv.exe','pytest.exe','python.exe' -and \$_.CommandLine -like '*$pattern' }
    \$procs | ForEach-Object { Write-Output ('stopping ' + \$_.ProcessId + ' ' + \$_.Name); Stop-Process -Id \$_.ProcessId -Force -ErrorAction SilentlyContinue }
    if (-not \$procs) { Write-Output 'no processes found' }
  "
else
    pkill -f -- "(pytest|python).*--junitxml=.*\.verify/evidence/$name/" && echo "stopped" || echo "no processes found"
fi
