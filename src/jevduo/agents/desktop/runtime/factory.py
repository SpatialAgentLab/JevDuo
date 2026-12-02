# Modified for the standalone JevDuo distribution.
"""Factory for desktop shared-runtime composition."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import TYPE_CHECKING

from jevduo.agentkit.runtime import (
    AgentRoundRuntime,
    AgentRuntimeCounterState,
    AgentSessionRuntime,
    AgentStepRuntime,
)
from jevduo.agents.desktop.session import JevDuoRoundCoordinator
from jevduo.core.models import StepLogRecord
from jevduo.core.enums import RuntimeMode
from jevduo.subagents.registry import SubagentRegistry
from jevduo.runtime.artifacts.store import JevDuoArtifactStore

from .contracts import DesktopRuntimeOptions

if TYPE_CHECKING:
    from jevduo.agents.desktop.round_execution.service import RoundExecutionService


@dataclass(slots=True)
class DesktopRuntimeFactory:
    """Build shared runtime instances from desktop facade/service components.

    Attributes:
        artifact_store: Artifact writer used by desktop step persistence.
        round_coordinator: Desktop queue/state facade for the active session.
        round_execution_service: Service bundle that owns existing adapters.
    """

    artifact_store: JevDuoArtifactStore
    round_coordinator: JevDuoRoundCoordinator
    round_execution_service: RoundExecutionService
    subagents: SubagentRegistry = field(default_factory=SubagentRegistry)

    def build_round_runtime(
        self,
        *,
        options: DesktopRuntimeOptions,
    ) -> AgentRoundRuntime[object, object, StepLogRecord]:
        """Build a complete shared round runtime for one desktop query.

        Args:
            options: Local/remote runtime strategies for this invocation.

        Returns:
            Shared round runtime wired to desktop observation, model,
            persistence, evaluation, and terminal-projection adapters.
        """

        from .orchestration import DesktopOrchestrationPorts, OrchestrationStateStore

        service = self.round_execution_service
        if service.app_config.websocket.runtime_mode != RuntimeMode.LOCAL:
            raise ValueError("Orchestration currently supports the local Python/OSWorld entry only")
        if service.app_config.evaluation.enabled:
            raise ValueError(
                "Orchestration currently requires evaluation.enabled=false; external scoring is independent"
            )
        if options.snapshot is not None or options.observation_context is not None:
            raise ValueError("Orchestration requires a live observation provider")
        if any(step.orchestration is None for step in self.round_coordinator.state.step_logs):
            raise ValueError("Legacy Desktop sessions cannot be resumed; use a new orchestration session")
        self.subagents.register_configured(service.app_config.orchestration, service.app_config.desktop)
        ports = DesktopOrchestrationPorts(
            service,
            self.artifact_store,
            self.round_coordinator,
            options,
            self.subagents,
        )
        counters = AgentRuntimeCounterState(session_id=self.round_coordinator.state.session_id)
        return AgentRoundRuntime(
            session_runtime=AgentSessionRuntime(
                counters=counters,
                state_store=OrchestrationStateStore(
                    counters,
                    self.round_coordinator,
                    service.state_store,
                    self.artifact_store,
                ),
            ),
            step_runtime=AgentStepRuntime(step_executor=ports, persistence=ports),
            terminal_projection=ports,
        )


__all__ = ["DesktopRuntimeFactory"]
