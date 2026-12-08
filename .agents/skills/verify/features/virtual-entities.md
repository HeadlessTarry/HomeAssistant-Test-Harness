# 🧪 Virtual entities

A test creates a registered entity with `given_an_entity`, shapes it with the builder, changes and asserts its state, and finds it gone in the next test.

## Sub-features

- `ve-create` creates a registered entity in a supported domain with an initial state.
- `ve-builder` sets device class, attributes, area and labels through the chained builder.
- `ve-set-state` changes the state of a created entity.
- `ve-assert` polls a state and attributes with `assert_entity_state`, including lambda predicates.
- `ve-rollback` removes the entity and restores area and label changes after the test.

## How to get to it (user POV)

- `home_assistant.given_an_entity(entity_id, state)` in a test, chained with `.with_device_class()`, `.with_attributes()`, `.in_area()`, `.with_labels()`.
- `home_assistant.set_state(entity_id, state, attributes)` and `home_assistant.assert_entity_state(...)`.

## Driving it with run.sh

Preconditions:

- A scaffolded project with the default `configuration.yaml`.
- Supported domains: `sensor`, `binary_sensor`, `switch`, `light`, `media_player`, `select`.

- **Create and shape.** In `test_a_create`, call `home_assistant.given_an_entity("binary_sensor.test_motion", "off").with_device_class("motion").with_attributes({"icon": "mdi:motion-sensor"})`. `get_state("binary_sensor.test_motion")` returns state `off` with `device_class` `motion` and `icon` `mdi:motion-sensor`.
- **Change and assert.** Call `home_assistant.set_state("binary_sensor.test_motion", "on")`, then `home_assistant.assert_entity_state("binary_sensor.test_motion", "on", expected_attributes={"device_class": "motion"})`. The assertion returns without raising.
- **Predicate.** For a `sensor.test_temp` created at `"21.5"`, `assert_entity_state("sensor.test_temp", lambda s: float(s) > 20)` passes.
- **Rollback.** In a second test, `test_b_gone`, `home_assistant.get_state("binary_sensor.test_motion")` is `None`. Pytest runs tests in file order, so `test_a_` runs first.
- **Break it.** Change the expected state in the assertion to `"off"`. The run exits `1` and the log shows `did not reach expected conditions within 5s. state did not match 'off' (current: 'on')`.
- **Proof.** `run.sh <name>` evidence: the log shows both tests passing on the good run and the mismatch on the broken run; `.exit` holds `0` and `1`.

## Gotchas

- An unsupported domain prefix (for example `input_boolean.`) raises; use `set_state` or persistent entities for other domains.
- `set_state` on an entity that `given_an_entity` did not create writes to the state machine only, without registry entry or cleanup; remove it with `remove_entity`.
- Area and label results live in the entity registry, which the public API does not read. Prove them through an automation or template that targets the area or label.
- Calling `given_an_entity` twice with the same ID updates the state in place; it stays one entity.
- `with_attributes({"friendly_name": ...})` has no effect: the entity's `friendly_name` stays its object ID (`test_motion`).
