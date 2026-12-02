"""Create a standalone invocation without importing evaluation infrastructure."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from cua_contracts.protocol import atomic_write

from jevduo.execution.bindings import resolve_config_models
from jevduo.execution.configuration import public_profile
from jevduo.execution.model_endpoint import apply_model_endpoint


def create_request(
    directory: Path,
    *,
    endpoint: str,
    desktop_instance_id: str,
    query: str,
    config: dict | None = None,
    credentials: dict | None = None,
    cycles: int = 3,
    seconds: float = 300,
    agent_desktop_path: str | None = None,
    desktop_tool_version: dict | None = None,
    model_endpoint: dict | None = None,
) -> Path:
    """Bind one new session to an existing desktop; never reset or score it."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    if config is None:
        config = json.loads(Path(__file__).with_name("desktop_example.json").read_text())
    config = deepcopy(config)
    registry = config.get("models") or json.loads(Path(__file__).with_name("model_registry.json").read_text())
    names = {api.get("api_key_env") for api in registry["apis"].values()}
    names.add(config.get("model", {}).get("api_key_env"))
    private = {name: os.environ[name] for name in names if name and name in os.environ}
    private.update({"JEVDUO_API_KEY": os.environ.get("JEVDUO_API_KEY", ""), **(credentials or {})})
    model_key = config.get("model", {}).get("api_key_env")
    if model_key and private.get(model_key):
        private["JEVDUO_API_KEY"] = private[model_key]
    if config.get("model", {}).get("api_key"):
        private["JEVDUO_API_KEY"] = config["model"].pop("api_key")
    config, private = apply_model_endpoint(config, private, model_endpoint)
    config, private = resolve_config_models(config, private)
    profile = public_profile(config["harness"])
    budget = profile["actor_budget"]
    budget["cycles"] = min(budget["cycles"], cycles)
    budget["seconds"] = min(budget["seconds"], seconds)
    session = uuid4().hex
    request = {
        "protocol_version": 1,
        "invocation_id": uuid4().hex,
        "session_id": session,
        "task_round": 1,
        "mode": "new",
        "query": query,
        "config_path": str(directory / "config/harness.json"),
        "credentials_path": str(directory / "credentials.json"),
        "artifact_root": str(directory / "agent"),
        "progress_path": str(directory / "progress.json"),
        "remaining_budget": budget,
        "desktop": {
            "endpoint": endpoint,
            "http_protocol_version": "osworld-http-v1",
            "instance_id": desktop_instance_id,
            "agent_desktop_path": agent_desktop_path or profile["desktop_tool_path"],
        },
    }
    if desktop_tool_version is not None:
        request["desktop"]["tool_version"] = desktop_tool_version
    if model_endpoint is not None:
        request["protocol_version"] = "1.1"
        request["model_endpoint"] = deepcopy(model_endpoint)
    atomic_write(Path(request["config_path"]), config)
    atomic_write(Path(request["credentials_path"]), private)
    path = directory / "request.json"
    atomic_write(path, request, kind="request")
    return path
