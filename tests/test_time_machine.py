"""Unit tests for TimeMachine, driven through a real HomeAssistant client against the I/O fakes.

This module is the reference pattern for unit tests: the harness's own classes run for
real, and only the HTTP and WebSocket boundaries are faked.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from ha_integration_test_harness import HomeAssistant, TimeMachine, TimeMachineError
from ha_integration_test_harness.time_machine import create_time_machine
from tests.fakes import FakeHttp, FakeWebSocketServer, reject_command


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


class FakeHaClock:
    """The ha_test_harness component's frozen clock, answering the time commands over the fake WebSocket."""

    def __init__(self, fake_websocket: FakeWebSocketServer, now: datetime) -> None:
        self.now = now
        self._fake_websocket = fake_websocket
        fake_websocket.on("ha_test_harness/time/get", lambda _msg: self._reply())
        fake_websocket.on("ha_test_harness/time/set", self._set)
        fake_websocket.on("ha_test_harness/time/advance", self._advance)

    @property
    def advances(self) -> list[float]:
        """The seconds of every time/advance command Home Assistant received."""
        return [msg["seconds"] for msg in self._fake_websocket.commands if msg["type"] == "ha_test_harness/time/advance"]

    def _reply(self) -> dict[str, Any]:
        return {"timestamp": self.now.isoformat(), "offset_seconds": 0.0}

    def _set(self, msg: dict[str, Any]) -> dict[str, Any]:
        self.now = datetime.fromisoformat(msg["timestamp"])
        return self._reply()

    def _advance(self, msg: dict[str, Any]) -> dict[str, Any]:
        self.now += timedelta(seconds=msg["seconds"])
        return self._reply()


@pytest.fixture
def clock(fake_websocket: FakeWebSocketServer) -> FakeHaClock:
    """Home Assistant's clock, starting on Wednesday 13 January 2027 at noon UTC (noon in London)."""
    return FakeHaClock(fake_websocket, utc(2027, 1, 13, 12))


@pytest.fixture
def machine(fake_http: FakeHttp, ha_client: HomeAssistant, clock: FakeHaClock) -> TimeMachine:
    """A TimeMachine for a Home Assistant configured for Europe/London."""
    fake_http.on("GET", "/api/config", {"time_zone": "Europe/London"})
    return create_time_machine(ha_client)


