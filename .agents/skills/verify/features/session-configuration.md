# ⚙️ Session configuration

The harness finds the project's `home_assistant/` config, applies the plugin's ini options, starts HA once per session and tears it down at the end.
Every `run.sh` run exercises config discovery from `home_assistant/`.

## Sub-features

- `sc-image` runs the HA image named by `ha_image` in `pytest.ini`.
- `sc-exclude` leaves files matching `ha_exclude_files` out of the staged config.
- `sc-teardown` removes the session's containers at the end.

## How to get to it (user POV)

- The `ha_image` and `ha_exclude_files` options in `pytest.ini`.

## Driving it with run.sh

Preconditions:

- A scaffolded project. `docker images homeassistant/home-assistant` lists the tags already pulled; another tag pulls first and takes minutes.

- **Image.** Append `ha_image = homeassistant/home-assistant:<tag>` to `pytest.ini`. `test_smoke` prints `HA version <tag>`.
- **Exclude.** Add `input_boolean: !include_dir_merge_named helpers/` to `configuration.yaml`, `home_assistant/helpers/kept.yaml` holding `kept_flag: {name: Kept}`, `home_assistant/helpers/excluded.yaml` holding `excluded_flag: {name: Excluded}`, and append `ha_exclude_files = helpers/excluded.yaml` to `pytest.ini`. In a test, assert `get_state("input_boolean.kept_flag")` is a state and `get_state("input_boolean.excluded_flag")` is `None`.
- **Teardown.** Every run's log ends its session with `Tearing down Docker containers`, and `doctor.sh <name>` then reports no stranded containers.
- **Break it.** Remove the appended `ha_exclude_files` line and keep `ha_image`. The run exits `1` because `input_boolean.excluded_flag` now exists.

## Gotchas

- A project without `pytest.ini` inherits the repo's `pyproject.toml` options.
- `run.sh` unsets `HOME_ASSISTANT_CONFIG_ROOT`, so the map has no recipe for discovery through that variable.
