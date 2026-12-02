# Modified for the standalone JevDuo distribution.
"""JevDuo-specific exceptions shared across runtime subsystems."""

from __future__ import annotations


class JevDuoError(RuntimeError):
    """Base exception for the JevDuo runtime."""


class ConfigValidationError(JevDuoError):
    """Raised when a JevDuo configuration payload is invalid."""


class SessionNotFoundError(JevDuoError):
    """Raised when a websocket or runtime session cannot be resolved."""


class MCPRegistryError(JevDuoError):
    """Raised when MCP registry lookup or registration fails."""


class PromptBuildError(JevDuoError):
    """Raised when typed prompt construction fails."""


class ObservationProbeExecutionError(JevDuoError):
    """Raised when an internal observation probe fails to execute successfully."""
