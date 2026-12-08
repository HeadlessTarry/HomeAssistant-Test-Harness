# 📦 Persistent entities

A project lists entities in a YAML file that the harness loads into HA at startup, so every test in the session can use them.

## Sub-features

- `pe-load` loads the entities from the file named by `ha_persistent_entities_path`.
- `pe-staging` leaves the project's own `configuration.yaml` unchanged.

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

- `pytest.ini` has `ha_persistent_entities_path = persistent_entities.yaml` appended.

- **Load.** In a test, `assert_entity_state("input_boolean.guest_mode", "off")` passes, and `call_action("input_boolean", "turn_on", {"entity_id": "input_boolean.guest_mode"})` turns it `on`. The log shows `Loaded persistent entities file`.
- **Original untouched.** After the run, `home_assistant/configuration.yaml` still holds only `default_config:`.
- **Break it.** Remove the appended `ha_persistent_entities_path = persistent_entities.yaml` line; the scaffold's comment line names the option too and can stay. The run exits `1` and the log shows `Entity input_boolean.guest_mode not found`.

## Gotchas

- Persistent entities live for the whole session; set one back at the end of a test that changes it.
- While a run is live, the staged config sits in `tmp/ha_test_config_<random>/` and includes your file as `_harness_persistent_entities_<uuid>.yaml`. The plugin removes it at session end.
