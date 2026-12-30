# Home Assistant Integration Test Harness

A pytest plugin that enables integration testing of Home Assistant configurations (automations, templates, scripts, custom entities) against a real but isolated HA instance: in Docker for integration tests, or inside the test process for unit tests of template entities.

## Language

**Test harness**:
The pytest plugin itself — the thing that orchestrates both test environments, API clients, virtual entities, and time manipulation to enable testing against a real HA instance.
_Avoid_: Test framework, test library

**Virtual entity**:
A fake entity registered with HA at runtime via websocket commands during test execution.
Created programmatically per-test, destroyed after the test completes.
Provides minimal implementation to satisfy test needs without mocking HA's entity system.
_Avoid_: Mock entity, test entity, dynamic entity

**Area**:
A named location within the property.
_Avoid_: Room, zone

**Floor**:
A level of the property that groups areas. An area sits on at most one floor.
_Avoid_: Level, storey

**Per-test entity**:
A virtual entity created within a test function via `given_an_entity()`.
Automatically destroyed after the test completes.
Synonymous with virtual entity in current usage.
_Avoid_: Test-only entity, temporary entity

**Session-scoped entity**:
An entity defined in YAML by the downstream project, registered with HA during startup (before HA comes online).
Available to all tests in the session.
Currently implemented as "persistent entities" via `ha_persistent_entities_path` config.
_Avoid_: Pre-registered entity, bootstrap entity

**Persistent entity**:
Synonym for session-scoped entity.
The term used in code (`ha_persistent_entities_path`) and documentation.
Registered during container startup, available throughout the test session.
_Avoid_: Bootstrap entity, pre-loaded entity

**Real entity**:
An entity that exists in HA without the harness — from the user's production config, HA native entities (sun.sun, zone.home), or integration-provided entities.
_Avoid_: Production entity, live entity

**Configuration under test**:
The Home Assistant configuration (YAML files for automations, templates, scripts, etc.) deployed into the HA instance. In the unit test environment, it is the template entities a test loads.
This is the combination of the downstream project's configuration files and the running HA instance that interprets them.
_Avoid_: HA config, test subject, system under test

**Injected state**:
State set via `set_state()` on any entity (virtual or real). Automatically rolled back after each test to prevent state leakage.
_Avoid_: Synthetic state, fake state, test state

**Test rollback**:
The automatic cleanup that occurs after each test. Virtual entities are destroyed; real and session-scoped entities have their state and config restored to pre-test values, and areas have their floor restored. Notifications recorded during the test are discarded, persistent notifications are dismissed, and notify stubs are removed. The AI task stub is cleared, AI task calls still waiting on its delay end with an error, and AI task calls recorded during the test are discarded. REST command stubs are removed, and REST command calls recorded during the test are discarded.
_Avoid_: Cleanup, teardown, reset

**Notification**:
A call that the configuration under test makes to an action in the `notify` domain during a test, as the test harness records it: its notification target, message, title and data, in the order the calls were made.
Includes notification clears.
_Avoid_: Notify call, alert, message

**Notification target**:
The full name of the `notify` action a notification is sent to, such as `notify.the_grown_ups` or `notify.mobile_app_pixel_7`.
A notification sent to a notify group, and each notification the group passes on to its members, are separate notifications with separate targets.
_Avoid_: Recipient, device

**Notification clear**:
A notification whose message is the `clear_notification` command.
It removes the earlier notification with the same tag from the device.
_Avoid_: Dismissal, deleting a notification

**Persistent notification**:
A notification that Home Assistant stores and shows in its own UI.
A notification sent to `notify.persistent_notification` creates one.
Not the same as a notification: a notification is the call, and a persistent notification is one possible result of it.
_Avoid_: Notification (when the stored notification is meant)

**Notify stub**:
A stand-in `notify` action declared within a test, for a notification target that does not exist in the Home Assistant under test, such as a mobile app device.
It accepts every notification sent to it.
_Avoid_: Mock notify service, fake device

**AI task stub**:
The outcome a test chooses for `ai_task.generate_data`: the data it returns, an error it raises, and how long it waits before responding.
It applies to every call until test rollback.
_Avoid_: AI mock, fake AI

**AI task call**:
A call that the configuration under test makes to `ai_task.generate_data` during a test, as the test harness records it: its task name, instructions, entity, structure and attachments, in the order the calls were made.
It records what the configuration asked, not what the AI task stub answered, and it is recorded even when the call is still waiting or ends in an error.
_Avoid_: AI request, prompt

**REST command stub**:
The responses a test chooses for one `rest_command` action in the configuration under test, given in order with the last one repeating, and optionally only for requests that match a URL, headers or body.
It applies until test rollback.
_Avoid_: Mock response, fake API

