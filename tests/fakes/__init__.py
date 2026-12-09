"""Fakes for the harness's three I/O boundaries, shared by every unit test.

Unit tests fake only these boundaries; everything inside the harness runs for real.
See docs/adr/0013-unit-test-pyramid.md.
"""

from .docker_cli import HA_CONTAINER_ID, HA_CONTAINER_NAME, FakeDockerCli, compose_ps_line
from .http import FakeHttp, RecordedRequest
from .websocket import FakeCommandError, FakeWebSocketServer

__all__ = ["HA_CONTAINER_ID", "HA_CONTAINER_NAME", "FakeCommandError", "FakeDockerCli", "FakeHttp", "FakeWebSocketServer", "RecordedRequest", "compose_ps_line"]
