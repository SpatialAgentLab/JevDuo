"""JevDuo Desktop Harness public Python API."""

from importlib import import_module

__version__ = "0.3.0.dev0"
_EXPORTS = {
    "execute": "jevduo.execution.api",
    "run_request": "jevduo.execution.api",
    "create_request": "jevduo.execution.requests",
    "public_profile": "jevduo.execution.configuration",
    "require_orchestration": "jevduo.execution.configuration",
    "resolve_gui_decision": "jevduo.execution.bindings",
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(name)
    value = getattr(import_module(_EXPORTS[name]), name)
    globals()[name] = value
    return value
