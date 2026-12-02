"""Protocol-neutral request, settings, usage and caller-owned retry contracts."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol


@dataclass(frozen=True)
class HttpRequestSpec:
    url: str
    headers: dict[str, str]
    body: dict[str, Any]
    direct_api: bool = True


@dataclass(frozen=True)
class ResolvedBackendSettings:
    """Resolved once at startup, without retaining plugin configuration."""

    backend: str
    model: str
    endpoint: str
    api_key: str = field(repr=False)
    timeout_seconds: float = 60
    max_tokens: int = 4096
    max_retries: int = 0
    reasoning_effort: str | None = None
    direct_api: bool = True
    extra: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True)
class NormalizedUsage:
    raw_usage: dict[str, Any] | None
    tokens: dict[str, Any]
    response_id: str | None = None
    response_model: str | None = None


@dataclass(frozen=True)
class RetryPolicy:
    """Constructed by the caller and injected into its executor, never a backend property."""

    statuses: frozenset[int]
    max_attempts: int
    retry_transport_errors: bool


class DecisionConfig(Protocol):
    """Structural configuration contract independent of plugin configuration models."""

    backend: str | None
    model: str | None
    base_url: str | None
    api_key_env: str
    max_tokens: int
    timeout_seconds: float
    max_retries: int
    reasoning_effort: str | None
    direct_api: bool


class DecisionBackend(Protocol):
    name: str

    def resolve_settings(
        self, config: DecisionConfig, *, api_entry: dict | None, credentials: dict[str, str]
    ) -> ResolvedBackendSettings: ...

    def build_request(
        self, request: dict[str, Any], settings: ResolvedBackendSettings
    ) -> HttpRequestSpec: ...

    def parse_response(
        self, body: dict[str, Any], questions: dict[str, Any]
    ) -> dict[str, Any]: ...

    def extract_usage(self, body: Any) -> NormalizedUsage: ...
