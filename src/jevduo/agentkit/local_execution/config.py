# Modified for the standalone JevDuo distribution.
"""Transport-local configuration for the JevDuo websocket transport."""

from __future__ import annotations

from pydantic import BaseModel

from jevduo.core.enums import RuntimeMode


class LocalExecutionTransportConfig(BaseModel):
    """Execution-focused transport config shared by the websocket server/client.

    Fields:
        runtime_mode: Whether this transport executes locally or via remote websocket devices.
    """

    runtime_mode: RuntimeMode = RuntimeMode.LOCAL
