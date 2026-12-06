# Installation Guide

## Requirements

- Python 3.14.2 or later
- Docker Engine (running and accessible)
- Docker Compose V2
- A Home Assistant configuration repository

## Installation

Since this is a **pytest plugin** for testing Home Assistant configurations, it should be installed as a **development dependency** in your Home Assistant configuration repository.

### Method 1: uv (Recommended)

Add the harness to your project's `dev` dependency group:

```bash
uv add --dev git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git
```

This writes the dependency to your `pyproject.toml`:

```toml
[dependency-groups]
dev = [
    "ha-integration-test-harness @ git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git",
    # Other dev dependencies (e.g., pytest, ruff, mypy)
]
```

Then install from the lockfile with:

```bash
uv sync --locked
```

### Method 2: requirements-dev.txt

Create a `requirements-dev.txt` file:

```text
ha-integration-test-harness @ git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git
```

Then install with:

```bash
pip install -r requirements-dev.txt
```

### Method 3: Poetry

If you use Poetry:

```bash
poetry add --group dev git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git
```

### Method 4: Direct Install (Not Recommended)

For quick testing only (doesn't add to your project's dependency list):

```bash
pip install git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git
```

## Verification

Verify the installation:

```bash
uv run python -c "import ha_integration_test_harness; print(ha_integration_test_harness.__version__)"
```

## Configuration

No configuration is required. The plugin automatically:

- Registers pytest fixtures when installed
- Detects your repository root
- Mounts your configuration into Docker containers

## Next Steps

- Read the [Usage Guide](usage.md) to learn how to write tests
- Review [Available Fixtures](fixtures.md) to understand what's provided
- Check [Troubleshooting](troubleshooting.md) if you encounter issues
