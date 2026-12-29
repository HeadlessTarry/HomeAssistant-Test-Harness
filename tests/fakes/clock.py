"""Fake for the wall clock and sleeping, so polling code runs instantly."""

from types import SimpleNamespace

import pytest

from ha_integration_test_harness import homeassistant_client


class FakeClock:
    """Stands in for ``time.monotonic`` and ``time.sleep`` as the client module sees them.

    ``sleep`` moves the clock forward by the requested seconds without waiting, so a
    polling loop reaches its timeout immediately. ``sleeps`` records every request.
    """

    def __init__(self) -> None:
        self.now = 1_000_000.0
        self.sleeps: list[float] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Route the client module's ``time`` calls to this fake."""
        monkeypatch.setattr(homeassistant_client, "time", SimpleNamespace(monotonic=lambda: self.now, sleep=self._sleep))

    def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
