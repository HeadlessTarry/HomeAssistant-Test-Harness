"""Home Assistant service calls on virtual entities: what automations do to them after they are created."""

from typing import Any

import pytest
from homeassistant.components.alarm_control_panel import AlarmControlPanelEntityFeature, AlarmControlPanelState
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.core import State
from homeassistant.exceptions import ServiceValidationError

from .conftest import ComponentHarness


def call_service(component: ComponentHarness, domain: str, service: str, entity_id: str, **data: Any) -> None:
    component.run(component.hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True))


def create(component: ComponentHarness, entity_id: str, state: str, **attributes: Any) -> None:
    reply = component.command("ha_test_harness/entity/create", entity_id=entity_id, state=state, attributes=attributes)
    assert reply["success"] is True


def state_of(component: ComponentHarness, entity_id: str) -> State:
    state = component.hass.states.get(entity_id)
    assert state is not None
    return state


class TestSwitch:
    def test_turn_on_and_off_change_the_state(self, component: ComponentHarness) -> None:
        create(component, "switch.plug", "off")

        call_service(component, "switch", "turn_on", "switch.plug")
        assert state_of(component, "switch.plug").state == "on"

        call_service(component, "switch", "turn_off", "switch.plug")
        assert state_of(component, "switch.plug").state == "off"

    def test_set_state_replaces_the_attributes(self, component: ComponentHarness) -> None:
        create(component, "switch.plug", "off", note="old")

        component.command("ha_test_harness/entity/set_state", entity_id="switch.plug", state="on", attributes={"note": "new"})

        state = state_of(component, "switch.plug")
        assert state.state == "on"
        assert state.attributes["note"] == "new"


class TestLight:
    def test_turn_on_records_brightness_and_defaults_to_colour_temperature_mode(self, component: ComponentHarness) -> None:
        create(component, "light.lamp", "off")

        call_service(component, "light", "turn_on", "light.lamp", brightness=120)

        state = state_of(component, "light.lamp")
        assert state.state == "on"
        assert state.attributes["brightness"] == 120
        assert state.attributes["color_mode"] == "color_temp"

    def test_turn_on_with_a_colour_switches_to_that_colour_mode(self, component: ComponentHarness) -> None:
        create(component, "light.lamp", "off")

        call_service(component, "light", "turn_on", "light.lamp", rgb_color=[255, 0, 0])

        assert state_of(component, "light.lamp").attributes["color_mode"] == "rgb"

    def test_turn_off_clears_the_colour_mode(self, component: ComponentHarness) -> None:
        create(component, "light.lamp", "on", brightness=200)

        call_service(component, "light", "turn_off", "light.lamp")

        state = state_of(component, "light.lamp")
        assert state.state == "off"
        assert state.attributes.get("color_mode") is None

    @pytest.mark.parametrize(
        ("attribute", "value", "color_mode"),
        [
            ("xy_color", [0.3, 0.3], "xy"),
            ("rgbww_color", [1, 2, 3, 4, 5], "rgbww"),
            ("rgbw_color", [1, 2, 3, 4], "rgbw"),
            ("rgb_color", [1, 2, 3], "rgb"),
            ("hs_color", [10.0, 20.0], "hs"),
            ("color_temp_kelvin", 3000, "color_temp"),
        ],
    )
    def test_set_state_derives_the_colour_mode_from_the_colour_attribute(self, component: ComponentHarness, attribute: str, value: Any, color_mode: str) -> None:
        create(component, "light.lamp", "off")

        component.command("ha_test_harness/entity/set_state", entity_id="light.lamp", state="on", attributes={attribute: value})

        assert state_of(component, "light.lamp").attributes["color_mode"] == color_mode


class TestSelect:
    def test_select_option_changes_the_state(self, component: ComponentHarness) -> None:
        create(component, "select.mode", "home", options=["home", "away"])

        call_service(component, "select", "select_option", "select.mode", option="away")

        assert state_of(component, "select.mode").state == "away"

    def test_a_state_outside_the_options_is_added_to_them(self, component: ComponentHarness) -> None:
        create(component, "select.mode", "guest", options=["home", "away"])

        assert state_of(component, "select.mode").attributes["options"] == ["home", "away", "guest"]

    def test_selecting_an_unknown_option_is_rejected(self, component: ComponentHarness) -> None:
        create(component, "select.mode", "home", options=["home", "away"])

        with pytest.raises(ServiceValidationError, match=r"not valid for entity select.mode"):
            call_service(component, "select", "select_option", "select.mode", option="holiday")

        assert state_of(component, "select.mode").state == "home"


