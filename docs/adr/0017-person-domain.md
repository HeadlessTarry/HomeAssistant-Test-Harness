# 🧑 Person domain

> **Status:** Active
> **Issue:** [#342 — Support the person domain in given_an_entity()](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/342)
> **Date:** 2026-12

## 🧭 Context

`given_an_entity("person.x", ...)` failed with `unsupported_domain`. Tests fell back to `set_state("person.x", "home")`, which writes only to the state machine: the entity is not registered, so it cannot be given an area or a label.

## ✅ Decision

Add `person` to `SUPPORTED_DOMAINS`, following [ADR 0014](0014-cover-domain.md) and [ADR 0016](0016-alarm-control-panel-domain.md): a `VirtualPersonEntity` class in `entity.py`, a `person.py` platform module, and a `person` branch in `_create_virtual_entity()`. The state is the name of the zone the person is in, such as `home` or `not_home`, and it keeps its case.

- **The person component needs an extra setup step.** The recipe of the earlier domains is not enough: with it, `ha_test_harness/entity/create` fails with `platform_timeout`. Home Assistant's `person` component creates its `EntityComponent` but never calls `EntityComponent.async_setup()`, so it never listens for the platforms that `discovery.async_load_platform()` loads. Before the `person` platform loads, the integration sets up the `person` component with the full configuration (`async_setup_component`), then calls `async_setup(config)` on its entity component, found in `hass.data[DATA_INSTANCES]["person"]`. Passing the full configuration lets the people that a downstream configuration defines, in YAML or through the UI, load as usual.
- **A failure stays inside the person platform.** Each domain's platform loads in its own task. If the person setup fails, the error is logged, the `person` platform never becomes ready, so `entity/create` for a person reports `platform_timeout`, and the other domains load as before.
- **The virtual person counts in `zone.home` like a real person.** The `zone` integration counts people by the `in_zones` attribute of the person's state, not by the state itself. A real `Person` fills in `in_zones` with `zone.home` when its state is `home` and its source gives no zone list. The virtual person follows the same rule on create and on every `set_state()`: unless the test gives `in_zones`, it is `["zone.home"]` while the state is `home` and `[]` for any other state. An `in_zones` that the test gives wins. `set_state()` without attributes keeps the attributes already given, including an `in_zones`; `set_state()` with attributes replaces them all, so the rule applies again unless the new attributes include `in_zones`.

## ⚠️ Consequences

Platform scope: the `person` domain in the harness's Home Assistant container, through the bundled `ha_test_harness` custom integration. Other domains are unchanged.

Known limitations:

- The virtual person is not linked to device trackers or to a Home Assistant user, and the `person` services do not apply to it.
- The home zone's latitude and longitude are not copied onto the virtual person.
- Other domains that need the same setup step, such as `input_boolean`, which has an unused platform module, are not changed.
- `set_state()` on a `person.*` entity that `given_an_entity()` did not create keeps its old behavior.
