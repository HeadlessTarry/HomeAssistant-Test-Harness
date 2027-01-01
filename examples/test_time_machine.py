"""Example tests demonstrating TimeMachine usage."""

from datetime import datetime, time, timedelta

from ha_integration_test_harness import HomeAssistant, TimeMachine


class TestTimeMachine:
    def parse_datetime(self, iso_string: str) -> datetime:
        """Parse ISO 8601 datetime string and strip timezone to get naive UTC datetime.

        This treats all timestamps as UTC (matching container timezone) without conversion,
        consistent with TimeMachine's behavior.

        Args:
            iso_string: ISO 8601 formatted datetime string (e.g., "2026-02-02T15:30:00+00:00").

        Returns:
            Naive datetime object in UTC with timezone info stripped for comparison.
        """
        return datetime.fromisoformat(iso_string).replace(tzinfo=None)

    def assert_datetime_is_approx(self, home_assistant: HomeAssistant, expected: datetime, tolerance_in_seconds: int = 5) -> None:
        """Helper to assert that the current datetime is close to expected (within a few seconds)."""

        home_assistant.assert_entity_state("sensor.current_datetime", lambda current_state: abs(self.parse_datetime(current_state) - expected) <= timedelta(seconds=tolerance_in_seconds))

    def first_of_next_month(self, moment: datetime) -> datetime:
        """Midnight at the start of the month after ``moment``."""
        return datetime.combine((moment.replace(day=1) + timedelta(days=32)).replace(day=1), time())

    def test_fast_forward_by_seconds(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing time by seconds."""
        # Query current time before advancement
        before_state = home_assistant.get_state("sensor.current_datetime")
        before_dt = self.parse_datetime(before_state["state"])

        # Fast forward by 30 seconds
        delta = timedelta(seconds=30)
        time_machine.fast_forward(delta)

        # Calculate expected time and verify
        expected_dt = before_dt + delta
        self.assert_datetime_is_approx(home_assistant, expected_dt)

    def test_fast_forward_by_days(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing time by days."""
        # Query current time before advancement
        before_state = home_assistant.get_state("sensor.current_datetime")
        before_dt = self.parse_datetime(before_state["state"])

        # Fast forward by 2 days
        delta = timedelta(days=2)
        time_machine.fast_forward(delta)

        # Calculate expected time and verify
        expected_dt = before_dt + delta
        self.assert_datetime_is_approx(home_assistant, expected_dt)

    def test_fast_forward_by_multiple_units(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing time using multiple time units."""
        # Query current time before advancement
        before_state = home_assistant.get_state("sensor.current_datetime")
        before_dt = self.parse_datetime(before_state["state"])

        # Fast forward by 1 day, 4 hours, 30 minutes
        delta = timedelta(days=1, hours=4, minutes=30)
        time_machine.fast_forward(delta)

        # Calculate expected time
        expected_dt = before_dt + delta
        self.assert_datetime_is_approx(home_assistant, expected_dt)

    def current_datetime(self, home_assistant: HomeAssistant) -> datetime:
        """The current fake time. The example Home Assistant runs in UTC."""
        return self.parse_datetime(home_assistant.get_state("sensor.current_datetime")["state"])

    def test_jump_to_next_weekday(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """A weekday on its own lands on midnight at the start of that day."""
        tomorrow = self.current_datetime(home_assistant) + timedelta(days=1)

        time_machine.jump_to_next(day=tomorrow.strftime("%A"))

        assert self.current_datetime(home_assistant) == datetime.combine(tomorrow.date(), time())

    def test_jump_to_next_month(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """A month on its own lands on midnight at the start of its first day."""
        first_of_next_month = self.first_of_next_month(self.current_datetime(home_assistant))

        time_machine.jump_to_next(month=first_of_next_month.strftime("%b"))

        assert self.current_datetime(home_assistant) == first_of_next_month

    def test_jump_to_first_of_month(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """A current time that already matches stays put; otherwise the next 1st starts at midnight."""
        before_dt = self.current_datetime(home_assistant)

        time_machine.jump_to_next(day_of_month=1)

        expected_dt = before_dt if before_dt.day == 1 else self.first_of_next_month(before_dt)
        assert self.current_datetime(home_assistant) == expected_dt

    def test_jump_to_next_with_time(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test jumping to next Monday at specific time."""
        before_dt = self.current_datetime(home_assistant)

        time_machine.jump_to_next(day="Monday", hour=10, minute=0, second=0)

        after_dt = self.current_datetime(home_assistant)
        assert after_dt >= before_dt
        assert after_dt.weekday() == 0
        assert after_dt.time() == time(10)

    def test_jump_to_next_hour_moves_to_next_day_when_already_past_hour_specified(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """An hour already past today is reached tomorrow, at the start of that hour."""
        time_machine.jump_to_next(hour=12)
        before_dt = self.current_datetime(home_assistant)

        time_machine.jump_to_next(hour=11)

        assert self.current_datetime(home_assistant) == datetime.combine(before_dt.date() + timedelta(days=1), time(11))

    def test_jump_to_next_matches_all_arguments_together(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """month, day and hour name one moment: the first Monday of that month at 10:00:00."""
        first_of_next_month = self.first_of_next_month(self.current_datetime(home_assistant))
        first_monday = first_of_next_month + timedelta(days=-first_of_next_month.weekday() % 7)

        time_machine.jump_to_next(month=first_of_next_month.strftime("%b"), day="Monday", hour=10)

        assert self.current_datetime(home_assistant) == first_monday.replace(hour=10)

    def test_jump_to_next_does_not_carry_over_unspecified_time_components(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """The current hour, minute and second play no part in where a weekday lands."""
        time_machine.fast_forward(timedelta(hours=14, minutes=37, seconds=42))
        tomorrow = self.current_datetime(home_assistant) + timedelta(days=1)

        time_machine.jump_to_next(day=tomorrow.strftime("%A"))

        assert self.current_datetime(home_assistant) == datetime.combine(tomorrow.date(), time())

    def test_advance_to_sunrise(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing to next sunrise."""
        # Ensure that we're starting before sunrise
        time_machine.jump_to_next(hour=3)
        home_assistant.assert_entity_state("sun.sun", "below_horizon")

        # Query sun state to get next_rising time
        sun_state_before = home_assistant.get_state("sun.sun")
        next_rising = self.parse_datetime(sun_state_before["attributes"]["next_rising"])

        # Advance to next sunrise
        time_machine.advance_to_preset("sunrise")

        # Verify current time matches sunrise
        self.assert_datetime_is_approx(home_assistant, next_rising)

        # Verify sun is above horizon (with polling to handle state transition delay)
        home_assistant.assert_entity_state("sun.sun", "above_horizon")

    def test_advance_to_before_sunrise(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing to 30 minutes before next sunrise."""
        # Ensure that we're starting before sunrise
        time_machine.jump_to_next(hour=3)
        home_assistant.assert_entity_state("sun.sun", "below_horizon")

        # Query sun state to get next_rising time
        sun_state_before = home_assistant.get_state("sun.sun")
        next_rising = self.parse_datetime(sun_state_before["attributes"]["next_rising"])

        # Advance to 30 minutes before next sunrise
        offset = timedelta(minutes=-30)
        time_machine.advance_to_preset("sunrise", offset)

        # Verify current time is 30 minutes before sunrise
        expected_dt = next_rising + offset
        self.assert_datetime_is_approx(home_assistant, expected_dt)

        # Verify sun is below horizon (30 min before sunrise = nighttime)
        home_assistant.assert_entity_state("sun.sun", "below_horizon")

    def test_advance_to_after_sunrise(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing to 30 minutes after next sunrise."""
        # Ensure that we're starting before sunrise
        time_machine.jump_to_next(hour=3)
        home_assistant.assert_entity_state("sun.sun", "below_horizon")

        # Query sun state to get next_rising time
        sun_state_before = home_assistant.get_state("sun.sun")
        next_rising = self.parse_datetime(sun_state_before["attributes"]["next_rising"])

        # Advance to 30 minutes after next sunrise
        offset = timedelta(minutes=30)
        time_machine.advance_to_preset("sunrise", offset)

        # Verify current time is 30 minutes after sunrise
        expected_dt = next_rising + offset
        self.assert_datetime_is_approx(home_assistant, expected_dt)

        # Verify sun is above horizon (30 min after sunrise = daytime)
        home_assistant.assert_entity_state("sun.sun", "above_horizon")

    def test_advance_to_sunset(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing to next sunset."""
        # Ensure that we're starting before sunset
        time_machine.jump_to_next(hour=15)
        home_assistant.assert_entity_state("sun.sun", "above_horizon")

        # Query sun state to get next_setting time
        sun_state_before = home_assistant.get_state("sun.sun")
        next_setting = self.parse_datetime(sun_state_before["attributes"]["next_setting"])

        # Advance to next sunset
        time_machine.advance_to_preset("sunset")

        # Verify current time matches sunset
        self.assert_datetime_is_approx(home_assistant, next_setting)

        # Verify sun is below horizon (with polling to handle state transition delay)
        # Sun setting can take minutes to fully transition to below_horizon, so we fast
        # forward a number of minutes first
        time_machine.fast_forward(timedelta(minutes=10))
        home_assistant.assert_entity_state("sun.sun", "below_horizon")

    def test_advance_to_before_sunset(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing to 1 hour before next sunset."""
        # Ensure that we're starting before sunset
        time_machine.jump_to_next(hour=15)
        home_assistant.assert_entity_state("sun.sun", "above_horizon")

        # Query sun state to get next_setting time
        sun_state_before = home_assistant.get_state("sun.sun")
        next_setting = self.parse_datetime(sun_state_before["attributes"]["next_setting"])

        # Advance to 30 minutes before next sunset
        offset = timedelta(minutes=-30)
        time_machine.advance_to_preset("sunset", offset)

        # Verify current time is 30 minutes before sunset
        expected_dt = next_setting + offset
        self.assert_datetime_is_approx(home_assistant, expected_dt)

        # Verify sun is above horizon (30 minutes before sunset = still daytime)
        home_assistant.assert_entity_state("sun.sun", "above_horizon")

    def test_advance_to_after_sunset(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing to 1 hour after next sunset."""
        # Ensure that we're starting before sunset
        time_machine.jump_to_next(hour=15)
        home_assistant.assert_entity_state("sun.sun", "above_horizon")

        # Query sun state to get next_setting time
        sun_state_before = home_assistant.get_state("sun.sun")
        next_setting = self.parse_datetime(sun_state_before["attributes"]["next_setting"])

        # Advance to 30 minutes after next sunset
        offset = timedelta(minutes=30)
        time_machine.advance_to_preset("sunset", offset)

        # Verify current time is 30 minutes after sunset
        expected_dt = next_setting + offset
        self.assert_datetime_is_approx(home_assistant, expected_dt)

        # Verify sun is below horizon (30 minutes after sunset = nighttime)
        home_assistant.assert_entity_state("sun.sun", "below_horizon")

    def test_fast_forward_by_one_year(self, home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
        """Test advancing time by one year to verify long-lived token works beyond 90-day refresh token limit."""
        # Query current time before advancement
        before_state = home_assistant.get_state("sensor.current_datetime")
        before_dt = self.parse_datetime(before_state["state"])

        # Fast forward by 1 year
        delta = timedelta(days=365)
        time_machine.fast_forward(delta)

        # Calculate expected time and verify
        # Use larger tolerance (15s) since chunking introduces more opportunity for drift
        expected_dt = before_dt + delta
        self.assert_datetime_is_approx(home_assistant, expected_dt, tolerance_in_seconds=15)
