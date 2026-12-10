"""Unit tests for ``HomeAssistant.assert_entity_was_in_state()``: window resolution, history filtering and failure messages.

The client runs for real against the fakes: the History API answers over HTTP, the fake
clock answers over the WebSocket, and a fake sleep makes recorder retries instant. The
default Home Assistant is in London with its clock at noon UTC on 13 January 2027 (GMT,
so local time and UTC agree).
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant
from tests.fakes import FakeClock, FakeHttp, FakeWebSocketServer, reject_command

ENTITY = "sensor.test_entity"
WINDOW = (time(10, 0), time(10, 30))
WINDOW_UTC = "(UTC: 2027-01-13T10:00:00+00:00 to 2027-01-13T10:30:00+00:00)"
HISTORY_PATH = "/api/history/period/2027-01-13T10:00:00+00:00"


def entry(state: str, at: str, attributes: dict[str, Any] | None = None) -> dict[str, Any]:
    """A History API entry for the entity, changed at ``at`` (HH:MM:SS) on 13 January 2027 UTC."""
    changed = f"2027-01-13T{at}+00:00"
    return {"entity_id": ENTITY, "state": state, "attributes": attributes or {}, "last_changed": changed, "last_updated": changed}


def history_path(window_start_utc: str) -> str:
    return f"/api/history/period/{window_start_utc}"


def home_assistant_clock_reads(fake_websocket: FakeWebSocketServer, timestamp: str) -> None:
    fake_websocket.on("ha_test_harness/time/get", lambda _command: {"timestamp": timestamp, "offset_seconds": 0.0})


@pytest.fixture(autouse=True)
def london_at_noon(fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, fake_clock: FakeClock) -> None:
    fake_http.on("GET", "/api/config", {"time_zone": "Europe/London"})
    home_assistant_clock_reads(fake_websocket, "2027-01-13T12:00:00+00:00")


def recorded(fake_http: FakeHttp, *entries: dict[str, Any], path: str = HISTORY_PATH) -> None:
    fake_http.on("GET", path, [list(entries)] if entries else [])


class TestTransitionMode:
    def test_returns_the_entries_in_the_expected_state(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:00:00"), entry("on", "10:05:00"), entry("off", "10:20:00"))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert entries == [entry("on", "10:05:00")]

    def test_asks_the_history_api_for_the_entity_over_the_window(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:05:00"))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        history_request = next(request for request in fake_http.requests if request.path == HISTORY_PATH)
        assert history_request.params == {"filter_entity_id": ENTITY, "end": "2027-01-13T10:30:00+00:00"}
        assert history_request.headers == {"Authorization": "Bearer token"}

    def test_accepts_a_state_predicate(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("3", "10:01:00"), entry("42", "10:05:00"))

        entries = ha_client.assert_entity_was_in_state(ENTITY, lambda state: state.isdigit() and int(state) > 40, between=WINDOW)

        assert [matching["state"] for matching in entries] == ["42"]

    def test_matches_attributes_by_value(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:01:00", {"brightness": 10}), entry("on", "10:05:00", {"brightness": 128}))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW, expected_attributes={"brightness": 128})

        assert [matching["attributes"] for matching in entries] == [{"brightness": 128}]

    def test_matches_attributes_by_predicate(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:01:00", {"brightness": 10}), entry("on", "10:05:00", {"brightness": 160}))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW, expected_attributes={"brightness": lambda value: value is not None and value >= 150})

        assert [matching["attributes"]["brightness"] for matching in entries] == [160]

    def test_checks_attributes_alone_when_no_state_is_given(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:05:00", {"brightness": 100}))

        entries = ha_client.assert_entity_was_in_state(ENTITY, None, between=WINDOW, expected_attributes={"brightness": 100})

        assert len(entries) == 1

    def test_ignores_placeholder_entries_with_no_state_or_attributes(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        ghost = {"entity_id": ENTITY, "state": "", "attributes": {}, "last_changed": "2027-01-13T10:00:00+00:00"}
        recorded(fake_http, ghost, entry("on", "10:05:00"))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert entries == [entry("on", "10:05:00")]

    def test_waits_for_the_recorder_to_flush_before_giving_up_on_an_empty_history(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on_sequence("GET", HISTORY_PATH, [[], [[entry("on", "10:05:00")]]])

        entries = ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert entries == [entry("on", "10:05:00")]
        assert fake_clock.sleeps == [0.5]


class TestFullDurationMode:
    def test_passes_when_every_entry_in_the_window_matches(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:00:00", {"brightness": 0}), entry("off", "10:10:00", {"brightness": 5}))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "off", between=WINDOW, require_full_duration=True)

        assert len(entries) == 2

    def test_passes_for_an_entity_created_during_the_window_in_the_expected_state(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        """Regression for issue #204."""
        recorded(fake_http, entry("off", "10:01:00"))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "off", between=WINDOW, require_full_duration=True)

        assert [matching["state"] for matching in entries] == ["off"]

    def test_fails_when_the_entity_changes_state_during_the_window(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:00:00"), entry("on", "10:10:00"))

        with pytest.raises(AssertionError, match="was not in state 'off' throughout the entire window"):
            ha_client.assert_entity_was_in_state(ENTITY, "off", between=WINDOW, require_full_duration=True)

    def test_fails_when_the_entity_only_enters_the_expected_state_part_way_through(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:00:00"), entry("on", "10:10:00"))

        with pytest.raises(AssertionError, match="was not in state 'on' throughout the entire window"):
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW, require_full_duration=True)

    def test_fails_when_an_attribute_differs_for_part_of_the_window(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:00:00", {"brightness": 200}), entry("on", "10:10:00", {"brightness": 50}))

        with pytest.raises(AssertionError, match=r"did not have expected attributes \(brightness\) throughout the entire window"):
            ha_client.assert_entity_was_in_state(ENTITY, None, between=WINDOW, expected_attributes={"brightness": 200}, require_full_duration=True)

    def test_passes_when_attributes_hold_throughout(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:00:00", {"brightness": 200, "color_temp": 3000}), entry("on", "10:10:00", {"brightness": 200}))

        entries = ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW, expected_attributes={"brightness": 200}, require_full_duration=True)

        assert len(entries) == 2


class TestFailureMessages:
    def test_a_state_mismatch_shows_the_window_the_difference_and_the_history(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:05:00"))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert str(failure.value) == (
            f"Entity {ENTITY} was not in state 'on' at some point during the window between 10:00:00 and 10:30:00 {WINDOW_UTC}.\n"
            "  State: expected 'on', got 'off'\n"
            "State changes in window:\n"
            "  [10:05:00] (+300.0s) off"
        )

    def test_retries_while_waiting_for_the_recorder_before_failing(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:05:00"))

        with pytest.raises(AssertionError):
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert fake_clock.sleeps == [0.5, 0.5, 0.5, 0.5]

    def test_a_predicate_mismatch_is_described_without_showing_the_function(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("off", "10:05:00"))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, lambda state: state == "on", between=WINDOW)

        assert f"was not in state predicate function at some point during the window between 10:00:00 and 10:30:00 {WINDOW_UTC}." in str(failure.value)
        assert "  State: expected predicate function, got 'off'" in str(failure.value)

    def test_an_attribute_only_mismatch_names_the_attributes(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:05:00", {"brightness": 100}))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, None, between=WINDOW, expected_attributes={"color": "red", "brightness": 200})

        assert str(failure.value).splitlines()[:3] == [
            f"Entity {ENTITY} did not have expected attributes (brightness, color) at some point during the window between 10:00:00 and 10:30:00 {WINDOW_UTC}.",
            "  Attribute 'brightness': expected 200, got 100",
            "  Attribute 'color': expected 'red', got None",
        ]

    def test_a_state_and_attribute_mismatch_names_both(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "10:05:00", {"brightness": 100}))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, "off", between=WINDOW, expected_attributes={"brightness": lambda value: value > 150})

        message = str(failure.value)
        assert f"was not in state 'off' with expected attributes (brightness) at some point during the window between 10:00:00 and 10:30:00 {WINDOW_UTC}." in message
        assert "  Attribute 'brightness': predicate returned False for value 100" in message

    def test_the_history_shows_attributes_and_says_when_it_is_cut_short(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, *[entry(str(index), f"10:{index:02d}:00", {"n": index}) for index in range(12)])

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, "never", between=WINDOW)

        lines = str(failure.value).splitlines()
        assert "  [10:01:00] (+60.0s) 1 | {'n': 1}" in lines
        assert lines[-1] == "  ... and 2 more changes"
        assert "  [10:11:00] (+660.0s) 11 | {'n': 11}" not in lines

    def test_the_history_copes_with_entries_missing_a_state_or_timestamp(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        stateless = {"entity_id": ENTITY, "attributes": {"a": 1}, "last_changed": "not-a-timestamp"}
        recorded(fake_http, stateless)

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert str(failure.value).splitlines()[-1] == "  [??:??:??] (??) <missing> | {'a': 1}"

    def test_an_unreachable_history_api_is_reported(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", HISTORY_PATH, {"message": "boom"}, status=500)

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        assert str(failure.value) == f"Failed to query history for {ENTITY} between 10:00:00 and 10:30:00 {WINDOW_UTC}"


class TestNoHistoryInTheWindow:
    def test_falls_back_to_the_current_state_when_it_matches(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http)
        current = {"entity_id": ENTITY, "state": "on", "attributes": {}}
        fake_http.on("GET", f"/api/states/{ENTITY}", current)

        assert ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW) == [current]

    def test_explains_how_the_current_state_differs(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http)
        fake_http.on("GET", f"/api/states/{ENTITY}", {"entity_id": ENTITY, "state": "off", "attributes": {"brightness": 1}})

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW, expected_attributes={"brightness": 2})

        assert str(failure.value) == (f"Entity {ENTITY} exists but does not match expectations:\n  State: expected 'on', got 'off'\n  Attribute 'brightness': expected 2, got 1")

    def test_reports_an_entity_that_does_not_exist(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http)
        fake_http.on("GET", f"/api/states/{ENTITY}", {}, status=404)

        with pytest.raises(AssertionError, match=f"^Entity {ENTITY} did not exist$"):
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

    def test_a_window_in_the_future_has_no_history_to_match(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", history_path("2027-01-13T12:30:00+00:00"), [])
        fake_http.on("GET", f"/api/states/{ENTITY}", {"entity_id": ENTITY, "state": "off", "attributes": {}})

        window = (time(12, 30), time(13, 0))

        with pytest.raises(AssertionError, match="exists but does not match expectations"):
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=window)