**REST command call**:
A request that the configuration under test makes through a `rest_command` action during a test, as the test harness records it: the action, and the rendered method, URL, headers and body, in the order the requests were made.
_Avoid_: HTTP call, API call

**Deploying configuration**:
Copying HA config files (automations, templates, scripts, session-scoped entity definitions) into the Docker instance during startup, so HA reads them on initialization.
_Avoid_: Deploying config, installing config, loading config

**Fake secrets**:
A `fakesecrets.yaml` file at the root of the downstream project's Home Assistant configuration, holding placeholder values for its `!secret` references.
When deploying configuration, the test harness deploys it as `secrets.yaml` unless a `secrets.yaml` is deployed too; the unit test environment reads it in place. A real `secrets.yaml` always wins.
_Avoid_: Dummy secrets, test secrets

**Dynamically registering virtual entities**:
Creating virtual entities at runtime via websocket commands during test execution, as opposed to deploying configuration at startup.
_Avoid_: Creating test entities, adding entities

**Injecting state**:
Setting entity state via `set_state()` on any entity (virtual or real). Automatically rolled back after each test.
_Avoid_: Manipulating state, faking state, overriding state

**Asserting entity state**:
Verifying that an entity's state or attributes match expected values after triggering an action or deploying configuration.
_Avoid_: Checking state, validating state, verifying state

**Downstream project**:
A project that consumes the test harness to validate its own Home Assistant configuration. Provides configuration files, session-scoped entity definitions, and test scenarios.
_Aliases_: client project, test suite

**Integration test environment**:
The isolated execution context for integration tests: a Docker container running Home Assistant with deployed configuration. Created at session start, destroyed at session end.
_Note_: Docker container is the infrastructure; HA instance is the application running inside it.

**Unit test environment**:
The isolated execution context for unit tests of template entities: a Home Assistant running inside the test process, without a container, holding only the template entities a test loads. Created and destroyed with each test.

**Assertion diagnostics**:
Automatic capture of state change history when `assert_entity_state` fails.
Queries the History API from test-start to assertion-failure, formats the transitions with timestamps and attribute deltas, and appends to the AssertionError message.
_Avoid_: Failure diagnostics, error context, debug output

**State change history**:
A sequence of state/attribute transitions for an entity during a test, captured via the History API.
Each transition includes: timestamp (relative to test-start + absolute), new state value, and attribute deltas (changed/added/removed attributes).
_Avoid_: State log, event history, transition log

**Test start time**:
The timestamp captured at the start of each test (via `pytest_runtest_setup` hook). Used as the start of the History API query window for assertion diagnostics.
_Avoid_: Test begin time, fixture start time

**Retrospective assertion**:
An assertion that queries historical state data rather than polling current state.
Used to verify that an entity entered or remained in a specific state during a past time window.
Implemented via `assert_entity_was_in_state()`.
_Avoid_: Historical assertion, past state check, history query

**Time window**:
A bounded interval of fake-clock time within which a retrospective assertion checks entity history.
Expressed as a pair of `datetime.time` objects (start and end) relative to the fake clock's date.
Supports midnight crossing (if start > end, the window spans into the next day).
_Avoid_: Time range, time period, duration window

**Transition semantics**:
Verification that an entity entered the expected state at some point during the time window.
The default mode for `assert_entity_was_in_state()`.
_Avoid_: Eventual state check, at-least-once check, occurrence check

**Full-duration semantics**:
Verification that an entity remained in the expected state throughout the entire time window.
Enabled by passing `require_full_duration=True` to `assert_entity_was_in_state()`.
_Avoid_: Continuous state check, persistent state check, duration check

**Fake clock**:
The wall clock Home Assistant reads under the test harness. It moves only when a test moves time, and only forward. Reaching any moment of a second reaches all of that second: everything Home Assistant scheduled within it is due.
_Avoid_: Fake time, frozen time, time offset

**Stabilization**:
_Defined term removed._ Previously referred to health check polling after time jumps.
With WebSocket-based time control replacing libfaketime, HA's asyncio event loop no longer
stalls after time manipulation, making defensive stabilization unnecessary.
The `check_health()` method and `is_unresponsive` flag remain for detecting genuine HA crashes.
_Avoid_: Health check, recovery, wait period

## Design Principles

**Test isolation**:
Each test must be independent and not affected by other tests. The integration test environment achieves this through Docker isolation (a separate HA instance per session) and automatic state rollback after each test; the unit test environment through a fresh HA instance per test.

## Known Discrepancies

- **persistent entities** vs **session-scoped entities**:
  The code and config files use "persistent entities" (e.g., `ha_persistent_entities_path`),
  but the conceptual term is "session-scoped entities".
  Both terms are now accepted in GLOSSARY.md.
  Tracking: [GitHub Issue #213](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/213)
