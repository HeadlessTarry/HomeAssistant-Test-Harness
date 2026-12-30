# 🧫 Unit test environment

The harness has two environments. Both give tests the same `home_assistant` and `time_machine` fixtures.

| | Integration test environment (default) | Unit test environment |
| --- | --- | --- |
| Home Assistant runs | in a Docker container, with your configuration | in the test process, holding only the template entities a test loads |
| Lifetime | one per session | a fresh one per test |
| Start-up | container start | about a second for the first test, far less after |
| Use it for | automations, scripts, wiring, restore behaviour, history | the logic of template entities |

## 📦 Install

Add the `unit` extra, which brings in the `homeassistant` package:

```bash
uv add --dev "ha_integration_test_harness[unit] @ git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git"
```

## 🚪 Opt a folder in

One import in the folder's `conftest.py` puts its tests in the unit test environment:

```python
from ha_integration_test_harness.unit import home_assistant, time_machine
```

Every other folder keeps the container. Both kinds run in one `pytest` session, and a run of unit tests alone needs no Docker.

## ✍️ Write a test

[`examples/unit/`](../examples/unit/test_heating_controller.py) tests a precedence-chain template sensor, one case per layer.

```python
home_assistant.set_state("binary_sensor.window", "on")
home_assistant.given_template_entities("templates/heating.yaml")
home_assistant.assert_entity_state("sensor.heating_reason", "window_open")
```

- `given_template_entities(*definitions)` loads definitions into Home Assistant's `template` integration. Each is a dict in the shape of one item of the
  `template:` list, or the path of a YAML file holding one item or a list of them. A relative path is resolved against the Home Assistant configuration root.
  Variables, `this`, attributes, triggers and `actions:` behave as they do in Home Assistant. An invalid definition fails the test with Home Assistant's message.
- `given_an_action_response(action, response)` stubs an action that a definition calls, such as `weather.get_forecasts`.
- Stubs, areas, labels, actions, state assertions and time travel work as in the integration test environment. Time starts at the current second and only moves forward.

Both new methods raise in the integration test environment.

### ⚠️ Set every input a test depends on

Reading an entity that a test never set is not an error, exactly as in Home Assistant: `states()` returns `unknown`, and filters such as `float(20)` fall back to
their default. A test that forgets an input can therefore pass with a plausible result. Set each input the case depends on, and give each branch an expected value that the defaults cannot produce.

## 📂 What is read from your project

The configuration root is found as for the integration test environment: `HOME_ASSISTANT_CONFIG_ROOT`, else `./home_assistant`. From it, a unit test gets:

- the macros in `custom_templates/`
- a `rest_command` action of `configuration.yaml`, once a test stubs it with `given_a_rest_command_response()`; an unstubbed one does not exist, so no request leaves the test
- `time_zone`, `latitude`, `longitude`, `elevation` and `unit_system` from the `homeassistant:` section of `configuration.yaml`

Everything else in your configuration stays out: load what a test needs with `given_template_entities()`.

### 🔑 Secrets

With no `secrets.yaml` at the configuration root, its `fakesecrets.yaml` supplies the secrets, for the settings above and for template definition files.
A `secrets.yaml` there is used alone. These are the [integration test environment's rules](usage.md#-secrets-fakesecretsyaml), except that
`ha_exclude_files` does not apply to unit tests: an excluded file is read like any other.

### 🛑 When your configuration cannot be read

Only what a test reads has to resolve, so a missing secret or `!include` elsewhere, including under `homeassistant: packages:`, has no effect.
The test fails with the reason when `configuration.yaml` is malformed, or when one of these cannot be resolved:

- the `homeassistant:` section or one of the settings above, as `home_assistant` starts
- the definition of a `rest_command` action, as the test stubs it

Home Assistant's defaults apply only to settings your project does not set, or when it has no `configuration.yaml`.

## 🚧 Limits

- Automations, scripts and restore behaviour need the integration test environment.
- No history is recorded: `assert_entity_was_in_state()` raises, and a failed `assert_entity_state()` reports expected and actual values only.

## 🏷️ One Home Assistant version

The `ha_version` pytest option chooses the Home Assistant version of both environments:

```toml
[tool.pytest.ini_options]
ha_version = "2026.12.2"
```

| `ha_version` | `homeassistant` package | Result |
| --- | --- | --- |
| set | installed, same version | both environments use it |
| set | installed, different version | the run fails and names both versions |
| set | not installed | the container uses `ha_version` |
| unset | installed | the container uses the package's version |
| unset | not installed | the container uses `stable` |

The comparison is exact, patch version included. Override it for one run with `pytest -o ha_version=2026.12.0b1`.

## 🔁 Migrating from `ha_image`

`ha_version` replaces the `ha_image` option, the `HA_IMAGE` environment variable and the `ha_image` fixture, with no compatibility layer.

| Before | After |
| --- | --- |
| `ha_image = "homeassistant/home-assistant:2026.12.2"` | `ha_version = "2026.12.2"` |
| `HA_IMAGE=homeassistant/home-assistant:2026.12.2 pytest` | `pytest -o ha_version=2026.12.2` |
| an `ha_image` fixture in `conftest.py` | the `ha_version` option |

The container always runs the official `homeassistant/home-assistant` image. Once the `unit` extra is installed, upgrade both environments by upgrading the `homeassistant` package.
