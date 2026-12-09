"""Unit tests for the state change history that a failed ``assert_entity_state()`` appends to its message (issue #120).

The client runs for real against the HTTP fake and a fake clock. Each test fails an
assertion on purpose and reads the history section of the message users see.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant
from tests.fakes import FakeClock, FakeHttp

ENTITY = "sensor.temp"
TEST_START = datetime(2026, 8, 22, 14, 20, 0)


def entry(state: str, changed: str, attributes: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"entity_id": ENTITY, "state": state, "attributes": attributes or {}, "last_changed": changed, "last_updated": changed}


def at(seconds: int, state: str = "on", attributes: dict[str, Any] | None = None) -> dict[str, Any]:
    """An entry changed ``seconds`` after the test started (14:20:00 UTC)."""
    return entry(state, f"2026-08-22T14:20:{seconds:02d}+00:00", attributes)


@pytest.fixture(autouse=True)
def ha_has_a_sensor_in_the_wrong_state(fake_http: FakeHttp, fake_clock: FakeClock) -> None:
    fake_http.on("GET", f"/api/states/{ENTITY}", {"entity_id": ENTITY, "state": "off", "attributes": {}})


def history_path(test_start: datetime) -> str:
    # The client reads a naive test start as local time, as the pytest plugin records it.
    return f"/api/history/period/{test_start.astimezone(UTC).isoformat()}"


def history_after_a_failed_assertion(fake_http: FakeHttp, ha_client: HomeAssistant, entries: list[dict[str, Any]], test_start: datetime = TEST_START) -> str:
    """Fail an assertion and return the message lines after the first, which describe the mismatch."""
    ha_client._test_start_time = test_start  # the pytest plugin records this when each test starts
    fake_http.on("GET", history_path(test_start), [entries] if entries else [])

    with pytest.raises(AssertionError) as failure:
        ha_client.assert_entity_state(ENTITY, "on", timeout=1)

    first_line, _, history = str(failure.value).partition("\n")
    assert first_line.startswith(f"Entity {ENTITY} did not reach expected conditions within 1s.")
    return history


class TestAppendedHistory:
    def test_shows_each_change_with_its_time_and_seconds_since_the_test_started(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [entry("25.0", "2026-08-22T14:20:02.300000+00:00", {"unit_of_measurement": "°C"})])

        assert history == "State change history:\n  [14:20:02] (+2.3s) 25.0 | unit_of_measurement: '°C' (new)"

    def test_shows_how_attributes_changed_between_entries(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(1, "on", {"brightness": 100, "color": "red"}), at(3, "on", {"brightness": 200, "color": "red"})])

        assert history.splitlines()[2] == "  [14:20:03] (+3.0s) on | brightness: 100→200"

    def test_marks_attributes_that_appear_and_disappear(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(1, "on", {}), at(2, "on", {"brightness": 50}), at(3, "on", {})])

        assert history.splitlines()[2:] == ["  [14:20:02] (+2.0s) on | brightness: 50 (new)", "  [14:20:03] (+3.0s) on | brightness: (removed)"]

    def test_shows_only_the_last_ten_changes_and_counts_the_rest(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(index, str(index)) for index in range(15)])

        lines = history.splitlines()
        assert lines[:2] == ["State change history:", "  … and 5 more changes"]
        assert lines[2] == "  [14:20:05] (+5.0s) 5"
        assert lines[-1] == "  [14:20:14] (+14.0s) 14"
        assert len(lines) == 12

    def test_marks_an_entity_that_began_unavailable_as_created(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(1, "unavailable"), at(2, "on")])

        assert history.splitlines()[1] == "  [14:20:01] (+1.0s) unavailable [created]"

    def test_marks_an_entity_that_began_unknown_as_created(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(1, "unknown")])

        assert history.splitlines()[1] == "  [14:20:01] (+1.0s) unknown [created]"

    def test_marks_an_entity_that_becomes_unavailable_later_as_unregistered(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(1, "on"), at(2, "unavailable")])

        assert history.splitlines()[1:] == ["  [14:20:01] (+1.0s) on", "  [14:20:02] (+2.0s) unavailable [unregistered]"]

    def test_does_not_mark_the_first_entry_created_when_changes_were_cut_off(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [at(0, "unavailable"), *[at(index, "on") for index in range(1, 12)]])

        assert "[created]" not in history

    def test_says_when_nothing_changed_during_the_test(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        assert history_after_a_failed_assertion(fake_http, ha_client, []) == "No state changes recorded during this test."

    def test_says_when_the_history_could_not_be_fetched(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ha_client._test_start_time = TEST_START
        fake_http.on("GET", history_path(TEST_START), {"message": "boom"}, status=500)

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_state(ENTITY, "on", timeout=1)

        assert str(failure.value).endswith("\nState change history unavailable.")

    def test_reads_an_unparseable_timestamp_as_the_moment_the_test_started(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        history = history_after_a_failed_assertion(fake_http, ha_client, [entry("on", "not-a-timestamp")])

        assert history.splitlines()[1] == "  [14:20:00] (+0.0s) on"

    def test_leaves_the_history_out_when_the_test_start_is_unknown(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_state(ENTITY, "on", timeout=1)

        assert "\n" not in str(failure.value)
        assert [request.path for request in fake_http.requests] == [f"/api/states/{ENTITY}"] * 2

    def test_leaves_the_history_out_for_an_entity_that_does_not_exist(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ha_client._test_start_time = TEST_START
        fake_http.on("GET", f"/api/states/{ENTITY}", {}, status=404)

        with pytest.raises(AssertionError, match=f"^Entity {ENTITY} not found$"):
            ha_client.assert_entity_state(ENTITY, "on", timeout=1)

        assert all(not request.path.startswith("/api/history/") for request in fake_http.requests)


class TestTimestampsInTheConfiguredTimezone:
    SEPTEMBER_START = datetime(2026, 9, 10, 17, 30, 0)
    SEPTEMBER_CHANGE = entry("25.0", "2026-09-10T17:30:08+00:00")

    def history_line(self, fake_http: FakeHttp, ha_client: HomeAssistant, change: dict[str, Any] | None = None, test_start: datetime = SEPTEMBER_START) -> str:
        return history_after_a_failed_assertion(fake_http, ha_client, [change or self.SEPTEMBER_CHANGE], test_start).splitlines()[1]

    def test_shows_utc_when_no_timezone_is_set(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        assert self.history_line(fake_http, ha_client) == "  [17:30:08] (+8.0s) 25.0"

    def test_shows_local_time_in_london_but_the_same_seconds_since_the_start(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ha_client.set_timezone("Europe/London")

        assert self.history_line(fake_http, ha_client) == "  [18:30:08] (+8.0s) 25.0"

    def test_shows_local_time_in_new_york(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ha_client.set_timezone("America/New_York")

        assert self.history_line(fake_http, ha_client) == "  [13:30:08] (+8.0s) 25.0"

    def test_follows_winter_time_in_london(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ha_client.set_timezone("Europe/London")
        winter_change = entry("25.0", "2026-01-15T12:00:08+00:00")

        assert self.history_line(fake_http, ha_client, winter_change, datetime(2026, 1, 15, 12, 0, 0)) == "  [12:00:08] (+8.0s) 25.0"

    def test_clearing_the_timezone_returns_to_utc(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ha_client.set_timezone("Europe/London")
        ha_client.set_timezone(None)

        assert self.history_line(fake_http, ha_client) == "  [17:30:08] (+8.0s) 25.0"

    def test_rejects_an_unknown_timezone(self, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match=r"Invalid timezone 'Invalid/Timezone'.*Use a valid IANA timezone name"):
            ha_client.set_timezone("Invalid/Timezone")
