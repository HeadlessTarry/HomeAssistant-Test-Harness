# 🔺 Unit test pyramid for the harness's own tests

> **Status:** Active
> **Date:** 2026-12

## 🧭 Context

The harness's only tests were the examples in `examples/`. Each starts real Home Assistant containers, so a full run takes minutes, and every edge case, error path and
message format was tested that way. Coverage was measured from the examples, so the slow suite was also the only coverage gate.

## ✅ Decision

The harness's own tests form a pyramid of two suites:

- **Unit tests** in `tests/` start no container, make no network call and open no HA connection. They fake only the I/O boundaries: `subprocess` (the Docker CLI),
  HTTP requests to the HA REST API, and the WebSocket connection. They also fake the clock that polling and retry loops sleep on, so those loops run instantly.
  Everything else inside the harness runs for real. The custom component, which runs inside HA, is
  unit-tested in-process against the `homeassistant` package.
- **Examples** in `examples/` show each public fixture feature working end to end against real HA, one test per feature or use case, and double as documentation
  for downstream users. Edge cases, error paths, message formatting and similar logic belong in unit tests.

Coverage is measured from the unit tests only, with the Baseline's 90% floor. The examples run without coverage. Code that only runs inside the container, such as
the entrypoint wrapper and the shell scripts, is excluded from coverage with a comment giving the reason.

A bare `pytest` runs the unit tests; the examples run only when named explicitly.

## ⚖️ Considered options

- **Coverage from unit and example tests combined.** Rejected: the examples would keep inflating the figure with Docker-heavy paths, and there would be no pressure
  to move scenarios down the pyramid.
- **Faking the harness's own classes**, such as a fake `HomeAssistant` when testing `TimeMachine`. Rejected: it tests wiring rather than behaviour, and each
  module would need its own fakes instead of sharing one set at the I/O boundaries.

## 📌 Consequences

- Turning coverage back on for the examples would undo this decision; raise the unit coverage instead.
- [0002-docker-for-isolation](0002-docker-for-isolation.md) still holds: it governs what the harness gives downstream users, not how the harness tests itself.
- While the unit suite is being built, the examples keep their coverage gate. The switch to unit-only coverage at 90% happens once the unit suite reaches it.
