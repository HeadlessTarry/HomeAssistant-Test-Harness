# AGENTS.md

This file provides guidance to AI agents when working with code in this repository.

## 🏠 Overview

A pytest plugin (`ha_integration_test_harness`) for integration testing Home Assistant
configurations using real Docker containers — no mocks — and unit testing template entities
in an in-process Home Assistant.

Cross-repo conventions (issues, labels, worktrees, commit messages, pull requests) live in the Home repo's [AGENTS.md](https://github.com/HeadlessTarry/Token-Effort/blob/main/AGENTS.md); this file does not restate them.

The harness's own tests are two suites: unit tests in `tests/`, which run in-process against the shared I/O fakes in `tests/fakes/`, and examples in `examples/`, which run against real Home Assistant containers. `tests/test_time_machine.py` is the reference pattern for unit tests. See [docs/running-checks.md](docs/running-checks.md#-run-the-tests) for how to run each.

## 🚪 Gate

**Before making changes:** run `./setup_dev_env.sh --skip-checks`.
See **[docs/development_environment.md](docs/development_environment.md)** — When setting up the development environment: prerequisites, install, editable install in another project.

**Before committing:** run `./run_checks.sh` and fix all failures. CI runs the same script.
See **[docs/running-checks.md](docs/running-checks.md)** — When running checks: what each check validates, running a single hook, code style.

## 📚 Documentation

- **[GLOSSARY.md](GLOSSARY.md)** — When understanding domain terminology: virtual entities, persistent entities, test rollback, downstream projects
- **[docs/installation.md](docs/installation.md)** — When installing the harness: pip, poetry, verification, requirements
- **[docs/usage.md](docs/usage.md)** — When getting started: auto-discovery, container lifecycle, configuration requirements
- **[docs/architecture.md](docs/architecture.md)** — When understanding the integration test environment: container layout, startup sequence, parallel execution, HA version
- **[docs/writing-tests.md](docs/writing-tests.md)** — When writing tests: basic patterns, time-based tests, calling actions, polling
- **[docs/persistent-entities.md](docs/persistent-entities.md)** — When you need entities available across multiple tests: YAML configuration, startup behavior, comparison with per-test entities
- **[docs/best-practices.md](docs/best-practices.md)** — When optimizing test patterns: cleanup strategies, factory fixtures, area/label testing
- **[docs/unit-test-environment.md](docs/unit-test-environment.md)** — When working on the unit test environment, template entity unit tests or `ha_version`
- **[docs/fixtures.md](docs/fixtures.md)** — When understanding available fixtures: docker, home_assistant, time_machine
- **[docs/home-assistant-fixture.md](docs/home-assistant-fixture.md)** — When interacting with Home Assistant: entity management, state assertions, action calls, notifications, area/label assignment
- **[docs/time-machine-fixture.md](docs/time-machine-fixture.md)** — When testing time-based automations: forward-only constraint, DST handling, session-scoped persistence, sunrise/sunset presets
- **[docs/troubleshooting.md](docs/troubleshooting.md)** — When encountering issues: common errors, debugging tips
- **[docs/development_environment.md](docs/development_environment.md)** — When setting up or troubleshooting the development environment
- **[docs/running-checks.md](docs/running-checks.md)** — When a check fails, or when adding or changing a hook or check
- **[docs/release_management.md](docs/release_management.md)** — When cutting a release: SemVer rules, the `Create Release` workflow, tag format
- **[CODING_STANDARDS.md](CODING_STANDARDS.md)** — When writing or reviewing changes: judgement-call rules for docs, config and permissions
- **[docs/adr/](docs/adr/)** — When understanding why a design decision was made: architecture decision records

## 🤖 Agent skills

- **[docs/agents/domain.md](docs/agents/domain.md)** — When navigating domain docs: GLOSSARY.md layout, ADR conventions
