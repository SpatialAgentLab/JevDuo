# Modified for the standalone JevDuo distribution.
"""Public terminal renderer package entrypoint with lazy renderer exports."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .desktop import JevDuoTerminalRenderer

_LAZY_RENDERERS: dict[str, tuple[str, str]] = {
    "JevDuoTerminalRenderer": ('jevduo.app.terminal_renderer.desktop', "JevDuoTerminalRenderer"),
}

__all__ = [
    "JevDuoTerminalRenderer",
]


def __getattr__(name: str) -> object:
    """Load terminal renderer classes only when callers request them.

    Args:
        name: Public renderer class name.

    Returns:
        Renderer class exported by this package.

    Raises:
        AttributeError: If ``name`` is not a known renderer export.
    """

    try:
        module_name, attr_name = _LAZY_RENDERERS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
