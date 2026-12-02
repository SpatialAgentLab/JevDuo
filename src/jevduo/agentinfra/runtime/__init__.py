# Modified for the standalone JevDuo distribution.
"""Shared runtime scaffolding for internal JevDuo agents.

Exports are lazy so CLI parser construction can import lightweight adapter
contracts without requiring NexAU-backed application classes.
"""

from __future__ import annotations

from importlib import import_module

_EXPORT_MODULES = {
    "AgentApplicationBase": 'jevduo.agentinfra.runtime.application',
    "AgentArtifactStoreBase": 'jevduo.agentinfra.runtime.artifacts',
    "AgentCliAdapterBase": 'jevduo.agentinfra.runtime.cli',
    "AgentKind": 'jevduo.agentinfra.runtime.protocol',
    "AgentRunRequest": 'jevduo.agentinfra.runtime.protocol',
    "AgentRunResult": 'jevduo.agentinfra.runtime.protocol',
    "AgentRunnerBase": 'jevduo.agentinfra.runtime.runner',
    "AgentRuntimeContext": 'jevduo.agentinfra.runtime.context',
    "AgentRuntimeDescriptor": 'jevduo.agentinfra.runtime.protocol',
    "AgentServerBase": 'jevduo.agentinfra.runtime.server',
    "AgentStepEvent": 'jevduo.agentinfra.runtime.protocol',
    "AgentTerminalEvent": 'jevduo.agentinfra.runtime.protocol',
    "AgentTransportCapabilities": 'jevduo.agentinfra.runtime.protocol',
    "ArtifactStoreFactory": 'jevduo.agentinfra.runtime.artifacts',
    "BrowserArtifactStoreBase": 'jevduo.agentinfra.runtime.artifacts',
    "BrowserStateProvider": 'jevduo.agentinfra.runtime.contracts',
    "BrowserStepEvent": 'jevduo.agentinfra.runtime.protocol',
    "DesktopRunRequest": 'jevduo.agentinfra.runtime.protocol',
    "DesktopRunResult": 'jevduo.agentinfra.runtime.protocol',
    "DesktopStepEvent": 'jevduo.agentinfra.runtime.protocol',
    "SessionScopedAgentFacade": 'jevduo.agentinfra.runtime.facade',
    "StepCallbackSet": 'jevduo.agentinfra.runtime.runner',
    "WebRunRequest": 'jevduo.agentinfra.runtime.protocol',
    "WebRunResult": 'jevduo.agentinfra.runtime.protocol',
    "WebStepEvent": 'jevduo.agentinfra.runtime.protocol',
}


def __getattr__(name: str) -> object:
    """Resolve compatibility exports without eager runtime imports."""

    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(name)
    return getattr(import_module(module_name), name)


__all__ = sorted(_EXPORT_MODULES)
