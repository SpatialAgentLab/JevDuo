"""Metered Chat Completions execution with its original caller-specific retry policy."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx

from .backends.chat_completions import INSTRUCTIONS, chat_endpoint, parse_answer
from .decision_schema import validate_questions
from .protocol import DecisionConfig, ResolvedBackendSettings, RetryPolicy
from .registry import get_backend

# Retain the public structural configuration name without owning plugin settings.
ChatDecisionConfig = DecisionConfig

__all__ = [
    "INSTRUCTIONS", "ChatDecisionConfig", "ChatDecisionModel", "ChatDecisionSettings",
    "chat_endpoint", "chat_policy", "parse_answer", "validate_questions",
]


def chat_policy(max_retries: int) -> RetryPolicy:
    # gui_jev Chat retries these statuses, but never transport errors.
    return RetryPolicy(frozenset({429, 503, 529}), max_retries + 1, False)


@dataclass(frozen=True)
class ChatDecisionSettings:
    config: ChatDecisionConfig
    endpoint: str
    api_key: str = field(repr=False)

    @classmethod
    def from_env(cls, config: ChatDecisionConfig):
        settings = get_backend("chat_completions").resolve_settings(config, api_entry=None, credentials={})
        return cls(config, settings.endpoint, settings.api_key)

    def resolved(self) -> ResolvedBackendSettings:
        config = self.config
        return ResolvedBackendSettings(
            backend="chat_completions",
            model=config.model,
            endpoint=self.endpoint,
            api_key=self.api_key,
            timeout_seconds=config.timeout_seconds,
            max_tokens=config.max_tokens,
            max_retries=config.max_retries,
            reasoning_effort=config.reasoning_effort,
            direct_api=config.direct_api,
        )


class ChatDecisionModel:
    def __init__(
        self, bridge, settings: ChatDecisionSettings, *, retry_policy: RetryPolicy | None = None,
        reask_rounds: int = 0,
    ):
        self.bridge, self.settings = bridge, settings
        self.retry_policy = retry_policy
        self.reask_rounds = reask_rounds

    def ask(self, request):
        questions = validate_questions(request)
        config = self.settings.config
        backend = get_backend("chat_completions")
        settings = self.settings.resolved()
        spec = backend.build_request(request, settings)
        policy = self.retry_policy
        if policy is None:
            policy = chat_policy(config.max_retries)

        async def ask():
            async def post():
                response = await self.bridge.post_model(
                    spec,
                    timeout=config.timeout_seconds,
                    backend="chat_completions",
                    attempt=attempt + 1,
                )
                response.raise_for_status()
                return backend.parse_response(response.json(), questions)

            for attempt in range(policy.max_attempts):
                try:
                    return await self.bridge.runtime.call_model(config.model, post)
                except httpx.HTTPStatusError as error:
                    status = error.response.status_code
                    if status not in policy.statuses or attempt == policy.max_attempts - 1:
                        raise RuntimeError(
                            f"Chat selection returned HTTP {status}; no action dispatched"
                        ) from None
                    await asyncio.sleep(0.5 * 2**attempt)
                except httpx.TransportError:
                    if not policy.retry_transport_errors or attempt == policy.max_attempts - 1:
                        raise RuntimeError(
                            "Chat selection returned no valid Jev answer; no action dispatched"
                        ) from None
                    await asyncio.sleep(0.5 * 2**attempt)
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    raise RuntimeError(
                        "Chat selection returned no valid Jev answer; no action dispatched"
                    ) from None
            raise RuntimeError("Chat selection stayed unavailable")

        return self.bridge.call(ask)
