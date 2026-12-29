"""The methods that only the unit test environment provides, called on an integration test client."""

import pytest

from ha_integration_test_harness import HomeAssistant, HomeAssistantClientError


def test_given_template_entities_is_rejected(ha_client: HomeAssistant) -> None:
    with pytest.raises(HomeAssistantClientError, match="only in the unit test environment"):
        ha_client.given_template_entities({"sensor": []})


def test_given_an_action_response_is_rejected(ha_client: HomeAssistant) -> None:
    with pytest.raises(HomeAssistantClientError, match="only in the unit test environment"):
        ha_client.given_an_action_response("weather.get_forecasts", {})
