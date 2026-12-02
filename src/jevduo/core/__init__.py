# Modified for the standalone JevDuo distribution.
"""Public names resolved on demand to keep package imports lightweight."""

from importlib import import_module

_EXPORTS = {
    "CommandRequestPayload": ("jevduo.core.protocol", "CommandRequestPayload"),
    "CommandResultPayload": ("jevduo.core.protocol", "CommandResultPayload"),
    "CommandExecutionResultRecord": ("jevduo.core.models", "CommandExecutionResultRecord"),
    "CommandRequestRecord": ("jevduo.core.models", "CommandRequestRecord"),
    "CoordinatePolicyConfig": ("jevduo.core.config", "CoordinatePolicyConfig"),
    "DesktopTaskRequestPayload": ("jevduo.core.protocol", "DesktopTaskRequestPayload"),
    "DesktopStateSnapshot": ("jevduo.core.models", "DesktopStateSnapshot"),
    "DesktopPolicyConfig": ("jevduo.core.config", "DesktopPolicyConfig"),
    "EvaluationConfig": ("jevduo.core.config", "EvaluationConfig"),
    "ErrorPayload": ("jevduo.core.protocol", "ErrorPayload"),
    "EvaluationLogRecord": ("jevduo.core.models", "EvaluationLogRecord"),
    "EvaluationOutputConfig": ("jevduo.core.config", "EvaluationOutputConfig"),
    "ExecutionConfig": ("jevduo.core.config", "ExecutionConfig"),
    "HeartbeatPayload": ("jevduo.core.protocol", "HeartbeatPayload"),
    "LLMTraceRecord": ("jevduo.core.models", "LLMTraceRecord"),
    "JevDuoAppConfig": ("jevduo.core.config", "JevDuoAppConfig"),
    "JevDuoWebSocketEnvelope": ("jevduo.core.protocol", "JevDuoWebSocketEnvelope"),
    "ObservationArtifact": ("jevduo.core.models", "ObservationArtifact"),
    "ObservationConfig": ("jevduo.core.config", "ObservationConfig"),
    "ObservationContext": ("jevduo.core.models", "ObservationContext"),
    "ProbeChainConfig": ("jevduo.core.config", "ProbeChainConfig"),
    "ProbeToolCallConfig": ("jevduo.core.config", "ProbeToolCallConfig"),
    "PromptPolicyConfig": ("jevduo.core.config", "PromptPolicyConfig"),
    "RoundInput": ("jevduo.core.models", "RoundInput"),
    "RoundState": ("jevduo.core.models", "RoundState"),
    "StepLogRecord": ("jevduo.core.models", "StepLogRecord"),
    "TaskAcceptedPayload": ("jevduo.core.protocol", "TaskAcceptedPayload"),
    "TaskFinishedPayload": ("jevduo.core.protocol", "TaskFinishedPayload"),
    "ToolExecutionRecord": ("jevduo.core.models", "ToolExecutionRecord"),
    "ToolResultArtifact": ("jevduo.core.models", "ToolResultArtifact"),
    "WebTaskRequestPayload": ("jevduo.core.protocol", "WebTaskRequestPayload"),
    "WebSocketServerConfig": ("jevduo.core.config", "WebSocketServerConfig"),
    "WindowState": ("jevduo.core.models", "WindowState"),
    "parse_task_request_payload": ("jevduo.core.protocol", "parse_task_request_payload"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> object:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module, attribute = target
    value = getattr(import_module(module), attribute)
    globals()[name] = value
    return value
