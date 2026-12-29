"""The one Home Assistant version a run uses, in the container and in the test process alike."""

import importlib.metadata


def installed_version() -> str | None:
    """The version of the installed ``homeassistant`` package, or None, found without importing it."""
    try:
        return importlib.metadata.version("homeassistant")
    except importlib.metadata.PackageNotFoundError:
        return None


def resolve_ha_version(configured: str | None) -> str | None:
    """Return the version the container should run, or None for ``stable``.

    Args:
        configured: The ``ha_version`` pytest option, if set.

    Raises:
        ValueError: If ``configured`` differs from the installed package's version.
    """
    installed = installed_version()
    if configured and installed and configured != installed:
        raise ValueError(
            f"ha_version is {configured}, but the installed homeassistant package is {installed}. "
            "Integration and unit tests must run one version: change ha_version, or install the package at that version."
        )
    return configured or installed
