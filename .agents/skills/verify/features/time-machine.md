# ⏩ Time machine

A test moves Home Assistant's clock forward to fire time-based automations without waiting in real time.

## Sub-features

- `tm-fast-forward` advances by a `timedelta`.
- `tm-jump` jumps to the next matching month, weekday, day of month or time of day.
- `tm-preset` advances to the next sunrise or sunset, with an optional offset.
- `tm-forward-only` rejects a negative delta and any target that is not in the future.

## How to get to it (user POV)

- The session-scoped `time_machine` fixture: `fast_forward(delta)`, `jump_to_next(...)`, `advance_to_preset(preset, offset)`.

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

- **Jump.** `time_machine.jump_to_next(hour=21, minute=59, second=0)`, then `assert_entity_state("input_boolean.night_mode", "off")`. Then `time_machine.fast_forward(timedelta(minutes=2))` and `assert_entity_state("input_boolean.night_mode", "on", timeout=10)`.
- **Preset.** `time_machine.advance_to_preset("sunset", timedelta(minutes=5))`. `get_state("sun.sun")["state"]` is `below_horizon`.
- **Forward only.** `pytest.raises(ValueError)` around `time_machine.fast_forward(timedelta(seconds=-1))` passes.
- **Break it.** Change the automation's `at:` to `"23:00:00"`. The `on` assertion times out and the run exits `1`.
- **Proof.** The `run.sh` evidence log shows the state before and after the jump, read back from HA.

## Gotchas

- Time persists across every test in the session and never goes back. Order tests so each target lies ahead of the last, or use one test per run.
- `jump_to_next` lands on the next occurrence after now, which may be tomorrow; assert on states, not on wall-clock dates.
- The time zone follows HA's configuration, `UTC` by default in a scaffolded project. Set `homeassistant: time_zone:` to try DST behavior.
