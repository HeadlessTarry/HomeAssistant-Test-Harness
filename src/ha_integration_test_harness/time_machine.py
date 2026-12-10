"""Time manipulation utilities for integration tests."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from datetime import time as dt_time
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta

from .exceptions import TimeMachineError

if TYPE_CHECKING:
    from .homeassistant_client import HomeAssistant

logger = logging.getLogger(__name__)

# Month name to number mapping (case-insensitive)
MONTH_NAMES = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

# Day name to weekday mapping (case-insensitive, Monday=0)
DAY_NAMES = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


class TimeMachine:
    """Manages time manipulation for integration tests using WebSocket time control.

    This class enables deterministic testing of time-based automations by allowing
    tests to advance time forward in the containerized Home Assistant environment.

    **IMPORTANT LIMITATION**: The public API (fast_forward, jump_to_next) only moves
    time forward, never backward. This is a design constraint to prevent test
    interdependence.

    The TimeMachine is session-scoped, meaning time persists across all tests in a
    test session. Tests that depend on specific time conditions must explicitly
    advance time to the desired state at the start of the test.
    """

    def __init__(
        self,
        apply_time_change: Callable[[datetime], None],
        advance_time: Callable[[timedelta], None],
        get_current_time_ws: Callable[[], datetime],
        on_time_set: Callable[[], None] | None = None,
        get_entity_state: Callable[[str], dict[str, Any] | None] | None = None,
        timezone: str | None = None,
        override_sun_callback: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        """Initialize the time machine.

        Args:
            apply_time_change: Callback to set absolute time via WebSocket (receives target datetime).
            advance_time: Callback to advance time by a relative offset via WebSocket (receives timedelta).
            get_current_time_ws: Callback to get current fake time via WebSocket.
            on_time_set: Optional callback to invoke after setting time (e.g., for post-time-change hooks).
            get_entity_state: Optional callback to get entity state (e.g., for sunrise/sunset times).
            timezone: IANA timezone name (e.g. "Europe/London") used by ``jump_to_next`` to
                interpret ``hour``/``minute``/``second`` arguments as local wall-clock time.
                When ``None`` (the default), those arguments are treated as UTC.
                Typically set to the timezone configured in Home Assistant so that test
                arguments match the HA automations being tested.
            override_sun_callback: Optional callback to override sun conditions via WebSocket.

        Raises:
            ValueError: If ``timezone`` is provided but is not a valid IANA timezone name.
        """
        self._apply_time_change = apply_time_change
        self._advance_time = advance_time
        self._get_current_time_ws = get_current_time_ws
        self._on_time_set = on_time_set
        self._get_entity_state = get_entity_state
        self._fake_time: datetime | None = None
        self._override_sun_callback = override_sun_callback

        if timezone is not None:
            try:
                self._tz: ZoneInfo | None = ZoneInfo(timezone)
            except (ZoneInfoNotFoundError, KeyError) as e:
                raise ValueError(f"Invalid timezone '{timezone}': {e}. Use a valid IANA timezone name such as 'Europe/London' or 'America/New_York'.") from e
        else:
            self._tz = None

    def _get_current_time(self) -> datetime:
        """Get current fake time from WebSocket.

        Always fetches fresh from WebSocket to ensure accuracy across test boundaries.
        This adds ~10-50ms latency per call, but ensures we always have the latest time
        even if another test has modified it. Since TimeMachine is session-scoped and
        time persists across tests, we cannot rely on cached values.

        Returns:
            Current fake time as a datetime object.
        """
        try:
            self._fake_time = self._get_current_time_ws().replace(tzinfo=None, microsecond=0)
            logger.debug(f"Fetched fake time from WebSocket: {self._fake_time}")
        except Exception as e:
            if self._fake_time is None:
                self._fake_time = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
            logger.debug(f"Using cached/fallback fake time: {self._fake_time} (WebSocket error: {e})")
        return self._fake_time

    def get_current_local_time(self) -> datetime:
        """Get the current fake time in the configured local timezone.

        Fetches the current fake time from the WebSocket (which returns UTC) and
        converts it to the local timezone configured on this TimeMachine instance.

        Returns:
            Timezone-aware datetime in the configured local timezone.

        Raises:
            ValueError: If no timezone was configured on this TimeMachine instance.
        """
        if self._tz is None:
            raise ValueError("Cannot get local time: no timezone configured. Pass timezone= (e.g. 'Europe/London') when constructing the TimeMachine.")
        current_utc = self._get_current_time().replace(tzinfo=UTC)
        return current_utc.astimezone(self._tz)

    def _local_time_to_utc(self, reference_utc: datetime, hour: int | None, minute: int | None, second: int | None, current_time: datetime) -> datetime:
        """Apply hour/minute/second constraints in the configured local timezone, returning naive UTC.

        Converts ``reference_utc`` to local time, applies the supplied h/m/s constraints, then
        converts back to naive UTC with full DST handling:

        - **Non-existent hour** (spring-forward gap): raises ``ValueError``.
        - **Ambiguous hour** (fall-back): returns the first occurrence (fold=0) if it is still in
          the future relative to ``current_time``, otherwise returns the second occurrence (fold=1).

        Args:
            reference_utc: Naive UTC datetime whose *date* establishes the target local date.
            hour: Target local hour (already range-validated by the caller), or None to preserve.
            minute: Target local minute (already range-validated by the caller), or None to preserve.
            second: Target local second (already range-validated by the caller), or None to preserve.
            current_time: Current naive UTC fake time used for ambiguous-hour resolution.

        Returns:
            Naive UTC datetime representing the requested local wall-clock time.

        Raises:
            ValueError: If the resulting local time does not exist on the target date (spring-forward gap).
        """
        assert self._tz is not None  # noqa: S101 - narrows the type for mypy; caller must check self._tz is set before calling this method

        # Convert the reference UTC datetime to local time to determine the target local date.
        # The time components of local_naive are overwritten below; only the date is meaningful here.
        local_naive = reference_utc.replace(tzinfo=UTC).astimezone(self._tz).replace(tzinfo=None)

        if hour is not None:
            local_naive = local_naive.replace(hour=hour)
        if minute is not None:
            local_naive = local_naive.replace(minute=minute)
        if second is not None:
            local_naive = local_naive.replace(second=second)

        # Detect non-existent hour (spring-forward gap).
        # Attaching the timezone with fold=0 and round-tripping through UTC back to local will
        # return a different wall-clock time if the hour doesn't exist (the UTC instant maps to
        # a time after the gap was skipped). The round trip must go through UTC: astimezone()
        # to a datetime's own tzinfo returns it unchanged.
        dt_aware_f0 = local_naive.replace(tzinfo=self._tz, fold=0)
        back_local = dt_aware_f0.astimezone(UTC).astimezone(self._tz)
        if back_local.hour != local_naive.hour or back_local.minute != local_naive.minute or back_local.second != local_naive.second:
            tz_name = self._tz.key or str(self._tz)
            raise ValueError(
                f"The time {local_naive.strftime('%H:%M:%S')} does not exist on "
                f"{local_naive.strftime('%Y-%m-%d')} in timezone {tz_name}: "
                f"clocks spring forward past this time. Use a time outside the gap, "
                f"or use fast_forward() to advance to the exact moment you need."
            )

        # Compute the UTC equivalent for both fold=0 and fold=1.
        utc0 = dt_aware_f0.astimezone(UTC).replace(tzinfo=None)
        utc1 = local_naive.replace(tzinfo=self._tz, fold=1).astimezone(UTC).replace(tzinfo=None)

        if utc0 == utc1:
            # Unambiguous: one unique UTC instant.
            return utc0

        # If both are in the past, utc1 is returned; the caller is responsible for
        # detecting this and retrying on the next valid date.
        return utc0 if utc0 > current_time else utc1

    def _set_time(self, target_dt: datetime, log_message: str, error_message_prefix: str) -> None:
        """Apply time change via WebSocket and update internal state.

        This helper method encapsulates the common pattern of applying time changes,
        updating internal state, logging, and invoking callbacks.

        Args:
            target_dt: Target datetime to set.
            log_message: Complete log message to emit (should include formatted time).
            error_message_prefix: Error message prefix (exception details will be appended).

        Raises:
            TimeMachineError: If time manipulation fails.
        """
        target_dt = target_dt.replace(microsecond=0)

        try:
            self._apply_time_change(target_dt)
            self._fake_time = target_dt
            logger.debug(log_message)

            if self._on_time_set is not None:
                self._on_time_set()
        except Exception as e:
            raise TimeMachineError(f"{error_message_prefix}: {e}") from e

    def fast_forward(self, delta: timedelta) -> None:
        """Advance time forward by the specified timedelta.

        This method advances time by a relative offset. The advancement is cumulative -
        calling this method multiple times will continue advancing from the current fake time.

        Args:
            delta: A timedelta object specifying the amount of time to advance.
                   Supports weeks, days, hours, minutes, seconds, and microseconds.

        Example:
            # Advance by 1 day
            time_machine.fast_forward(timedelta(days=1))

            # Advance by 1 hour and 30 minutes
            time_machine.fast_forward(timedelta(hours=1, minutes=30))

            # Advance by 2 weeks, 3 days, and 4 hours
            time_machine.fast_forward(timedelta(weeks=2, days=3, hours=4))

            # Advance by 30 seconds
            time_machine.fast_forward(timedelta(seconds=30))

        Raises:
            ValueError: If delta is negative (time can only move forward).
            TimeMachineError: If time manipulation fails.
        """
        if delta.total_seconds() < 0:
            raise ValueError(f"Cannot advance time backwards: delta={delta}. Time can only move forward.")

        try:
            self._advance_time(delta)
            self._fake_time = self._get_current_time()
            logger.debug(f"Advanced time by {delta} -> {self._fake_time}")

            if self._on_time_set is not None:
                self._on_time_set()
        except Exception as e:
            raise TimeMachineError(f"Failed to advance time by {delta}: {e}") from e

    def jump_to_next(
        self,
        *,
        month: str | None = None,
        day: str | None = None,
        day_of_month: int | None = None,
        time: dt_time | None = None,
        hour: int | None = None,
        minute: int | None = None,
        second: int | None = None,
    ) -> None:
        """Jump to the next occurrence of specified calendar constraints.

        This method advances time to the next datetime matching the specified constraints.
        Constraints are applied in a specific order to ensure predictable behavior:

        1. Month: Advance to the next occurrence of the specified month
        2. Day of month: Set the day of the month (may advance to next month if needed)
        3. Weekday: Advance to the next occurrence of the specified weekday
        4. Time: Set hour/minute/second (preserving unspecified components)

        All parameters are optional and keyword-only. Unspecified time components
        (hour/minute/second) preserve their values from the current fake time, unless ``time``
        is given.

        Args:
            month: Month name ("Jan"/"January") or 3-char abbreviation (case-insensitive).
            day: Weekday name ("Mon"/"Monday") or 3-char abbreviation (case-insensitive).
            day_of_month: Day of the month (1-31). Applied after month, before weekday.
            time: Time of day as a naive ``datetime.time``, in place of ``hour``/``minute``/``second``.
                It sets all three: ``time(1, 23)`` means 01:23:00, not 01:23 at the current fake
                second. ``jump_to_next(time=time(1, 23))`` behaves exactly like
                ``jump_to_next(hour=1, minute=23, second=0)``. Fake time has whole-second
                resolution, so microseconds are dropped. Cannot be combined with ``hour``,
                ``minute`` or ``second``, and must not carry a ``tzinfo``.
            hour: Hour of day (0-23). Preserves current hour if omitted.
            minute: Minute (0-59). Preserves current minute if omitted.
            second: Second (0-59). Preserves current second if omitted.

        Example:
            # Jump to next Monday at current time
            time_machine.jump_to_next(day="Monday")

            # Jump to next February, preserving current day and time
            time_machine.jump_to_next(month="Feb")

            # Jump to 1st of next month (or current month if before the 1st)
            time_machine.jump_to_next(day_of_month=1)

            # Complex: From Jan 31 14:30:00, jump to next Monday in February at 10:00:00
            # Result: Feb 3 10:00:00 (1st of Feb is Sat, next Mon is 3rd, time set to 10:00)
            time_machine.jump_to_next(month="Feb", day="Monday", hour=10)

            # Constraint sequence example: From Tue Jan 31 14:30:00
            # jump_to_next(day_of_month=1, day="Monday")
            # Step 1: Set to Feb 1 14:30:00 (day_of_month=1, but Feb 1 is Saturday)
            # Step 2: Advance to next Monday -> Feb 3 14:30:00

        **Timezone behaviour:**
        When the ``TimeMachine`` was constructed with a ``timezone`` (e.g. ``"Europe/London"``),
        ``hour``, ``minute``, and ``second`` are interpreted as **local wall-clock time** in that
        timezone. The internal fake time is always stored and written to the container as naive UTC,
        so the conversion from local time → UTC is handled automatically — callers do not need to
        know whether DST is currently active.

        When no ``timezone`` was configured, ``hour``/``minute``/``second`` are applied as UTC
        (the legacy behaviour).

        **DST edge cases (when timezone is configured):**

        - **Non-existent hour** (spring-forward gap, e.g. ``hour=1, minute=30`` in Europe/London on
          the spring-forward date): ``ValueError`` is raised with a message explaining which hour
          is skipped and on which date.
        - **Ambiguous hour** (fall-back, e.g. ``hour=1, minute=30`` on the fall-back date, which
          occurs twice): the first occurrence (pre-transition, DST) is chosen if it has not yet
          passed; otherwise the second occurrence (post-transition, standard time) is used. This
          ensures the ``jump_to_next`` always lands on the *next* upcoming occurrence of the
          requested local time.

        Raises:
            ValueError: If month/day names are invalid, numeric values are out of range, the
                requested hour does not exist in the configured timezone on the target date,
                ``time`` is combined with ``hour``/``minute``/``second``, or ``time`` has a ``tzinfo``.
            TypeError: If any argument is passed by position.
            TimeMachineError: If time manipulation fails.
        """
        if time is not None:
            clashing = [name for name, value in (("hour", hour), ("minute", minute), ("second", second)) if value is not None]
            if clashing:
                raise ValueError(f"Cannot combine 'time' with {', '.join(repr(name) for name in clashing)}: 'time' already sets the hour, minute and second.")
            if time.tzinfo is not None:
                raise ValueError(f"'time' must not have a tzinfo (got {time.tzinfo!r}): the time of day is always local to the timezone configured in the harness.")
            hour, minute, second = time.hour, time.minute, time.second

        current_time = self._get_current_time()
        target_dt = current_time

        # Step 1: Apply month constraint if specified
        if month is not None:
            month_lower = month.lower()
            if month_lower not in MONTH_NAMES:
                raise ValueError(f"Invalid month name '{month}'. Use full name or 3-char abbreviation (e.g., 'Jan', 'January').")

            target_month = MONTH_NAMES[month_lower]
            original_day = target_dt.day

            # For "next occurrence" semantics:
            # - If target month is the same as or earlier than the current month, advance to next year
            if target_month <= target_dt.month:
                # Advance to next year and safely set month
                # relativedelta with day=31 sets to last valid day of the month
                target_dt = target_dt + relativedelta(years=1, month=target_month)
                # Try to preserve the original day, or use last day of month if it doesn't exist
                try:
                    target_dt = target_dt.replace(day=original_day)
                except ValueError:
                    # Day doesn't exist in target month, use last day
                    target_dt = target_dt + relativedelta(day=31)  # relativedelta day=31 gives last day of month
            else:
                # Same year, safely set month
                target_dt = target_dt + relativedelta(month=target_month)
                # Try to preserve the original day
                try:
                    target_dt = target_dt.replace(day=original_day)
                except ValueError:
                    # Day doesn't exist in target month, use last day
                    target_dt = target_dt + relativedelta(day=31)  # relativedelta day=31 gives last day of month

        # Step 2: Apply day_of_month constraint if specified
        if day_of_month is not None:
            if not 1 <= day_of_month <= 31:
                raise ValueError(f"Invalid day_of_month '{day_of_month}'. Must be between 1 and 31.")

            try:
                # Try to set the day in current month
                candidate_dt = target_dt.replace(day=day_of_month)

                # If this is not in the future, advance to next month
                if candidate_dt <= current_time:
                    # Move to next month and try again
                    target_dt = target_dt + relativedelta(months=1)
                    # Handle month-end edge cases (e.g., day=31 in February)
                    try:
                        target_dt = target_dt.replace(day=day_of_month)
                    except ValueError:
                        # Day doesn't exist in target month, use last day of month
                        target_dt = target_dt + relativedelta(day=31)  # relativedelta day=31 gives last day
                else:
                    target_dt = candidate_dt
            except ValueError:
                # Day doesn't exist in current month, advance to next month
                target_dt = target_dt + relativedelta(months=1, day=day_of_month)

        # Step 3: Apply weekday constraint if specified
        if day is not None:
            day_lower = day.lower()
            if day_lower not in DAY_NAMES:
                raise ValueError(f"Invalid day name '{day}'. Use full name or 3-char abbreviation (e.g., 'Mon', 'Monday').")

            target_weekday = DAY_NAMES[day_lower]
            current_weekday = target_dt.weekday()

            # Calculate days until target weekday
            days_ahead = (target_weekday - current_weekday) % 7

            # If days_ahead is 0 and we're on the target weekday already,
            # check if this would still be in the future
            if days_ahead == 0 and target_dt <= current_time:
                # Need to advance a full week
                days_ahead = 7

            if days_ahead > 0:
                target_dt = target_dt + timedelta(days=days_ahead)

        # Step 4: Apply time constraints (hour/minute/second) if specified.
        #
        # When self._tz is set, hour/minute/second are interpreted as local wall-clock
        # time in that timezone and the result is converted to naive UTC for storage.
        # This ensures callers always reason in local time regardless of DST state.
        #
        # When self._tz is None, the arguments are applied directly as UTC (legacy behaviour).

        # Validate ranges up-front regardless of timezone mode
        if hour is not None and not 0 <= hour <= 23:
            raise ValueError(f"Invalid hour '{hour}'. Must be between 0 and 23.")
        if minute is not None and not 0 <= minute <= 59:
            raise ValueError(f"Invalid minute '{minute}'. Must be between 0 and 59.")
        if second is not None and not 0 <= second <= 59:
            raise ValueError(f"Invalid second '{second}'. Must be between 0 and 59.")

        time_args_specified = any(x is not None for x in (hour, minute, second))

        if time_args_specified and self._tz is not None:
            # --- Timezone-aware path ---
            # Apply h/m/s in local time with full DST handling (non-existent / ambiguous hours).
            target_dt = self._local_time_to_utc(target_dt, hour, minute, second, current_time)

            # Forward-only check: if the resulting UTC is still in the past, the target
            # local time has already passed today — advance by one local day (or a full week
            # to preserve a weekday constraint), then redo the full DST-aware conversion for the
            # new date so non-existent and ambiguous hours on the retry date are also handled.
            if target_dt <= current_time:
                days_to_add = 7 if day is not None else 1
                next_day_utc = target_dt + timedelta(days=days_to_add)
                target_dt = self._local_time_to_utc(next_day_utc, hour, minute, second, current_time)

        else:
            # --- UTC path (legacy behaviour when no timezone is configured) ---
            if hour is not None:
                target_dt = target_dt.replace(hour=hour)
            if minute is not None:
                target_dt = target_dt.replace(minute=minute)
            if second is not None:
                target_dt = target_dt.replace(second=second)

            # Check if time constraints resulted in a time that's not in the future.
            # If so, advance to the next valid occurrence at the specified time.
            if target_dt <= current_time:
                # Preserve the requested weekday by advancing a full week; with no weekday constraint, just move to the next day.
                target_dt = target_dt + timedelta(days=7) if day is not None else target_dt + timedelta(days=1)

        # Apply time change
        time_str = target_dt.strftime("%Y-%m-%d %H:%M:%S")
        self._set_time(
            target_dt,
            log_message=f"Jumped to next occurrence matching constraints -> {time_str}",
            error_message_prefix=f"Failed to jump to {time_str}",
        )

    def advance_to_preset(self, preset: str, offset: timedelta | None = None) -> None:
        """Advance time to the next sunrise or sunset, with optional offset.

        This method queries the Home Assistant sun.sun entity to get the next occurrence
        of sunrise or sunset, applies an optional offset, and advances time to that point.

        Args:
            preset: Either "sunrise" or "sunset" (case-insensitive).
            offset: Optional timedelta to add to the preset time (can be negative for "before").

        Example:
            # Advance to next sunrise
            time_machine.advance_to_preset("sunrise")

            # Advance to 30 minutes after next sunrise
            time_machine.advance_to_preset("sunrise", timedelta(minutes=30))

            # Advance to 1 hour before next sunset
            time_machine.advance_to_preset("sunset", timedelta(hours=-1))

        Raises:
            ValueError: If get_entity_state callback is not configured or preset is invalid.
            TimeMachineError: If entity fetch fails, parsing fails, or result would not be in future.
        """
        # Validate callback is configured
        if self._get_entity_state is None:
            raise ValueError("Cannot use advance_to_preset: get_entity_state callback not configured in TimeMachine. This callback is required to fetch sunrise/sunset times from Home Assistant.")

        # Validate preset
        preset_lower = preset.lower()
        if preset_lower not in ("sunrise", "sunset"):
            raise ValueError(f"Invalid preset '{preset}'. Must be 'sunrise' or 'sunset'.")

        # Fetch sun.sun entity state
        sun_state = self._get_entity_state("sun.sun")
        if sun_state is None:
            raise TimeMachineError("Could not retrieve sun.sun entity state from Home Assistant.")

        # Extract the appropriate attribute
        attributes = sun_state.get("attributes", {})
        time_str_from_entity = attributes.get("next_rising") if preset_lower == "sunrise" else attributes.get("next_setting")  # otherwise sunset

        if not time_str_from_entity:
            raise TimeMachineError(f"Could not find {preset_lower} time in sun.sun entity attributes. Available attributes: {list(attributes.keys())}")

        # Parse the ISO 8601 datetime string
        try:
            # Home Assistant returns ISO 8601 format with timezone
            # e.g., "2026-01-21T07:30:00+00:00"
            preset_dt = datetime.fromisoformat(time_str_from_entity)
            # Containers run in UTC, so strip timezone info to get naive UTC datetime
            preset_dt = preset_dt.replace(tzinfo=None)
        except (ValueError, AttributeError) as e:
            raise TimeMachineError(f"Failed to parse {preset_lower} time '{time_str_from_entity}': {e}") from e

        # Apply offset if provided
        offset_applied = offset if offset is not None else timedelta()
        target_dt = preset_dt + offset_applied

        # Validate that we're moving forward in time
        current_time = self._get_current_time()
        if target_dt <= current_time:
            raise TimeMachineError(
                f"Cannot advance to {preset_lower}: calculated target time would not be in the future.\n"
                f"  Current fake time: {current_time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"  Preset ({preset_lower}): {preset_dt.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"  Offset applied: {offset_applied}\n"
                f"  Target time: {target_dt.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"Time can only move forward. The sun.sun entity's next_{('rising' if preset_lower == 'sunrise' else 'setting')} "
                f"may be stale or the offset may be too negative."
            )

        # Apply time change
        time_str = target_dt.strftime("%Y-%m-%d %H:%M:%S")
        self._set_time(
            target_dt,
            log_message=f"Advanced to {preset_lower} with offset {offset_applied} -> {time_str}",
            error_message_prefix=f"Failed to advance to {preset_lower} at {time_str}",
        )

    def override_sun(
        self,
        state: str | None = None,
        elevation: float | None = None,
        azimuth: float | None = None,
    ) -> None:
        """Override sun conditions for testing.

        Patches the sun helper functions (is_up, get_astral_event_next, astral.sun.elevation)
        to return the specified values, independent of the actual fake time. Also sets the
        sun.sun entity state and attributes.

        This is useful for testing automations with sun conditions (sun.is_set, sun.is_up, etc.)
        at specific times without needing to jump to a date where the sun would naturally be
        in the desired position.

        Args:
            state: "above_horizon" or "below_horizon" (optional). If only state is provided,
                a plausible elevation is set automatically (+15° for above, -5° for below).
            elevation: Sun elevation in degrees (optional). If only elevation is provided,
                the state is derived from it (> -0.833° = above_horizon, else below_horizon).
            azimuth: Sun azimuth in degrees (optional).

        Examples:
            # Force sun to be set (for testing sun.is_set condition)
            time_machine.override_sun("below_horizon")

            # Force sun to be up (for testing sun.is_up condition)
            time_machine.override_sun("above_horizon")

            # Set specific elevation (for testing elevation-based conditions)
            time_machine.override_sun(elevation=-10.0)

            # Set both state and elevation
            time_machine.override_sun("below_horizon", elevation=-6.0)

        Raises:
            ValueError: If override_sun_callback is not configured, or if arguments are invalid.
        """
        if self._override_sun_callback is None:
            raise ValueError("Cannot use override_sun: override_sun_callback not configured in TimeMachine. This callback is required to override sun conditions via WebSocket.")

        # Validate arguments
        if state is None and elevation is None:
            raise ValueError("At least one of 'state' or 'elevation' must be provided.")

        if state is not None and state not in ("above_horizon", "below_horizon"):
            raise ValueError(f"Invalid sun state '{state}'. Must be 'above_horizon' or 'below_horizon'.")

        if elevation is not None and (elevation < -90.0 or elevation > 90.0):
            raise ValueError(f"Invalid elevation '{elevation}'. Must be between -90 and 90 degrees.")

        # Call the callback
        self._override_sun_callback(state=state, elevation=elevation, azimuth=azimuth)


def create_time_machine(home_assistant: HomeAssistant) -> TimeMachine:
    """Build a TimeMachine that controls time in ``home_assistant`` over its WebSocket time commands.

    Reads the timezone from Home Assistant's config so ``jump_to_next`` takes local wall-clock times.

    Args:
        home_assistant: The client for the Home Assistant instance whose clock to control.

    Returns:
        A TimeMachine wired to ``home_assistant``.

    Raises:
        RuntimeError: If Home Assistant's config cannot be fetched or names an unrecognised timezone.
    """
    try:
        ha_config = home_assistant.get_config()
        timezone_str = ha_config.get("time_zone")
    except Exception as e:
        raise RuntimeError(f"time_machine fixture: failed to fetch Home Assistant config at session startup — is Home Assistant healthy? Underlying error: {e}") from e

    def _apply_time_change(target_dt: datetime) -> None:
        if target_dt.tzinfo is None:
            target_dt = target_dt.replace(tzinfo=UTC)
        timestamp_str = target_dt.isoformat()
        home_assistant.ws_time_set(timestamp_str)

    def _advance_time(delta: timedelta) -> None:
        # Break large advances into chunks to handle cascading timers
        # Each chunk is a separate WebSocket call to avoid cumulative timeouts
        # Use adaptive chunk size based on total duration to avoid too many iterations
        total_seconds = delta.total_seconds()
        if total_seconds <= 300:  # 5 minutes or less
            chunk_size = 60.0  # Max 5 iterations
        elif total_seconds <= 3600:  # 1 hour or less
            chunk_size = 300.0  # 5 minutes, max 12 iterations
        elif total_seconds <= 86400:  # 1 day or less
            chunk_size = 3600.0  # 1 hour, max 24 iterations
        else:  # More than 1 day
            chunk_size = 86400.0  # 1 day, max 365 iterations for 1 year

        remaining = total_seconds
        while remaining > 0:
            chunk = min(chunk_size, remaining)
            home_assistant.ws_time_advance(chunk)
            remaining -= chunk

    def _get_current_time_ws() -> datetime:
        result = home_assistant.ws_time_get()
        return datetime.fromisoformat(result["timestamp"])

    def _override_sun_callback(state: str | None = None, elevation: float | None = None, azimuth: float | None = None) -> dict[str, Any]:
        return home_assistant.ws_sun_override(state=state, elevation=elevation, azimuth=azimuth)

    try:
        return TimeMachine(
            apply_time_change=_apply_time_change,
            advance_time=_advance_time,
            get_current_time_ws=_get_current_time_ws,
            get_entity_state=home_assistant.get_state,
            timezone=timezone_str,
            override_sun_callback=_override_sun_callback,
        )
    except ValueError as e:
        raise RuntimeError(
            f"time_machine fixture: Home Assistant returned an unrecognised timezone '{timezone_str}'. "
            f"Check the 'time_zone' field in your HA configuration.yaml. "
            f"See: https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/blob/main/docs/usage.md "
            f"Underlying error: {e}"
        ) from e
