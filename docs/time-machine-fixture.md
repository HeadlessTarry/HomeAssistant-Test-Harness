# Time Machine Fixture

## `time_machine` (session scope)

Manages time manipulation for deterministic testing of time-based automations.

**IMPORTANT LIMITATION**: Time can only move forward, never backward. The fixture is session-scoped, meaning time persists
across all tests in the session and cannot be reset to real time or an earlier point. This is a fundamental constraint of the Home Assistant container, which employs a monotonic clock.

## Reaching a second

Fake time has whole-second resolution, and reaching any moment of a second reaches all of that second: everything Home Assistant scheduled within it is due. Home Assistant arms many callbacks a fraction of a second after the time they name. A `trigger: time` with `at: "03:33:00"` fires at 03:33:00 plus a random 50-500 ms. So a jump that lands on 03:33:00 fires that automation before the call returns. A deadline at the start of the next second still waits for the next second.

`jump_to_next()` without `second` or `time` lands on `:00`, unless the current fake time already matches, in which case fake time stays at its current second. When the target must be the start of a minute, pass `time=` (for example `jump_to_next(time=time(3, 33))`) or `second=0`.

## API

```python
time_machine.fast_forward(delta: timedelta) -> None
time_machine.jump_to_next(*, month=None, day=None, day_of_month=None, time=None, hour=None, minute=None, second=None) -> None
time_machine.advance_to_preset(preset: str, offset: Optional[timedelta] = None) -> None
```

## Usage

```python
from datetime import timedelta


def test_time_manipulation(home_assistant, time_machine):
    # Advance time by 5 days
    time_machine.fast_forward(timedelta(days=5))

    # Jump to next Monday at 10:00 AM
    time_machine.jump_to_next(day="Monday", hour=10, minute=0)

    # Advance to 30 minutes after next sunrise
    time_machine.advance_to_preset("sunrise", timedelta(minutes=30))

    # Verify time-based automation triggered
    home_assistant.assert_entity_state("light.scheduled", "on")

    # NOTE: Time cannot be reset - it persists for the entire test session
```

## Methods

### `fast_forward(delta: timedelta)`

Advances time forward by the specified timedelta. The advancement is cumulative - calling this method multiple times will continue advancing from the current fake time.

**Parameters:**

- **delta**: A timedelta object specifying the amount of time to advance. Supports weeks, days, hours, minutes, seconds, and microseconds.

**Examples:**

```python
# Advance by 1 day
time_machine.fast_forward(timedelta(days=1))

# Advance by 1 hour and 30 minutes
time_machine.fast_forward(timedelta(hours=1, minutes=30))

# Advance by 2 weeks, 3 days, and 4 hours
time_machine.fast_forward(timedelta(weeks=2, days=3, hours=4))

# Advance by 30 seconds
time_machine.fast_forward(timedelta(seconds=30))
```

**Raises:**

- `ValueError`: If delta is negative (time can only move forward)
- `TimeMachineError`: If time manipulation fails

### `jump_to_next(*, month=None, day=None, day_of_month=None, time=None, hour=None, minute=None, second=None)`

Jumps to the earliest moment, at or after the current fake time, that matches every argument ([ADR 0020](adr/0020-jump-to-next-earliest-match.md)). All parameters are optional and keyword-only: `jump_to_next("Feb")` raises `TypeError`.

- **All given arguments match together.** `day_of_month=1, day="Monday"` is the next 1st that is a Monday.
- **Arguments left out are free.** They take whatever value gives the earliest match: `day="Monday"` lands on Monday 00:00:00, and `hour=16` lands on 16:00:00.
- **A current time that already matches is the target.** Fake time stays where it is. From 14:30:20, `hour=14, minute=30` does not move, while `time=time(14, 30)` pins the second to 0 and lands on the next day. A call with no arguments does not move.
- **Dates that lack the requested day are skipped.** `month="Feb", day_of_month=29` lands in the next leap year, and `day_of_month=31` skips the shorter months.

**Timezone and DST behaviour:**

When the `time_machine` fixture is used through the harness, every argument is matched against the **local** date and time in the timezone configured in Home Assistant
(e.g. `Europe/London`). Callers always reason in the same timezone as their automations, and the harness converts the result to UTC. A `TimeMachine` without a timezone matches in UTC.

`jump_to_next(hour=20, minute=30)` lands on 20:30 local time, even if a clock change occurs in between.

