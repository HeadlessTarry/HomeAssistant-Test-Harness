# 🪟 Cover domain

> **Status:** Active
> **Issue:** [#226 — Support the cover domain in given_an_entity()](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/226)
> **Date:** 2026-12

## 🧭 Context

`given_an_entity("cover.x", ...)` failed with `unsupported_domain`, so tests could not exercise automations that open or close covers, such as the `cover.open_cover` and `cover.close_cover` calls in the HomeAssistant repo.

## ✅ Decision

Add `cover` to `SUPPORTED_DOMAINS`, following the pattern of [ADR 0003](0003-media-player-and-select-domains.md): a `VirtualCoverEntity(CoverEntity)` class in `entity.py`, a `cover.py` platform module, and a `cover` branch in `_create_virtual_entity()`.

- The state is one of the standard cover states: `open`, `closed`, `opening` or `closing`. A test can set any of them directly through `given_an_entity()` or `set_state()`.
- **Transitions are instant.** `cover.open_cover` sets `open` and `cover.close_cover` sets `closed` at once. The entity never passes through `opening` or `closing` by itself. This matches the instant-change model of the light and media_player virtual entities.
- `cover.stop_cover` leaves the state as it is.
- The entity advertises the OPEN, CLOSE and STOP features.
- Extra attributes pass through as state attributes.

## ⚠️ Consequences

Platform scope: the `cover` domain in the harness's Home Assistant container, through the bundled `ha_test_harness` custom integration. Other domains are unchanged.

Known limitations:

- No simulated movement over time: a cover never moves from `opening` to `open` or from `closing` to `closed` on its own. A test that needs the intermediate state sets it explicitly.
- No position or tilt support. `current_position` and `current_tilt_position` can be passed as plain attributes, but `set_cover_position`, `set_cover_tilt_position` and the tilt services do nothing useful because the features are not advertised.
- No `device_class` handling beyond passing it through as an attribute.
- Any state string other than `closed`, `opening` or `closing` reports as `open`, because Home Assistant derives the cover state from three flags.
