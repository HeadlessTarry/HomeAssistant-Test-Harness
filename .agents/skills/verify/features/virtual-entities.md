# 🧪 Virtual entities

A test creates a registered entity with `given_an_entity`, shapes it with the builder, changes and asserts its state, and finds it gone in the next test.

## Sub-features

- `ve-create` creates a registered entity with an initial state, device class and attributes.
- `ve-set-state` changes the state of a created entity and asserts it.
- `ve-location` assigns the entity to an area, optionally on a floor.
- `ve-rollback` removes the entity after the test.

## How to get to it (user POV)

- `home_assistant.given_an_entity(entity_id, state)` in a test, chained with `.with_device_class()`, `.with_attributes()` and `.in_area(area, floor=...)`.
- `home_assistant.set_state(entity_id, state)` and `home_assistant.assert_entity_state(...)`.

## Driving it with run.sh

Preconditions:

- A scaffolded project with the default `configuration.yaml`.
- Supported domains: `sensor`, `binary_sensor`, `switch`, `light`, `media_player`, `select`, `cover`, `alarm_control_panel`, `person`.

- **Create and shape.** In `test_a_create`, call `home_assistant.given_an_entity("binary_sensor.test_motion", "off").with_device_class("motion").with_attributes({"icon": "mdi:motion-sensor"})`. `get_state("binary_sensor.test_motion")` returns state `off` with `device_class` `motion` and `icon` `mdi:motion-sensor`.
- **Change and assert.** In the same test, call `home_assistant.set_state("binary_sensor.test_motion", "on")`, then `home_assistant.assert_entity_state("binary_sensor.test_motion", "on", expected_attributes={"device_class": "motion"})`. The assertion returns without raising.
- **Locate.** In a test, call `home_assistant.given_an_entity("light.test_landing_lamp", "off").in_area("test_landing", floor="test_upstairs")`, then `home_assistant.call_action("light", "turn_on", {"floor_id": "test_upstairs"})`. `home_assistant.assert_entity_state("light.test_landing_lamp", "on")` passes.
- **Rollback.** In a second test, `test_b_gone`, `home_assistant.get_state("binary_sensor.test_motion")` is `None`. Pytest runs tests in file order, so `test_a_` runs first.
- **Break it.** Change the expected state in the assertion to `"off"`. The run exits `1` and the log shows `did not reach expected conditions within 5s. state did not match 'off' (current: 'on')`.

## Gotchas

- An unsupported domain prefix (for example `input_boolean.`) raises; use persistent entities or config-defined helpers for other domains.
- `with_attributes({"friendly_name": ...})` has no effect: the entity's `friendly_name` stays its object ID (`test_motion`).
