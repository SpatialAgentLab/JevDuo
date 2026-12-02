"""TypeSafe-compatible decisions client, separate from loop policy."""

import http.client
import ipaddress
import os
import time
from typing import Any
from urllib.parse import urlsplit

from jevduo.agentinfra.providers.token_usage import normalize_usage
from jevduo.choice_model.http import HttpStatusError, post_json
from jevduo.choice_model.protocol import (
    DecisionConfig,
    HttpRequestSpec,
    NormalizedUsage,
    ResolvedBackendSettings,
)


def model_endpoint(value, *, setting="TYPESAFE_BASE_URL", allow_http=False):
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        loopback = host == "localhost"
        try:
            loopback = loopback or ipaddress.ip_address(host).is_loopback
        except ValueError:
            pass
        if (
            not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or parsed.scheme not in ("https", "http")
            or (parsed.scheme == "http" and not loopback and not allow_http)
            or (port is not None and not 0 < port <= 65535)
        ):
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError(
            f"{setting} must use HTTPS, or explicitly enabled HTTP, without credentials"
        ) from None
    return value


def resolve_model(model, endpoint):
    host = urlsplit(endpoint).hostname
    return f"~typesafe/{model}" if "/" not in model and host == "openrouter.ai" else model


def post_model_json(endpoint, api_key, request, *, sleep=time.sleep):
    for attempt in range(3):
        try:
            return post_json(endpoint, request, headers={"Authorization": f"Bearer {api_key}"})
        except HttpStatusError as error:
            if error.status in (429, 503, 529) and attempt < 2:
                sleep(0.5 * 2**attempt)
                continue
            raise RuntimeError(
                f"the model returned HTTP {error.status}; no action dispatched for this decision"
            ) from None
        except (ValueError, UnicodeError):
            raise RuntimeError(
                "the model returned an invalid response; no action dispatched for this decision"
            ) from None
        except (OSError, http.client.HTTPException):
            raise RuntimeError(
                "the model could not be reached; no action dispatched for this decision"
            ) from None
    raise RuntimeError("the model stayed unavailable")


class TypeSafeModel:
    def __init__(
        self,
        api_key,
        *,
        endpoint="https://api.typesafe.ai/v1/systemone",
        model="jev-latest",
        sleep=time.sleep,
        allow_http=False,
    ):
        if not api_key:
            raise ValueError("TYPESAFE_API_KEY unset")
        self.endpoint = model_endpoint(endpoint, allow_http=allow_http)
        self.api_key = api_key
        self.model = resolve_model(model, self.endpoint)
        self.sleep = sleep

    @classmethod
    def from_env(cls):
        return cls(
            os.environ.get("TYPESAFE_API_KEY"),
            endpoint=os.environ.get("TYPESAFE_BASE_URL", "https://api.typesafe.ai/v1/systemone"),
            model=os.environ.get("TYPESAFE_MODEL", "jev-latest"),
            allow_http=os.environ.get("TYPESAFE_ALLOW_HTTP") == "1",
        )

    def ask(self, request):
        result = post_model_json(
            self.endpoint, self.api_key, {**request, "model": self.model}, sleep=self.sleep
        )
        return TypeSafeBackend().parse_response(result, {})


class TypeSafeBackend:
    name = "typesafe"

    def resolve_settings(
        self, config: DecisionConfig, *, api_entry: dict | None = None, credentials: dict[str, str]
    ) -> ResolvedBackendSettings:
        if api_entry is not None:
            raise NotImplementedError("api_entry inheritance lands in Phase 2")
        key = credentials.get("TYPESAFE_API_KEY", os.environ.get("TYPESAFE_API_KEY"))
        if not key:
            raise ValueError("TYPESAFE_API_KEY unset")
        endpoint = model_endpoint(
            os.environ.get("TYPESAFE_BASE_URL", "https://api.typesafe.ai/v1/systemone"),
            allow_http=os.environ.get("TYPESAFE_ALLOW_HTTP") == "1",
        )
        return ResolvedBackendSettings(
            backend=self.name,
            model=resolve_model(os.environ.get("TYPESAFE_MODEL", "jev-latest"), endpoint),
            endpoint=endpoint,
            api_key=key,
            timeout_seconds=config.timeout_seconds,
            max_tokens=config.max_tokens,
            max_retries=config.max_retries,
            reasoning_effort=config.reasoning_effort,
            direct_api=config.direct_api,
        )

    def build_request(self, request: dict[str, Any], settings: ResolvedBackendSettings) -> HttpRequestSpec:
        return HttpRequestSpec(
            settings.endpoint,
            {"Authorization": f"Bearer {settings.api_key}"} if settings.api_key else {},
            {**request, "model": settings.model},
            direct_api=settings.direct_api,
        )

    def parse_response(self, body: dict[str, Any], questions: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict) or not isinstance(body.get("answers"), dict):
            raise RuntimeError(
                "the model returned an invalid response; no action dispatched for this decision"
            )
        return body

    def extract_usage(self, body: Any) -> NormalizedUsage:
        raw = body.get("usage") if isinstance(body, dict) else None
        return NormalizedUsage(
            raw_usage=raw,
            tokens=normalize_usage(raw),
            response_id=body.get("id") if isinstance(body, dict) else None,
            response_model=body.get("model") if isinstance(body, dict) else None,
        )
