# Home Assistant Fixture

## `home_assistant` (session scope)

Home Assistant API client with automatic authentication and retry logic.

## API

```python
home_assistant.set_state(entity_id: str, state: str, attributes: dict = None) -> None
home_assistant.get_state(entity_id: str) -> dict
home_assistant.get_config() -> dict
home_assistant.assert_entity_state(entity_id: str, expected_state: str | Callable[[str], bool] | None = None, expected_attributes: dict = None, timeout: int = 5) -> None
home_assistant.remove_entity(entity_id: str) -> None
home_assistant.given_an_entity(entity_id: str, state: str, *, attributes: dict = None) -> EntityBuilder
home_assistant.clean_up_test_entities() -> None
home_assistant.restore_entity_config() -> None
home_assistant.call_action(domain: str, action: str, data: dict = None) -> None
home_assistant.given_a_notify_action(action: str) -> None
home_assistant.get_notifications(target: str | None = None, tag: str | None = None) -> list[dict]
home_assistant.assert_notification_sent(target: str, message: str | None = None, title: str | None = None, data: dict | None = None, timeout: int = 5) -> None
home_assistant.assert_notification_cleared(target: str, tag: str, timeout: int = 5) -> None
home_assistant.assert_notification_not_sent(target: str, message: str | None = None, title: str | None = None, data: dict | None = None) -> None
home_assistant.clean_up_notifications() -> None
home_assistant.given_an_ai_task_response(data: Any = <default>, error: str | None = None, delay_seconds: float = 0) -> None
home_assistant.get_ai_task_calls(task_name: str | None = None) -> list[dict]
home_assistant.assert_ai_task_called(task_name: str | None = None, instructions: str | None = None, instructions_containing: str | Sequence[str] | None = None, entity_id: str | None = None, structure: dict | None = None, timeout: int = 5) -> None
home_assistant.clean_up_ai_task() -> None
home_assistant.given_a_rest_command_response(action: str, *responses: RestCommandResponse, when_url: str | None = None, when_headers: dict[str, str] | None = None, when_body: dict | str | None = None) -> None
home_assistant.get_rest_command_calls(action: str | None = None) -> list[dict]
home_assistant.assert_rest_command_called(action: str, url: str | None = None, headers: dict[str, str] | None = None, body: dict | str | None = None, timeout: int = 5) -> None
home_assistant.clean_up_rest_commands() -> None
```

## Usage

```python
def test_home_assistant(home_assistant):
    # Create entity with automatic cleanup
    home_assistant.given_an_entity("switch.test", "on")

    # Get entity state
    state = home_assistant.get_state("switch.test")
    assert state["state"] == "on"

    # Poll until condition is met (with timeout)
    home_assistant.assert_entity_state("timer.test", "idle", timeout=30)

    # Entity is automatically cleaned up after test
```

### Alternative: Manual cleanup

```python
def test_manual_cleanup(home_assistant):
    # Set entity state (manual cleanup required)
    home_assistant.set_state("switch.test", "on")

    # Get entity state
    state = home_assistant.get_state("switch.test")
    assert state["state"] == "on"

    # Manual cleanup
    home_assistant.remove_entity("switch.test")
```

## Methods

### `set_state(entity_id, state, attributes=None)`

Sets the state of an entity.

- If the entity was created in the current test via `given_an_entity()`, the update is routed through the
  bundled `ha_test_harness` integration via WebSocket, which preserves its entity registry registration.
- Otherwise, the state is injected directly via the REST API (`POST /api/states`). REST-injected entities
  are written only to the HA state machine — they are **not** registered in the entity registry.