class TestArguments:
    def test_requires_a_state_or_attributes_to_check(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match="At least one of expected_state or expected_attributes must be provided"):
            ha_client.assert_entity_was_in_state(ENTITY, None, between=WINDOW)

    def test_requires_a_window(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match="The 'between' parameter is required"):
            ha_client.assert_entity_was_in_state(ENTITY, "on")

    def test_rejects_a_zero_width_window(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        window = (time(12, 0), time(12, 0))

        with pytest.raises(ValueError, match="Zero-width time window"):
            ha_client.assert_entity_was_in_state(ENTITY, "on", between=window)

        assert fake_http.requests == []


class TestWindowResolution:
    def test_reads_the_window_as_local_time_not_utc(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        """Regression for issue #199: 17:55 to 18:05 on a British Summer Time evening is 16:55 to 17:05 UTC."""
        home_assistant_clock_reads(fake_websocket, "2027-09-12T17:10:00+00:00")
        recorded(fake_http, entry("on", "17:00:00"), path=history_path("2027-09-12T16:55:00+00:00"))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=(time(17, 55), time(18, 5)))

        history_request = next(request for request in fake_http.requests if request.path.startswith("/api/history/"))
        assert history_request.params is not None
        assert history_request.params["end"] == "2027-09-12T17:05:00+00:00"

    def test_a_window_that_crosses_midnight_ends_on_the_next_day(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        recorded(fake_http, entry("on", "23:30:00"), path=history_path("2027-01-13T23:00:00+00:00"))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=(time(23, 0), time(1, 0)))

        history_request = next(request for request in fake_http.requests if request.path.startswith("/api/history/"))
        assert history_request.params is not None
        assert history_request.params["end"] == "2027-01-14T01:00:00+00:00"

    def test_takes_the_date_from_the_fake_clock_in_utc(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        home_assistant_clock_reads(fake_websocket, "2027-01-14T01:00:00+02:00")
        recorded(fake_http, entry("on", "10:05:00"))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

    def test_falls_back_to_todays_date_when_the_fake_clock_is_unavailable(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        fake_websocket.on("ha_test_harness/time/get", reject_command)
        for day in range(-1, 2):
            window_start = datetime.combine(datetime.now(UTC).date() + timedelta(days=day), WINDOW[0], tzinfo=UTC)
            recorded(fake_http, entry("on", "10:05:00"), path=history_path(window_start.isoformat()))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=WINDOW)

        requested = next(request.path for request in fake_http.requests if request.path.startswith("/api/history/"))
        assert date.fromisoformat(requested.removeprefix("/api/history/period/")[:10]) in {
            datetime.now(UTC).date() - timedelta(days=1),
            datetime.now(UTC).date(),
            datetime.now(UTC).date() + timedelta(days=1),
        }

    def test_falls_back_to_utc_when_the_configured_timezone_is_unavailable(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        home_assistant_clock_reads(fake_websocket, "2027-07-14T12:00:00+00:00")
        fake_http.on("GET", "/api/config", {}, status=500)
        recorded(fake_http, entry("on", "17:00:00"), path=history_path("2027-07-14T17:55:00+00:00"))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=(time(17, 55), time(18, 5)))

    def test_falls_back_to_utc_when_home_assistant_has_no_timezone(self, fake_http: FakeHttp, fake_websocket: FakeWebSocketServer, ha_client: HomeAssistant) -> None:
        home_assistant_clock_reads(fake_websocket, "2027-07-14T12:00:00+00:00")
        fake_http.on("GET", "/api/config", {})
        recorded(fake_http, entry("on", "17:00:00"), path=history_path("2027-07-14T17:55:00+00:00"))

        ha_client.assert_entity_was_in_state(ENTITY, "on", between=(time(17, 55), time(18, 5)))
