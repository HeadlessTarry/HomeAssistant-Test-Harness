# 🚨 Alarm control panel domain

> **Status:** Active
> **Issue:** [#191 — Support the alarm_control_panel domain in given_an_entity()](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/191)
> **Date:** 2026-12

## 🧭 Context

`given_an_entity("alarm_control_panel.x", ...)` failed with `unsupported_domain`, so tests could not exercise automations that arm or disarm an alarm panel, such as `nobody_at_home__arm_house_alarm` and the security automations in the HomeAssistant repo.

## ✅ Decision

Add `alarm_control_panel` to `SUPPORTED_DOMAINS`, following the pattern of [ADR 0003](0003-media-player-and-select-domains.md) and [ADR 0014](0014-cover-domain.md): a `VirtualAlarmControlPanelEntity(AlarmControlPanelEntity)` class in `entity.py`, an `alarm_control_panel.py` platform module, and an `alarm_control_panel` branch in `_create_virtual_entity()`.

- The state is any standard `AlarmControlPanelState`: `disarmed`, `armed_home`, `armed_away`, `armed_night`, `armed_vacation`, `armed_custom_bypass`, `pending`, `arming`, `disarming` or `triggered`. A test can set any of them directly through `given_an_entity()` or `set_state()`.
- **Transitions are instant.** The services change the state at once, with no `pending` or `arming` delay. This matches the instant-change model of the cover, light and media_player virtual entities.

  | Service | Resulting state |
  | --- | --- |
  | `alarm_disarm` | `disarmed` |
  | `alarm_arm_home` | `armed_home` |
  | `alarm_arm_away` | `armed_away` |
  | `alarm_arm_night` | `armed_night` |
  | `alarm_arm_vacation` | `armed_vacation` |
  | `alarm_trigger` | `triggered` |

- **No code is needed.** `code_format` is `None` and `code_arm_required` is `False`, so every service call succeeds without a `code` argument.
- The entity advertises the ARM_HOME, ARM_AWAY, ARM_NIGHT, ARM_VACATION and TRIGGER features, so Home Assistant accepts the service calls above.
- The entity sets `alarm_state`, the current Home Assistant property, and not the deprecated `state` override.
- Extra attributes pass through as state attributes.

## ⚠️ Consequences

Platform scope: the `alarm_control_panel` domain in the harness's Home Assistant container, through the bundled `ha_test_harness` custom integration. Other domains are unchanged.

Known limitations:

- No codes: a `code` argument is accepted but never checked, and a test cannot configure `code_format` or `code_arm_required`.
- No timed transitions: the panel never moves from `pending` to `triggered` or from `arming` to `armed_*` on its own. A test that needs `arming`, `disarming`, `pending` or `armed_custom_bypass` sets it explicitly, because no service call produces them.
- No `alarm_arm_custom_bypass` service: the feature is not advertised.
- No integration-specific behavior, such as that of Abode or Manual Alarm, beyond the standard entity contract.
- A state string that is not a standard alarm state fails the create or set command with an error reply, and no entity is registered.