**DST edge cases:**

- **Non-existent time** (spring-forward gap, e.g. `hour=1, minute=30` in Europe/London): raises `ValueError` when the gap is still ahead on the first matching date and the free arguments allow no other moment on that date. When the free arguments allow another moment, it is used: on the spring-forward date, `minute=30` from 00:45 lands on 02:30. A gap already past counts as a passed time.
- **Ambiguous time** (fall-back, e.g. `hour=1, minute=30`, which occurs twice): the next upcoming occurrence is chosen.

**Parameters:**

- **month**: Month name ("Jan"/"January") or 3-char abbreviation (case-insensitive)
- **day**: Weekday name ("Mon"/"Monday") or 3-char abbreviation (case-insensitive)
- **day_of_month**: Day of the month (1-31)
- **time**: Time of day as a `datetime.time`, in local timezone, in place of `hour`/`minute`/`second`. It sets all three, so the seconds are 0 unless the `time` carries them: `time(1, 23)` means 01:23:00, and `jump_to_next(time=time(1, 23))` behaves exactly like `jump_to_next(hour=1, minute=23, second=0)`. Fake time has whole-second resolution, so microseconds are dropped. Raises `ValueError` when combined with `hour`, `minute` or `second`, or when it has a `tzinfo`
- **hour**: Hour of day (0-23), in local timezone
- **minute**: Minute (0-59), in local timezone
- **second**: Second (0-59), in local timezone

**Examples,** each from **Wed 2026-07-15 14:30:20**:

```python
time_machine.jump_to_next(day="Monday")  # Mon 2026-07-20 00:00:00
time_machine.jump_to_next(day="Monday", hour=10)  # Mon 2026-07-20 10:00:00
time_machine.jump_to_next(hour=16)  # Wed 2026-07-15 16:00:00
time_machine.jump_to_next(minute=15)  # Wed 2026-07-15 15:15:00
time_machine.jump_to_next(hour=14, minute=30)  # stays at Wed 2026-07-15 14:30:20
time_machine.jump_to_next(month="Aug")  # Sat 2026-08-01 00:00:00
time_machine.jump_to_next(day_of_month=1, day="Monday")  # Mon 2027-02-01 00:00:00
time_machine.jump_to_next(month="Feb", day_of_month=29)  # Tue 2028-02-29 00:00:00

# needs: from datetime import time
time_machine.jump_to_next(time=time(14, 30))  # Thu 2026-07-16 14:30:00
```

**Raises:**

- `ValueError`: If month/day names are invalid, numeric values are out of range, no date can ever match (`month="Feb", day_of_month=30`), or the requested time does not exist in the configured timezone (spring-forward gap). Fake time does not move
- `TimeMachineError`: If time manipulation fails

### `advance_to_preset(preset, offset=None)`

Advances time to the next sunrise or sunset, with optional offset. Uses the `sun.sun` entity from Home Assistant to determine sunrise/sunset times.

**Parameters:**

- **preset**: Either "sunrise" or "sunset" (case-insensitive)
- **offset**: Optional `timedelta` to add to the preset time (can be negative for "before")

**Examples:**

```python
# Advance to next sunrise
time_machine.advance_to_preset("sunrise")

# Advance to 30 minutes after next sunrise
time_machine.advance_to_preset("sunrise", timedelta(minutes=30))

# Advance to 1 hour before next sunset
time_machine.advance_to_preset("sunset", timedelta(hours=-1))
```

**Raises:**

- `ValueError`: If get_entity_state callback is not configured or preset is invalid
- `TimeMachineError`: If entity fetch fails, parsing fails, or result would not be in future

## Limitations and Considerations

### Time Can Only Move Forward (Critical Limitation)

**You CANNOT move time backward or reset time to real time.** This is a fundamental constraint of the Home Assistant container.

```python
# ✅ Supported - advance forward
time_machine.fast_forward(timedelta(days=1))

# ✅ Supported - jump to the next matching moment (never in the past)
time_machine.jump_to_next(day="Monday")

# ❌ NOT SUPPORTED - cannot move time backward
# Once time has advanced, it CANNOT go back

# ❌ This will raise an error:
time_machine.fast_forward(timedelta(days=-1))  # Negative values not allowed

# ❌ There is NO way to reset time to real time or an earlier point
# No reset_time() method exists
```

### Session-Scoped Fixture Means Persistent Time

