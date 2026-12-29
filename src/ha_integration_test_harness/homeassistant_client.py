"""Home Assistant API client."""

import contextlib
import json
import logging
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from datetime import time as dt_time
from pathlib import Path
from typing import Any, NoReturn, overload
from urllib.parse import urlparse, urlunparse
from zoneinfo import ZoneInfo

import requests
import websocket

from . import ai_task_calls, rest_command
from .entity_builder import EntityBuilder
from .exceptions import HomeAssistantClientError, HomeAssistantTimeoutError
from .notifications import CLEAR_MESSAGE, describe_query, describe_recorded, matches, tag_of
from .rest_command import RestCommandResponse

logger = logging.getLogger(__name__)

_HEALTH_CHECK_TIMEOUT = 3
_HEALTH_CHECK_POLL_TIMEOUT = 10
_HEALTH_CHECK_INITIAL_INTERVAL = 0.1
_HEALTH_CHECK_MAX_INTERVAL = 1.0
_PREDICATE_FUNCTION_DESC = "predicate function"
_SUN_ENTITY_ID = "sun.sun"

# Sentinel object used to distinguish "not provided" from ``None`` in optional parameters.
# Typed as ``Any`` so mypy accepts it as a default for parameters typed ``Optional[str]``
# or ``Optional[list[str]]`` without raising an incompatible-default-value error.
_UNSET: Any = object()


