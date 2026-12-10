"""Unit tests for ``HomeAssistant.assert_entity_state()``: matching, polling and failure messages.

The client runs for real against the HTTP fake and a fake clock, so polling reaches its
timeout instantly.
"""

from typing import Any

import pytest

from ha_integration_test_harness import HomeAssistant
from tests.fakes import FakeClock, FakeHttp

ENTITY = "sensor.test_entity"
STATE_PATH = f"/api/states/{ENTITY}"


def state_of(state: Any, attributes: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"entity_id": ENTITY, "state": state, "attributes": attributes or {}}


class TestMatching:
    def test_passes_at_once_when_the_state_matches(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on"))

        ha_client.assert_entity_state(ENTITY, "on")

        assert len(fake_http.requests) == 1
        assert fake_clock.sleeps == []

    def test_passes_when_a_predicate_accepts_the_state(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("42"))

        ha_client.assert_entity_state(ENTITY, lambda state: int(state) > 40)

    def test_passes_when_the_state_and_attributes_match(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on", {"icon": "mdi:thermometer", "min": 10, "ignored": True}))

        ha_client.assert_entity_state(ENTITY, "on", {"icon": "mdi:thermometer"})

    def test_checks_attributes_alone_when_no_state_is_given(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("anything", {"icon": "mdi:thermometer"}))

        ha_client.assert_entity_state(ENTITY, expected_attributes={"icon": "mdi:thermometer"})

    def test_passes_when_attribute_predicates_accept_the_values(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on", {"min": 10, "max": 30}))

        ha_client.assert_entity_state(ENTITY, expected_attributes={"min": lambda value: float(value) >= 10, "max": lambda value: float(value) <= 30})

    def test_an_absent_attribute_reaches_its_predicate_as_none(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on"))

        ha_client.assert_entity_state(ENTITY, expected_attributes={"brightness": lambda value: value is None})


class TestPolling:
    def test_polls_every_second_until_the_state_arrives(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on_sequence("GET", STATE_PATH, [state_of("idle"), state_of("idle"), state_of("active")])

        ha_client.assert_entity_state(ENTITY, "active")

        assert fake_clock.sleeps == [1, 1]

    def test_polls_until_an_attribute_arrives(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on_sequence("GET", STATE_PATH, [state_of("on", {"level": 1}), state_of("on", {"level": 2})])

        ha_client.assert_entity_state(ENTITY, "on", {"level": 2})

        assert fake_clock.sleeps == [1]

    def test_gives_up_when_the_timeout_has_passed(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("off"))

        with pytest.raises(AssertionError):
            ha_client.assert_entity_state(ENTITY, "on", timeout=3)

        assert fake_clock.sleeps == [1, 1, 1]


class TestFailureMessages:
    def test_a_state_mismatch_names_the_expected_and_current_state(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("off"))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_state(ENTITY, "on", timeout=2)

        assert str(failure.value) == f"Entity {ENTITY} did not reach expected conditions within 2s. state did not match 'on' (current: 'off')"

    def test_a_state_predicate_mismatch_says_so(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("off"))

        with pytest.raises(AssertionError, match=r"state did not match predicate function \(current: 'off'\)"):
            ha_client.assert_entity_state(ENTITY, lambda state: state == "on", timeout=1)

    def test_an_attribute_mismatch_lists_the_expected_and_actual_values(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on", {"icon": "mdi:other"}))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_state(ENTITY, expected_attributes={"icon": "mdi:thermometer"}, timeout=1)

        assert str(failure.value).endswith("attributes did not match ('icon': expected 'mdi:thermometer', got 'mdi:other')")

    def test_an_attribute_predicate_mismatch_shows_the_actual_value(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on", {"min": 5}))

        with pytest.raises(AssertionError, match=r"attributes did not match \('min': predicate not satisfied \(actual: 5\)\)"):
            ha_client.assert_entity_state(ENTITY, expected_attributes={"min": lambda value: value >= 10}, timeout=1)

    def test_a_state_and_attribute_mismatch_reports_both(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("off", {"icon": "x"}))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_state(ENTITY, "on", {"icon": "y"}, timeout=1)

        assert str(failure.value).endswith("state did not match 'on' (current: 'off'); attributes did not match ('icon': expected 'y', got 'x')")

    def test_only_the_part_that_mismatches_is_reported(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of("on", {"icon": "x"}))

        with pytest.raises(AssertionError) as failure:
            ha_client.assert_entity_state(ENTITY, "on", {"icon": "y"}, timeout=1)

        assert "state did not match" not in str(failure.value)

    def test_a_missing_entity_fails_without_polling_or_history(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, {}, status=404)

        with pytest.raises(AssertionError, match=f"^Entity {ENTITY} not found$"):
            ha_client.assert_entity_state(ENTITY, "on", timeout=5)

        assert fake_clock.sleeps == []
        assert len(fake_http.requests) == 1

    def test_a_state_that_is_not_text_is_reported(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, state_of(None))

        with pytest.raises(AssertionError, match=f"Entity {ENTITY} has unexpected state value: None"):
            ha_client.assert_entity_state(ENTITY, "on")

    def test_a_response_that_is_not_an_object_is_reported(self, fake_http: FakeHttp, fake_clock: FakeClock, ha_client: HomeAssistant) -> None:
        fake_http.on("GET", STATE_PATH, ["unexpected"])

        with pytest.raises(AssertionError, match=f"Unexpected state response format for entity {ENTITY}"):
            ha_client.assert_entity_state(ENTITY, "on")


class TestArguments:
    def test_requires_a_state_or_attributes_to_check(self, fake_http: FakeHttp, ha_client: HomeAssistant) -> None:
        with pytest.raises(ValueError, match="At least one of expected_state or expected_attributes must be provided"):
            ha_client.assert_entity_state(ENTITY)

        assert fake_http.requests == []
