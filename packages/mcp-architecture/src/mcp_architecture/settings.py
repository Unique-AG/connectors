"""The settings an MCP reads from its environment, which may hold its secrets."""

import importlib
import sys
from collections.abc import Iterator
from typing import cast

from pydantic_settings import BaseSettings


def settings_showing_input_in_errors(package: str) -> list[str]:
    """Each settings class of `package` whose validation error would print the value it was given,
    such as an API key from the environment. `mcp_configs.shared_config` hides it.

    `main` builds every settings class the MCP has, so importing it loads them all.
    """
    importlib.import_module(f"{package}.main")
    return sorted(
        f"{settings.__module__}.{settings.__qualname__}"
        for settings in _subclasses(BaseSettings)
        if settings.__module__.partition(".")[0] == package
        and not settings.model_config.get("hide_input_in_errors")
    )


def package_settings(package: str) -> list[type[BaseSettings]]:
    """The settings classes `package` reads from its environment: its own, the ones they extend and
    the shared ones its modules import, such as `mcp_configs.ZitadelSettings`. A shared class no
    module of `package` imports is loaded with `mcp_configs` but never read."""
    importlib.import_module(f"{package}.main")
    own = [
        settings
        for settings in _subclasses(BaseSettings)
        if settings.__module__.partition(".")[0] == package
    ]
    imported = {
        value
        for name, module in list(sys.modules.items())
        if name.partition(".")[0] == package
        for value in cast(dict[str, object], vars(module)).values()
        if isinstance(value, type) and issubclass(value, BaseSettings)
    }
    bases = {
        base for settings in own for base in settings.__mro__ if issubclass(base, BaseSettings)
    }
    return sorted(
        {*own, *imported, *bases} - {BaseSettings},
        key=lambda settings: (settings.__module__, settings.__qualname__),
    )


def _subclasses(cls: type[BaseSettings]) -> Iterator[type[BaseSettings]]:
    for subclass in cls.__subclasses__():
        yield subclass
        yield from _subclasses(subclass)