class HomeAssistant:
    """Client for interacting with Home Assistant API.

    Provides methods for managing entity states using a long-lived access token
    for authentication.
    """

    def __init__(self, base_url: str, access_token: str, timeout: int = 10) -> None:
        """Initialize the Home Assistant client.

        Args:
            base_url: The base URL of the Home Assistant instance.
            access_token: The long-lived access token for authentication.
            timeout: Default timeout in seconds for HTTP requests (default: 10).
        """
        # The connection beneath the public methods; the unit test environment replaces both
        self._http: Any = requests
        self._websocket: Any = websocket
        self._base_url = base_url
        self._access_token = access_token
        self._timeout = timeout
        self._created_entities: set[str] = set()
        self._entity_original_config: dict[str, dict[str, Any]] = {}
        self._entity_original_state: dict[str, dict[str, Any] | None] = {}
        self._frozen_entities: set[str] = set()
        self._notify_stubs: set[str] = set()
        self._known_area_ids: set[str] | None = None
        self._known_floor_ids: set[str] | None = None
        self._known_label_ids: set[str] | None = None
        self._area_original_floor: dict[str, str | None] = {}
        self._area_test_floor: dict[str, str] = {}
        self._is_unresponsive: bool = False
        self._test_start_time: datetime | None = None
        self._tz: ZoneInfo | None = None

    @property
    def is_unresponsive(self) -> bool:
        """Whether Home Assistant has been confirmed unresponsive.

        Set to ``True`` after ``check_health()`` determines the API is unreachable.
        Once set, the pytest plugin skips remaining tests and suppresses futile cleanup.
        """
        return self._is_unresponsive

    def given_template_entities(self, *definitions: str | Path | dict[str, Any]) -> None:
        """Load template entity definitions into Home Assistant's ``template`` integration. Unit test environment only.

        Args:
            definitions: One or more definitions, each a Python dict in the shape of one item of
                Home Assistant's ``template:`` list, or the path of a YAML file holding one item or
                a list of them. A relative path is resolved against the Home Assistant configuration root.

        Raises:
            HomeAssistantClientError: If a definition does not load, with Home Assistant's own
                message, or in the integration test environment.
        """
        raise HomeAssistantClientError("given_template_entities() works only in the unit test environment. In the integration test environment, define template entities in your configuration.")

    def given_an_action_response(self, action: str, response: dict[str, Any]) -> None:
        """Stub an action that a definition calls, such as ``weather.get_forecasts``. Unit test environment only.

        Args:
            action: The full action name, ``<domain>.<action>``.
            response: What every call to the action returns.

        Raises:
            ValueError: If ``action`` is not a full action name.
            HomeAssistantClientError: In the integration test environment.
        """
        raise HomeAssistantClientError("given_an_action_response() works only in the unit test environment.")

    def set_timezone(self, timezone_name: str | None) -> None:
        """Set the timezone for timestamp display in assertion diagnostics.

        Args:
            timezone_name: IANA timezone name (e.g. "Europe/London") or None for UTC.

        Raises:
            ValueError: If timezone_name is provided but is not a valid IANA timezone name.
        """
        if timezone_name is None:
            self._tz = None
            return

        try:
            self._tz = ZoneInfo(timezone_name)
        except KeyError as e:
            raise ValueError(f"Invalid timezone '{timezone_name}': {e}. Use a valid IANA timezone name such as 'Europe/London' or 'America/New_York'.") from e

    def _handle_http_error(self, e: Exception, method: str, url: str) -> NoReturn:
        """Convert a requests exception to the appropriate harness exception. Always raises."""
        if isinstance(e, requests.Timeout):
            raise HomeAssistantTimeoutError(f"{method} {url}: timed out: {e}")
        if isinstance(e, requests.ConnectionError):
            raise HomeAssistantClientError(f"{method} {url}: connection failed: {e}")
        raise HomeAssistantClientError(f"{method} {url}: {e}")

    def _ws_extract_result(self, response: dict[str, Any], command: str) -> dict[str, Any]:
        """Validate a WebSocket response and extract the result dict."""
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to {command} via WebSocket: {response}")
        result = response.get("result")
        if not isinstance(result, dict):
            raise HomeAssistantClientError(f"Failed to {command} via WebSocket: unexpected result: {response}")
        return result

    def set_state(self, entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
        """Set the state and/or attributes of a Home Assistant entity.

        If the entity was created via ``given_an_entity()``, the update is routed through
        the bundled ``ha_test_harness`` custom integration via WebSocket, which preserves
        the entity's registration in the entity registry.

        Otherwise, the state is injected directly via the REST API (``POST /api/states``).
        REST-injected entities are written only to the HA state machine — they are **not**
        registered in the entity registry and cannot be used with area/label assignment.

        Before the first ``set_state()`` call per entity per test, the current state is
        snapshot and will be automatically restored after the test completes. If the entity
        didn't exist before ``set_state()`` was called, it will be removed at teardown.

        Args:
            entity_id: The entity ID to set the state for (e.g., 'light.living_room').
            state: The state value to set for the entity.
            attributes: Optional dictionary of attributes to set for the entity.

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails due to network issues or API errors.
        """
        if entity_id not in self._entity_original_state:
            self._entity_original_state[entity_id] = self.get_state(entity_id)

        self._apply_state(entity_id, state, attributes)

    def _apply_state(self, entity_id: str, state: str, attributes: dict[str, Any] | None = None, *, _freeze: bool = True) -> None:
        """Apply state and/or attributes to an entity via the appropriate mechanism.

        Routes the state update through WebSocket for entities created via ``given_an_entity()``
        (to preserve entity registry registration), or through REST API for other entities.

        For sun.sun, routes through the sun override mechanism to also override sun conditions.

        Args:
            entity_id: The entity ID to update.
            state: The state value to set.
            attributes: Optional dictionary of attributes to set.
            _freeze: Whether to freeze the entity before applying state (internal use only).

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails.
        """
        # Special handling for sun.sun - route through sun override
        if entity_id == _SUN_ENTITY_ID:
            elevation = attributes.get("elevation") if attributes else None
            azimuth = attributes.get("azimuth") if attributes else None
            # Pass all attributes to preserve custom ones like friendly_name
            self.ws_sun_override(state=state, elevation=elevation, azimuth=azimuth, attributes=attributes)
            return

        if entity_id in self._created_entities:
            payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/entity/set_state", "entity_id": entity_id, "state": state}
            if attributes is not None:
                payload["attributes"] = attributes
            response = self._ws_send_receive(payload)
            if not response.get("success"):
                raise HomeAssistantClientError(f"Failed to set state for entity {entity_id} via ha_test_harness: {response}")
            return

        # Freeze before writing: the write can re-render a template that reads its own state,
        # and that render would overwrite the write if the entity were not frozen yet.
        if _freeze:
            self._freeze_entity(entity_id)

        url = f"{self._base_url}/api/states/{entity_id}"
        headers = {"Authorization": f"Bearer {self._access_token}"}
        body: dict[str, Any] = {"state": state}
        if attributes is not None:
            body["attributes"] = attributes

        try:
            response_http = self._http.post(url, json=body, headers=headers, timeout=self._timeout)
            response_http.raise_for_status()
        except requests.RequestException as e:
            self._handle_http_error(e, "POST", url)

    def get_state(self, entity_id: str) -> dict[str, Any] | None:
        """Get the state of an entity from Home Assistant.

        Args:
            entity_id: The entity ID to query (e.g., "light.foobar").

        Returns:
            The state dictionary of the entity, or None if not found (404 response).

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails due to network issues or API errors.
        """
        url = f"{self._base_url}/api/states/{entity_id}"
        headers = {"Authorization": f"Bearer {self._access_token}"}

        try:
            response = self._http.get(url, headers=headers, timeout=self._timeout)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except requests.RequestException as e:
            self._handle_http_error(e, "GET", url)

    def get_config(self) -> dict[str, Any]:
        """Fetch the Home Assistant configuration.

        Returns:
            The configuration dictionary from ``GET /api/config``.
            Relevant keys include ``time_zone`` (IANA timezone name, e.g. ``"Europe/London"``),
            ``latitude``, ``longitude``, and ``unit_system``.

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails due to network issues or API errors.
        """
        url = f"{self._base_url}/api/config"
        headers = {"Authorization": f"Bearer {self._access_token}"}

        try:
            response = self._http.get(url, headers=headers, timeout=self._timeout)
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except requests.RequestException as e:
            self._handle_http_error(e, "GET", url)

    @overload
    def assert_entity_state(self, entity_id: str, expected_state: str, expected_attributes: dict[str, Any] | None = None, timeout: int = 5) -> None: ...

    @overload
    def assert_entity_state(self, entity_id: str, expected_state: Callable[[str], bool], expected_attributes: dict[str, Any] | None = None, timeout: int = 5) -> None: ...

    @overload
    def assert_entity_state(self, entity_id: str, expected_state: None = None, expected_attributes: dict[str, Any] | None = None, timeout: int = 5) -> None: ...

    def assert_entity_state(
        self,
        entity_id: str,
        expected_state: str | Callable[[str], bool] | None = None,
        expected_attributes: dict[str, Any] | None = None,
        timeout: int = 5,
    ) -> None:
        """Assert that an entity is in the expected state and/or has the expected attributes.

        Polls the entity state every second until all conditions are met or the timeout is reached.
        At least one of ``expected_state`` or ``expected_attributes`` must be provided.

        Args:
            entity_id: The entity ID to check (e.g., "light.foobar").
            expected_state: Either a string for exact match, or a callable that takes the current
                state string and returns True when satisfied. Pass None (or omit) to skip state checking.
            timeout: Maximum time to wait in seconds (default: 5).
            expected_attributes: Optional dictionary of attribute name to expected value. Each value
                may be an exact value (compared with ``==``) or a callable predicate that takes the
                actual attribute value and returns True when satisfied. Only the attributes listed here
                are checked; any additional attributes on the entity are ignored.

        Raises:
            ValueError: If neither ``expected_state`` nor ``expected_attributes`` is provided.
            AssertionError: If the entity is not found, or if state/attributes do not match within
                the timeout period.
        """
        if expected_state is None and expected_attributes is None:
            raise ValueError("At least one of expected_state or expected_attributes must be provided")

        start_time = time.monotonic()
        last_state = None
        state_desc = _PREDICATE_FUNCTION_DESC if callable(expected_state) else f"'{expected_state}'"

        while True:
            state_response = self.get_state(entity_id)

            if state_response is None:
                raise AssertionError(f"Entity {entity_id} not found")

            if not isinstance(state_response, dict):
                raise AssertionError(f"Unexpected state response format for entity {entity_id}: {state_response}")

            # Extract the actual state value from the response
            current_state = state_response.get("state")
            if not isinstance(current_state, str):
                raise AssertionError(f"Entity {entity_id} has unexpected state value: {current_state}")

            # Check if state matches expectation
            state_matches = True
            if expected_state is not None:
                state_matches = expected_state(current_state) if callable(expected_state) else current_state == expected_state

            # Check if attributes match expectation
            attributes_match = True
            mismatched_attributes: dict[str, Any] = {}
            if expected_attributes is not None:
                current_attributes = state_response.get("attributes", {})
                for attr_name, attr_expected in expected_attributes.items():
                    attr_actual = current_attributes.get(attr_name)
                    if callable(attr_expected):
                        if not attr_expected(attr_actual):
                            attributes_match = False
                            mismatched_attributes[attr_name] = attr_actual
                    else:
                        if attr_actual != attr_expected:
                            attributes_match = False
                            mismatched_attributes[attr_name] = attr_actual

            if state_matches and attributes_match:
                if last_state is not None:
                    if expected_state is not None:
                        condition_desc = f"state {state_desc}"
                        if expected_attributes is not None:
                            condition_desc += " and expected attributes"
                    elif expected_attributes is not None:
                        attr_keys = ", ".join(sorted(expected_attributes.keys()))
                        condition_desc = f"expected attributes ({attr_keys})"
                    else:
                        condition_desc = "expected conditions"
                    logger.debug(f"Entity {entity_id} reached {condition_desc} after {time.monotonic() - start_time:.1f}s")
                return

            # Check timeout
            elapsed = time.monotonic() - start_time
            if elapsed >= timeout:
                failure_parts = []
                if expected_state is not None and not state_matches:
                    failure_parts.append(f"state did not match {state_desc} (current: '{current_state}')")
                if expected_attributes is not None and not attributes_match:
                    attr_details = []
                    for k, v in mismatched_attributes.items():
                        expected_val = expected_attributes[k]
                        if callable(expected_val):
                            attr_details.append(f"'{k}': predicate not satisfied (actual: {v!r})")
                        else:
                            attr_details.append(f"'{k}': expected {expected_val!r}, got {v!r}")
                    failure_parts.append(f"attributes did not match ({'; '.join(attr_details)})")
                error_msg = f"Entity {entity_id} did not reach expected conditions within {timeout}s. " + "; ".join(failure_parts)
                diagnostics = self._build_assertion_diagnostics(entity_id)
                if diagnostics:
                    error_msg += "\n" + diagnostics
                raise AssertionError(error_msg)

            last_state = current_state
            time.sleep(1)

    @overload
    def assert_entity_was_in_state(
        self,
        entity_id: str,
        expected_state: str,
        between: tuple[dt_time, dt_time],
        expected_attributes: dict[str, Any] | None = None,
        require_full_duration: bool = False,
    ) -> list[dict[str, Any]]: ...

    @overload
    def assert_entity_was_in_state(
        self,
        entity_id: str,
        expected_state: Callable[[str], bool],
        between: tuple[dt_time, dt_time],
        expected_attributes: dict[str, Any] | None = None,
        require_full_duration: bool = False,
    ) -> list[dict[str, Any]]: ...

    @overload
    def assert_entity_was_in_state(
        self,
        entity_id: str,
        expected_state: None,
        between: tuple[dt_time, dt_time],
        expected_attributes: dict[str, Any],
        require_full_duration: bool = False,
    ) -> list[dict[str, Any]]: ...

    def assert_entity_was_in_state(
        self,
        entity_id: str,
        expected_state: str | Callable[[str], bool] | None = None,
        between: tuple[dt_time, dt_time] | None = None,
        expected_attributes: dict[str, Any] | None = None,
        require_full_duration: bool = False,
    ) -> list[dict[str, Any]]:
        """Assert that an entity was in a specific state during a time window.

        Queries the History API to verify an entity entered (or remained in) a specific state
        during a time window expressed as time-of-day pairs relative to the fake clock.

        **Two modes:**

        - **Transition mode** (default): Asserts the entity entered the expected state at some
          point during the window.
        - **Full-duration mode** (``require_full_duration=True``): Asserts the entity remained
          in the expected state throughout the entire window.

        **Behavior:**

        - Resolves ``between`` time-of-day pairs as local times in the timezone configured in
          Home Assistant, converted to UTC datetimes using the fake clock's date (or real UTC
          if no fake time is set).
        - Supports midnight crossing: if ``min_time > max_time``, assumes ``max_time`` is on
          the next day.
        - Returns the matching history entries (list of dicts).
        - Raises ``AssertionError`` with window-scoped history on failure.
        - Failure messages include both the local time window and the UTC datetimes used.

        Args:
            entity_id: The entity ID to check (e.g., "light.bathroom").
            expected_state: Either a string for exact match, or a callable that takes the current
                state string and returns True when satisfied. Pass None to skip state checking
                (requires ``expected_attributes``).
            between: A tuple of two ``datetime.time`` objects defining the time window (inclusive).
                Required parameter.
            expected_attributes: Optional dictionary of attribute name to expected value. Each value
                may be an exact value (compared with ``==``) or a callable predicate.
            require_full_duration: If True, asserts the entity remained in the expected state
                throughout the entire window. If False (default), asserts the entity entered the
                expected state at some point during the window.

        Returns:
            A list of history entry dicts matching the criteria.

        Raises:
            ValueError: If neither ``expected_state`` nor ``expected_attributes`` is provided,
                or if ``between`` is not provided, or if ``min_time == max_time``.
            AssertionError: If the entity was not in the expected state during the window.
        """
        if expected_state is None and expected_attributes is None:
            raise ValueError("At least one of expected_state or expected_attributes must be provided")
        if between is None:
            raise ValueError("The 'between' parameter is required")

        min_time, max_time = between
        if min_time == max_time:
            raise ValueError("Zero-width time window: min_time and max_time must differ")

        start_dt, end_dt = self._resolve_time_window(min_time, max_time)

        history, matching_entries = self._query_history_with_retry(entity_id, expected_state, expected_attributes, require_full_duration, start_dt, end_dt, min_time, max_time)

        if not history:
            current_state = self.get_state(entity_id)
            if current_state is None:
                raise AssertionError(f"Entity {entity_id} did not exist")
            if self._entry_matches_expectations(current_state, expected_state, expected_attributes):
                return [current_state]
            error_msg = self._build_current_state_mismatch_message(entity_id, expected_state, expected_attributes, current_state)
            raise AssertionError(error_msg)

        if not matching_entries:
            error_msg = self._build_assertion_error_message(entity_id, expected_state, expected_attributes, require_full_duration, min_time, max_time, start_dt, end_dt, history)
            raise AssertionError(error_msg)

        return matching_entries

    def _query_history_with_retry(
        self,
        entity_id: str,
        expected_state: str | Callable[[str], bool] | None,
        expected_attributes: dict[str, Any] | None,
        require_full_duration: bool,
        start_dt: datetime,
        end_dt: datetime,
        min_time: dt_time,
        max_time: dt_time,
    ) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]]]:
        """Query history with retry logic to handle recorder flush delays.

        Args:
            entity_id: The entity ID to query.
            expected_state: Expected state value or predicate.
            expected_attributes: Expected attributes dict.
            require_full_duration: Whether to check full-duration mode.
            start_dt: Start of the time window (UTC).
            end_dt: End of the time window (UTC).
            min_time: Start of the time window (local time, for error messages).
            max_time: End of the time window (local time, for error messages).

        Returns:
            A tuple of (history, matching_entries).
        """
        max_retries = 5
        retry_delay = 0.5
        history: list[dict[str, Any]] | None = None
        matching_entries: list[dict[str, Any]] = []

        for attempt in range(max_retries):
            history = self._get_state_history(entity_id, start_dt, end_dt)
            if history is None:
                raise AssertionError(f"Failed to query history for {entity_id} between {min_time} and {max_time} (UTC: {start_dt.isoformat()} to {end_dt.isoformat()})")

            if history:
                matching_entries = self._filter_history_entries(history, expected_state, expected_attributes, require_full_duration)
                if matching_entries:
                    break

            if attempt < max_retries - 1:
                time.sleep(retry_delay)

        return history, matching_entries

    def _build_assertion_error_message(
        self,
        entity_id: str,
        expected_state: str | Callable[[str], bool] | None,
        expected_attributes: dict[str, Any] | None,
        require_full_duration: bool,
        min_time: dt_time,
        max_time: dt_time,
        start_dt: datetime,
        end_dt: datetime,
        history: list[dict[str, Any]],
    ) -> str:
        """Build error message for assertion failure.

        Args:
            entity_id: The entity ID that was checked.
            expected_state: Expected state value or predicate.
            expected_attributes: Expected attributes dict.
            require_full_duration: Whether full-duration mode was used.
            min_time: Start of the time window (local time).
            max_time: End of the time window (local time).
            start_dt: Start of the time window (UTC).
            end_dt: End of the time window (UTC).
            history: History entries for the window.

        Returns:
            Formatted error message.
        """
        mode_desc = "throughout the entire window" if require_full_duration else "at some point during the window"
        history_snippet = self._format_window_history(history, start_dt)
        utc_range = f"(UTC: {start_dt.isoformat()} to {end_dt.isoformat()})"

        last_entry = history[-1]
        actual_state = last_entry.get("state", "")
        actual_attrs = last_entry.get("attributes", {})
        mismatch_lines = self._format_mismatch_lines(expected_state, expected_attributes, actual_state, actual_attrs)
        mismatch_detail = "\n".join(mismatch_lines) if mismatch_lines else ""

        if expected_state is None and expected_attributes is not None:
            attr_keys = ", ".join(sorted(expected_attributes.keys()))
            header = f"Entity {entity_id} did not have expected attributes ({attr_keys}) {mode_desc} between {min_time} and {max_time} {utc_range}."
        elif expected_attributes is None:
            state_desc = _PREDICATE_FUNCTION_DESC if callable(expected_state) else f"'{expected_state}'"
            header = f"Entity {entity_id} was not in state {state_desc} {mode_desc} between {min_time} and {max_time} {utc_range}."
        else:
            state_desc = _PREDICATE_FUNCTION_DESC if callable(expected_state) else f"'{expected_state}'"
            attr_keys = ", ".join(sorted(expected_attributes.keys()))
            header = f"Entity {entity_id} was not in state {state_desc} with expected attributes ({attr_keys}) {mode_desc} between {min_time} and {max_time} {utc_range}."

        parts = [header]
        if mismatch_detail:
            parts.append(mismatch_detail)
        parts.append(history_snippet)
        return "\n".join(parts)

    def _build_current_state_mismatch_message(
        self,
        entity_id: str,
        expected_state: str | Callable[[str], bool] | None,
        expected_attributes: dict[str, Any] | None,
        current_state: dict[str, Any],
    ) -> str:
        """Build error message when entity exists but current state doesn't match expectations.

        Args:
            entity_id: The entity ID that was checked.
            expected_state: Expected state value or predicate.
            expected_attributes: Expected attributes dict.
            current_state: Current state dict from get_state().

        Returns:
            Formatted error message showing expected vs actual.
        """
        actual_state = current_state.get("state", "")
        actual_attrs = current_state.get("attributes", {})
        mismatch_lines = self._format_mismatch_lines(expected_state, expected_attributes, actual_state, actual_attrs)
        return f"Entity {entity_id} exists but does not match expectations:\n" + "\n".join(mismatch_lines)

    def _format_mismatch_lines(
        self,
        expected_state: str | Callable[[str], bool] | None,
        expected_attributes: dict[str, Any] | None,
        actual_state: str,
        actual_attrs: dict[str, Any],
    ) -> list[str]:
        """Format mismatch lines comparing expected vs actual state and attributes.

        Args:
            expected_state: Expected state value or predicate.
            expected_attributes: Expected attributes dict.
            actual_state: Actual state string.
            actual_attrs: Actual attributes dict.

        Returns:
            List of formatted mismatch description lines.
        """
        lines: list[str] = []

        if expected_state is not None:
            if callable(expected_state):
                lines.append(f"  State: expected {_PREDICATE_FUNCTION_DESC}, got '{actual_state}'")
            elif actual_state != expected_state:
                lines.append(f"  State: expected '{expected_state}', got '{actual_state}'")

        if expected_attributes is not None:
            for attr_name, expected_value in sorted(expected_attributes.items()):
                actual_value = actual_attrs.get(attr_name)
                if callable(expected_value):
                    if not expected_value(actual_value):
                        lines.append(f"  Attribute '{attr_name}': predicate returned False for value {actual_value!r}")
                elif actual_value != expected_value:
                    lines.append(f"  Attribute '{attr_name}': expected {expected_value!r}, got {actual_value!r}")

        return lines

    def _resolve_time_window(self, min_time: dt_time, max_time: dt_time) -> tuple[datetime, datetime]:
        """Resolve time-of-day pairs to UTC datetimes using the fake clock's date.

        Args:
            min_time: Start of the time window.
            max_time: End of the time window.

        Returns:
            A tuple of (start_utc, end_utc) as timezone-aware UTC datetimes.
        """
        reference_date = self._get_reference_date()
        local_tz = self._get_local_timezone()

        start_dt = datetime.combine(reference_date, min_time, tzinfo=local_tz).astimezone(UTC)
        end_dt = datetime.combine(reference_date, max_time, tzinfo=local_tz).astimezone(UTC)

        if min_time > max_time:
            end_dt += timedelta(days=1)

        return start_dt, end_dt

    def _get_reference_date(self) -> date:
        """Get the reference date for resolving time windows.

        Uses the fake clock's date if available, otherwise falls back to real UTC.

        Returns:
            A date object representing the reference date.
        """
        with contextlib.suppress(Exception):
            fake_time_result = self.ws_time_get()
            fake_timestamp = fake_time_result.get("timestamp")
            if fake_timestamp:
                fake_dt = datetime.fromisoformat(fake_timestamp)
                if fake_dt.tzinfo is not None:
                    fake_dt = fake_dt.astimezone(UTC)
                return fake_dt.date()
        return datetime.now(UTC).date()

    def _get_local_timezone(self) -> ZoneInfo | timezone:
        """Get the local timezone configured in Home Assistant.

        Returns:
            A timezone object representing the configured local timezone, or UTC if not configured.
        """
        with contextlib.suppress(Exception):
            ha_config = self.get_config()
            tz_name = ha_config.get("time_zone")
            if tz_name:
                return ZoneInfo(tz_name)
        return UTC

    def _filter_history_entries(
        self,
        history: list[dict[str, Any]],
        expected_state: str | Callable[[str], bool] | None,
        expected_attributes: dict[str, Any] | None,
        require_full_duration: bool,
    ) -> list[dict[str, Any]]:
        """Filter history entries based on expected state/attributes and mode.

        Args:
            history: List of history entry dicts from the History API.
            expected_state: Expected state value or predicate.
            expected_attributes: Expected attributes dict.
            require_full_duration: Whether to check full-duration or transition mode.

        Returns:
            List of matching history entries.
        """
        matching = [entry for entry in history if self._entry_matches_expectations(entry, expected_state, expected_attributes)]

        if require_full_duration and matching and not self._check_full_duration(history, matching):
            return []

        return matching

    def _is_ghost_entry(self, entry: dict[str, Any]) -> bool:
        """Check if a history entry is a ghost entry with no actual state data.

        The HA history API sometimes returns placeholder entries with empty state
        and attributes when queried for periods where no state changes occurred.

        Args:
            entry: A history entry dict.

        Returns:
            True if the entry has empty state and empty attributes.
        """
        state = entry.get("state", "")
        attrs = entry.get("attributes", {})
        return state == "" and (not attrs or attrs == {})

    def _entry_matches_expectations(
        self,
        entry: dict[str, Any],
        expected_state: str | Callable[[str], bool] | None,
        expected_attributes: dict[str, Any] | None,
    ) -> bool:
        """Check if a history entry matches expected state and attributes.

        Args:
            entry: A history entry dict.
            expected_state: Expected state value or predicate.
            expected_attributes: Expected attributes dict.

        Returns:
            True if the entry matches all expectations.
        """
        current_state = entry.get("state", "")
        current_attrs = entry.get("attributes", {})

        state_matches = self._state_matches(current_state, expected_state)
        attrs_match = self._attributes_match(current_attrs, expected_attributes)

        return state_matches and attrs_match

    def _state_matches(
        self,
        current_state: str,
        expected_state: str | Callable[[str], bool] | None,
    ) -> bool:
        """Check if current state matches expected state.

        Args:
            current_state: The actual state value.
            expected_state: Expected state value or predicate.

        Returns:
            True if states match or no expectation was provided.
        """
        if expected_state is None:
            return True
        if callable(expected_state):
            return expected_state(current_state)
        return current_state == expected_state

    def _attributes_match(
        self,
        current_attrs: dict[str, Any],
        expected_attributes: dict[str, Any] | None,
    ) -> bool:
        """Check if current attributes match expected attributes.

        Args:
            current_attrs: The actual attributes dict.
            expected_attributes: Expected attributes dict.

        Returns:
            True if all attributes match or no expectations were provided.
        """
        if expected_attributes is None:
            return True

        for attr_name, attr_expected in expected_attributes.items():
            attr_actual = current_attrs.get(attr_name)
            if callable(attr_expected):
                if not attr_expected(attr_actual):
                    return False
            elif attr_actual != attr_expected:
                return False

        return True

    def _check_full_duration(
        self,
        history: list[dict[str, Any]],
        matching_entries: list[dict[str, Any]],
    ) -> bool:
        """Check if the entity remained in the expected state throughout the entire window.

        Verifies that every history entry in the window matches the expected state/attributes.
        If the first matching entry is also the first entry in the history, the entity was
        created during the window in the expected state (pass). Otherwise, the entity existed
        before the window and changed state during it (fail).

        Args:
            history: Full history for the window.
            matching_entries: Entries that match the expected state/attributes.

        Returns:
            True if the entity was in the expected state for the entire window.
        """
        if not matching_entries:
            return False

        if len(matching_entries) != len(history):
            return False

        first_match_ts = self._parse_history_timestamp(matching_entries[0])
        first_history_ts = self._parse_history_timestamp(history[0])
        # If the first matching entry is the first entry in the history, the entity was
        # created during the window (or at the window start) in the expected state.
        # Otherwise, the entity existed before the window and changed state during it.
        return first_match_ts == first_history_ts

    def _parse_history_timestamp(self, entry: dict[str, Any]) -> datetime:
        """Parse a timestamp from a history entry.

        Args:
            entry: A history entry dict.

        Returns:
            A timezone-aware UTC datetime.

        Raises:
            ValueError: If the timestamp cannot be parsed.
        """
        ts_str = entry.get("last_changed", entry.get("last_updated", ""))
        ts = datetime.fromisoformat(ts_str)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return ts

    def _format_window_history(self, history: list[dict[str, Any]], start_dt: datetime) -> str:
        """Format history entries for inclusion in error messages.

        Args:
            history: List of history entry dicts.
            start_dt: Start of the time window (for relative timestamps).

        Returns:
            A formatted string showing the history.
        """
        if not history:
            return "No state changes recorded in the window."

        lines: list[str] = ["State changes in window:"]
        for entry in history[:10]:
            ts_str = entry.get("last_changed", entry.get("last_updated", ""))
            try:
                ts = datetime.fromisoformat(ts_str)
                if ts.tzinfo is not None:
                    ts = ts.replace(tzinfo=None)
                relative = (ts - start_dt.replace(tzinfo=None)).total_seconds()
                relative_str = f"+{relative:.1f}s" if relative >= 0 else f"{relative:.1f}s"
                absolute_str = ts.strftime("%H:%M:%S")
            except Exception:
                relative_str = "??"
                absolute_str = "??:??:??"

            state = entry.get("state", "<missing>")
            attrs = entry.get("attributes", {})
            attr_str = f" | {attrs}" if attrs else ""
            lines.append(f"  [{absolute_str}] ({relative_str}) {state}{attr_str}")

        if len(history) > 10:
            lines.append(f"  ... and {len(history) - 10} more changes")

        return "\n".join(lines)

    def _get_state_history(self, entity_id: str, start_time: datetime, end_time: datetime) -> list[dict[str, Any]] | None:
        if start_time.tzinfo is None:
            start_time = start_time.astimezone(UTC)
        if end_time.tzinfo is None:
            end_time = end_time.astimezone(UTC)

        url = f"{self._base_url}/api/history/period/{start_time.isoformat()}"
        params = {"filter_entity_id": entity_id, "end": end_time.isoformat()}
        logger.debug(f"Querying history for {entity_id}: {url} with params {params}")
        try:
            headers = {"Authorization": f"Bearer {self._access_token}"}
            response = self._http.get(url, headers=headers, params=params, timeout=self._timeout)
            response.raise_for_status()
            result: list[list[dict[str, Any]]] = response.json()
            if result and len(result) > 0:
                raw_entries = result[0]
                return [entry for entry in raw_entries if not self._is_ghost_entry(entry)]
            return []
        except Exception as e:
            logger.warning(f"Failed to get state history for {entity_id}: {e}")
            return None

    def _build_assertion_diagnostics(self, entity_id: str) -> str:
        if self._test_start_time is None:
            return ""
        end_time = datetime.now()
        history = self._get_state_history(entity_id, self._test_start_time, end_time)
        return self._format_state_history(history, self._test_start_time)

    def _format_timestamp(self, ts_str: str, test_start_time: datetime) -> tuple[str, str]:
        try:
            ts = datetime.fromisoformat(ts_str)
        except Exception:
            ts = test_start_time

        ts_utc = ts.astimezone(UTC).replace(tzinfo=None) if ts.tzinfo is not None else ts

        relative = (ts_utc - test_start_time).total_seconds()
        relative_str = f"+{relative:.1f}s" if relative >= 0 else f"{relative:.1f}s"

        ts_display = ts.astimezone(self._tz).replace(tzinfo=None) if ts.tzinfo is not None and self._tz is not None else ts_utc

        absolute_str = ts_display.strftime("%H:%M:%S")
        return absolute_str, relative_str

    def _compute_attr_deltas(self, prev_attrs: dict[str, Any], current_attrs: dict[str, Any]) -> list[str]:
        attr_parts: list[str] = []
        all_attr_keys = set(prev_attrs.keys()) | set(current_attrs.keys())
        for key in sorted(all_attr_keys):
            old_val = prev_attrs.get(key)
            new_val = current_attrs.get(key)
            if key not in prev_attrs:
                attr_parts.append(f"{key}: {new_val!r} (new)")
            elif key not in current_attrs:
                attr_parts.append(f"{key}: (removed)")
            elif old_val != new_val:
                attr_parts.append(f"{key}: {old_val!r}→{new_val!r}")
        return attr_parts

    def _get_state_prefix(self, state: str, index: int, total_transitions: int, max_transitions: int) -> str:
        if state == "unavailable" and index > 0:
            return " [unregistered]"
        if index == 0 and total_transitions <= max_transitions and state in ("unavailable", "unknown"):
            return " [created]"
        return ""

    def _format_state_history(self, history: list[dict[str, Any]] | None, test_start_time: datetime) -> str:
        if history is None:
            return "State change history unavailable."
        if not history:
            return "No state changes recorded during this test."

        max_transitions = 10
        total_transitions = len(history)
        shown_entries = history[-max_transitions:] if total_transitions > max_transitions else history
        omitted = total_transitions - max_transitions if total_transitions > max_transitions else 0

        lines: list[str] = []
        prev_attrs: dict[str, Any] = {}

        for i, entry in enumerate(shown_entries):
            ts_str = entry.get("last_changed", entry.get("last_updated", ""))
            absolute_str, relative_str = self._format_timestamp(ts_str, test_start_time)
            state = entry.get("state", "")
            current_attrs = entry.get("attributes", {})
            prefix = self._get_state_prefix(state, i, total_transitions, max_transitions)
            attr_parts = self._compute_attr_deltas(prev_attrs, current_attrs)

            line = f"  [{absolute_str}] ({relative_str}) {state}{prefix}"
            if attr_parts:
                line += f" | {', '.join(attr_parts)}"
            lines.append(line)
            prev_attrs = dict(current_attrs)

        result_lines: list[str] = ["State change history:"]
        if omitted > 0:
            result_lines.append(f"  … and {omitted} more changes")
        result_lines.extend(lines)
        return "\n".join(result_lines)

    def remove_entity(self, entity_id: str) -> None:
        """Remove an entity from Home Assistant.

        If the entity was created via ``given_an_entity()``, it is removed via the
        bundled ``ha_test_harness`` custom integration WebSocket command, which deletes
        the entity from both the state machine and the entity registry. This operation
        is idempotent — if the entity is not found the command still succeeds.

        Otherwise, the entity is removed via the REST API (``DELETE /api/states``), which
        removes it from the state machine only (no entity registry entry to clean up).

        Args:
            entity_id: The entity ID to remove (e.g., 'light.living_room').

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails due to network issues or API errors.
        """
        if entity_id in self._created_entities:
            payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/entity/delete", "entity_id": entity_id}
            response = self._ws_send_receive(payload)
            if not response.get("success"):
                raise HomeAssistantClientError(f"Failed to remove entity {entity_id} via ha_test_harness: {response}")
            self._forget_entity(entity_id)
            return

        url = f"{self._base_url}/api/states/{entity_id}"
        headers = {"Authorization": f"Bearer {self._access_token}"}

        try:
            response_http = self._http.delete(url, headers=headers, timeout=self._timeout)
            if response_http.status_code != 404:
                response_http.raise_for_status()
        except requests.RequestException as e:
            self._handle_http_error(e, "DELETE", url)

        self._forget_entity(entity_id)

    def _forget_entity(self, entity_id: str) -> None:
        """Remove an entity from internal tracking dictionaries.

        Called after successful entity removal to prevent test rollback from attempting
        to restore state or clean up an entity that no longer exists.

        Args:
            entity_id: The entity ID to remove from tracking.
        """
        self._created_entities.discard(entity_id)
        self._entity_original_state.pop(entity_id, None)

    def call_action(self, domain: str, action: str, data: dict[str, Any] | None = None) -> None:
        """Call a Home Assistant action (service).

        Args:
            domain: The domain of the action (e.g., 'light', 'switch', 'input_boolean').
            action: The action to call (e.g., 'turn_on', 'turn_off', 'toggle').
            data: Optional dictionary of action data (e.g., {'entity_id': 'light.living_room'}).

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails due to network issues or API errors.
        """
        url = f"{self._base_url}/api/services/{domain}/{action}"
        headers = {"Authorization": f"Bearer {self._access_token}"}

        try:
            response = self._http.post(url, json=data or {}, headers=headers, timeout=self._timeout)
            response.raise_for_status()
        except requests.RequestException as e:
            self._handle_http_error(e, "POST", url)

    def call_action_with_response(self, domain: str, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        """Call a Home Assistant action (service) and return its response.

        Args:
            domain: The domain of the action (e.g., 'light', 'switch', 'ai_task').
            action: The action to call (e.g., 'turn_on', 'generate_data').
            data: Optional dictionary of action data.

        Returns:
            The service response dictionary from the service call.

        Raises:
            HomeAssistantTimeoutError: If the request times out.
            HomeAssistantClientError: If the request fails due to network issues or API errors.
        """
        url = f"{self._base_url}/api/services/{domain}/{action}?return_response"
        headers = {"Authorization": f"Bearer {self._access_token}"}

        try:
            response = self._http.post(url, json=data or {}, headers=headers, timeout=self._timeout)
            if response.status_code >= 400:
                raise HomeAssistantClientError(f"Failed to call action {domain}.{action} at {url}: {response.status_code} {response.reason}\n" + f"Response body: {response.text}")
            response_json = response.json()
            service_response = response_json.get("service_response", response_json)
            assert isinstance(service_response, dict)  # noqa: S101 - narrows the type for mypy; the HA API always returns an object here
            return dict(service_response)
        except requests.RequestException as e:
            if isinstance(e, HomeAssistantClientError):
                raise
            self._handle_http_error(e, "POST", url)
        raise HomeAssistantClientError(f"POST {url}: unexpected fallthrough")  # pragma: no cover

    def check_health(self) -> bool:
        """Check whether Home Assistant is responsive.

        Polls ``GET /api/config`` with exponential backoff (0.1s → 1s max interval),
        up to a total timeout of 10 seconds. Validates that the response is valid JSON.
        Returns ``True`` if the API responds with HTTP 200 and valid JSON, ``False`` otherwise.
        On failure, sets ``_is_unresponsive`` to ``True`` so the pytest plugin can
        skip remaining tests and suppress futile cleanup.

        This method never raises — it is purely diagnostic, but has the side-effect
        of marking the client as unresponsive on failure.

        Returns:
            ``True`` if Home Assistant is responsive, ``False`` if unreachable.
        """
        url = f"{self._base_url}/api/config"
        headers = {"Authorization": f"Bearer {self._access_token}"}
        start_time = time.monotonic()
        interval = _HEALTH_CHECK_INITIAL_INTERVAL

        while True:
            try:
                response = self._http.get(url, headers=headers, timeout=_HEALTH_CHECK_TIMEOUT)
                if response.status_code == 200:
                    response.json()
                    return True
                if response.status_code == 401:
                    return True
            except requests.RequestException:
                pass

            elapsed = time.monotonic() - start_time
            if elapsed >= _HEALTH_CHECK_POLL_TIMEOUT:
                self._is_unresponsive = True
                return False

            time.sleep(interval)
            interval = min(interval * 2, _HEALTH_CHECK_MAX_INTERVAL)

    def given_an_entity(self, entity_id: str, state: str, *, attributes: dict[str, Any] | None = None) -> EntityBuilder:
        """Create a fully-registered entity for testing purposes with automatic cleanup.

        Creates the entity via the bundled ``ha_test_harness`` custom integration using
        a WebSocket command. The entity is registered in the HA entity registry (it has a
        ``unique_id``), appears in the HA UI, and supports area/label assignment via the
        returned builder. Supported domains: ``sensor``, ``binary_sensor``,
        ``switch``, ``light``, ``media_player``, ``select``, ``cover``, ``alarm_control_panel``, ``person``.

        Pass ``attributes`` to create the entity with its attributes in the same state write
        as its state. See "Templates that read attributes" in ``docs/writing-tests.md`` for why
        this matters to templates.

        If called a second time with the same ``entity_id``, the existing entity's state
        (and ``attributes``, when given) is updated in place in one write (equivalent to
        calling ``set_state()``). The entity is tracked for automatic cleanup at the end of
        the test regardless.

        Args:
            entity_id: The entity ID to create (e.g., 'sensor.test_temp'). The domain prefix
                must be one of the supported domains listed above.
            state: The initial state value for the entity.
            attributes: Optional attributes to create the entity with, written together with
                ``state``. The returned builder starts from them, so later ``.with_attributes()``
                and ``.with_device_class()`` calls merge with them.

        Returns:
            An EntityBuilder instance for fluent configuration of the entity.

        Raises:
            HomeAssistantClientError: If the entity could not be created, or if the domain
                is not supported by the ha_test_harness integration.
        """
        if entity_id in self._created_entities:
            # Entity already exists — update its state in place.
            self.set_state(entity_id, state, attributes)
            return EntityBuilder(self, entity_id)

        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/entity/create", "entity_id": entity_id, "state": state}
        if attributes is not None:
            payload["attributes"] = attributes
        # Use a generous timeout: the server-side handler waits up to 30s for the platform to be
        # ready (e.g. on the very first entity creation after HA starts), so the socket timeout must
        # exceed that to avoid a spurious WebSocket timeout error.
        response = self._ws_send_receive(payload, timeout=60)
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to create entity {entity_id} via ha_test_harness: {response}")
        self._created_entities.add(entity_id)
        return EntityBuilder(self, entity_id)

    def _ws_send_receive(self, payload: dict[str, Any], timeout: int = 10) -> dict[str, Any]:
        """Authenticate over the WebSocket API and send a single command, returning the response.

        Opens a new WebSocket connection for each call, performs the HA authentication
        handshake, sends ``payload``, and returns the result message.

        Note: A new TCP connection and auth exchange is opened per call. Operations like
        ``given_an_entity()`` followed by area/label assignment in the same test will each
        open their own connection. This is acceptable for a test harness, but if suite startup
        latency becomes a concern, consider introducing a persistent/reusable connection.

        Args:
            payload: The command payload to send. Must include an ``"id"`` field.
            timeout: Socket timeout in seconds (default 10). Pass a larger value for commands
                that may block server-side (e.g. waiting for a platform to become ready).

        Returns:
            The response message dict returned by Home Assistant.

        Raises:
            HomeAssistantTimeoutError: If the WebSocket connection or command times out.
            HomeAssistantClientError: If the connection, authentication, or command fails.
        """
        ws_parsed = urlparse(self._base_url)
        ws_scheme = "wss" if ws_parsed.scheme == "https" else "ws"
        ws_url = urlunparse(ws_parsed._replace(scheme=ws_scheme, path="/api/websocket"))
        ws = self._websocket.WebSocket()
        try:
            ws.connect(ws_url, timeout=timeout)

            # Use a short timeout for the auth handshake: on a healthy HA instance the
            # auth_required and auth_ok messages arrive in well under a second.  The full
            # `timeout` is only needed for the command response, which may block server-side
            # (e.g. waiting for a platform to become ready on the first entity/create call).
            # Without this split, ws.connect(timeout=60) sets sock.settimeout(60) globally,
            # and all three recv() calls independently inherit that ceiling — worst case
            # 3 x 60 s = 180 s before a connection problem surfaces.
            ws.sock.settimeout(10)

            # Receive auth_required
            auth_required = json.loads(ws.recv())
            if auth_required.get("type") != "auth_required":
                raise HomeAssistantClientError(f"Unexpected WebSocket message during handshake: {auth_required}")

            # Send auth
            ws.send(json.dumps({"type": "auth", "access_token": self._access_token}))

            # Receive auth_ok
            auth_result = json.loads(ws.recv())
            if auth_result.get("type") != "auth_ok":
                raise HomeAssistantClientError(f"WebSocket authentication failed: {auth_result}")

            # Restore the caller-supplied timeout for the command response.
            ws.sock.settimeout(timeout)

            # Send command and receive response
            ws.send(json.dumps(payload))
            response: dict[str, Any] = json.loads(ws.recv())
            return response
        except websocket.WebSocketTimeoutException as e:
            raise HomeAssistantTimeoutError(f"Home Assistant request timed out: WebSocket error communicating with Home Assistant at {ws_url}: {e}") from e
        except websocket.WebSocketException as e:
            raise HomeAssistantClientError(f"WebSocket error communicating with Home Assistant at {ws_url}: {e}") from e
        finally:
            ws.close()

    def _get_entity_config(self, entity_id: str) -> dict[str, Any]:
        """Fetch the current entity registry config (labels and area_id) for an entity.

        Uses the WebSocket ``config/entity_registry/get`` command to retrieve the
        current labels and area assignment for an entity in a single round-trip.

        Args:
            entity_id: The entity ID to query (e.g., 'light.living_room').

        Returns:
            A dict with keys ``"labels"`` (list[str]) and ``"area_id"`` (Optional[str]).

        Raises:
            HomeAssistantClientError: If the entity registry cannot be read.
        """
        response = self._ws_send_receive({"id": 1, "type": "config/entity_registry/get", "entity_id": entity_id})
        # id=1 is safe: _ws_send_receive opens a fresh connection per call, so there is no ID collision.
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to get entity registry config for {entity_id}: {response}")
        result = response.get("result")
        if not isinstance(result, dict):
            raise HomeAssistantClientError(f"Failed to get entity registry config for {entity_id}: unexpected result payload: {response}")
        raw_labels = result.get("labels", [])
        labels = [] if raw_labels is None else raw_labels
        return {
            "labels": labels,
            "area_id": result.get("area_id"),
        }

    def _update_entity_registry(self, entity_id: str, area: str | None = _UNSET, labels: list[str] | None = _UNSET) -> None:
        """Send a single entity-registry update containing only the specified fields.

        Builds a ``config/entity_registry/update`` payload from the supplied arguments,
        including only the fields that were explicitly provided (i.e. not the sentinel).
        Both fields may be supplied together, resulting in a single atomic round-trip.

        Args:
            entity_id: The entity ID to update (e.g., 'light.living_room').
            area: The area ID to assign, or ``None`` to remove the area assignment.
                Omit to leave the area field out of the payload entirely.
            labels: The complete list of label IDs to assign (``None`` is normalised to
                ``[]``). Omit to leave the labels field out of the payload entirely.

        Raises:
            HomeAssistantClientError: If the entity registry update fails.
        """
        payload: dict[str, Any] = {"id": 1, "type": "config/entity_registry/update", "entity_id": entity_id}
        # id=1 is safe: _ws_send_receive opens a fresh connection per call, so there is no ID collision.
        if area is not _UNSET:
            payload["area_id"] = area
        if labels is not _UNSET:
            payload["labels"] = labels if labels is not None else []
        response = self._ws_send_receive(payload)
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to update entity registry for {entity_id}: {response}")

    def _ensure_area_exists(self, area_id: str) -> None:
        """Ensure an area with the given ID exists in the area registry, creating it if necessary.

        The known area IDs are fetched from the registry on the first call and cached on the
        instance for the lifetime of the session. Subsequent calls skip the list round-trip
        entirely when the area is already known. New areas are added to the cache after
        successful creation so that later calls for the same ID are also free of network overhead.

        Args:
            area_id: The area ID to check and, if absent, create (e.g., ``'living_room'``).

        Raises:
            HomeAssistantClientError: If listing or creating the area fails.
        """
        if self._known_area_ids is None:
            list_response = self._ws_send_receive({"id": 1, "type": "config/area_registry/list"})
            # id=1 is safe: _ws_send_receive opens a fresh connection per call, so there is no ID collision.
            if not list_response.get("success"):
                raise HomeAssistantClientError(f"Failed to list area registry: {list_response}")
            self._known_area_ids = {entry["area_id"] for entry in (list_response.get("result") or [])}
        if area_id not in self._known_area_ids:
            create_response = self._ws_send_receive({"id": 1, "type": "config/area_registry/create", "name": area_id})
            if not create_response.get("success"):
                raise HomeAssistantClientError(f"Failed to create area '{area_id}': {create_response}")
            self._known_area_ids.add(area_id)

    def _ensure_floor_exists(self, floor_id: str) -> None:
        """Ensure a floor with the given ID exists in the floor registry, creating it if necessary.

        The known floor IDs are fetched from the registry on the first call and cached on the
        client for the session, so later calls skip the listing. New floors are added to the
        cache after creation.

        Args:
            floor_id: The floor ID to check and, if absent, create (e.g., ``'upstairs'``).

        Raises:
            HomeAssistantClientError: If listing or creating the floor fails.
        """
        if self._known_floor_ids is None:
            list_response = self._ws_send_receive({"id": 1, "type": "config/floor_registry/list"})
            # id=1 is safe: _ws_send_receive opens a fresh connection per call, so there is no ID collision.
            if not list_response.get("success"):
                raise HomeAssistantClientError(f"Failed to list floor registry: {list_response}")
            self._known_floor_ids = {entry["floor_id"] for entry in (list_response.get("result") or [])}
        if floor_id not in self._known_floor_ids:
            create_response = self._ws_send_receive({"id": 1, "type": "config/floor_registry/create", "name": floor_id})
            if not create_response.get("success"):
                raise HomeAssistantClientError(f"Failed to create floor '{floor_id}': {create_response}")
            self._known_floor_ids.add(floor_id)

    def _get_area_floor(self, area_id: str) -> str | None:
        """Return the floor ID the area currently sits on, or ``None`` when it sits on no floor."""
        response = self._ws_send_receive({"id": 1, "type": "config/area_registry/list"})
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to list area registry: {response}")
        for entry in response.get("result") or []:
            if entry["area_id"] == area_id:
                floor_id: str | None = entry.get("floor_id")
                return floor_id
        return None

    def _update_area_floor(self, area_id: str, floor_id: str | None) -> None:
        """Put the area on the given floor, or on no floor when ``floor_id`` is ``None``."""
        response = self._ws_send_receive({"id": 1, "type": "config/area_registry/update", "area_id": area_id, "floor_id": floor_id})
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to move area '{area_id}' to floor '{floor_id}': {response}")

    def _set_area_floor(self, area_id: str, floor_id: str) -> None:
        """Put an area on a floor for the rest of the test, creating the floor and area if missing.

        The area's floor before the test is saved for ``restore_entity_config()``. Putting the
        same area on a different floor twice in one test is a mistake and raises; putting it on
        the same floor again does nothing.

        Args:
            area_id: The area ID to move.
            floor_id: The floor ID to put the area on.

        Raises:
            HomeAssistantClientError: If the area was already put on a different floor in this
                test, or the floor or area cannot be created or updated.
        """
        assigned = self._area_test_floor.get(area_id)
        if assigned == floor_id:
            return
        if assigned is not None:
            raise HomeAssistantClientError(f"Area '{area_id}' cannot be on two floors in one test: it was put on floor '{assigned}' and now on floor '{floor_id}'")
        self._ensure_floor_exists(floor_id)
        self._ensure_area_exists(area_id)
        if area_id not in self._area_original_floor:
            self._area_original_floor[area_id] = self._get_area_floor(area_id)
        self._update_area_floor(area_id, floor_id)
        self._area_test_floor[area_id] = floor_id

    def _restore_area_floors(self) -> list[str]:
        """Put every area moved during the test back on its original floor; return the failures."""
        self._area_test_floor.clear()
        errors = []
        restored = []
        for area_id, original_floor in self._area_original_floor.items():
            try:
                self._update_area_floor(area_id, original_floor)
            except HomeAssistantClientError as e:
                errors.append(str(e))
            else:
                restored.append(area_id)
        for area_id in restored:
            del self._area_original_floor[area_id]
        return errors

    def _ensure_labels_exist(self, label_ids: list[str]) -> None:
        """Ensure all given label IDs exist in the label registry, creating any that are missing.

        The known label IDs are fetched from the registry on the first call and cached on the
        instance for the lifetime of the session. Subsequent calls skip the list round-trip
        entirely when all requested labels are already known. New labels are added to the cache
        after successful creation so that later calls for the same IDs are also free of network
        overhead. Duplicate IDs within ``label_ids`` are silently de-duplicated.

        Args:
            label_ids: The label IDs to check and, if absent, create (e.g., ``['morning', 'night_mode']``).

        Raises:
            HomeAssistantClientError: If listing or creating labels fails.
        """
        if not label_ids:
            return
        if self._known_label_ids is None:
            list_response = self._ws_send_receive({"id": 1, "type": "config/label_registry/list"})
            # id=1 is safe: _ws_send_receive opens a fresh connection per call, so there is no ID collision.
            if not list_response.get("success"):
                raise HomeAssistantClientError(f"Failed to list label registry: {list_response}")
            self._known_label_ids = {entry["label_id"] for entry in (list_response.get("result") or [])}
        for label_id in dict.fromkeys(label_ids):
            if label_id not in self._known_label_ids:
                create_response = self._ws_send_receive({"id": 1, "type": "config/label_registry/create", "name": label_id})
                if not create_response.get("success"):
                    raise HomeAssistantClientError(f"Failed to create label '{label_id}': {create_response}")
                self._known_label_ids.add(label_id)

    def _track_entity_config_for_rollback(self, entity_id: str) -> None:
        """Save the entity's current area and labels for rollback if not already saved.

        Called by EntityBuilder before the first area/label change to ensure the pre-test
        configuration can be restored. If called multiple times for the same entity_id,
        only the first call saves the config (preserving the original state).

        Args:
            entity_id: The entity ID to track for rollback.
        """
        if entity_id not in self._entity_original_config:
            self._entity_original_config[entity_id] = self._get_entity_config(entity_id)

    def _set_entity_area(self, entity_id: str, area: str) -> None:
        """Assign an area to an entity, creating the area if it doesn't exist.

        Args:
            entity_id: The entity ID to update.
            area: The area ID to assign.

        Raises:
            HomeAssistantClientError: If the area cannot be created or the entity registry
                cannot be updated.
        """
        self._ensure_area_exists(area)
        self._update_entity_registry(entity_id, area=area)

    def _set_entity_labels(self, entity_id: str, labels: list[str]) -> None:
        """Assign labels to an entity, creating any labels that don't exist.

        Args:
            entity_id: The entity ID to update.
            labels: The list of label IDs to assign.

        Raises:
            HomeAssistantClientError: If the labels cannot be created or the entity registry
                cannot be updated.
        """
        self._ensure_labels_exist(labels)
        self._update_entity_registry(entity_id, labels=labels)

    def _given_entity_has(
        self,
        entity_id: str,
        area: str | None = _UNSET,
        labels: list[str] | None = _UNSET,
    ) -> None:
        """Assign an area and/or labels to an entity for testing purposes, with automatic rollback.

        Internal method retained for rollback operations. Use the EntityBuilder API
        (``given_an_entity().in_area()`` and ``.with_labels()``) instead.

        Saves the entity's current area and labels before any modification so they can be
        restored at the end of the test by ``restore_entity_config()``. If called multiple
        times for the same ``entity_id`` during a test, only the config captured on the
        first call is saved (preserving the pre-test state regardless of subsequent updates).

        At least one of ``area`` or ``labels`` must be provided (i.e. not left as the
        default sentinel). The update is sent as a single WebSocket call — only the fields
        explicitly provided are included in the payload, leaving omitted fields unchanged.

        If the specified area or any of the specified labels do not yet exist in the
        Home Assistant registries, they are created automatically before the entity
        registry update is applied. Areas and labels created this way are **not** removed
        at the end of the test — they persist for the remainder of the test session.

        Args:
            entity_id: The entity ID to update (e.g., ``'light.living_room'``). Must be
                an entity registered in the HA entity registry.
            area: The area ID to assign (e.g., ``'living_room'``), ``None`` to remove the
                entity from its current area, or omit entirely to leave the area unchanged.
                If the area does not exist in the area registry it is created automatically.
            labels: The complete list of label IDs to assign (e.g., ``['night_mode']``),
                ``None`` to remove all labels, or omit entirely to leave labels unchanged.
                Any label IDs that do not exist in the label registry are created automatically.

        Raises:
            ValueError: If neither ``area`` nor ``labels`` is provided.
            HomeAssistantClientError: If the entity registry cannot be read or updated, or
                if creating a missing area or label fails.
        """
        if area is _UNSET and labels is _UNSET:
            raise ValueError("At least one of 'area' or 'labels' must be explicitly provided")

        self._track_entity_config_for_rollback(entity_id)

        if area is not _UNSET and area is not None:
            self._ensure_area_exists(area)
        if labels is not _UNSET and labels is not None:
            self._ensure_labels_exist(labels)

        self._update_entity_registry(entity_id, area=area, labels=labels)

    def restore_entity_config(self) -> None:
        """Restore all entity labels and areas modified by _given_entity_has(), and area floors, to their original values.

        This method is called automatically after each test function completes.
        It restores both labels and area for all entities modified via ``_given_entity_has()``.
        Successfully restored entities are cleared from tracking immediately, while
        failed restorations remain tracked.

        Raises:
            HomeAssistantClientError: If any config restoration fails.
        """
        errors = []
        successfully_restored = []

        for entity_id, original_config in list(self._entity_original_config.items()):
            try:
                # Re-entering _given_entity_has() here is safe: the snapshot guard
                # ("if entity_id not in self._entity_original_config") is still False
                # for each entity_id because we have not yet deleted entries from
                # _entity_original_config (that happens in the loop below, only after
                # success).  So the pre-test config is not overwritten by the restore call.
                self._given_entity_has(entity_id, area=original_config["area_id"], labels=original_config["labels"])
                successfully_restored.append(entity_id)
            except HomeAssistantClientError as e:
                errors.append(str(e))

        for entity_id in successfully_restored:
            del self._entity_original_config[entity_id]

        floor_errors = self._restore_area_floors()

        messages = []
        if errors:
            messages.append(f"Failed to restore config for {len(errors)} entities:\n" + "\n".join(errors))
        if floor_errors:
            messages.append(f"Failed to restore floor of {len(floor_errors)} areas:\n" + "\n".join(floor_errors))
        if messages:
            raise HomeAssistantClientError("\n".join(messages))

    def _freeze_entity(self, entity_id: str) -> None:
        """Freeze an entity to prevent self-updating behavior from overwriting state overrides.

        Sends a WebSocket command to the ha_test_harness integration to add the entity
        to the frozen set. Supported entities:
        - Template entities: monkey-patched TemplateEntity._handle_results skips re-evaluation
        - sun.sun: monkey-patched Sun._async_write_ha_state skips writes, and scheduled
          callbacks (update_sun_position, update_events) are cancelled

        Idempotent.
        """
        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/entity/freeze", "entity_id": entity_id}
        response = self._ws_send_receive(payload)
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to freeze entity {entity_id}: {response}")
        self._frozen_entities.add(entity_id)

    def _unfreeze_entity(self, entity_id: str) -> None:
        """Unfreeze an entity to restore normal self-updating behavior."""
        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/entity/unfreeze", "entity_id": entity_id}
        response = self._ws_send_receive(payload)
        if not response.get("success"):
            raise HomeAssistantClientError(f"Failed to unfreeze entity {entity_id}: {response}")
        self._frozen_entities.discard(entity_id)

    def restore(self, entity_id: str) -> None:
        """Restore an entity to its natural state by unfreezing it.

        Unfreezes a previously frozen entity (template entity or sun.sun), allowing
        it to resume normal re-evaluation or self-updating behavior. This is useful
        when a test wants to override an entity's state temporarily and then let it
        return to normal operation within the same test.

        If the entity is not currently frozen, this method is a no-op.

        Args:
            entity_id: The entity ID to restore (e.g., 'sun.sun' or 'sensor.template_sensor').

        Raises:
            HomeAssistantClientError: If the unfreeze operation fails.
        """
        if entity_id == _SUN_ENTITY_ID:
            self.ws_sun_restore()
        elif entity_id in self._frozen_entities:
            self._unfreeze_entity(entity_id)

    def restore_entity_states(self) -> None:
        """Restore all entity states modified by set_state() to their original values.

        This method is called automatically after each test function completes.
        It restores both state and attributes for all entities modified via ``set_state()``.
        If an entity didn't exist before ``set_state()`` was called (snapshot is None),
        it is removed. Tracking is cleared regardless of success or failure to prevent
        state pollution across tests.

        Frozen entities are unfrozen before state restoration to allow normal
        self-updating behavior to resume.

        For sun.sun, restores via ws_sun_restore to clear any sun condition overrides
        and allow the sun to recalculate from the current fake time.

        Raises:
            HomeAssistantClientError: If any state restoration fails.
        """
        errors = []

        # Handle sun.sun specially - restore via sun override mechanism first
        if _SUN_ENTITY_ID in self._entity_original_state:
            try:
                self.ws_sun_restore()
            except HomeAssistantClientError as e:
                errors.append(str(e))

        # Unfreeze all other frozen entities (sun.sun is already handled)
        frozen_entities = list(self._frozen_entities)
        self._frozen_entities.clear()
        for entity_id in frozen_entities:
            if entity_id != _SUN_ENTITY_ID:  # Already handled above
                self._unfreeze_entity(entity_id)

        # Restore all other entity states
        for entity_id, original_state in list(self._entity_original_state.items()):
            if entity_id == _SUN_ENTITY_ID:
                continue  # Already handled above
            try:
                if original_state is None:
                    self.remove_entity(entity_id)
                else:
                    state_value = original_state.get("state", "")
                    attributes_value = original_state.get("attributes")
                    self._apply_state(entity_id, state_value, attributes_value, _freeze=False)
            except HomeAssistantClientError as e:
                errors.append(str(e))

        self._entity_original_state.clear()

        if errors:
            raise HomeAssistantClientError(f"Failed to restore state for {len(errors)} entities:\n" + "\n".join(errors))

    def clean_up_test_entities(self) -> None:
        """Remove all entities created via given_an_entity().

        This method is called automatically after each test function completes.
        It removes all tracked test entities. Successfully removed entities are
        cleared from tracking immediately, while failed removals remain tracked
        for potential retry.

        Raises:
            HomeAssistantClientError: If any entity removal fails.
        """
        errors = []
        successfully_removed = []

        for entity_id in list(self._created_entities):
            try:
                self.remove_entity(entity_id)
                successfully_removed.append(entity_id)
            except HomeAssistantClientError as e:
                errors.append(str(e))

        # Remove only successfully deleted entities from tracking
        for entity_id in successfully_removed:
            self._created_entities.discard(entity_id)

        # Raise if there were any errors
        if errors:
            raise HomeAssistantClientError(f"Failed to clean up {len(errors)} test entities:\n" + "\n".join(errors))

    def given_a_notify_action(self, action: str) -> None:
        """Declare a notify stub for the current test, so notifications to ``action`` succeed and are recorded.

        Use it for a notification target that does not exist in the integration test environment, such as
        ``notify.mobile_app_<device>``. Test rollback removes the stub.

        A call to a missing notify action with no stub fails with ``ServiceNotFound``, and a notify group
        silently drops a missing member. Declare a stub for every group member the test cares about.

        Args:
            action: The full action name, e.g. ``"notify.mobile_app_pixel_7"``.

        Raises:
            ValueError: If ``action`` is not in the ``notify`` domain, or already exists in Home Assistant.
            HomeAssistantClientError: If the WebSocket connection fails.
        """
        domain, _, name = action.partition(".")
        if domain != "notify" or not name:
            raise ValueError(f"{action!r} is not a notify action; a notify stub must be named notify.<name>")
        response = self._ws_send_receive({"id": 1, "type": "ha_test_harness/notify/stub_add", "action": action})
        if not response.get("success"):
            raise ValueError(f"Cannot declare {action} as a notify stub: {response.get('error', {}).get('message', response)}")
        self._notify_stubs.add(action)

    def get_notifications(self, target: str | None = None, tag: str | None = None) -> list[dict[str, Any]]:
        """Return the notifications recorded since the test began, in call order.

        Every call to an action in the ``notify`` domain is recorded: groups, notify stubs,
        ``notify.persistent_notification`` and notification clears included. A call to a group and each
        call it passes on to its members are separate notifications.

        Args:
            target: Only return notifications sent to this full action name (e.g. ``"notify.the_grown_ups"``).
            tag: Only return notifications whose ``data.tag`` equals this.

        Returns:
            A list of dicts with ``action``, ``message``, ``title``, ``data`` (the params as the caller
            passed them) and ``time`` (a ``datetime`` from Home Assistant's clock, so it follows the time machine).

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        response = self._ws_send_receive({"id": 1, "type": "ha_test_harness/notify/get"})
        recorded = self._ws_extract_result(response, "get notifications")["notifications"]
        notifications = [{**notification, "time": datetime.fromisoformat(notification["time"])} for notification in recorded]
        return [n for n in notifications if (target is None or n["action"] == target) and (tag is None or tag_of(n) == tag)]

    def assert_notification_sent(
        self,
        target: str,
        message: str | None = None,
        title: str | None = None,
        data: dict[str, Any] | None = None,
        timeout: int = 5,
    ) -> None:
        """Assert that a matching notification was sent at some point since the test began.

        Polls every second until a notification matches or the timeout is reached. Only the params you pass
        are checked. ``data`` is compared as a recursive dict subset; lists inside it are compared exactly.

        Args:
            target: The full notify action name (e.g. ``"notify.the_grown_ups"``), matched literally.
            message: Expected message.
            title: Expected title.
            data: Expected data, as a subset.
            timeout: Maximum time to wait in seconds (default: 5).

        Raises:
            AssertionError: If no notification matches within the timeout. The message lists every
                notification recorded in the test.
        """
        self._wait_for_notification(target, message, title, data, timeout)

    def assert_notification_cleared(self, target: str, tag: str, timeout: int = 5) -> None:
        """Assert that a notification clear for ``tag`` was sent to ``target`` since the test began.

        A clear is a notification whose message is ``clear_notification`` and whose ``data.tag`` is ``tag``.
        Polls like :meth:`assert_notification_sent`.

        Raises:
            AssertionError: If no such clear is recorded within the timeout. The message lists every
                notification recorded in the test.
        """
        self._wait_for_notification(target, CLEAR_MESSAGE, None, {"tag": tag}, timeout)

    def assert_notification_not_sent(
        self,
        target: str,
        message: str | None = None,
        title: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Assert that no matching notification has been recorded so far. Does not poll.

        Takes the same matching params as :meth:`assert_notification_sent`.

        Raises:
            AssertionError: If a matching notification was sent. The message lists every notification
                recorded in the test.
        """
        notifications = self.get_notifications()
        if any(matches(n, target, message, title, data) for n in notifications):
            raise AssertionError(f"Expected no notification to {describe_query(target, message, title, data)}, but one was sent.\n{describe_recorded(notifications)}")

    def _wait_for_notification(self, target: str, message: str | None, title: str | None, data: dict[str, Any] | None, timeout: int) -> None:
        start_time = time.monotonic()
        while True:
            notifications = self.get_notifications()
            if any(matches(n, target, message, title, data) for n in notifications):
                return
            if time.monotonic() - start_time >= timeout:
                raise AssertionError(f"No notification to {describe_query(target, message, title, data)} was sent within {timeout}s.\n{describe_recorded(notifications)}")
            time.sleep(1)

    def clean_up_notifications(self) -> None:
        """Discard recorded notifications, dismiss persistent notifications and remove declared notify stubs.

        This method is called automatically after each test function completes. Recorded notifications
        are discarded even when a stub cannot be removed; stubs that fail to remove stay tracked.

        Raises:
            HomeAssistantClientError: If the reset or a stub removal fails.
        """
        errors = []
        for action in sorted(self._notify_stubs):  # a copy: the loop removes from the set
            try:
                response = self._ws_send_receive({"id": 1, "type": "ha_test_harness/notify/stub_remove", "action": action})
                self._ws_extract_result(response, f"remove notify stub {action}")
                self._notify_stubs.discard(action)
            except HomeAssistantClientError as e:
                errors.append(str(e))
        try:
            self._ws_extract_result(self._ws_send_receive({"id": 1, "type": "ha_test_harness/notify/reset"}), "reset notifications")
        except HomeAssistantClientError as e:
            errors.append(str(e))
        if errors:
            raise HomeAssistantClientError("Failed to clean up notifications:\n" + "\n".join(errors))

    def given_an_ai_task_response(self, data: Any = _UNSET, error: str | None = None, delay_seconds: float = 0) -> None:
        """Declare an AI task stub for the current test: the outcome of every ``ai_task.generate_data`` call.

        From now until test rollback every ``ai_task.generate_data`` call behaves as the stub says, whatever
        its ``task_name``, ``instructions`` or ``entity_id``. Calls are not matched to stubs and there is no
        queue. A second declaration in the same test replaces the first. With no stub, a call returns
        ``"Mock AI response"`` at once.

        The delay runs on the same clock as Home Assistant's own timers, so it passes in real seconds and
        ``time_machine`` advances move it forward like a script's ``delay`` or ``wait_for_trigger`` timeout.
        Test rollback clears the stub and ends every call still waiting on its delay with a
        ``HomeAssistantError``.

        Args:
            data: Any JSON value (a string, or a dict for a task with a ``structure``), returned unchanged as
                the response's ``data``. Defaults to ``"Mock AI response"``. ``conversation_id`` is a fresh
                UUID on each call.
            error: A message; the action raises ``HomeAssistantError(error)`` instead of responding.
                Cannot be combined with ``data``.
            delay_seconds: How long the call waits before it responds or raises.

        Raises:
            ValueError: If both ``data`` and ``error`` are given, or ``delay_seconds`` is negative.
            HomeAssistantClientError: If Home Assistant refuses the declaration.
        """
        if data is not _UNSET and error is not None:
            raise ValueError("Cannot declare an AI task stub with both data and error; give one or the other")
        if delay_seconds < 0:
            raise ValueError(f"delay_seconds must not be negative, got {delay_seconds}")
        command: dict[str, Any] = {"id": 1, "type": "ha_test_harness/ai_task/set", "delay_seconds": delay_seconds}
        if data is not _UNSET:
            command["data"] = data
        if error is not None:
            command["error"] = error
        self._ws_extract_result(self._ws_send_receive(command), "declare AI task stub")

    def get_ai_task_calls(self, task_name: str | None = None) -> list[dict[str, Any]]:
        """Return the ``ai_task.generate_data`` calls recorded since the test began, in call order.

        A call is recorded when it arrives, so a call still waiting on the stub's delay, one that test
        rollback ends and one that ends in the stub's error are all included. The record holds what the
        caller asked, never the stub's outcome.

        Args:
            task_name: Only return calls whose ``task_name`` equals this exactly.

        Returns:
            A list of dicts with ``task_name``, ``instructions``, ``entity_id``, ``structure`` and
            ``attachments`` (each ``None`` when the caller did not pass it) and ``time`` (a ``datetime``
            from Home Assistant's clock, so it follows the time machine).

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        response = self._ws_send_receive({"id": 1, "type": "ha_test_harness/ai_task/get"})
        recorded = self._ws_extract_result(response, "get AI task calls")["calls"]
        calls = [{**call, "time": datetime.fromisoformat(call["time"])} for call in recorded]
        return [c for c in calls if task_name is None or c["task_name"] == task_name]

    def assert_ai_task_called(
        self,
        task_name: str | None = None,
        instructions: str | None = None,
        instructions_containing: str | Sequence[str] | None = None,
        entity_id: str | None = None,
        structure: dict[str, Any] | None = None,
        timeout: int = 5,
    ) -> None:
        """Assert that a matching ``ai_task.generate_data`` call was recorded at some point since the test began.

        Polls every second until one recorded call matches or the timeout is reached. Only the params you
        pass are checked, and they must all hold for the same call. To check ``attachments``, read them
        through :meth:`get_ai_task_calls`.

        Args:
            task_name: Expected task name, matched exactly.
            instructions: Expected instructions, matched exactly.
            instructions_containing: A fragment, or a sequence of fragments, that must each be a substring
                of the call's instructions.
            entity_id: Expected AI task entity, matched exactly.
            structure: Expected structure, as a recursive dict subset; lists inside it are compared exactly.
            timeout: Maximum time to wait in seconds (default: 5).

        Raises:
            AssertionError: If no call matches within the timeout. The message lists every AI task call
                recorded in the test.
        """
        start_time = time.monotonic()
        while True:
            calls = self.get_ai_task_calls()
            if any(ai_task_calls.matches(c, task_name, instructions, instructions_containing, entity_id, structure) for c in calls):
                return
            if time.monotonic() - start_time >= timeout:
                query = ai_task_calls.describe_query(task_name, instructions, instructions_containing, entity_id, structure)
                raise AssertionError(f"No AI task call with {query} was made within {timeout}s.\n{ai_task_calls.describe_recorded(calls)}")
            time.sleep(1)

    def clean_up_ai_task(self) -> None:
        """Clear the AI task stub, end the ``ai_task.generate_data`` calls still waiting on its delay and discard the recorded calls.

        This method is called automatically after each test function completes. It always contacts Home
        Assistant, because a call can be recorded without the test declaring a stub.

        Raises:
            HomeAssistantClientError: If the clear fails.
        """
        self._ws_extract_result(self._ws_send_receive({"id": 1, "type": "ha_test_harness/ai_task/reset"}), "clear AI task stub")

    def given_a_rest_command_response(
        self,
        action: str,
        *responses: RestCommandResponse,
        when_url: str | None = None,
        when_headers: dict[str, str] | None = None,
        when_body: dict[str, Any] | str | None = None,
    ) -> None:
        """Declare a REST command stub for the current test: the responses a ``rest_command`` action receives.

        The real ``rest_command`` handler runs, so the command's URL, header and payload templates render, but
        the request is answered by the stub and never leaves Home Assistant. Responses are used in order, and
        the last one repeats until test rollback.

        Every condition given must match the request as the command rendered it. An action can have several
        stubs: the most recently declared match wins, and each stub keeps its own place in its sequence.
        Declaring the same action and conditions again replaces the earlier stub and restarts its sequence.
        When an action has stubs and none matches, the call raises ``HomeAssistantError``.

        Args:
            action: A ``rest_command`` action of the configuration under test (e.g. ``"rest_command.list_issues"``).
            responses: At least one :class:`RestCommandResponse`.
            when_url: The full URL, exactly.
            when_headers: Headers the request must carry. Only these are checked; names ignore case and
                values match exactly.
            when_body: A dict matches as a recursive subset of the JSON body, with lists compared exactly. A
                string matches the whole body exactly.

        Raises:
            ValueError: If no response is given.
            HomeAssistantClientError: If the action is not a ``rest_command`` action of the configuration
                under test, or Home Assistant otherwise refuses the declaration.
        """
        if not responses:
            raise ValueError(f"Give at least one response for the REST command stub of {action}")
        command = {
            "id": 1,
            "type": "ha_test_harness/rest_command/stub",
            "action": action,
            "responses": [response.to_wire() for response in responses],
            **rest_command.conditions_to_wire(when_url, when_headers, when_body),
        }
        self._ws_extract_result(self._ws_send_receive(command), f"declare REST command stub for {action}")

    def get_rest_command_calls(self, action: str | None = None) -> list[dict[str, Any]]:
        """Return the REST command calls recorded since the test began, in call order.

        Every request made through a ``rest_command`` action is recorded, stubbed or not, whatever its
        outcome. A call whose template fails to render makes no request, so it is not recorded.

        Args:
            action: Only return calls of this action (e.g. ``"rest_command.list_issues"``).

        Returns:
            A list of dicts with ``action``, ``method``, ``url``, ``headers``, ``body`` (text, or ``None``)
            and ``time`` (a ``datetime`` from Home Assistant's clock, so it follows the time machine).
            ``headers`` holds the values, secrets included.

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        calls, _ = self._query_rest_command_calls({})
        return [call for call in calls if action is None or call["action"] == action]

    def assert_rest_command_called(
        self,
        action: str,
        url: str | None = None,
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | str | None = None,
        timeout: int = 5,
    ) -> None:
        """Assert that a matching REST command call was recorded at some point since the test began.

        Polls every second until one recorded call matches every param passed, by the same rules as the
        ``when_*`` conditions of :meth:`given_a_rest_command_response`.

        Args:
            action: The ``rest_command`` action that made the request.
            url: The full URL, exactly.
            headers: Headers the request carried; names ignore case and values match exactly.
            body: A dict subset of the JSON body, or the whole body as a string.
            timeout: Maximum time to wait in seconds (default: 5).

        Raises:
            AssertionError: If no call matches within the timeout. The message lists every REST command
                call recorded in the test, with header names only.
        """
        query = {"action": action, **rest_command.conditions_to_wire(url, headers, body)}
        start_time = time.monotonic()
        while True:
            calls, matched = self._query_rest_command_calls(query)
            if matched:
                return
            if time.monotonic() - start_time >= timeout:
                description = rest_command.describe_query(action, url, headers, body)
                raise AssertionError(f"No REST command call to {description} was made within {timeout}s.\n{rest_command.describe_recorded(calls)}")
            time.sleep(1)

    def _query_rest_command_calls(self, query: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        """Return every recorded REST command call, and whether one of them matches ``query``."""
        response = self._ws_send_receive({"id": 1, "type": "ha_test_harness/rest_command/get", **query})
        result = self._ws_extract_result(response, "get REST command calls")
        return [{**call, "time": datetime.fromisoformat(call["time"])} for call in result["calls"]], result["matched"]

    def clean_up_rest_commands(self) -> None:
        """Remove every REST command stub and discard the recorded REST command calls.

        This method is called automatically after each test function completes. It always contacts Home
        Assistant, because a call can be recorded without the test declaring a stub.

        Raises:
            HomeAssistantClientError: If the clear fails.
        """
        self._ws_extract_result(self._ws_send_receive({"id": 1, "type": "ha_test_harness/rest_command/reset"}), "clear REST command stubs")

    def ws_time_set(self, timestamp: str) -> dict[str, Any]:
        """Set the fake time to an absolute ISO 8601 timestamp via WebSocket.

        Args:
            timestamp: ISO 8601 formatted datetime string (e.g., "2026-02-02T15:30:00+00:00").

        Returns:
            The result dict with "timestamp" and "offset_seconds" keys.

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/time/set", "timestamp": timestamp}
        response = self._ws_send_receive(payload)
        return self._ws_extract_result(response, "set time")

    def ws_time_advance(self, seconds: float) -> dict[str, Any]:
        """Advance the fake time by the specified number of seconds via WebSocket.

        Args:
            seconds: Number of seconds to advance (can be negative to move time backward).

        Returns:
            The result dict with "timestamp" and "offset_seconds" keys.

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/time/advance", "seconds": seconds}
        response = self._ws_send_receive(payload)
        return self._ws_extract_result(response, "advance time")

    def ws_time_get(self) -> dict[str, Any]:
        """Get the current fake time via WebSocket.

        Returns:
            The result dict with "timestamp" and "offset_seconds" keys.

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/time/get"}
        response = self._ws_send_receive(payload)
        return self._ws_extract_result(response, "get time")

    def ws_sun_override(
        self,
        state: str | None = None,
        elevation: float | None = None,
        azimuth: float | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Override sun conditions via WebSocket.

        Args:
            state: "above_horizon" or "below_horizon" (optional)
            elevation: Sun elevation in degrees (optional)
            azimuth: Sun azimuth in degrees (optional)
            attributes: Additional attributes to set on sun.sun (optional)

        Returns:
            The result dict with "override" and "state" keys.

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        if _SUN_ENTITY_ID not in self._entity_original_state:
            self._entity_original_state[_SUN_ENTITY_ID] = self.get_state(_SUN_ENTITY_ID)

        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/sun/override"}
        if state is not None:
            payload["state"] = state
        if elevation is not None:
            payload["elevation"] = elevation
        if azimuth is not None:
            payload["azimuth"] = azimuth
        if attributes is not None:
            payload["attributes"] = attributes
        response = self._ws_send_receive(payload)
        return self._ws_extract_result(response, "override sun")

    def ws_sun_restore(self) -> dict[str, Any]:
        """Restore sun conditions to time-aligned calculation via WebSocket.

        Returns:
            The result dict with "restored" key.

        Raises:
            HomeAssistantClientError: If the WebSocket command fails.
        """
        payload: dict[str, Any] = {"id": 1, "type": "ha_test_harness/sun/restore"}
        response = self._ws_send_receive(payload)
        return self._ws_extract_result(response, "restore sun")
