# ⚙️ Session configuration

The harness finds the project's HA config, applies the plugin's ini options, starts HA once per session and tears it down at the end.

## Sub-features

- `sc-discovery` uses `HOME_ASSISTANT_CONFIG_ROOT` when set, else `home_assistant/` under the working directory.
- `sc-missing-config` fails the session when no `configuration.yaml` is found.
- `sc-image` picks the HA image from `HA_IMAGE`, then `ha_image` in `pytest.ini`.
- `sc-exclude` leaves files matching `ha_exclude_files` out of the staged config.
- `sc-teardown` removes the session's containers at the end, even after failures.

## How to get to it (user POV)

- The project layout, the `HOME_ASSISTANT_CONFIG_ROOT` and `HA_IMAGE` environment variables, and the `ha_image` and `ha_exclude_files` options in `pytest.ini`.

## Driving it with run.sh

Preconditions:

- A scaffolded project. `run.sh` unsets `HOME_ASSISTANT_CONFIG_ROOT`, so discovery uses the project's `home_assistant/`.

- **Image.** Add `ha_image = homeassistant/home-assistant:<tag>` to `pytest.ini`. `test_smoke` prints that version.
- **Exclude.** Add `input_boolean: !include_dir_merge_named helpers/` to `configuration.yaml`, `home_assistant/helpers/kept.yaml` holding `kept_flag: {name: Kept}`, `home_assistant/helpers/excluded.yaml` holding `excluded_flag: {name: Excluded}`, and `ha_exclude_files = helpers/excluded.yaml` in `pytest.ini`. `get_state("input_boolean.kept_flag")` is a state and `get_state("input_boolean.excluded_flag")` is `None`; without the option, both exist.
- **Missing config.** Rename `home_assistant/configuration.yaml`. The session errors with a message naming `HOME_ASSISTANT_CONFIG_ROOT`, and the run exits non-zero.
- **Teardown.** After any run, `doctor.sh` reports no stranded containers.
- **Proof.** The `run.sh` evidence log shows the printed version, the startup error, or the teardown log line `Tearing down Docker containers`.

## Gotchas

- The staged config under `tmp/` is removed at session end; inspect it while the run is live, from a second shell.
- A project without `pytest.ini` inherits the repo's `pyproject.toml` options.
- `examples/test_downstream_sessions.py` covers these paths as pytester tests; extend it once an experiment is worth keeping.
