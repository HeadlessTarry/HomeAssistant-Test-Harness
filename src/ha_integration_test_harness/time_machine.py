"""Time manipulation utilities for integration tests."""

import logging
from calendar import monthrange
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from itertools import product
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

    **IMPORTANT LIMITATION**: The public API (fast_forward, jump_to_next) never moves
    time backward, and jump_to_next stays put when the current time already matches.
    This is a design constraint to prevent test interdependence.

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
            timezone: IANA timezone name (e.g. "Europe/London") in which
                ``jump_to_next`` matches all of its arguments, calendar and time of day.
                When ``None`` (the default), they are matched in UTC.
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

    def _find_next_match(self, current_time: datetime, date_matches: Callable[[date], bool], hours: Sequence[int], minutes: Sequence[int], seconds: Sequence[int]) -> datetime:
        """Find the earliest moment, at or after ``current_time``, whose local date and time of day match.

        Walks the local dates forward from today. A local time repeated by a fall-back has two
        instants, and the earliest one not yet passed wins.

        Args:
            current_time: Current naive UTC fake time.
            date_matches: Whether a local date satisfies the calendar arguments. It must accept some date.
            hours: Acceptable local hours, ascending.
            minutes: Acceptable local minutes, ascending.
            seconds: Acceptable local seconds, ascending.

        Returns:
            The matching moment as naive UTC.

        Raises:
            ValueError: If the first matching date only offers times that a spring-forward gap, still ahead, skips.
        """
        tz = self._tz or UTC
        now = current_time.replace(tzinfo=UTC)
        day = now.astimezone(tz).date()

        while True:
            if date_matches(day):
                walls = (datetime.combine(day, dt_time(hour, minute, second)) for hour, minute, second in product(hours, minutes, seconds))
                earliest, skipped = self._scan_date(walls, now)
                if earliest is not None:
                    return earliest.replace(tzinfo=None)
                if skipped is not None:
                    raise ValueError(
                        f"The time {skipped.strftime('%H:%M:%S')} does not exist on "
                        f"{skipped.strftime('%Y-%m-%d')} in timezone {tz}: "
                        f"clocks spring forward past this time. Use a time outside the gap, "
                        f"or use fast_forward() to advance to the exact moment you need."
                    )
            day += timedelta(days=1)

    def _scan_date(self, walls: Iterable[datetime], now: datetime) -> tuple[datetime | None, datetime | None]:
        """Scan one local date's matching wall-clock times for the earliest instant not yet passed.

        Args:
            walls: Naive local times on one date, ascending.
            now: Current fake time, aware UTC.

        Returns:
            The earliest upcoming instant in UTC, or None if there is none, and the first time still
            ahead that a spring-forward gap skips, or None if the scan met no such time.
        """
        tz = self._tz or UTC
        local_now = now.astimezone(tz).replace(tzinfo=None)
        earliest: datetime | None = None
        skipped: datetime | None = None

        for wall in walls:
            instants = [wall.replace(tzinfo=tz, fold=fold).astimezone(UTC) for fold in (0, 1)]
            # Only a time inside a spring-forward gap fails to survive the round trip through UTC.
            if instants[0].astimezone(tz).replace(tzinfo=None) != wall:
                if skipped is None and wall > local_now:
                    skipped = wall
                continue
            upcoming = [instant for instant in instants if instant >= now]
            if upcoming and (earliest is None or upcoming[0] < earliest):
                earliest = upcoming[0]
            # Later wall times cannot come earlier once the first occurrence of this one is upcoming.
            if instants[0] >= now:
                break

        return earliest, skipped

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
        """Jump to the earliest moment, at or after the current fake time, that matches every argument.

        All arguments are optional and keyword-only, and all the given ones must match together:
        ``day_of_month=1, day="Monday"`` is the next 1st that is a Monday. An argument left out
        is free and takes whatever value gives the earliest match, so ``day="Monday"`` lands on
        Monday 00:00:00 and ``hour=16`` lands on 16:00:00.

        A current fake time that already matches is itself the target, and fake time stays where
        it is. From 14:30:20, ``hour=14, minute=30`` does not move, while ``time=time(14, 30)``
        pins the second to 0 and lands on the next day. A call with no arguments does not move.

        Args:
            month: Month name ("Jan"/"January") or 3-char abbreviation (case-insensitive).
            day: Weekday name ("Mon"/"Monday") or 3-char abbreviation (case-insensitive).
            day_of_month: Day of the month (1-31). Months that lack the day are skipped.
            time: Time of day as a naive ``datetime.time``, in place of ``hour``/``minute``/``second``.
                It sets all three: ``time(1, 23)`` means 01:23:00, so
                ``jump_to_next(time=time(1, 23))`` behaves exactly like
                ``jump_to_next(hour=1, minute=23, second=0)``. Fake time has whole-second
                resolution, so microseconds are dropped. Cannot be combined with ``hour``,
                ``minute`` or ``second``, and must not carry a ``tzinfo``.
            hour: Hour of day (0-23).
            minute: Minute (0-59).
            second: Second (0-59).

        Example:
            # From Wed 2026-07-15 14:30:20
            time_machine.jump_to_next(day="Monday")                    # Mon 2026-07-20 00:00:00
            time_machine.jump_to_next(day="Monday", hour=10)           # Mon 2026-07-20 10:00:00

            # From Wed 2026-07-15 14:30:20
            time_machine.jump_to_next(month="Aug")                     # Sat 2026-08-01 00:00:00
            time_machine.jump_to_next(day_of_month=1, day="Monday")    # Mon 2027-02-01 00:00:00

        **Timezone behaviour:**
        When the ``TimeMachine`` was constructed with a ``timezone`` (e.g. ``"Europe/London"``),
        every argument is matched against the **local** date and time in that timezone. The
        internal fake time is always stored and written to the container as naive UTC, so the
        conversion is handled automatically. Without a ``timezone``, arguments are matched in UTC.

        **DST edge cases (when timezone is configured):**

        - **Non-existent time** (spring-forward gap, e.g. ``hour=1, minute=30`` in Europe/London):
          ``ValueError`` is raised when the gap is still ahead on the first matching date and the
          free components allow no other moment on that date. A gap already past counts as a
          passed time.
        - **Ambiguous time** (fall-back, e.g. ``hour=1, minute=30``, which occurs twice): the
          next upcoming occurrence is chosen.

        Raises:
            ValueError: If month/day names are invalid, numeric values are out of range, no date can
                ever match ``month`` with ``day_of_month``, the requested time does not exist in the
                configured timezone, ``time`` is combined with ``hour``/``minute``/``second``, or
                ``time`` has a ``tzinfo``. Fake time does not move.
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

        target_month: int | None = None
        if month is not None:
            target_month = MONTH_NAMES.get(month.lower())
            if target_month is None:
                raise ValueError(f"Invalid month name '{month}'. Use full name or 3-char abbreviation (e.g., 'Jan', 'January').")

        target_weekday: int | None = None
        if day is not None:
            target_weekday = DAY_NAMES.get(day.lower())
            if target_weekday is None:
                raise ValueError(f"Invalid day name '{day}'. Use full name or 3-char abbreviation (e.g., 'Mon', 'Monday').")

        if day_of_month is not None and not 1 <= day_of_month <= 31:
            raise ValueError(f"Invalid day_of_month '{day_of_month}'. Must be between 1 and 31.")
        if hour is not None and not 0 <= hour <= 23:
            raise ValueError(f"Invalid hour '{hour}'. Must be between 0 and 23.")
        if minute is not None and not 0 <= minute <= 59:
            raise ValueError(f"Invalid minute '{minute}'. Must be between 0 and 59.")
        if second is not None and not 0 <= second <= 59:
            raise ValueError(f"Invalid second '{second}'. Must be between 0 and 59.")

        # A leap year shows each month at its longest.
        if target_month is not None and day_of_month is not None and day_of_month > monthrange(2000, target_month)[1]:
            raise ValueError(f"No date matches month='{month}' with day_of_month={day_of_month}: that month never has that many days.")

        def date_matches(candidate: date) -> bool:
            return (
                (target_month is None or candidate.month == target_month)
                and (day_of_month is None or candidate.day == day_of_month)
                and (target_weekday is None or candidate.weekday() == target_weekday)
            )

        current_time = self._get_current_time()
        target_dt = self._find_next_match(
            current_time,
            date_matches,
            hours=range(24) if hour is None else (hour,),
            minutes=range(60) if minute is None else (minute,),
            seconds=range(60) if second is None else (second,),
        )

        if target_dt == current_time:
            # Setting the clock again would drop its microseconds, which moves it backwards.
            logger.debug(f"Fake time {current_time} already matches; not moving")
            return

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

    Reads the timezone from Home Assistant's config so ``jump_to_next`` takes local dates and times.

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
