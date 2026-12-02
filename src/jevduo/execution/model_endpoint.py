"""Apply Chat endpoint overrides while preserving native decision backends."""

from __future__ import annotations

import json
from copy import deepcopy
from urllib.parse import urlsplit


def endpoint_role(endpoint: dict, name: str) -> dict:
    default = endpoint.get("default")
    if not isinstance(default, dict):
        raise ValueError("model_endpoint.default is required")
    roles = endpoint.get("roles", {})
    value = {**default, **roles.get(name, {})}
    url = urlsplit(value.get("base_url", ""))
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.query
        or url.fragment
        or url.username is not None
    ):
        raise ValueError(f"Invalid model endpoint for {name}")
    if not isinstance(value.get("route"), str) or not value["route"]:
        raise ValueError(f"model_endpoint route required for {name}")
    if not isinstance(value.get("api_key", ""), str):
        raise ValueError("model_endpoint api_key must be a string")
    return value


def apply_model_endpoint(config: dict, credentials: dict, endpoint: dict | None) -> tuple[dict, dict]:
    if not endpoint:
        return config, credentials
    config, credentials = deepcopy(config), dict(credentials)
    slow = endpoint_role(endpoint, "slow")
    config["model"] = {**config.get("model", {}), "base_url": slow["base_url"], "model": slow["route"]}
    credentials["JEVDUO_API_KEY"] = slow.get("api_key", "")
    from jevduo.subagents.registry import prepare_models

    config["harness"], credentials, _ = prepare_models(
        config["harness"],
        credentials=credentials,
        model_endpoint=endpoint,
    )
    # Router natively uses TypeSafe. A Slow Chat endpoint alone must not replace
    # that protocol; an explicit role binding still selects a Chat router.
    if "fast_router" in endpoint.get("roles", {}):
        router = endpoint_role(endpoint, "fast_router")
        credentials["JEVDUO_ROUTER_ENDPOINT"] = json.dumps(
            {"base_url": router["base_url"], "model": router["route"], "api_key_env": "JEVDUO_ROUTER_API_KEY"}
        )
        credentials["JEVDUO_ROUTER_API_KEY"] = router.get("api_key", "")
    return config, credentials
