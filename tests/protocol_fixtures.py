"""Public snapshot fixtures for worker recovery tests."""

import json
from pathlib import Path

from cua_contracts.protocol import SCHEMA_ROOT, atomic_write, read


def write_progress(directory: Path, *, steps: int = 2, model_calls: int = 3, tool_calls: int = 1):
    request_path = directory / "agent_request.json"
    if request_path.exists():
        request = read(request_path, "request")
    else:
        request = json.loads((SCHEMA_ROOT / "golden/request.json").read_text())
        request["invocation_id"] = directory.name
        request["progress_path"] = str(directory / "agent_progress.json")
        atomic_write(request_path, request, kind="request")
    identity = {
        key: request[key] for key in ("protocol_version", "invocation_id", "session_id", "task_round")
    }
    atomic_write(
        directory / "agent_progress.json",
        {
            **identity,
            "sequence": 1,
            "heartbeat_at": 1,
            "step_count": steps,
            "usage": {"model_calls": model_calls, "tool_calls": tool_calls, "cleanup_tool_calls": 0},
        },
        kind="progress",
    )


def limits(harness):
    return dict(harness["actor_budget"])


def write_request(
    directory,
    *,
    model,
    harness,
    query,
    session_id,
    log_dir,
    endpoint,
    desktop_instance_id,
    budget,
    credentials,
    task_round=1,
    desktop_tool_version=None,
):
    from uuid import uuid4

    config_path = directory / "config/harness.json"
    atomic_write(
        config_path, {"model": {k: v for k, v in model.items() if k != "api_key"}, "harness": harness}
    )
    private = directory / "credentials.json"
    atomic_write(private, {"JEVDUO_API_KEY": str(model.get("api_key", "")), **credentials})
    request = {
        "protocol_version": 1,
        "invocation_id": uuid4().hex,
        "session_id": session_id,
        "task_round": task_round,
        "mode": "new",
        "query": query,
        "config_path": str(config_path),
        "credentials_path": str(private),
        "artifact_root": str(log_dir),
        "progress_path": str(directory / "agent_progress.json"),
        "remaining_budget": budget,
        "desktop": {
            "endpoint": endpoint,
            "http_protocol_version": "osworld-http-v1",
            "instance_id": desktop_instance_id,
            "agent_desktop_path": harness.get(
                "desktop_tool_path", "/opt/jev/agent-desktop/bin/agent-desktop"
            ),
        },
    }
    if desktop_tool_version is not None:
        request["desktop"]["tool_version"] = desktop_tool_version
    path = directory / "agent_request.json"
    atomic_write(path, request, kind="request")
    return path
