# ⏩ Time machine

A test moves Home Assistant's clock forward to fire time-based automations without waiting in real time.

## Sub-features

- `tm-jump` jumps to the next matching time of day, then `fast_forward` advances by a `timedelta`.
- `tm-preset` advances to the next sunrise or sunset, with an optional offset.

## How to get to it (user POV)

- The session-scoped `time_machine` fixture: `jump_to_next(...)`, `fast_forward(delta)`, `advance_to_preset(preset, offset)`.

## Driving it with run.sh

Preconditions:

- The project's `home_assistant/configuration.yaml` adds, below `default_config:`:

  ```yaml
  input_boolean:
    night_mode:
      name: Night mode
  automation:
    - alias: Night mode at 22:00
      triggers:
        - trigger: time
          at: "22:00:00"
      actions:
        - action: input_boolean.turn_on
          target:
            entity_id: input_boolean.night_mode
  ```

Drive both steps in one test, in this order, printing `get_state("input_boolean.night_mode")["state"]` before and after each move.

- **Jump.** `time_machine.jump_to_next(hour=21, minute=59, second=0)`, then `assert_entity_state("input_boolean.night_mode", "off")`. Then `time_machine.fast_forward(timedelta(minutes=2))` and `assert_entity_state("input_boolean.night_mode", "on", timeout=10)`.
- **Preset.** `time_machine.advance_to_preset("sunset", timedelta(minutes=5))`. `get_state("sun.sun")["state"]` is `below_horizon`.
- **Break it.** Change the automation's `at:` to `"23:00:00"`. The run exits `1` and the log shows `did not reach expected conditions within 10s. state did not match 'on' (current: 'off')`.

## Gotchas

- Time persists across every test in the session and never moves backward. Keep the journey in one test, or order tests so each target lies ahead of the last.
- `jump_to_next` lands on the next occurrence at or after now, which may be tomorrow; assert on states, not on wall-clock dates.
- The time zone follows HA's configuration, `UTC` in a scaffolded project.
