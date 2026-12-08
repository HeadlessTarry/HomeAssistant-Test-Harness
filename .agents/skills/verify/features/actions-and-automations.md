# ⚡ Actions and automations

A test calls a Home Assistant action and proves that an automation in the project's own `configuration.yaml` reacts, reading the result back from HA.

## Sub-features

- `aa-call` calls an action with `call_action(domain, action, data)`.
- `aa-automation` changes a trigger entity and proves a config-defined automation acted.

## How to get to it (user POV)

- An automation or helper under `home_assistant/configuration.yaml` in the project.
- `home_assistant.call_action(...)` in a test.

## Driving it with run.sh

Preconditions:

- The project's `home_assistant/configuration.yaml` adds, below `default_config:`:

  ```yaml
  input_boolean:
    porch_light:
      name: Porch light
  automation:
    - alias: Porch light on motion
      triggers:
        - trigger: state
          entity_id: binary_sensor.test_porch_motion
          to: "on"
      actions:
        - action: input_boolean.turn_on
          target:
            entity_id: input_boolean.porch_light
  ```

- **Call an action.** `home_assistant.call_action("input_boolean", "toggle", {"entity_id": "input_boolean.porch_light"})`, then `assert_entity_state("input_boolean.porch_light", "on")`. Toggle it back and assert `off` before the next step.
- **Fire the automation.** `assert_entity_state("automation.porch_light_on_motion", "on")` confirms HA loaded it. Then `home_assistant.given_an_entity("binary_sensor.test_porch_motion", "off")` and `home_assistant.set_state("binary_sensor.test_porch_motion", "on")`. `assert_entity_state("input_boolean.porch_light", "on", timeout=10)` passes.
- **Break it.** Change the automation's `to: "on"` to `to: "unavailable"`. The run exits `1` and the log shows `did not reach expected conditions within 10s. state did not match 'on' (current: 'off')`.

## Gotchas

- `set_state` freezes the entity at the state it sets: a template entity then keeps that state even after its source changes. To prove a template reacts, change its source with `call_action` and leave the template itself alone.
- Helpers defined in `configuration.yaml` persist for the whole session; set them back at the end of each test that changes them.
