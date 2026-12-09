#!/usr/bin/env bash
set -euo pipefail

echo "✅ Running hook checks..."
# no-commit-to-branch guards commits, not code; skip it so checks also pass on main.
SKIP=no-commit-to-branch uv run --locked prek run --all-files

echo ""
echo "🔗 Checking Markdown links, external URLs included..."
uv run --locked prek run check-markdown-links-online --all-files --hook-stage manual

echo ""
echo "🧪 Running unit tests with coverage..."
# The harness is a pytest plugin, so measure with `coverage run -m pytest`: `pytest --cov`
# starts measuring after the plugin is imported and would miss its import-time lines.
# Unit coverage is printed without a gate; the example run below holds the gate (ADR 0013).
uv run --locked coverage run -m pytest tests/
uv run --locked coverage report

echo ""
echo "🧪 Running example tests with coverage..."
if [[ ! -f .env ]]; then
    echo "❌ .env not found. Example tests require a configured environment."
    echo "   Please run ./setup_dev_env.sh to generate .env before running run_checks.sh."
    exit 1
fi
# The floor is the coverage the examples alone measure (64%), now that Docker-manager, plugin, client and entity-builder edge cases are unit-tested (ADR 0013);
# it was 74% when the gate was added. The gate moves to unit-test coverage at 90% once the unit suite reaches it.
COVERAGE_FLOOR=64
uv run --locked --env-file .env coverage run -m pytest examples/
uv run --locked coverage report --fail-under="$COVERAGE_FLOOR"
uv run --locked coverage xml

echo ""
echo "📦 Building package distribution..."
uv run --locked python -m build

echo ""
echo "🔍 Testing package installation..."
# Install the built wheel in a temporary way to test it
WHEEL_FILE=$(find dist -name '*.whl' -printf '%T@ %p\n' | sort -rn | head -n1 | cut -d' ' -f2-)
uv pip install --force-reinstall "$WHEEL_FILE"
uv run --no-sync python -c "import ha_integration_test_harness; print(f'Successfully imported version {ha_integration_test_harness.__version__}')"

echo ""
echo "✅ All checks passed!"
