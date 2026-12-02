# Modified for the standalone JevDuo distribution.
"""MCP runtime adapters for JevDuo."""

from __future__ import annotations

from .builtin_servers import ensure_builtin_mcp_servers_registered
from .registry import MCPFactoryContext, JevDuoMCPRegistry, RegisteredMCPServer
from .shared_bridge_plugin import register as _register_shared_bridge

_register_shared_bridge()

__all__ = [
    "MCPFactoryContext",
    "JevDuoMCPRegistry",
    "RegisteredMCPServer",
    "ensure_builtin_mcp_servers_registered",
]
