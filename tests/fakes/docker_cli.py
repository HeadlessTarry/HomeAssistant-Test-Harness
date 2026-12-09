"""Fake for ``subprocess`` calls to the Docker CLI."""

import subprocess
from collections.abc import Callable
from typing import Any

import pytest

Effect = Callable[[list[str], dict[str, Any]], None]


class FakeDockerCli:
    """Stands in for ``subprocess.run`` with answers keyed by the leading command arguments.

    The longest registered prefix of a call's argument list picks its answer; ``ANY``
    in a prefix matches any one argument, such as the random project name after ``-p``. Like
    ``subprocess.run``, a non-zero exit code raises ``CalledProcessError`` when the
    call passes ``check=True``. A call with no matching prefix fails the test.

    ``calls`` holds each call's arguments, and ``kwargs`` holds the keyword arguments
    (``env``, ``cwd``, ``input`` and so on) of the call at the same index.
    """

    ANY = "<any argument>"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.kwargs: list[dict[str, Any]] = []
        self._docker_installed = True
        self._answers: dict[tuple[str, ...], tuple[int, str, str, Effect | None]] = {}

    def on(self, *command: str, stdout: str = "", stderr: str = "", returncode: int = 0, effect: Effect | None = None) -> None:
        """Answer every call whose arguments start with ``command``.

        ``effect`` runs with the call's arguments and keyword arguments just before the
        answer, to observe what the real command would see (a mounted directory, say).
        """
        self._answers[command] = (returncode, stdout, stderr, effect)

    def without_docker(self) -> None:
        """Make every call fail as it does when the ``docker`` executable is not on ``PATH``."""
        self._docker_installed = False

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Route ``subprocess.run`` to this fake."""
        monkeypatch.setattr(subprocess, "run", self._run)

    @classmethod
    def _matches(cls, prefix: tuple[str, ...], args: list[str]) -> bool:
        return len(args) >= len(prefix) and all(expected in (cls.ANY, actual) for expected, actual in zip(prefix, args, strict=False))

    def _run(self, args: list[str], *, check: bool = False, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        args = list(args)
        self.calls.append(args)
        self.kwargs.append(kwargs)
        if not self._docker_installed:
            raise FileNotFoundError(2, "No such file or directory", args[0])
        matches = [prefix for prefix in self._answers if self._matches(prefix, args)]
        if not matches:
            raise AssertionError(f"FakeDockerCli has no answer for {args}")
        returncode, stdout, stderr, effect = self._answers[max(matches, key=len)]
        if effect is not None:
            effect(args, kwargs)
        if check and returncode != 0:
            raise subprocess.CalledProcessError(returncode, args, stdout, stderr)
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)
