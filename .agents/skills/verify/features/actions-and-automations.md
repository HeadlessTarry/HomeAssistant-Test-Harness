# ⚡ Actions and automations

A test calls a Home Assistant action and proves that the automations in the project's own `configuration.yaml` react, reading the result back from HA.

## Sub-features

- `aa-call` calls an action with `call_action(domain, action, data)`.
- `aa-response` calls an action that returns data with `call_action_with_response`.
- `aa-automation` changes a trigger entity and proves a config-defined automation acted.
- `aa-history` proves a past state with `assert_entity_was_in_state`.

## How to get to it (user POV)

- An automation or helper under `home_assistant/configuration.yaml` in the project.
- `home_assistant.call_action(...)`, `home_assistant.call_action_with_response(...)`, `home_assistant.assert_entity_was_in_state(...)` in a test.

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

- **Call an action.** `home_assistant.call_action("input_boolean", "toggle", {"entity_id": "input_boolean.porch_light"})`, then `assert_entity_state("input_boolean.porch_light", "on")`. Toggle it back to `off` before the next step.
- **Fire the automation.** `home_assistant.given_an_entity("binary_sensor.test_porch_motion", "off")`, then `home_assistant.set_state("binary_sensor.test_porch_motion", "on")`. `assert_entity_state("input_boolean.porch_light", "on", timeout=10)` passes.
- **Break it.** Change the automation's `to: "on"` to `to: "unavailable"`. The assertion times out, the run exits `1`, and the log shows the porch light stayed `off`.
- **Proof.** The `run.sh` evidence log shows the action, the state read back, and on the broken run the mismatch.

## Gotchas

- A template entity's state is derived from its source; `set_state` on it has no lasting effect. Call its action or change the source entity.
- Helpers defined in `configuration.yaml` persist for the whole session; reset them at the end of each test that changes them.
- YAML errors in the project's config make HA start without the automation. Assert the automation entity (`automation.porch_light_on_motion`) is `on` before relying on it.
