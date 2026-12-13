"""Integration test for rate-limited template triggers under a frozen fake clock.

A template that iterates a whole domain re-renders at most once a second. A render that
hits the limit is replayed one second later on the event loop's real clock. Under a
frozen fake clock the replay found the limit unexpired, and the trigger stopped
listening to the domain for good. This is the regression test for issue #334.

Run with: pytest examples/test_rate_limit_replay.py -v
"""

import time
from datetime import timedelta

from ha_integration_test_harness import HomeAssistant, TimeMachine

LABEL = "rate_limit_replay"
CHIME = "light.rate_limit_replay_chime"
DOORBELL = "binary_sensor.rate_limit_replay_doorbell"
REPLAY_DELAY = 1.5  # real seconds: Home Assistant replays a rate-limited render after 1 s


def test_a_domain_template_trigger_fires_after_its_replay_ran_while_the_clock_was_frozen(home_assistant: HomeAssistant, time_machine: TimeMachine) -> None:
    home_assistant.given_an_entity(CHIME, "off")
    # Two binary_sensor writes at one frozen instant: the second hits the rate limit and defers a replay
    home_assistant.given_an_entity("binary_sensor.rate_limit_replay_hallway", "off")
    home_assistant.given_an_entity("binary_sensor.rate_limit_replay_landing", "off")
    time.sleep(REPLAY_DELAY)  # the replay fires while the fake clock stays frozen

    home_assistant.given_an_entity(DOORBELL, "off").with_labels([LABEL])
    home_assistant.set_state(DOORBELL, "on")
    time_machine.fast_forward(timedelta(seconds=15))

    home_assistant.assert_entity_state(CHIME, "on")
