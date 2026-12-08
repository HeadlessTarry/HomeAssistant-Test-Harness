# 🗺️ Harness verification map

The maintained source for verifying what a downstream user of the harness sees. Read this index, then use the matching feature file as the recipe.

## 🧰 Baseline preconditions

- `.agents/skills/verify/scripts/doctor.sh` passes.
- The project was scaffolded with `new.sh <name>` and keeps its `pytest.ini` and `test_smoke`.
- Each run drives only the containers its own `run.sh` started.

## 🕹️ Driving conventions

- Write each step as a test in `.verify/projects/<name>/test_experiment.py` and run it with `run.sh <name>`.
- Use the public fixtures `home_assistant`, `time_machine` and `docker`, and the public methods in `docs/`.
- Read end states back from HA: `get_state`, `assert_entity_state`, `assert_entity_was_in_state`.
- Use entity IDs prefixed `test_` for virtual entities so they never collide with config-defined ones.

## 🧾 Proof and skip reporting

- Proof is the `run.sh` evidence: the log showing the action and the read-back state, and the exit code.
- Pair every passing proof with one deliberately broken run that exits `1`.
- Record the feature ID and entry point with each evidence path.
- Report an unreachable path with the attempted call and the unmet precondition. A path verified through a different entry point stays unverified.

## 📐 Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the user-visible behavior, then exactly four H2 sections in this order:

1. `Sub-features` lists short IDs, one line each.
2. `How to get to it (user POV)` lists every user entry point.
3. `Driving it with run.sh` starts with `Preconditions:` and pairs each user action with exact code and the observable result.
4. `Gotchas` lists traps that waste or invalidate a run.

## 📋 Features

- [Virtual entities](./virtual-entities.md) covers per-test entities, the builder, state assertions and per-test rollback.
- [Actions and automations](./actions-and-automations.md) covers calling actions and proving config-defined automations react.
- [Time machine](./time-machine.md) covers moving HA time forward to fire time-based automations.
- [Persistent entities](./persistent-entities.md) covers entities loaded from a YAML file at startup.
- [Session configuration](./session-configuration.md) covers config discovery, ini options and startup failures.
