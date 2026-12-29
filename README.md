# 🧪 Home Assistant Integration Test Harness

A pytest plugin for integration testing Home Assistant configurations using Docker containers, and unit testing template entities without one.

[![Continuous Integration][ci-badge]][ci-url]
[![Quality Gate Status][quality-badge]][quality-url]
[![License: MIT][license-badge]][license-url]
[![Python 3.14.2+][python-badge]][python-url]
[![Code style: Ruff][ruff-badge]][ruff-url]

[ci-badge]: https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/actions/workflows/ci.yml/badge.svg
[ci-url]: https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/actions/workflows/ci.yml
[quality-badge]: https://sonarcloud.io/api/project_badges/measure?project=HeadlessTarry_HomeAssistant-Test-Harness&metric=alert_status
[quality-url]: https://sonarcloud.io/summary/new_code?id=HeadlessTarry_HomeAssistant-Test-Harness
[license-badge]: https://img.shields.io/badge/License-MIT-yellow.svg
[license-url]: https://opensource.org/licenses/MIT
[python-badge]: https://img.shields.io/badge/python-3.14.2%2B-blue.svg
[python-url]: https://www.python.org/downloads/
[ruff-badge]: https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json
[ruff-url]: https://github.com/astral-sh/ruff

## ℹ️ About

A pytest plugin (`ha_integration_test_harness`) for integration testing Home Assistant
configurations using real Docker containers — no mocks. Template entities can also be unit-tested in an [in-process Home Assistant](docs/unit-test-environment.md). Tests run against real instances, ensuring
your configuration works correctly in an environment that mirrors production.

## 🗺️ Layout

| Path | Holds |
| --- | --- |
| `src/ha_integration_test_harness/` | The pytest plugin: fixtures, Docker orchestration, the Home Assistant client and the time machine |
| `tests/` | Unit tests for the harness, with shared fakes for its I/O boundaries in `tests/fakes/`. A bare `pytest` runs them |
| `examples/` | Example tests that exercise the plugin against real Home Assistant containers. They run only when named: `pytest examples/` |
| `docs/` | User and developer documentation, and the architecture decision records in `docs/adr/` |
| `.agents/skills/` | Repo-local agent skills, with `.claude/skills` a symlink to them |
| `.github/workflows/` | CI, release and dependency workflows |

## 📚 Documentation

- **[GLOSSARY.md](GLOSSARY.md)** — When understanding domain terminology: virtual entities, persistent entities, test rollback, downstream projects
- **[docs/installation.md](docs/installation.md)** — When installing the harness: pip, poetry, verification, requirements
- **[docs/usage.md](docs/usage.md)** — When getting started: auto-discovery, container lifecycle, configuration requirements
- **[docs/architecture.md](docs/architecture.md)** — When understanding the integration test environment: container layout, startup sequence, parallel execution, HA version
- **[docs/writing-tests.md](docs/writing-tests.md)** — When writing tests: basic patterns, time-based tests, calling actions, polling
- **[docs/persistent-entities.md](docs/persistent-entities.md)** — When you need entities available across multiple tests: YAML configuration, startup behavior, comparison with per-test entities
- **[docs/best-practices.md](docs/best-practices.md)** — When optimizing test patterns: cleanup strategies, factory fixtures, area/label testing
- **[docs/unit-test-environment.md](docs/unit-test-environment.md)** — When unit-testing template entities without a container, or choosing the Home Assistant version
- **[docs/fixtures.md](docs/fixtures.md)** — When understanding available fixtures: docker, home_assistant, time_machine
- **[docs/home-assistant-fixture.md](docs/home-assistant-fixture.md)** — When interacting with Home Assistant: entity management, state assertions, action calls, area/label assignment
- **[docs/time-machine-fixture.md](docs/time-machine-fixture.md)** — When testing time-based automations: forward-only constraint, DST handling, session-scoped persistence, sunrise/sunset presets
- **[docs/troubleshooting.md](docs/troubleshooting.md)** — When encountering issues: common errors, debugging tips
- **[docs/development_environment.md](docs/development_environment.md)** — When setting up the development environment
- **[docs/running-checks.md](docs/running-checks.md)** — When running checks: what each check validates, code style
- **[docs/release_management.md](docs/release_management.md)** — When cutting a release
- **[docs/adr/](docs/adr/)** — When understanding why a design decision was made: architecture decision records

## 🔗 Links

- **Repository**: <https://github.com/HeadlessTarry/HomeAssistant-Test-Harness>
- **Issues**: <https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues>
- **Changelog**: <https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/releases>

## 🤝 Contributing

Contributions are welcome! Please see the [development environment guide](docs/development_environment.md) and the [running checks guide](docs/running-checks.md) for details on:

- Setting up the development environment
- Code standards and style guide
- Running tests and validation

Please read our [Code of Conduct](https://github.com/HeadlessTarry/.github/blob/main/CODE_OF_CONDUCT.md) before contributing.

## 🔒 Security

For security issues, please see our [Security Policy](https://github.com/HeadlessTarry/.github/blob/main/SECURITY.md) for responsible disclosure guidelines.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
