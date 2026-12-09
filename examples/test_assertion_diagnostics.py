"""Tests for failed assertion diagnostics (issue #120)."""

import pytest

from ha_integration_test_harness import HomeAssistant


class TestAssertionDiagnosticsIntegration:
    def test_diagnostics_appear_on_timeout(self, home_assistant: HomeAssistant) -> None:
        home_assistant.given_an_entity("sensor.diag_test", state="initial")
        with pytest.raises(AssertionError, match="did not reach expected conditions") as exc_info:
            home_assistant.assert_entity_state("sensor.diag_test", "expected_state", timeout=2)
        error_msg = str(exc_info.value)
        assert "State change history:" in error_msg or "No state changes recorded" in error_msg
