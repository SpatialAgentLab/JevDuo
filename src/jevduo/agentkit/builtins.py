"""Built-in AgentKit spec aggregation."""

from __future__ import annotations

from jevduo.agents.desktop.agentkit import desktop_agent_spec

from .spec import AgentSpec


def builtin_agent_specs() -> tuple[AgentSpec, ...]:
    """Return the bundled AgentKit specs.

    Returns:
        The Desktop spec supported by this Harness.
    """

    return (desktop_agent_spec(),)
