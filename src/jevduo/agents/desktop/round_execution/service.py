# Modified for the standalone JevDuo distribution.
"""Round-execution service composition for desktop tasks."""

from __future__ import annotations


from nexau.archs.main_sub.config import AgentConfig
from nexau.archs.session import SessionManager

from jevduo.agentinfra.runtime.protocol import AgentTransportCapabilities
from jevduo.agentinfra.tracing.log_writer import LLMTraceLogWriter
from jevduo.agentkernel.tools.surface import ToolSurfaceService
from jevduo.agentkernel.tracing.capture import TraceCaptureService
from jevduo.agents.desktop.observation import ObservationCoordinator
from jevduo.agents.desktop.session import JevDuoRoundCoordinator
from jevduo.core.config import JevDuoAppConfig
from jevduo.core.enums import ResultStatus, RuntimeMode
from jevduo.core.models import (
    CommandExecutionResultRecord,
    DesktopStateSnapshot,
    ObservationContext,
    RoundInput,
    StepLogRecord,
)
from jevduo.core.protocol import CommandRequestPayload, CommandResultPayload
from jevduo.platforms.desktop import DesktopPlatformRuntime
from jevduo.platforms.dispatch import PlatformCommandExecutor
from jevduo.runtime.artifacts.store import JevDuoArtifactStore
from jevduo.runtime.desktop import DesktopObservationService
from jevduo.runtime.mcp.device_executor import JevDuoDeviceCommandExecutor
from jevduo.agentkit.local_execution.contracts import ExternalToolDispatcher
from jevduo.agentkit.local_execution.transport import LocalExecutionTransport

from ..services.session_state import RoundStateStore
from .step_persistence import RoundStepPersister
from .verification import RoundEndVerificationCapture




class RoundExecutionService:
    """Run one round end-to-end and persist the focused step log."""

    def __init__(
        self,
        *,
        app_config: JevDuoAppConfig,
        agent_config: AgentConfig,
        artifact_store: JevDuoArtifactStore,
        round_coordinator: JevDuoRoundCoordinator,
        session_manager: SessionManager,
        execution_transport: LocalExecutionTransport,
        user_id: str,
        transport_capabilities: AgentTransportCapabilities | None = None,
        platform_runtime: DesktopPlatformRuntime | None = None,
    ) -> None:
        self.app_config = app_config
        self.agent_config = agent_config
        self.artifact_store = artifact_store
        self.round_coordinator = round_coordinator
        self.session_manager = session_manager
        self.execution_transport = execution_transport
        self.user_id = user_id
        self.transport_capabilities = transport_capabilities or AgentTransportCapabilities()
        self.platform_runtime = platform_runtime

        if platform_runtime is not None and platform_runtime.observation_service is not None:
            self.observation_service = platform_runtime.observation_service
        else:
            observation_coordinator = ObservationCoordinator.for_local(
                app_config=app_config,
                agent_config=agent_config,
                artifact_store=artifact_store,
            )
            self.observation_service = DesktopObservationService(coordinator=observation_coordinator)
        self.state_store = RoundStateStore(session_manager, user_id=user_id)
        self.tool_surface_service = ToolSurfaceService()
        if agent_config.llm_config is None:
            raise ValueError("Desktop round execution requires agent_config.llm_config")
        self.trace_capture_service = TraceCaptureService(agent_config.llm_config)
        self.llm_trace_writer = LLMTraceLogWriter(artifact_store.llm_trace_log_path)
        if app_config.websocket.runtime_mode != RuntimeMode.LOCAL:
            raise ValueError("Desktop execution supports LOCAL only")
        if platform_runtime is not None and platform_runtime.action_executor is not None:
            self.local_device_executor = PlatformCommandExecutor(platform_runtime)
        else:
            self.local_device_executor = JevDuoDeviceCommandExecutor()
        self.verification_capture = RoundEndVerificationCapture(
            desktop_policy=app_config.desktop,
            artifact_store=artifact_store,
            command_executor=self.local_device_executor,
        )
        self.step_persister = RoundStepPersister(
            artifact_store=artifact_store,
            state_store=self.state_store,
            round_coordinator=round_coordinator,
            session_manager=session_manager,
            user_id=user_id,
            llm_trace_writer=self.llm_trace_writer,
        )

    async def run_round(
        self,
        round_input: RoundInput,
        *,
        snapshot: DesktopStateSnapshot | None = None,
        observation_context: ObservationContext | None = None,
        remote_tool_dispatcher: ExternalToolDispatcher | None = None,
    ) -> StepLogRecord:
        """Reject the removed single-step entry; Desktop tasks use run_query."""

        raise ValueError("Desktop supports orchestration only; use run_query instead of run_round")

    async def capture_step_limit_verification(
        self,
        step_log: StepLogRecord,
        *,
        remote_tool_dispatcher: ExternalToolDispatcher | None = None,
    ) -> None:
        """Attach a final screenshot when a local task stops at max steps.

        The normal round-end hook only runs for model terminal decisions. Local
        max-step exits happen in the task runner after the last step is already
        persisted, so the facade calls this helper before rewriting
        ``steps.jsonl``.

        Args:
            step_log: Last persisted step log before the step limit was hit.
            remote_tool_dispatcher: Optional remote dispatcher used when the
                active desktop lives behind the websocket controller.
        """

        self.verification_capture.set_command_executor(self.local_device_executor)
        await self.verification_capture.capture_for_step_limit(
            step_log=step_log,
            runtime_mode=self.app_config.websocket.runtime_mode,
            remote_tool_dispatcher=remote_tool_dispatcher,
            previous_steps=self.round_coordinator.state.step_logs,
        )


    async def drain_background_tasks(self) -> None:
        """Retain the shared shutdown hook; no internal evaluator tasks are scheduled."""

        return None
