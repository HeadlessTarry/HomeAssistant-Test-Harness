# Usage Guide

## Overview

The integration test harness provides a complete Docker-based integration test environment for
Home Assistant. Tests run against a real instance, not mocks, ensuring
your configuration works correctly.

## Installation

See [Installation Guide](installation.md) for details.

## Auto-Discovery

When you run tests, the harness:

1. **Checks environment variable**: Looks for `HOME_ASSISTANT_CONFIG_ROOT`
2. **Falls back to subdirectory**: If the environment variable is not set, looks for a `home_assistant/` subdirectory in the current working directory
3. **Validates configuration**: Checks that `configuration.yaml` exists in the Home Assistant root (raises error if missing)
4. **Mounts directory**: Mounts a staged copy of the directory as `/config` in the Home Assistant container

**Note:** You can run tests from any directory by using either:

**Option 1 - Use default directory structure** (recommended):

```text
my-project/
├── home_assistant/          # Home Assistant configuration
│   └── configuration.yaml
└── tests/                  # Your test files
    └── test_integration.py
```

**Option 2 - Set the environment variable explicitly**:

```bash
export HOME_ASSISTANT_CONFIG_ROOT=/path/to/homeassistant/config
pytest
```

If neither the environment variable is set nor the default subdirectory exists, configuration validation will fail.

## Container Lifecycle

- **Session-scoped**: Containers start once per test session and are shared across all tests
- **Automatic cleanup**: Containers are stopped and removed after all tests complete
- **Parallel-safe**: Dynamic port allocation allows multiple test runs concurrently

## Configuration Requirements

Your Home Assistant repository must contain:

- `configuration.yaml` at the root
- Valid Home Assistant configuration structure
- Any referenced files (automations, scripts, templates, etc.)

The harness mounts your entire repository, so all files are available to Home Assistant.

## 🚫 Excluding files

Set `ha_exclude_files` in your pytest configuration to a list of paths or glob patterns, relative to the root of your
Home Assistant configuration, for files the harness must not deploy as they are:

```ini
[pytest]
ha_exclude_files =
    packages/needs_hardware.yaml
    www/*
```

What happens to an excluded file depends on what it is:

- An excluded `.yaml` file is staged as an **empty file**. An explicit `!include` of it still resolves, and it contributes nothing, so an automation defined in it does not exist.
- An excluded file of any other type is left out of the staged configuration.
- An excluded folder is left out, with everything in it.
- Your own configuration directory is never modified.

A directory include such as `!include_dir_list` or `!include_dir_merge_named` over a folder that holds an excluded `.yaml`
file reads that empty file along with the folder's other files.

## 🔑 Secrets

A configuration that uses `!secret` fails to load when `secrets.yaml` is missing, and teams usually keep
the real `secrets.yaml` out of git. To keep a fresh clone or CI run working, put placeholder values in
`fakesecrets.yaml` at the root of your Home Assistant configuration:

```text
home_assistant/
├── configuration.yaml
└── fakesecrets.yaml         # placeholder values for every !secret reference
```

When the harness stages your configuration, it applies these rules:

- If no `secrets.yaml` is staged, the harness copies `fakesecrets.yaml` into the staged configuration as `secrets.yaml`.
- If a `secrets.yaml` is staged, it is used unchanged. A real `secrets.yaml` always wins.
- A file that matches `ha_exclude_files` counts as not staged for this decision. Excluding `secrets.yaml` makes `fakesecrets.yaml` take its place. Excluding `fakesecrets.yaml` stops it from being substituted.
- Only the configuration root is checked. A `fakesecrets.yaml` in a subdirectory is staged as an ordinary file.
- `fakesecrets.yaml` itself is still staged as an ordinary file, and your own configuration directory is never modified.

Make sure `fakesecrets.yaml` defines every secret your configuration references: the harness does not check this.
Run `pytest --log-level=DEBUG` to see which source the staged `secrets.yaml` came from.

The unit test environment reads your configuration in place instead of staging it: see [its secrets rule](unit-test-environment.md#-secrets).

## Documentation

- **[Architecture](architecture.md)** — When understanding the integration test environment: container layout, startup sequence, parallel execution, HA version
- **[Writing Tests](writing-tests.md)** — When writing tests: basic patterns, time-based tests, calling actions, polling
- **[Persistent Entities](persistent-entities.md)** — When you need entities available across multiple tests: YAML configuration, startup behavior, comparison with per-test entities
- **[Best Practices](best-practices.md)** — When optimizing test patterns: cleanup strategies, factory fixtures, area/label testing, time machine isolation
- **[Fixtures Reference](fixtures.md)** — When understanding available fixtures: docker, home_assistant, time_machine
- **[Troubleshooting](troubleshooting.md)** — When encountering issues: common errors, debugging tips