- A REST-injected state also freezes the entity, so a template entity keeps the injected state instead of
  re-evaluating its template. The harness unfreezes the entity after the test. See
  [Writing Tests](writing-tests.md#actions-vs-set_state-template-entities).

- **entity_id**: Entity ID (e.g., `"switch.test"`)
- **state**: State value (e.g., `"on"`, `"off"`, `"20.5"`)
- **attributes**: Optional dictionary of entity attributes

### `get_state(entity_id)`

Returns entity state as a dictionary with `state`, `attributes`, `last_changed`, etc.

### `get_config()`

Returns the Home Assistant configuration as a dictionary (from `GET /api/config`). Useful for
reading runtime settings such as the configured timezone (`time_zone`), `latitude`, `longitude`,
and `unit_system`. The `time_machine` fixture calls this automatically at session startup to
determine the timezone for `jump_to_next` local-time conversions.

### `assert_entity_state(entity_id, expected_state=None, expected_attributes=None, timeout=5)`

Polls entity state and/or attributes until all conditions are met, or the timeout expires. Raises `AssertionError` if the timeout occurs.
At least one of `expected_state` or `expected_attributes` must be provided.

- **entity_id**: Entity ID (e.g., `"switch.test"`)
- **expected_state**: State value to match exactly (e.g., `"on"`), or a callable predicate that receives the current state string and returns `True` when satisfied.
  Pass `None` (or omit) to skip state checking.
- **timeout**: Maximum seconds to wait (default: 5)
- **expected_attributes**: Optional dictionary of attribute names to expected values. Each value may be an exact value (compared with `==`) or a callable predicate
  that receives the actual attribute value and returns `True` when satisfied. Only the attributes listed here are checked; additional attributes on the entity are ignored.

**Examples:**

```python
# 1. Assert state only
home_assistant.assert_entity_state("switch.test", "on", timeout=10)

# 2. Assert state and attributes
home_assistant.assert_entity_state(
    "light.living_room",
    "on",
    expected_attributes={"brightness": 255, "color_temp": 300},
)

# 3. Assert attributes only (no state check)
home_assistant.assert_entity_state(
    "climate.thermostat",
    expected_attributes={"hvac_action": "heating"},
    timeout=10,
)

# 4. Assert attribute using a lambda predicate
home_assistant.assert_entity_state(
    "sensor.temperature",
    expected_attributes={"unit_of_measurement": lambda u: u in ("°C", "°F")},
)

# 5. Assert multiple attributes
home_assistant.assert_entity_state(
    "media_player.living_room",
    "playing",
    expected_attributes={
        "volume_level": lambda v: v > 0.1,
        "media_title": "My Song",
    },
    timeout=15,
)
```

### `remove_entity(entity_id)`

Removes an entity from Home Assistant.

- If the entity was created via `given_an_entity()`, it is removed via the `ha_test_harness` integration
  WebSocket command, which deletes the entity from both the state machine and the entity registry.
  This is idempotent — if the entity is not found the command still succeeds.
- Otherwise, the entity is removed via the REST API, which removes it from the state machine only.

### `given_an_entity(entity_id, state, *, attributes=None) -> EntityBuilder`

Creates a fully-registered entity for testing with **automatic cleanup**.

Unlike `set_state()`, `given_an_entity()` creates the entity via the bundled `ha_test_harness` custom
integration. The entity is registered in the HA entity registry (it has a `unique_id`), appears in the HA UI,
and supports area/label assignment via the returned builder. The entity is tracked and automatically removed
after the test function completes.

Supported domains: `sensor`, `binary_sensor`, `switch`, `light`, `media_player`, `select`, `cover`, `alarm_control_panel`, `person`.

A virtual `person` counts in `zone.home` the way a real person does. Unless you give an `in_zones` attribute, it is `["zone.home"]` while the state is `home` and `[]` for any other state, and `set_state()` applies the rule again on every call. An `in_zones` that you give wins. See [ADR 0017](adr/0017-person-domain.md).

- **entity_id**: Entity ID (e.g., `"sensor.test_temp"`). The domain prefix must be one of the supported domains listed above.
- **state**: Initial state value (e.g., `"on"`, `"off"`, `"20.5"`)
- **attributes**: Optional attributes to create the entity with, written in the same state write as `state`. The returned builder starts from them, so later `.with_attributes()` and `.with_device_class()` calls merge with them.

Returns an `EntityBuilder` for fluent configuration. See [EntityBuilder](#entitybuilder) below.

If called multiple times with the same `entity_id`, the entity's state (and `attributes`, when given) is updated in place in one write — it is tracked only once.

Pass the attributes that your configuration's templates read as `attributes`, rather than chaining `.with_attributes()`. See [Templates that read attributes](writing-tests.md#templates-that-read-attributes).

**Basic example:**

```python
def test_automation(home_assistant):
    home_assistant.given_an_entity("sensor.test", "42")
    assert home_assistant.get_state("sensor.test")["state"] == "42"
    # No cleanup needed - handled automatically!
```

**With attributes:**

```python
def test_template_reads_an_attribute(home_assistant):
    home_assistant.given_an_entity("switch.schedule_morning_alarm", "on", attributes={"next_trigger": "2026-07-02T08:30:00+00:00"})
```

**With builder chaining:**

```python
def test_area_label_on_per_test_entity(home_assistant):
    home_assistant.given_an_entity("light.test_light", "off").in_area("living_room").with_labels(["night_mode"]).with_attributes({"brightness": 200})

    # Entity exists, is registered, and has area/label assigned
    assert home_assistant.get_state("light.test_light") is not None
    # Both entity and entity config are automatically cleaned up after the test
```

### `clean_up_test_entities()`

Removes all entities created via `given_an_entity()`. This method is called automatically by the test harness after each test function, so you typically don't need to call it manually.

If cleanup fails for some entities, all tracked entities are still removed from tracking, and errors are reported collectively.

### `restore_entity_config()`

Restores all entity area assignments and labels modified by the builder's `in_area()` and `with_labels()` methods to the values they had before the test. It also restores the original floor (including none) of every area that `in_area(..., floor=...)` moved. Floors and areas the harness created are not deleted.
This method is called automatically by the test harness after each test function, so you typically don't need to call it manually.

If restoration fails for some entities, errors are reported collectively.

### `call_action(domain, action, data=None)`

Calls a Home Assistant action (service). This is the standard way to trigger entity behaviour in Home Assistant — for example turning a light on or off —
and is preferred over `set_state()` for entities whose state is derived from other entities.

- **domain**: The service domain (e.g., `"light"`, `"switch"`, `"input_boolean"`)
- **action**: The action to call (e.g., `"turn_on"`, `"turn_off"`, `"toggle"`)
- **data**: Optional dictionary of action data (e.g., `{"entity_id": "light.living_room"}`)

> **Important:** For entities whose state is computed from another entity (e.g., a template `light` whose value is derived from an `input_boolean`), call
> the appropriate action to exercise the real behaviour. `set_state()` on the derived entity overrides and freezes it: the source entity keeps its old state,
> and the derived entity stops following it until the test ends. See [Writing Tests](writing-tests.md#actions-vs-set_state-template-entities) for more detail.

**Example:**

```python
def test_turn_on_light_via_action(home_assistant):
    # Turn on a light via action (preferred approach)
    home_assistant.call_action("light", "turn_on", {"entity_id": "light.living_room"})

    home_assistant.assert_entity_state("light.living_room", "on", timeout=5)
```

## Notifications

The harness records every call to an action in the `notify` domain during a test, so you can assert what an automation or script sent ([ADR 0015](adr/0015-recording-notifications.md)).
A recorded notification is a dict with `action` (the notification target, e.g. `notify.the_grown_ups`), `message`, `title`, `data` (the params exactly as the caller passed them) and `time`.

Recording covers every `notify` action: groups, notify stubs, `notify.persistent_notification`, `notify.send_message` and notification clears (`message: clear_notification`).
Targets match literally. A call to a notify group and each call the group passes on to its members are separate notifications, so with stubs for both members one send to
`notify.the_grown_ups` records three notifications. Filter by `target` when you count.

> **Warning:** Home Assistant drops a notify group's missing members silently, with no error. A group member that does not exist in the integration test environment (such as
> `notify.mobile_app_<device>`) is skipped, and the test sees nothing wrong. Declare a stub for every group member the test cares about.
> A direct call to a missing `notify` action with no stub still fails with `ServiceNotFound`.

### `given_a_notify_action(action)`

Declares a notify stub for the current test: `action` is registered so that calls to it succeed and are recorded. Test rollback removes it.

- **action**: The full action name, e.g. `"notify.mobile_app_pixel_7"`.

Raises `ValueError`, naming the action, when `action` is not in the `notify` domain or already exists in Home Assistant (for example `notify.persistent_notification` or a configured group).

### `get_notifications(target=None, tag=None)`

Returns the notifications recorded since the test began, in call order, as a list of dicts (`action`, `message`, `title`, `data`, `time`).
`time` is a `datetime` from Home Assistant's clock, so it follows the time machine. Pass `target` to keep one notification target, and `tag` to keep notifications whose `data.tag` matches.

### `assert_notification_sent(target, message=None, title=None, data=None, timeout=5)`

Passes when any notification recorded since the test began matches. It polls every second until `timeout`, like `assert_entity_state()`.
Only the params you pass are checked. `data` is compared as a recursive dict subset; lists inside it are compared exactly.

### `assert_notification_cleared(target, tag, timeout=5)`

Same semantics, matching a notification clear: `message == "clear_notification"` and `data.tag == tag`.

### `assert_notification_not_sent(target, message=None, title=None, data=None)`

Fails if any notification recorded so far matches. It does not poll, so it checks what has been recorded at the moment it runs.

When any of these asserts fails, the `AssertionError` lists every notification recorded in the test.

**Example:**

```python
def test_garage_door_alert(home_assistant):
    home_assistant.given_a_notify_action("notify.mobile_app_alice")

    home_assistant.call_action("script", "send_garage_alert")

    home_assistant.assert_notification_sent(
        "notify.mobile_app_alice",
        title="Garage",
        data={"tag": "garage_door", "actions": [{"action": "CLOSE_GARAGE", "title": "Close it"}]},
    )
    assert len(home_assistant.get_notifications(tag="garage_door")) == 1
```

### `clean_up_notifications()`

Discards the recorded notifications, dismisses persistent notifications and removes notify stubs declared with `given_a_notify_action()`.
This method is called automatically by the test harness after each test function, so you typically don't need to call it manually.

## AI tasks

The harness provides its own `ai_task.generate_data` action. With no stub it returns `{"conversation_id": <new UUID>, "data": "Mock AI response"}` at once.
A test changes that with an AI task stub, to test how the configuration copes with an AI call that fails or is slow.
The harness also records every call, so a test can assert what the configuration asked the AI.

### `given_an_ai_task_response(data=<default>, error=None, delay_seconds=0)`

Declares the AI task stub for the current test. From then until test rollback, every `ai_task.generate_data` call behaves as the stub says, whatever its `task_name`, `instructions` or `entity_id`.
Calls are not matched to stubs and there is no queue. A second declaration in the same test replaces the first.

- **data**: Any JSON value (a string, or a dict for a task with a `structure`), returned unchanged as the response's `data`. Defaults to `"Mock AI response"`. `conversation_id` is a fresh UUID on each call.
- **error**: A message. The action raises `HomeAssistantError(<message>)` instead of responding. Cannot be combined with `data`.
- **delay_seconds**: How long the call waits before it responds or raises. The wait runs on the same clock as Home Assistant's own timers: it passes in real seconds, and `time_machine` advances move it forward like a script's `delay` or `wait_for_trigger` timeout.

Raises `ValueError`, before contacting Home Assistant, when both `data` and `error` are given or `delay_seconds` is negative.

**Example:** a script races the AI call against a `wait_for_trigger` with a timeout, and falls back when the AI is too slow or fails:

```python
def test_falls_back_when_the_ai_is_slow(home_assistant, time_machine):
    home_assistant.given_an_ai_task_response(data="Hello", delay_seconds=60)
    home_assistant.call_action("script", "send_notification")

    time_machine.fast_forward(timedelta(seconds=16))  # past the script's 15-second timeout

    home_assistant.assert_notification_sent("notify.mobile_app_alice", message="Default message")


def test_falls_back_when_the_ai_fails(home_assistant):
    home_assistant.given_an_ai_task_response(error="The AI is down")
    home_assistant.call_action("script", "send_notification")

    home_assistant.assert_notification_sent("notify.mobile_app_alice", message="Default message")
```

### `get_ai_task_calls(task_name=None)`

Returns the `ai_task.generate_data` calls recorded since the test began, in call order. Each call is recorded when it arrives, so a call still waiting on the stub's delay, one that test rollback ends and one that ends in the stub's error are all included. The record holds what the caller asked, never the stub's outcome.

- **task_name**: Only return the calls with exactly this task name.

Each call is a dict with `task_name`, `instructions`, `entity_id`, `structure` and `attachments` (each `None` when the caller did not pass it) and `time`, a `datetime` from Home Assistant's clock, so it follows the time machine.

```python
def test_asks_the_ai_about_the_weather(home_assistant):
    home_assistant.call_action("script", "turn_on", {"entity_id": "script.morning_briefing"})

    [call] = home_assistant.get_ai_task_calls(task_name="Weather summary")
    assert "umbrella" in call["instructions"]
```

### `assert_ai_task_called(task_name=None, instructions=None, instructions_containing=None, entity_id=None, structure=None, timeout=5)`

Asserts that a matching call was recorded at some point since the test began. Polls every second until one call matches or the timeout is reached. Only the params you pass are checked, and they must all hold for the same call.

- **task_name**, **instructions**, **entity_id**: Must match exactly.
- **instructions_containing**: A string, or a sequence of strings. Each must be a substring of the call's `instructions`.
- **structure**: Matched as a recursive dict subset, the same way `data` matches in `assert_notification_sent()`. Lists are compared exactly.
- **timeout**: Maximum time to wait in seconds (default: 5).

Raises `AssertionError` when no call matches. The message describes the query and lists every AI task call recorded in the test. There is no `attachments` param: read them through `get_ai_task_calls()`. To check how many calls were made, use `len(home_assistant.get_ai_task_calls())`.

```python
home_assistant.assert_ai_task_called(task_name="Weather summary", instructions_containing=["message", "umbrella"], structure={"summary": {"required": True}})
```

### `clean_up_ai_task()`

Clears the AI task stub, discards the recorded AI task calls, and ends every `ai_task.generate_data` call still waiting on its delay with `HomeAssistantError("AI task stub cleared by test rollback")`, so a stale response cannot reach the next test.
This method is called automatically by the test harness after each test function, so you typically don't need to call it manually.

## REST commands

Home Assistant cannot reach the internet, so a `rest_command` action with no stub fails with a connection error.
A test chooses its responses with a REST command stub, and reads or asserts the requests it made.
The real `rest_command` handler still runs, so the command's URL, header and payload templates render.

### `given_a_rest_command_response(action, *responses, when_url=None, when_headers=None, when_body=None)`

Declares a REST command stub for the current test. Responses are used in order, and the last one repeats until test rollback.

```python
from ha_integration_test_harness import RestCommandResponse

home_assistant.given_a_rest_command_response(
    "rest_command.list_issues",
    RestCommandResponse(content=[]),
    RestCommandResponse(content=[{"number": 12}]),
)
home_assistant.given_a_rest_command_response(
    "rest_command.get_issue",
    RestCommandResponse(status=500, content="oops"),
    when_url="https://api.github.com/repos/o/r/issues/12",
)
```

A `RestCommandResponse` is either:

- `status` (default 200), `content` (default `""`) and `headers`. Dict, list and other non-string content arrives in the automation as parsed JSON; a string arrives as text. A non-200 status is a normal response.
- `error`: `"timeout"` or `"connection"`. The request fails, and Home Assistant raises its own `rest_command` error. It cannot be combined with the others.

The conditions are optional, and every one given must match the request as the command rendered it:

- **when_url**: The full URL, exactly, either as the command renders it or as it is sent. The two differ where sending re-encodes the URL, such as a space in a query.
- **when_headers**: Only the headers listed are checked. Names ignore case; values match exactly.
- **when_body**: A dict matches as a recursive subset of the JSON body, with lists compared exactly. A string matches the whole body exactly.

An action can have several stubs. The most recently declared match wins, and each stub keeps its own place in its sequence.
Declaring the same action and conditions again replaces the earlier stub and restarts its sequence.
When an action has stubs and none matches, the call raises `HomeAssistantError` and logs the request and the conditions tried, with header names only.

The action must exist in the configuration under test. Raises `HomeAssistantClientError` naming the action otherwise, and `ValueError` when no response is given.
Stubs and recording survive `rest_command.reload`.

### `get_rest_command_calls(action=None)`

Returns every request made through a `rest_command` action since the test began, in call order, stubbed or not, whatever its outcome.
A call whose template fails to render makes no request and is not recorded.

- **action**: Only return the calls of this action.

Each call is a dict with `action`, `method`, `url`, `headers`, `body` (text, or `None`) and `time`, a `datetime` from Home Assistant's clock, so it follows the time machine.
`url` is the URL as it is sent, percent-encoded. `headers` holds the values, secrets included.

### `assert_rest_command_called(action, url=None, headers=None, body=None, timeout=5)`

Polls every second until one recorded call matches every param passed, by the same rules as the `when_*` conditions.
Raises `AssertionError` when none does. The message describes the query and lists every recorded REST command call, with header names only.
To check how many calls were made, use `len(home_assistant.get_rest_command_calls(...))`.

```python
home_assistant.assert_rest_command_called("rest_command.add_comment", body={"body": "hello"})
```

### `clean_up_rest_commands()`

Removes the REST command stubs and discards the recorded calls.
This method is called automatically by the test harness after each test function, so you typically don't need to call it manually.

## EntityBuilder

The `EntityBuilder` provides a fluent, chainable API for configuring virtual entities after creation.

### Builder Methods

#### `in_area(area: str, floor: str | None = None) -> Self`

Assigns the entity to an area. Creates the area in the area registry if it doesn't exist.

With `floor` given, the harness also puts the area on that floor, creating the floor in the floor registry if it doesn't exist. With `floor` omitted, the area's current floor is left exactly as it is, so a test that depends on a floor must say so here. An entity can't be on a floor without an area.

```python
home_assistant.given_an_entity("light.test", "off").in_area("living_room")
home_assistant.given_an_entity("light.test", "off").in_area("landing", floor="upstairs")
```

An area that already sits on a floor can be moved to another floor by a test. Putting the same area on two different floors within one test raises `HomeAssistantClientError`; putting it on the same floor again does nothing.

#### `with_labels(labels: list[str]) -> Self`

Assigns labels to the entity. Creates any missing labels in the label registry.

```python
home_assistant.given_an_entity("light.test", "off").with_labels(["night_mode", "security"])
```

#### `with_device_class(device_class: str) -> Self`

Sets the device_class attribute for the entity.

```python
home_assistant.given_an_entity("binary_sensor.test", "off").with_device_class("motion")
```

#### `with_attributes(attributes: dict) -> Self`

Sets custom attributes for the entity. Successive calls merge attributes.

```python
home_assistant.given_an_entity("sensor.test", "20").with_attributes({"unit_of_measurement": "°C", "device_class": "temperature"})
```

### Chaining Example

```python
def test_complex_entity(home_assistant):
    home_assistant.given_an_entity("light.living_room", "off").in_area("living_room").with_labels(["night_mode"]).with_device_class("light").with_attributes({"brightness": 200, "color_temp": 300})

    # Entity is fully configured and will be cleaned up automatically
```