class TestMediaPlayer:
    PLAYER = "media_player.tv"

    def test_turn_on_moves_an_off_player_to_idle_and_turn_off_switches_it_off(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "off")

        call_service(component, "media_player", "turn_on", self.PLAYER)
        assert state_of(component, self.PLAYER).state == "idle"

        call_service(component, "media_player", "turn_off", self.PLAYER)
        assert state_of(component, self.PLAYER).state == "off"

    def test_play_media_starts_playback_of_the_item(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "off")

        call_service(component, "media_player", "play_media", self.PLAYER, media_content_type="music", media_content_id="song-1")

        state = state_of(component, self.PLAYER)
        assert state.state == "playing"
        assert state.attributes["media_content_id"] == "song-1"
        assert state.attributes["media_content_type"] == "music"
        assert state.attributes["media_track"] == 0

    def test_pause_then_play_resumes_playback(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "media_pause", self.PLAYER)
        assert state_of(component, self.PLAYER).state == "paused"

        call_service(component, "media_player", "media_play", self.PLAYER)
        assert state_of(component, self.PLAYER).state == "playing"

    def test_play_and_pause_do_nothing_when_the_player_is_off_or_idle(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "off")

        call_service(component, "media_player", "media_play", self.PLAYER)
        call_service(component, "media_player", "media_pause", self.PLAYER)

        assert state_of(component, self.PLAYER).state == "off"

    def test_play_pause_toggles_between_playing_and_paused(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "media_play_pause", self.PLAYER)
        assert state_of(component, self.PLAYER).state == "paused"

        call_service(component, "media_player", "media_play_pause", self.PLAYER)
        assert state_of(component, self.PLAYER).state == "playing"

    def test_play_pause_leaves_an_off_player_off(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "off")

        call_service(component, "media_player", "media_play_pause", self.PLAYER)

        assert state_of(component, self.PLAYER).state == "off"

    def test_stop_returns_a_playing_player_to_idle_and_forgets_the_media(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "off")
        call_service(component, "media_player", "play_media", self.PLAYER, media_content_type="music", media_content_id="song-1")

        call_service(component, "media_player", "media_stop", self.PLAYER)

        state = state_of(component, self.PLAYER)
        assert state.state == "idle"
        assert "media_content_id" not in state.attributes

    def test_next_and_previous_track_move_the_track_and_stop_at_zero(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "media_next_track", self.PLAYER)
        call_service(component, "media_player", "media_next_track", self.PLAYER)
        assert state_of(component, self.PLAYER).attributes["media_track"] == 2

        for _ in range(3):
            call_service(component, "media_player", "media_previous_track", self.PLAYER)
        assert state_of(component, self.PLAYER).attributes["media_track"] == 0

    def test_seek_sets_the_position(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "media_seek", self.PLAYER, seek_position=42.5)

        assert state_of(component, self.PLAYER).attributes["media_position"] == 42.5

    def test_set_volume_sets_the_volume_level(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "volume_set", self.PLAYER, volume_level=0.4)

        assert state_of(component, self.PLAYER).attributes["volume_level"] == 0.4

    def test_volume_up_and_down_step_the_volume_within_the_range(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")
        call_service(component, "media_player", "volume_set", self.PLAYER, volume_level=0.95)

        call_service(component, "media_player", "volume_up", self.PLAYER)
        assert state_of(component, self.PLAYER).attributes["volume_level"] == 1.0

        call_service(component, "media_player", "volume_down", self.PLAYER)
        assert state_of(component, self.PLAYER).attributes["volume_level"] == pytest.approx(0.9)

    def test_volume_down_stops_at_silence(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")
        call_service(component, "media_player", "volume_set", self.PLAYER, volume_level=0.05)

        call_service(component, "media_player", "volume_down", self.PLAYER)

        assert state_of(component, self.PLAYER).attributes["volume_level"] == 0.0

    def test_volume_steps_start_from_silence_when_no_volume_is_set(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "volume_up", self.PLAYER)

        assert state_of(component, self.PLAYER).attributes["volume_level"] == pytest.approx(0.1)

    def test_mute_and_shuffle_are_reported_in_the_state(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "playing")

        call_service(component, "media_player", "volume_mute", self.PLAYER, is_volume_muted=True)
        call_service(component, "media_player", "shuffle_set", self.PLAYER, shuffle=True)

        state = state_of(component, self.PLAYER)
        assert state.attributes["is_volume_muted"] is True
        assert state.attributes["shuffle"] is True

    def test_set_state_applies_media_attributes(self, component: ComponentHarness) -> None:
        create(component, self.PLAYER, "idle")

        component.command(
            "ha_test_harness/entity/set_state",
            entity_id=self.PLAYER,
            state="playing",
            attributes={
                "media_content_id": "song-2",
                "media_content_type": "music",
                "media_track": 3,
                "media_position": 12.0,
                "volume_level": 0.25,
                "is_volume_muted": True,
                "shuffle": True,
            },
        )

        state = state_of(component, self.PLAYER)
        assert state.state == "playing"
        assert state.attributes["media_content_id"] == "song-2"
        assert state.attributes["media_track"] == 3
        assert state.attributes["media_position"] == 12.0
        assert state.attributes["volume_level"] == 0.25
        assert state.attributes["is_volume_muted"] is True
        assert state.attributes["shuffle"] is True


COVER_STATES = ["open", "closed", "opening", "closing"]


class TestCover:
    COVER = "cover.window"

    @pytest.mark.parametrize("initial", COVER_STATES)
    def test_create_accepts_every_standard_cover_state(self, component: ComponentHarness, initial: str) -> None:
        create(component, self.COVER, initial)

        assert state_of(component, self.COVER).state == initial

    @pytest.mark.parametrize("new_state", COVER_STATES)
    def test_set_state_accepts_every_standard_cover_state(self, component: ComponentHarness, new_state: str) -> None:
        create(component, self.COVER, "closed" if new_state == "open" else "open")

        component.command("ha_test_harness/entity/set_state", entity_id=self.COVER, state=new_state, attributes={})

        assert state_of(component, self.COVER).state == new_state

    def test_open_cover_opens_at_once(self, component: ComponentHarness) -> None:
        create(component, self.COVER, "closed")

        call_service(component, "cover", "open_cover", self.COVER)

        assert state_of(component, self.COVER).state == "open"

    def test_close_cover_closes_at_once(self, component: ComponentHarness) -> None:
        create(component, self.COVER, "open")

        call_service(component, "cover", "close_cover", self.COVER)

        assert state_of(component, self.COVER).state == "closed"

    @pytest.mark.parametrize("initial", COVER_STATES)
    def test_stop_cover_leaves_the_state_unchanged(self, component: ComponentHarness, initial: str) -> None:
        create(component, self.COVER, initial)

        call_service(component, "cover", "stop_cover", self.COVER)

        assert state_of(component, self.COVER).state == initial

    def test_cover_advertises_open_close_and_stop(self, component: ComponentHarness) -> None:
        create(component, self.COVER, "closed")

        assert state_of(component, self.COVER).attributes["supported_features"] == CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP

    def test_attributes_passed_at_create_time_are_exposed(self, component: ComponentHarness) -> None:
        create(component, self.COVER, "closed", note="front", device_class="window")

        attributes = state_of(component, self.COVER).attributes
        assert attributes["note"] == "front"
        assert attributes["device_class"] == "window"


ALARM_STATES = [state.value for state in AlarmControlPanelState]
ALARM_SERVICE_STATES = [
    ("alarm_disarm", "disarmed"),
    ("alarm_arm_home", "armed_home"),
    ("alarm_arm_away", "armed_away"),
    ("alarm_arm_night", "armed_night"),
    ("alarm_arm_vacation", "armed_vacation"),
    ("alarm_trigger", "triggered"),
]


class TestAlarmControlPanel:
    PANEL = "alarm_control_panel.house"

    @pytest.mark.parametrize("initial", ALARM_STATES)
    def test_create_accepts_every_standard_alarm_state(self, component: ComponentHarness, initial: str) -> None:
        create(component, self.PANEL, initial)

        assert state_of(component, self.PANEL).state == initial

    @pytest.mark.parametrize("new_state", ALARM_STATES)
    def test_set_state_accepts_every_standard_alarm_state(self, component: ComponentHarness, new_state: str) -> None:
        create(component, self.PANEL, "armed_home" if new_state == "disarmed" else "disarmed")

        component.command("ha_test_harness/entity/set_state", entity_id=self.PANEL, state=new_state, attributes={})

        assert state_of(component, self.PANEL).state == new_state

    @pytest.mark.parametrize(("service", "expected"), ALARM_SERVICE_STATES)
    def test_service_call_without_a_code_moves_to_the_matching_state(self, component: ComponentHarness, service: str, expected: str) -> None:
        create(component, self.PANEL, "armed_home" if expected == "disarmed" else "disarmed")

        call_service(component, "alarm_control_panel", service, self.PANEL)

        assert state_of(component, self.PANEL).state == expected

    def test_create_rejects_a_state_that_is_not_a_standard_alarm_state(self, component: ComponentHarness) -> None:
        reply = component.command("ha_test_harness/entity/create", entity_id=self.PANEL, state="bogus", attributes={})

        assert reply["success"] is False
        assert component.hass.states.get(self.PANEL) is None

    def test_alarm_advertises_arm_and_trigger_features(self, component: ComponentHarness) -> None:
        create(component, self.PANEL, "disarmed")

        expected = (
            AlarmControlPanelEntityFeature.ARM_HOME
            | AlarmControlPanelEntityFeature.ARM_AWAY
            | AlarmControlPanelEntityFeature.ARM_NIGHT
            | AlarmControlPanelEntityFeature.ARM_VACATION
            | AlarmControlPanelEntityFeature.TRIGGER
        )
        assert state_of(component, self.PANEL).attributes["supported_features"] == expected

    def test_alarm_requires_no_code(self, component: ComponentHarness) -> None:
        create(component, self.PANEL, "disarmed")

        assert state_of(component, self.PANEL).attributes["code_format"] is None
        assert state_of(component, self.PANEL).attributes["code_arm_required"] is False

    def test_attributes_passed_at_create_time_are_exposed(self, component: ComponentHarness) -> None:
        create(component, self.PANEL, "disarmed", note="hallway", changed_by="test")

        attributes = state_of(component, self.PANEL).attributes
        assert attributes["note"] == "hallway"
        assert attributes["changed_by"] == "test"
