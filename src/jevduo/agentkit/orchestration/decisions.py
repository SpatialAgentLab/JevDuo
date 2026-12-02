"""Shared, metered System One transport for routing and GUI decisions."""

from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace

import httpx

from jevduo.agentinfra.providers.token_usage import ModelUsageLedger
from jevduo.choice_model.protocol import HttpRequestSpec, RetryPolicy


ROUTER_POLICY = RetryPolicy(frozenset({429, 500, 502, 503, 504, 529}), 3, True)


class DecisionClient:
    def __init__(self, config, *, timeout=30, retry_policy=ROUTER_POLICY, reask_rounds=0):
        self.config, self.timeout = config, timeout
        self.retry_policy, self.reask_rounds = retry_policy, reask_rounds

    @classmethod
    def from_env(cls, *, model=None, timeout=30):
        injected = os.environ.get("JEVDUO_ROUTER_ENDPOINT")
        if injected:
            from jevduo.choice_model.chat import chat_endpoint

            config = json.loads(injected)
            return cls(
                SimpleNamespace(
                    model=config["model"],
                    endpoint=chat_endpoint(config["base_url"]),
                    api_key=os.environ[config["api_key_env"]],
                    backend="chat_completions",
                ),
                timeout=timeout,
            )
        from jevduo.choice_model import TypeSafeModel

        config = TypeSafeModel.from_env()
        if model:
            from jevduo.choice_model.backends.typesafe import resolve_model

            config.model = resolve_model(model, config.endpoint)
        return cls(config, timeout=timeout)

    async def ask(self, request, call_model, *, post_model=None, model_usage: ModelUsageLedger | None = None):
        backend = getattr(self.config, "backend", "typesafe")
        payload = {**request, "model": self.config.model}
        if backend == "chat_completions":
            from jevduo.choice_model.chat import INSTRUCTIONS, parse_answer, validate_questions

            questions = validate_questions(request)
            payload = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": INSTRUCTIONS},
                    {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
                ],
                "response_format": {"type": "json_object"},
                "stream": False,
            }

        async def post():
            call_id = (
                model_usage.start(self.config.model, backend=backend, attempt=attempt + 1)
                if model_usage
                else None
            )
            try:
                if post_model is None:
                    async with httpx.AsyncClient(
                        follow_redirects=False, trust_env=backend != "chat_completions"
                    ) as client:
                        response = await client.post(
                            self.config.endpoint,
                            headers={"Authorization": f"Bearer {self.config.api_key}"}
                            if self.config.api_key
                            else {},
                            json=payload,
                            timeout=self.timeout,
                        )
                else:
                    response = await post_model(
                        HttpRequestSpec(
                            self.config.endpoint,
                            {"Authorization": f"Bearer {self.config.api_key}"}
                            if self.config.api_key else {},
                            payload,
                            direct_api=False,
                        ),
                        timeout=self.timeout,
                        backend=backend,
                        attempt=attempt + 1,
                    )
                try:
                    result = response.json()
                except ValueError:
                    result = None
                if model_usage is not None:
                    model_usage.response(call_id, result, http_status=response.status_code)
                response.raise_for_status()
                if backend == "chat_completions":
                    return parse_answer(result, questions)
                if not isinstance(result, dict) or not isinstance(result.get("answers"), dict):
                    raise ValueError("invalid Jev response")
                return result
            except BaseException as error:
                if model_usage is not None:
                    model_usage.failure(call_id, error)
                raise

        policy = self.retry_policy
        for attempt in range(policy.max_attempts):
            try:
                return await call_model(self.config.model, post)
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in policy.statuses or attempt == policy.max_attempts - 1:
                    raise RuntimeError(f"Jev returned HTTP {error.response.status_code}") from None
                await asyncio.sleep(0.5 * 2**attempt)
            except httpx.TransportError:
                if not policy.retry_transport_errors or attempt == policy.max_attempts - 1:
                    raise RuntimeError("Jev transport stayed unavailable; no action dispatched") from None
                await asyncio.sleep(0.5 * 2**attempt)
            except (httpx.HTTPError, ValueError):
                raise RuntimeError("Jev returned no valid decision; no action dispatched") from None
        raise RuntimeError("Jev stayed unavailable")
