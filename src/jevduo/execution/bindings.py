"""Harness model aliases and credential bindings; independent of Infra settings."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path


def select_model(config: dict, name: str | None) -> tuple[str, dict]:
    models = config["models"]
    key = name or models.get("default")
    apis = models["apis"]
    if key not in apis:
        raise ValueError(f"未知模型 {key!r}；可选: {', '.join(apis)}")
    return key, dict(apis[key])


def _key(api: dict, environ=None) -> str:
    name = api.get("api_key_env") or ""
    env = os.environ if environ is None else environ
    value = env.get(name, "") if name else ""
    if name and not value:
        raise ValueError(f"环境变量 {name} 为空（模型 {api.get('model')} 需要 key）")
    return value


def _credential_env_names(value: object) -> set[str]:
    """Read explicit model credential references from prepared plugin settings."""
    if isinstance(value, dict):
        name = value.get("api_key_env")
        names = {name} if isinstance(name, str) else set()
        for nested in value.values():
            names.update(_credential_env_names(nested))
        return names
    if isinstance(value, list):
        return {name for nested in value for name in _credential_env_names(nested)}
    return set()


def resolve_gui_decision(config: dict, harness: dict, *, environ=None) -> tuple[dict, dict]:
    """Resolve an independent selector alias without putting its key in app YAML."""
    from jevduo.subagents.registry import plugin_configs, prepare_models

    original = dict(environ or {})
    harness, resolved, roles = prepare_models(
        harness,
        registry=config["models"],
        credentials=original,
    )
    required = {
        name
        for plugin, settings in plugin_configs(harness)
        if plugin.name in roles
        for name in _credential_env_names(plugin.config_model.model_validate(settings).model_dump())
    }
    return harness, {
        key: value
        for key, value in resolved.items()
        if key in required or key not in original or value != original[key]
    }


def resolve_config_models(config: dict, credentials: dict) -> tuple[dict, dict]:
    """Resolve standalone model aliases without depending on Infra's registry."""
    config, credentials = deepcopy(config), dict(credentials)
    registry = config.get("models")
    if registry is None:
        registry = json.loads(Path(__file__).with_name("model_registry.json").read_text())
    model = config.get("model") or {}
    if not model.get("base_url"):
        alias, api = select_model({"models": registry}, model.get("name"))
        credentials["JEVDUO_API_KEY"] = credentials.get("JEVDUO_API_KEY") or _key(api, credentials)
        config["model"] = {**api, "name": alias}
    from jevduo.subagents.registry import prepare_models

    config["harness"], credentials, _ = prepare_models(
        config["harness"],
        registry=registry,
        credentials=credentials,
    )
    return config, credentials