class TestCreateTimeMachine:
    def test_without_a_configured_timezone_takes_times_as_utc(self, fake_http: FakeHttp, ha_client: HomeAssistant, clock: FakeHaClock) -> None:
        fake_http.on("GET", "/api/config", {})
        clock.now = utc(2027, 7, 14, 12)
        time_machine = create_time_machine(ha_client)

        time_machine.jump_to_next(hour=18)

        assert clock.now == utc(2027, 7, 14, 18)

    def test_rejects_an_unrecognised_timezone(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {"time_zone": "Mars/Olympus_Mons"})

        with pytest.raises(RuntimeError, match="unrecognised timezone 'Mars/Olympus_Mons'"):
            create_time_machine(ha_client)

    def test_reports_an_unreachable_config(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", "/api/config", {"message": "boom"}, status=500)

        with pytest.raises(RuntimeError, match="failed to fetch Home Assistant config"):
            create_time_machine(ha_client)


class TestFastForward:
    def test_advances_home_assistant_clock_by_delta(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        machine.fast_forward(timedelta(days=2, hours=3, seconds=30))

        assert clock.now == utc(2027, 1, 15, 15, 0, 30)

    def test_advances_in_day_sized_steps_past_one_day(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        machine.fast_forward(timedelta(days=2, hours=6))

        assert clock.advances == [86400.0, 86400.0, 21600.0]

    def test_refuses_to_move_time_backwards(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        with pytest.raises(ValueError, match="Cannot advance time backwards"):
            machine.fast_forward(timedelta(minutes=-1))

        assert clock.now == utc(2027, 1, 13, 12)
        assert clock.advances == []

    def test_reports_home_assistant_rejecting_the_advance(self, machine: TimeMachine, fake_websocket: FakeWebSocketServer) -> None:
        fake_websocket.on("ha_test_harness/time/advance", reject_command)

        with pytest.raises(TimeMachineError, match="Failed to advance time by 0:01:00"):
            machine.fast_forward(timedelta(minutes=1))


class TestJumpToNext:
    @pytest.mark.parametrize(
        ("constraints", "expected"),
        [
            pytest.param({"hour": 15}, utc(2027, 1, 13, 15), id="later-hour-today"),
            pytest.param({"hour": 9, "minute": 15}, utc(2027, 1, 14, 9, 15), id="passed-hour-tomorrow"),
            pytest.param({"day": "Friday"}, utc(2027, 1, 15), id="weekday-this-week"),
            pytest.param({"day": "wed"}, utc(2027, 1, 13, 12), id="todays-weekday-stays"),
            pytest.param({"day": "Wednesday", "hour": 9}, utc(2027, 1, 20, 9), id="todays-weekday-at-passed-hour"),
            pytest.param({"day": "Mon", "hour": 10}, utc(2027, 1, 18, 10), id="weekday-and-hour"),
            pytest.param({"month": "Feb"}, utc(2027, 2, 1), id="later-month-this-year"),
            pytest.param({"month": "JANUARY"}, utc(2027, 1, 13, 12), id="current-month-stays"),
            pytest.param({"day_of_month": 20}, utc(2027, 1, 20), id="later-day-this-month"),
            pytest.param({"day_of_month": 1}, utc(2027, 2, 1), id="passed-day-next-month"),
            pytest.param({"month": "Feb", "day": "Monday", "hour": 10}, utc(2027, 2, 1, 10), id="month-weekday-and-hour"),
        ],
    )
    def test_jumps_to_next_matching_time(self, machine: TimeMachine, clock: FakeHaClock, constraints: dict[str, Any], expected: datetime) -> None:
        machine.jump_to_next(**constraints)

        assert clock.now == expected

    def test_month_without_a_day_lands_on_its_first_day(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 1, 31, 12)

        machine.jump_to_next(month="Feb")

        assert clock.now == utc(2027, 2, 1)

    def test_day_of_month_missing_from_this_month_moves_to_next_month(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 2, 10, 12)

        machine.jump_to_next(day_of_month=31)

        # Midnight in London, which is on summer time by then.
        assert clock.now == utc(2027, 3, 30, 23)

    def test_takes_hours_as_london_wall_clock_time_in_summer(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 7, 14, 12)

        machine.jump_to_next(hour=18)

        assert clock.now == utc(2027, 7, 14, 17)

    def test_rejects_a_time_skipped_by_the_spring_forward(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 3, 28, 0, 0)

        with pytest.raises(ValueError, match="01:30:00 does not exist on 2027-03-28 in timezone Europe/London"):
            machine.jump_to_next(hour=1, minute=30)

        assert clock.now == utc(2027, 3, 28, 0, 0)

    @pytest.mark.parametrize(
        ("now", "expected"),
        [
            pytest.param(utc(2027, 10, 31, 0, 0), utc(2027, 10, 31, 0, 30), id="first-occurrence-in-summer-time"),
            pytest.param(utc(2027, 10, 31, 0, 45), utc(2027, 10, 31, 1, 30), id="second-occurrence-in-winter-time"),
        ],
    )
    def test_picks_the_next_occurrence_of_a_time_repeated_by_the_fall_back(self, machine: TimeMachine, clock: FakeHaClock, now: datetime, expected: datetime) -> None:
        clock.now = now

        machine.jump_to_next(hour=1, minute=30)

        assert clock.now == expected

    @pytest.mark.parametrize(
        ("constraints", "message"),
        [
            pytest.param({"month": "Smarch"}, "Invalid month name 'Smarch'", id="month"),
            pytest.param({"day": "Caturday"}, "Invalid day name 'Caturday'", id="day"),
            pytest.param({"day_of_month": 0}, "Invalid day_of_month '0'", id="day-of-month-low"),
            pytest.param({"day_of_month": 32}, "Invalid day_of_month '32'", id="day-of-month-high"),
            pytest.param({"hour": 24}, "Invalid hour '24'", id="hour"),
            pytest.param({"minute": 60}, "Invalid minute '60'", id="minute"),
            pytest.param({"second": -1}, "Invalid second '-1'", id="second"),
        ],
    )
    def test_rejects_invalid_constraints_without_moving_time(self, machine: TimeMachine, clock: FakeHaClock, constraints: dict[str, Any], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            machine.jump_to_next(**constraints)

        assert clock.now == utc(2027, 1, 13, 12)

    def test_reports_home_assistant_rejecting_the_jump(self, machine: TimeMachine, fake_websocket: FakeWebSocketServer) -> None:
        fake_websocket.on("ha_test_harness/time/set", reject_command)

        with pytest.raises(TimeMachineError, match="Failed to jump to 2027-01-13 15:00:00"):
            machine.jump_to_next(hour=15)

    def test_carries_on_from_the_last_set_time_when_home_assistant_cannot_report_its_clock(self, machine: TimeMachine, clock: FakeHaClock, fake_websocket: FakeWebSocketServer) -> None:
        machine.jump_to_next(hour=15)
        fake_websocket.on("ha_test_harness/time/get", reject_command)

        machine.jump_to_next(minute=30)

        assert clock.now == utc(2027, 1, 13, 15, 30)


def local(text: str, timezone: str = "Europe/London") -> datetime:
    """The instant of a wall-clock time such as ``2027-10-31 01:30 GMT``; the abbreviation picks the side of a repeated hour."""
    wall, abbreviation = text.rsplit(" ", 1)
    for fold in (0, 1):
        moment = datetime.fromisoformat(wall).replace(tzinfo=ZoneInfo(timezone), fold=fold)
        if moment.tzname() == abbreviation:
            return moment.astimezone(UTC)
    raise AssertionError(f"{wall} is never {abbreviation} in {timezone}")


class TestJumpToNextLanding:
    @pytest.mark.parametrize(
        ("start", "constraints", "expected"),
        [
            ("2026-12-31 23:08 GMT", {"month": "Mar", "day_of_month": 31, "hour": 22, "minute": 30}, "2027-03-31 22:30 BST"),
            ("2026-07-01 00:30 BST", {"day_of_month": 1, "hour": 12, "minute": 0}, "2026-07-01 12:00 BST"),
            ("2026-07-01 00:30 BST", {"day": "Wed", "hour": 12, "minute": 0}, "2026-07-01 12:00 BST"),
            ("2026-07-01 00:30 BST", {"month": "Aug", "hour": 12, "minute": 0}, "2026-08-01 12:00 BST"),
            ("2026-07-15 00:30 BST", {"day_of_month": 15, "hour": 12, "minute": 0}, "2026-07-15 12:00 BST"),
            ("2026-07-01 00:30 BST", {"day_of_month": 1}, "2026-07-01 00:30 BST"),
            ("2026-07-01 13:00 BST", {"day_of_month": 1, "hour": 12, "minute": 0}, "2026-08-01 12:00 BST"),
            ("2026-07-01 13:00 BST", {"day": "Wed", "hour": 12, "minute": 0}, "2026-07-08 12:00 BST"),
            ("2026-07-01 13:00 BST", {"month": "Jul", "hour": 12, "minute": 0}, "2026-07-02 12:00 BST"),
            ("2026-07-01 09:00 BST", {"month": "Jul", "day_of_month": 15}, "2026-07-15 00:00 BST"),
            ("2026-07-15 09:00 BST", {"month": "Jul", "day_of_month": 15}, "2026-07-15 09:00 BST"),
            ("2026-07-15 09:00 BST", {"month": "Jul", "day_of_month": 15, "hour": 12, "minute": 0}, "2026-07-15 12:00 BST"),
            ("2026-07-15 13:00 BST", {"month": "Jul", "day_of_month": 15, "hour": 12, "minute": 0}, "2027-07-15 12:00 BST"),
            ("2026-07-16 09:00 BST", {"month": "Jul", "day_of_month": 15}, "2027-07-15 00:00 BST"),
            ("2026-07-01 09:00 BST", {"month": "Jul", "day": "Monday"}, "2026-07-06 00:00 BST"),
            ("2026-07-28 09:00 BST", {"month": "Jul", "day": "Monday"}, "2027-07-05 00:00 BST"),
            ("2026-07-15 14:30:20 BST", {"day": "Monday"}, "2026-07-20 00:00:00 BST"),
            ("2026-07-15 14:30:20 BST", {"month": "Aug"}, "2026-08-01 00:00:00 BST"),
            ("2026-07-15 14:30:20 BST", {"day_of_month": 1, "day": "Monday"}, "2027-02-01 00:00:00 GMT"),
            ("2026-07-15 14:30:20 BST", {"hour": 14, "minute": 30}, "2026-07-15 14:30:20 BST"),
            ("2026-07-15 14:30:20 BST", {"time": time(14, 30)}, "2026-07-16 14:30:00 BST"),
            ("2026-07-15 14:30:20 BST", {"minute": 15}, "2026-07-15 15:15:00 BST"),
            ("2026-07-15 14:30:20 BST", {"hour": 16}, "2026-07-15 16:00:00 BST"),
            ("2026-07-15 14:30:20 BST", {}, "2026-07-15 14:30:20 BST"),
            ("2026-07-15 13:00 BST", {"month": "Feb", "day_of_month": 29}, "2028-02-29 00:00 GMT"),
            ("2026-03-29 10:00 BST", {"hour": 1, "minute": 30}, "2026-03-30 01:30 BST"),
            ("2026-03-29 00:45 GMT", {"minute": 30}, "2026-03-29 02:30 BST"),
            ("2026-10-25 01:45 BST", {"hour": 1, "minute": 30}, "2026-10-25 01:30 GMT"),
        ],
    )
    def test_lands_on_the_earliest_matching_london_moment(self, machine: TimeMachine, clock: FakeHaClock, start: str, constraints: dict[str, Any], expected: str) -> None:
        clock.now = local(start)

        machine.jump_to_next(**constraints)

        assert clock.now == local(expected)

    @pytest.mark.parametrize(
        ("timezone", "start", "constraints", "expected"),
        [
            ("America/New_York", "2026-06-30 22:00 EDT", {"day_of_month": 1, "hour": 12, "minute": 0}, "2026-07-01 12:00 EDT"),
            ("Australia/Sydney", "2026-07-02 06:00 AEST", {"day": "Thu", "hour": 12, "minute": 0}, "2026-07-02 12:00 AEST"),
        ],
    )
    def test_matches_in_the_configured_timezone(self, fake_http: FakeHttp, ha_client: HomeAssistant, clock: FakeHaClock, timezone: str, start: str, constraints: dict[str, Any], expected: str) -> None:
        fake_http.on("GET", "/api/config", {"time_zone": timezone})
        time_machine = create_time_machine(ha_client)
        clock.now = local(start, timezone)

        time_machine.jump_to_next(**constraints)

        assert clock.now == local(expected, timezone)

    def test_matches_calendar_constraints_in_utc_without_a_timezone(self, fake_http: FakeHttp, ha_client: HomeAssistant, clock: FakeHaClock) -> None:
        fake_http.on("GET", "/api/config", {})
        time_machine = create_time_machine(ha_client)
        clock.now = utc(2026, 6, 30, 23, 30)

        time_machine.jump_to_next(day_of_month=1)

        assert clock.now == utc(2026, 7, 1)

    @pytest.mark.parametrize(
        ("start", "constraints", "message"),
        [
            ("2026-07-15 13:00 BST", {"month": "Feb", "day_of_month": 30}, "No date matches"),
            ("2026-03-28 22:00 GMT", {"day": "Sun", "hour": 1, "minute": 30}, "does not exist on 2026-03-29"),
        ],
    )
    def test_rejects_a_moment_that_cannot_be_reached_without_moving_time(self, machine: TimeMachine, clock: FakeHaClock, start: str, constraints: dict[str, Any], message: str) -> None:
        clock.now = local(start)

        with pytest.raises(ValueError, match=message):
            machine.jump_to_next(**constraints)

        assert clock.now == local(start)


class TestJumpToNextTime:
    @pytest.mark.parametrize(
        ("start", "other_constraints"),
        [
            pytest.param(utc(2027, 1, 13, 12, 0, 45), {}, id="later-today-from-a-non-zero-second"),
            pytest.param(utc(2027, 1, 13, 12, 0, 45), {"day": "Friday"}, id="weekday"),
            pytest.param(utc(2027, 1, 13, 12, 0, 45), {"month": "Feb"}, id="month"),
            pytest.param(utc(2027, 1, 13, 12, 0, 45), {"day_of_month": 20}, id="day-of-month"),
            pytest.param(utc(2027, 10, 31, 0, 45, 15), {}, id="fall-back-day"),
        ],
    )
    def test_lands_where_hour_minute_and_zero_seconds_land(self, machine: TimeMachine, clock: FakeHaClock, start: datetime, other_constraints: dict[str, Any]) -> None:
        clock.now = start
        machine.jump_to_next(hour=1, minute=23, second=0, **other_constraints)
        expected = clock.now

        clock.now = start
        machine.jump_to_next(time=time(1, 23), **other_constraints)

        assert clock.now == expected

    def test_without_a_timezone_lands_where_hour_minute_and_zero_seconds_land(self, fake_http: FakeHttp, ha_client: HomeAssistant, clock: FakeHaClock) -> None:
        fake_http.on("GET", "/api/config", {})
        time_machine = create_time_machine(ha_client)
        clock.now = utc(2027, 1, 13, 12, 0, 45)

        time_machine.jump_to_next(time=time(18, 5))

        assert clock.now == utc(2027, 1, 13, 18, 5, 0)

    def test_carries_the_seconds_into_the_result(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        machine.jump_to_next(time=time(15, 30, 20))

        assert clock.now == utc(2027, 1, 13, 15, 30, 20)

    def test_resets_the_seconds_when_the_time_has_none(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 1, 13, 12, 0, 45)

        machine.jump_to_next(time=time(15, 30))

        assert clock.now == utc(2027, 1, 13, 15, 30, 0)

    def test_drops_microseconds(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        machine.jump_to_next(time=time(15, 30, 20, 999_999))

        assert clock.now == utc(2027, 1, 13, 15, 30, 20)

    def test_rejects_a_time_skipped_by_the_spring_forward(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 3, 28, 0, 0)

        with pytest.raises(ValueError, match="01:30:00 does not exist on 2027-03-28 in timezone Europe/London"):
            machine.jump_to_next(time=time(1, 30))

    def test_picks_the_next_occurrence_of_a_time_repeated_by_the_fall_back(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 10, 31, 0, 45)

        machine.jump_to_next(time=time(1, 30))

        assert clock.now == utc(2027, 10, 31, 1, 30)

    @pytest.mark.parametrize("clashing", ["hour", "minute", "second"])
    def test_rejects_a_time_given_with_hour_minute_or_second(self, machine: TimeMachine, clock: FakeHaClock, clashing: str) -> None:
        with pytest.raises(ValueError, match=rf"time.*{clashing}"):
            machine.jump_to_next(time=time(1, 23), **{clashing: 1})

        assert clock.now == utc(2027, 1, 13, 12)

    def test_rejects_a_time_with_a_timezone(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        with pytest.raises(ValueError, match="tzinfo"):
            machine.jump_to_next(time=time(1, 23, tzinfo=UTC))

        assert clock.now == utc(2027, 1, 13, 12)

    def test_takes_every_argument_by_keyword(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        with pytest.raises(TypeError):
            machine.jump_to_next("Feb")  # ty: ignore[too-many-positional-arguments]

        assert clock.now == utc(2027, 1, 13, 12)


class TestGetCurrentLocalTime:
    def test_returns_home_assistant_time_in_london(self, machine: TimeMachine, clock: FakeHaClock) -> None:
        clock.now = utc(2027, 7, 14, 12)

        assert machine.get_current_local_time().isoformat() == "2027-07-14T13:00:00+01:00"

    def test_needs_a_configured_timezone(self, fake_http: FakeHttp, ha_client: HomeAssistant, clock: FakeHaClock) -> None:
        fake_http.on("GET", "/api/config", {})
        time_machine = create_time_machine(ha_client)

        with pytest.raises(ValueError, match="no timezone configured"):
            time_machine.get_current_local_time()


SUN = {"entity_id": "sun.sun", "state": "above_horizon", "attributes": {"next_rising": "2027-01-14T08:05:00+00:00", "next_setting": "2027-01-13T16:10:00+00:00"}}


class TestAdvanceToPreset:
    @pytest.mark.parametrize(
        ("preset", "offset", "expected"),
        [
            pytest.param("sunrise", None, utc(2027, 1, 14, 8, 5), id="sunrise"),
            pytest.param("Sunrise", timedelta(minutes=30), utc(2027, 1, 14, 8, 35), id="after-sunrise"),
            pytest.param("sunset", timedelta(hours=-1), utc(2027, 1, 13, 15, 10), id="before-sunset"),
        ],
    )
    def test_jumps_to_the_next_sun_event(self, machine: TimeMachine, clock: FakeHaClock, fake_http: FakeHttp, preset: str, offset: timedelta | None, expected: datetime) -> None:
        fake_http.on("GET", "/api/states/sun.sun", SUN)

        machine.advance_to_preset(preset, offset)

        assert clock.now == expected

    def test_refuses_a_target_in_the_past(self, machine: TimeMachine, clock: FakeHaClock, fake_http: FakeHttp) -> None:
        fake_http.on("GET", "/api/states/sun.sun", SUN)

        with pytest.raises(TimeMachineError, match="Cannot advance to sunset: calculated target time would not be in the future"):
            machine.advance_to_preset("sunset", timedelta(hours=-5))

        assert clock.now == utc(2027, 1, 13, 12)

    def test_rejects_an_unknown_preset(self, machine: TimeMachine) -> None:
        with pytest.raises(ValueError, match="Invalid preset 'noon'"):
            machine.advance_to_preset("noon")

    @pytest.mark.parametrize(
        ("status", "body", "message"),
        [
            pytest.param(404, None, "Could not retrieve sun.sun entity state", id="no-sun-entity"),
            pytest.param(200, {"attributes": {"elevation": 10}}, r"Could not find sunrise time .* \['elevation'\]", id="no-next-rising"),
            pytest.param(200, {"attributes": {"next_rising": "dawn-ish"}}, "Failed to parse sunrise time 'dawn-ish'", id="unparseable"),
        ],
    )
    def test_reports_an_unusable_sun_entity(self, machine: TimeMachine, fake_http: FakeHttp, status: int, body: Any, message: str) -> None:
        fake_http.on("GET", "/api/states/sun.sun", body, status=status)

        with pytest.raises(TimeMachineError, match=message):
            machine.advance_to_preset("sunrise")


class TestOverrideSun:
    def test_sends_the_override_to_home_assistant(self, machine: TimeMachine, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer) -> None:
        fake_http.on("GET", "/api/states/sun.sun", SUN)
        fake_websocket.on("ha_test_harness/sun/override", lambda _msg: {"override": True, "state": "below_horizon"})

        machine.override_sun("below_horizon", elevation=-6.0, azimuth=200.0)

        assert fake_websocket.commands[-1] == {"id": 1, "type": "ha_test_harness/sun/override", "state": "below_horizon", "elevation": -6.0, "azimuth": 200.0}

    @pytest.mark.parametrize(
        ("arguments", "message"),
        [
            pytest.param({}, "At least one of 'state' or 'elevation'", id="nothing"),
            pytest.param({"state": "eclipsed"}, "Invalid sun state 'eclipsed'", id="state"),
            pytest.param({"elevation": 91.0}, "Invalid elevation '91.0'", id="elevation"),
        ],
    )
    def test_rejects_invalid_arguments(self, machine: TimeMachine, fake_websocket: FakeWebSocketServer, arguments: dict[str, Any], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            machine.override_sun(**arguments)

        assert all(msg["type"] != "ha_test_harness/sun/override" for msg in fake_websocket.commands)
