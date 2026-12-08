# 📦 Persistent entities

A project lists entities in a YAML file that the harness loads into HA at startup, so every test in the session can use them.

## Sub-features

- `pe-load` loads helpers and template entities from the file named by `ha_persistent_entities_path`.
- `pe-staging` leaves the project's own `configuration.yaml` unchanged.
- `pe-invalid` fails the session at startup when the file is not valid YAML.

## How to get to it (user POV)

- `ha_persistent_entities_path = <file>` in `pytest.ini`, relative to `pytest.ini`.

## Driving it with run.sh

Preconditions:

- `.verify/projects/<name>/persistent_entities.yaml` holds:

  ```yaml
  input_boolean:
    guest_mode:
      name: Guest Mode
      initial: false
  ```

- `pytest.ini` has `ha_persistent_entities_path = persistent_entities.yaml`.

- **Load.** In a test, `assert_entity_state("input_boolean.guest_mode", "off")` passes, and `call_action("input_boolean", "turn_on", {"entity_id": "input_boolean.guest_mode"})` turns it `on`.
- **Original untouched.** After the run, `home_assistant/configuration.yaml` still holds only what you wrote.
- **Invalid file.** Replace the file's content with `input_boolean: [`. The session errors before any test runs and the run exits non-zero.
- **Break it.** Remove the `ha_persistent_entities_path` line. The `off` assertion fails because `input_boolean.guest_mode` does not exist.
- **Proof.** The `run.sh` evidence log shows the entity's state read back, and the startup error on the invalid run.

## Gotchas

- Persistent entities live for the whole session; a test that changes one resets it.
- The staged `configuration.yaml` under `tmp/` includes a generated `_harness_persistent_entities_<uuid>.yaml`, not your file name.
- Template entities need a `unique_id` to enter the entity registry.
