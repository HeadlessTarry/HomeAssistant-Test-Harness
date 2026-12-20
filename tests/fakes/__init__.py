"""Fakes for the harness's I/O boundaries and the clock, shared by every unit test.

Unit tests fake only these boundaries, plus the clock that polling loops sleep on;
everything inside the harness runs for real.
See docs/adr/0013-unit-test-pyramid.md.
"""

from .clock import FakeClock
from .docker_cli import HA_CONTAINER_ID, HA_CONTAINER_NAME, FakeDockerCli, compose_ps_line, compose_ps_lines, proxy_ps_line
from .http import FakeHttp, RecordedRequest
from .websocket import FakeCommandError, FakeWebSocketServer, reject_command

__all__ = [
    "HA_CONTAINER_ID",
    "HA_CONTAINER_NAME",
    "FakeClock",
    "FakeCommandError",
    "FakeDockerCli",
    "FakeHttp",
    "FakeWebSocketServer",
    "RecordedRequest",
    "compose_ps_line",
    "compose_ps_lines",
    "proxy_ps_line",
    "reject_command",
]
