# In-process unit test environment, with one Home Assistant version

> **Status:** Active
> **Date:** 2026-12
> **Amends:** [0002 Docker for isolation](0002-docker-for-isolation.md)

## Context

Downstream projects hold much of their logic in template entities, and could test it only against a container: slow to start, and needing time control and entity isolation for every case.

## Decision

A test folder can opt in to a unit test environment: a real Home Assistant inside the test process, one per test, running the bundled `ha_test_harness` component.
It offers the same `HomeAssistant` and `TimeMachine` API by replacing only the connection beneath the client's public methods.

Both environments run one Home Assistant version, chosen by the `ha_version` option or the installed package. It replaces `ha_image`.

## Rejected options

- **The container's template API:** keeps the slow start.
- **`pytest-homeassistant-custom-component`:** its releases trail Home Assistant and pin one version, and it pins pytest and many plugins to exact versions.
- **Separate fixture names:** tests would have to be rewritten to move between environments.

## Consequences

- Template logic is testable without Docker. Automations, scripts, restore behaviour and history still need the container.
- `homeassistant` is an optional extra with a minimum version only, so a downstream project upgrades Home Assistant without a harness release.
- The custom image override is gone: the container always runs the official image.

## Platforms and limitations

- Proven on Windows, and on Linux through CI. macOS is untested.
- The environment relies on Home Assistant internals (the component's patches and the `template` integration's loading functions), which a new release can change.
- The patches are process-wide and restored after each test, so unit tests within one process run one at a time.
