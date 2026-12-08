"""Fake for ``subprocess`` calls to the Docker CLI."""

import subprocess
from typing import Any

import pytest


class FakeDockerCli:
    """Stands in for ``subprocess.run`` with answers keyed by the leading command arguments.

    The longest registered prefix of a call's argument list picks its answer. Like
    ``subprocess.run``, a non-zero exit code raises ``CalledProcessError`` when the
    call passes ``check=True``. A call with no matching prefix fails the test.
    """

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self._answers: dict[tuple[str, ...], tuple[int, str, str]] = {}

    def on(self, *command: str, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        """Answer every call whose arguments start with ``command``."""
        self._answers[command] = (returncode, stdout, stderr)

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Route ``subprocess.run`` to this fake."""
        monkeypatch.setattr(subprocess, "run", self._run)

    def _run(self, args: list[str], *, check: bool = False, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        args = list(args)
        self.calls.append(args)
        matches = [prefix for prefix in self._answers if tuple(args[: len(prefix)]) == prefix]
        if not matches:
            raise AssertionError(f"FakeDockerCli has no answer for {args}")
        returncode, stdout, stderr = self._answers[max(matches, key=len)]
        if check and returncode != 0:
            raise subprocess.CalledProcessError(returncode, args, stdout, stderr)
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)
