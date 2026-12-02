# Modified for the standalone JevDuo distribution.
"""AgentKit spec for the bundled desktop agent."""

from __future__ import annotations

import sys

from jevduo.agentinfra.runtime.protocol import DesktopRunRequest
from jevduo.agentkit.builtin_common import tool_specs_from_mcp_server_prefix
from jevduo.agentkit.spec import (
    AgentCliSpec,
    AgentPresentationSpec,
    AgentRemoteSpec,
    AgentRuntimeSpec,
    AgentSpec,
    ObservationSpec,
    PromptSpec,
)
from jevduo.core.config import DesktopPolicyConfig
from jevduo.core.protocol import DesktopTaskRequestPayload
from jevduo_protocol.capabilities import Capability, PlatformKind

_DESKTOP_MCP_REGISTRATION_HOOK = 'jevduo.runtime.mcp.builtin_servers:ensure_builtin_mcp_servers_registered'
_DESKTOP_REMOTE_CAPABILITIES = frozenset(
    {Capability.DESKTOP_INPUT, Capability.DESKTOP_SCREENSHOT, Capability.DESKTOP_WINDOW}
)


def desktop_agent_spec() -> AgentSpec:
    """Return the bundled desktop AgentKit spec.

    Returns:
        AgentKit spec that wires desktop CLI, runtime, presentation, and remote
        runner metadata.
    """
    return AgentSpec(
        runtime=_desktop_runtime_spec(),
        cli=AgentCliSpec(agent_name="desktop", help="Use jevduo run --request --result"),
        remote=AgentRemoteSpec(),
        prompt=PromptSpec(
            system_template="jevduo/agents/desktop/prompt/templates/computer_using_agent_system.j2",
            observation_template="jevduo/agents/desktop/prompt/templates/computer_using_agent_observation_user.j2",
        ),
        observation=ObservationSpec(default_probe_names=("desktop_screenshot", "desktop_a11y")),
        presentation=AgentPresentationSpec(renderer_cls='jevduo.app.terminal_renderer:JevDuoTerminalRenderer'),
        settings_model=DesktopPolicyConfig,
        request_model=DesktopRunRequest,
        task_payload_model=DesktopTaskRequestPayload,
        application_cls='jevduo.agents.desktop.application:DesktopApplication',
        facade_cls='jevduo.agents.desktop.facade:JevDuoAgentFacade',
        server_cls='jevduo.agents.desktop.server:JevDuoWebSocketServer',
        runner_cls=None,
        artifact_store_cls='jevduo.runtime.artifacts.store:JevDuoArtifactStore',
        tools=tool_specs_from_mcp_server_prefix("DesktopNative", registration_hook=_DESKTOP_MCP_REGISTRATION_HOOK),
    )


def _desktop_runtime_spec() -> AgentRuntimeSpec:
    """Return runtime metadata advertised to AgentKit."""

    return AgentRuntimeSpec(
        kind="desktop",
        display_name="JevDuo Desktop",
        platform={"darwin": PlatformKind.MACOS, "win32": PlatformKind.WINDOWS}.get(sys.platform, PlatformKind.LINUX),
        capabilities=_DESKTOP_REMOTE_CAPABILITIES,
    )
