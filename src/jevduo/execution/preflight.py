"""JevDuo configuration and release validation, outside benchmark code."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from cua_contracts.protocol import atomic_write

from jevduo.execution.bindings import _key, resolve_gui_decision, select_model
from jevduo.execution.configuration import public_profile, require_orchestration
from jevduo.subagents.registry import desktop_tools, prepare_models


def prepare(config: dict, *, bind_runtime: bool = False) -> dict:
    require_orchestration(config["harness"])
    harness, credentials = resolve_gui_decision(config, config["harness"])
    harness.update(public_profile(harness))
    result = {"harness": harness, "credentials": credentials}
    if bind_runtime:
        from jevduo.execution.runtime_binding import bind

        runtime = bind(config)
        # Runtime validation belongs to this Harness and runs in its interpreter.
        runtime["actor_command"] = [
            runtime["actor_python"],
            "-m",
            "jevduo",
            "run",
            "--request",
            "{request}",
            "--result",
            "{result}",
        ]
        runtime["preflight_command"] = [
            runtime["actor_python"],
            "-m",
            "jevduo",
            "preflight",
            "--verify-runtime",
            "{runtime}",
        ]
        environment = {}
        if runtime["mode"] == "dev":
            environment["PYTHONPATH"] = str(Path(runtime["harness_source"]) / "src")
        runtime["environment"] = environment
        result["runtime"] = runtime
    return result


def run(args) -> int:
    if args.verify_runtime:
        import importlib

        from jevduo.execution.runtime_binding import verify_bound

        importlib.import_module("jevduo")
        importlib.import_module("nexau")
        verify_bound(json.loads(args.verify_runtime.read_text()))
        return 0
    if args.config is None or args.output is None:
        raise ValueError("preflight requires --config and --output")
    result = prepare(json.loads(args.config.read_text()), bind_runtime=args.bind_runtime)
    if getattr(args, "export_actor", None):
        result = export_actor(json.loads(args.config.read_text()), args.export_actor)
    atomic_write(args.output, result)
    return 0


def export_actor(config: dict, directory: Path) -> dict:
    """Emit the opaque public actor spec, without importing a benchmark or runner."""
    import cua_contracts

    directory = directory.absolute()
    directory.mkdir(parents=True, exist_ok=True)
    prepared = prepare(config)
    harness = prepared["harness"]
    alias, api = select_model(config, config.get("selection", {}).get("model"))
    credentials = {**prepared["credentials"], "JEVDUO_API_KEY": _key(api)}
    model = {key: value for key, value in api.items() if key not in {"api_key", "api_key_env"}}
    model["name"] = alias
    root = Path(config.get("runtime", {}).get("harness_source", Path(__file__).resolve().parents[3]))
    python = Path(config.get("runtime", {}).get("actor_python", sys.executable)).absolute()
    mode = config.get("runtime", {}).get("mode", "dev")
    if mode == "release":
        from jevduo.execution.runtime_binding import NEXAU_REVISION, _bind_actor_wheel, packages

        inventory = packages(python, ["jevduo", "nexau", "cua-contracts"])
        if any(item["editable"] for item in inventory.values()):
            raise ValueError("Release actor dependencies cannot be editable")
        if inventory["nexau"]["vcs_commit"] != NEXAU_REVISION:
            raise ValueError("Unsupported NexAU revision")
        manifest = json.loads(Path(config["runtime"]["actor_manifest"]).read_text())
        if manifest.get("dirty", True) or not manifest.get("tag") or not manifest.get("commit"):
            raise ValueError("Release JevDuo requires a clean tagged actor manifest")
        _bind_actor_wheel(manifest, inventory["jevduo"])
    environment = {"PYTHONPATH": str(root / "src")} if mode == "dev" else {}
    # Bind the complete installed environment and the source roots actually used.
    paths = [str(python), str(Path(cua_contracts.__file__).parent)]
    env_root = python.parent.parent
    if (env_root / "pyvenv.cfg").exists():
        paths.extend([str(env_root / "pyvenv.cfg"), str(env_root / "lib")])
    if mode == "dev":
        paths.append(str(root / "src"))
    manifest_path = directory / "actor-runtime.json"
    atomic_write(manifest_path, {"name": "jevduo", "paths": paths, "mode": mode})
    credentials_path = directory / "credentials.json"
    atomic_write(credentials_path, credentials)
    budget = {
        **harness["actor_budget"],
        "seconds": float(harness.get("max_wall_seconds", 10800)),
        "evaluation_reserve_seconds": float(harness.get("evaluation_reserve_seconds", 600)),
        "inactivity_timeout_seconds": float(harness.get("inactivity_timeout_seconds", 720)),
    }
    actor = {
        "name": "jevduo",
        "runtime_mode": mode,
        "command": [str(python), "-m", "jevduo", "run", "--request", "{request}", "--result", "{result}"],
        "environment": environment,
        "manifest": str(manifest_path),
        "config": {"model": model, "harness": harness},
        "credentials_path": str(credentials_path),
        "budget": budget,
        "desktop_tools": desktop_tools(harness),
        "capabilities": {"usage": "exact", "direct_vm": True},
    }
    endpoint = {
        "default": {
            "base_url": api["base_url"],
            "route": api["model"],
            "api_key": credentials["JEVDUO_API_KEY"],
            "direct_api": api.get("direct_api", False),
        }
    }
    _, _, roles = prepare_models(harness, credentials=credentials)
    if roles:
        endpoint["roles"] = roles
    return {"actor": actor, "model_endpoint": endpoint}