The `time_machine` fixture is **session-scoped**, meaning time persists across all tests in the session. Tests must explicitly advance time to their desired starting conditions.

**Best practice:** Each test that uses time manipulation should explicitly set its initial time state.

**Warning:** Repeating a jump whose target already matches leaves fake time where it is, rather than moving to the next day. A test that needs a fresh day pins the second and advances past the previous target first:

```python
time_machine.fast_forward(timedelta(seconds=1))
time_machine.jump_to_next(time=time(7, 0))
```

Then set the state the test starts from:

```python
def test_morning_automation(home_assistant, time_machine):
    # Explicitly advance to desired starting time
    time_machine.jump_to_next(day="Monday", hour=7)

    # ... test logic ...


def test_evening_automation(home_assistant, time_machine):
    # This test runs AFTER test_morning_automation, so time is already
    # Monday 07:00 or later. We need to explicitly advance to evening:
    time_machine.jump_to_next(hour=19)  # 7 PM

    # ... test logic ...
```

### Second-Level Granularity

Time manipulation works at second-level precision. Sub-second accuracy is not supported:

```python
# ✅ Supported
time_machine.fast_forward(timedelta(seconds=60))

# ⚠️ Fractional seconds are truncated
time_machine.fast_forward(timedelta(seconds=3, milliseconds=500))  # Can only advance by whole seconds
```

### Timezone Mirrors Home Assistant Configuration

The `time_machine` fixture reads the configured timezone from Home Assistant (`GET /api/config`) at
session startup and uses it for all `jump_to_next` local-time conversions. You cannot change the
timezone during a test session — it is determined by the Home Assistant configuration and is fixed
for the lifetime of the session.

### State Persistence Across Tests

The `docker` and `home_assistant` fixtures are session-scoped, so entity states persist across tests. The `time_machine` fixture is also session-scoped,
so time persists and cannot be reset.

**Best practice:** Always explicitly set initial time at the start of tests that use time manipulation. Reset relevant entity states if needed:

```python
def test_automation_sequence(home_assistant, time_machine):
    # Set initial conditions
    time_machine.jump_to_next(day="Monday", hour=6, minute=0, second=0)  # Start from known time
    home_assistant.set_state("input_boolean.test_mode", "off")

    # ... test logic ...
```

### Network Waits and Real-Clock Sleeps May Outlive a Time Jump

A time method returns when Home Assistant's pending work goes idle, or after 2 seconds at the latest. An automation asleep in a `delay:` or a wait counts as idle, so it does not hold the call up ([ADR 0010](adr/0010-websocket-time-control.md) describes the check).

Work that is waiting on a network reply or a real-clock sleep can look the same as a sleeping automation, and so can an executor job that an integration starts directly with `loop.run_in_executor`. The time method may return before that work finishes. Poll for its effects instead of reading them at once:

```python
time_machine.fast_forward(timedelta(minutes=5))

# The automation calls a slow web service before it turns the light on
home_assistant.assert_entity_state("light.porch", "on", timeout=10)
```

### Real-Time Services May Behave Differently

Some Home Assistant integrations rely on real-time APIs (e.g., weather services, sun position
calculations). These may not respond correctly with a fake time set.

```python
from ha_integration_test_harness import HomeAssistant, TimeMachine


def test_heating_schedule(home_assistant: HomeAssistant, time_machine: TimeMachine):
    """Test that heating turns on at scheduled time and turns off after delay."""

    # Advance to Monday morning before heating schedule (6:00 AM)
    time_machine.jump_to_next(day="Monday", hour=6, minute=0, second=0)

    # Verify heating is off
    state = home_assistant.get_state("climate.thermostat")
    assert state["attributes"]["hvac_action"] == "off"

    # Advance to heating schedule start (7:00 AM)
    time_machine.fast_forward(timedelta(hours=1))

    # Verify heating turned on
    home_assistant.assert_entity_state("climate.thermostat", "heat", timeout=10)

    # Simulate someone leaving home
    home_assistant.set_state("person.homeowner", "not_home")

    # Verify heating turned off (automation should detect absence)
    home_assistant.assert_entity_state("climate.thermostat", "off", timeout=5)

    # NOTE: Time remains at Monday 7:00 AM for subsequent test
```

**Important:** Because time persists and cannot be reset, time-dependent test scenarios should always explicitly set their initial time conditions.
