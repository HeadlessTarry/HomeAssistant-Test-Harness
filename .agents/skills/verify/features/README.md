# 🗺️ Harness verification map

The maintained source for verifying what a downstream user of the harness sees. Read this index, then use the matching feature file as the recipe.

Each feature carries one happy path: the top of the test pyramid, proving the feature works as its docs describe. Edge cases and error paths belong to
the unit tests and examples ([ADR 0013](../../../../docs/adr/0013-unit-test-pyramid.md)).

## 🧰 Baseline preconditions

- `doctor.sh` passes and the project was scaffolded with `new.sh`, as in [SKILL.md](../SKILL.md).

## 🕹️ Driving conventions

- Write the journey as tests appended to `.verify/projects/<name>/test_experiment.py`, after `test_smoke`, and run it with `run.sh <name>`.
- **Break it** means editing the project in place, then a second `run.sh <name>`; add `-k <test>` to run only the broken test.
- Use the public fixtures `home_assistant`, `time_machine` and `docker`, and the public methods in `docs/`.
- Read end states back from HA with `get_state` or `assert_entity_state`, and `print` each state you read so the evidence log shows it.
- Append ini options to the scaffold's `pytest.ini`; its comment lists the option names.
- Use entity IDs prefixed `test_` for virtual entities so they never collide with config-defined ones.

## 🧾 Proof and skip reporting

- Proof meets the standards in the Evidence section of [SKILL.md](../SKILL.md). The **Break it** bullet in each feature file is that feature's broken run.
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
- [Session configuration](./session-configuration.md) covers the ini options for the HA image and excluded files, and teardown.
