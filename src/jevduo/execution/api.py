# Modified for the standalone JevDuo distribution.
"""Public request execution shared by the CLI and Python API."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

from cua_contracts.protocol import ProtocolError, atomic_write, read, validate

from jevduo.execution.bindings import resolve_config_models
from jevduo.execution.configuration import execution_harness, write_configs
from jevduo.execution.desktop_policy import validate_desktop_policy
from jevduo.execution.exports import export_session
from jevduo.execution.initialization import _redact, initialize
from jevduo.execution.model_endpoint import apply_model_endpoint
from jevduo.execution.progress import IDENTITY_KEYS, ProgressWriter


def _reason(info):
    decision = info.get("terminal_decision", {})
    if info.get("error") or info.get("terminal_status") == "error":
        return "runtime_error"
    if info.get("hit_step_limit") or decision.get("reason") == "max_steps":
        return "max_steps"
    if decision.get("reason") == "budget_exhausted":
        return "budget_exhausted"
    return {"finish": "completed", "fail": "failed"}.get(info.get("terminal_status"), "no_terminal")


async def run_application(args: argparse.Namespace, *, progress: ProgressWriter | None = None) -> dict:
    from jevduo.agentinfra.runtime.protocol import DesktopRunRequest
    from jevduo.agents.desktop.application import JevDuoApplication

    initialize(tool_pair_repair=not getattr(args, "no_tool_pair_repair", False), fault_dir=Path(args.log_dir))
    app = JevDuoApplication.from_app_config(
        args.app_config, session_id=args.session_id, artifact_root_dir_override=args.log_dir
    )
    if getattr(args, "install_signal_handlers", None):
        args.install_signal_handlers()
    info = {"session_id": args.session_id, "artifact_root": str(app.artifact_store.root)}
    heartbeat = None
    started = time.time()
    try:
        if getattr(args, "resume", False):
            from jevduo.agentkit.runtime import AgentRuntimeCounterState
            from jevduo.agents.desktop.runtime.orchestration import OrchestrationStateStore

            facade = app.facade
            await facade.hydrate_state()
            # The baseline SessionManager is in-memory. One protocol invocation
            # owns one query/round; identity + query are durably bound by the marker.
            # Seed that round, then let the native hydrator recover journaled
            # consumption and committed cycles independently.
            facade.rounds.state.round_num = 1
            facade.rounds.state.latest_request = args.query
            await facade.state_store.save(facade.rounds.state)
            await OrchestrationStateStore(
                AgentRuntimeCounterState(session_id=args.session_id),
                facade.rounds,
                facade.round_execution_service.state_store,
                app.artifact_store,
            ).hydrate()
            restore_remaining_budget(
                app.app_config.orchestration, facade.rounds.state, args.original_limits, args.remaining_budget
            )
        if getattr(args, "no_budget", False):
            state = app.facade.rounds.state
            info.update(
                terminal_status="fail",
                hit_step_limit=False,
                terminal_decision={"reason": "budget_exhausted"},
                step_count=sum(
                    1
                    for step in state.step_logs
                    if step.round_num == state.round_num
                    and step.orchestration is not None
                    and not step.orchestration.synthetic
                ),
                usage=state.orchestration.usage.model_dump(),
                step_log_path=str(app.artifact_store.step_log_path),
                runtime_log_path=str(app.artifact_store.runtime_log_path),
            )
            return info
        heartbeat = asyncio.create_task(progress.heartbeat(lambda: app)) if progress else None
        result = await app.run_query(
            DesktopRunRequest(
                session_id=args.session_id,
                query=args.query,
                max_steps=args.max_steps,
                max_session_steps=0,
                metadata={"resume": True} if getattr(args, "resume", False) else {},
            )
        )
        metadata = dict(result.terminal_decision).get("metadata", {})
        usage = metadata.get("usage")
        if (
            metadata.get("step_unit") != "orchestration_cycle"
            or not isinstance(usage, dict)
            or any(kind not in usage for kind in ("model_calls", "tool_calls", "cleanup_tool_calls"))
        ):
            raise RuntimeError("Desktop actor must return orchestration_cycle metadata and complete usage")
        info.update(
            terminal_status=result.terminal_status,
            hit_step_limit=result.hit_step_limit,
            step_count=result.step_count,
            terminal_decision=dict(result.terminal_decision),
            step_log_path=str(result.step_log_path),
            runtime_log_path=str(result.runtime_log_path),
            step_unit="orchestration_cycle",
            usage=usage,
        )
    finally:
        try:
            if progress:
                progress.sample(app)
        finally:
            try:
                if heartbeat:
                    heartbeat.cancel()
                    with suppress(asyncio.CancelledError):
                        await heartbeat
            finally:
                await app.stop()
    info["seconds"] = round(time.time() - started, 3)
    return info


def restore_remaining_budget(config, state, original: dict, remaining: dict) -> None:
    """Keep persisted consumption while translating *remaining* resume quotas.

    A journaled dispatch was charged before its side effect. Never reset usage,
    subtract it a second time, or enlarge the configured total quota on resume.
    """
    for wire, field in (("model_calls", "max_model_calls"), ("tool_calls", "max_tool_calls")):
        setattr(
            config,
            field,
            original[field]
            if remaining[wire] is None
            else min(original[field], getattr(state.orchestration.usage, wire) + remaining[wire]),
        )
    completed = sum(
        1
        for step in state.step_logs
        if step.round_num == state.round_num
        and step.orchestration is not None
        and not step.orchestration.synthetic
    )
    config.max_cycles = (
        original["max_cycles"]
        if remaining["cycles"] is None
        else min(original["max_cycles"], completed + remaining["cycles"])
    )
    elapsed = max(0.0, time.time() - state.orchestration.started_at)
    config.max_seconds = (
        original["max_seconds"]
        if remaining["seconds"] is None
        else min(original["max_seconds"], elapsed + remaining["seconds"])
    )


def _prepare(request):
    # Credentials are consumed only by the actor, never exported as config contents.
    path = Path(request["credentials_path"])
    if path.stat().st_mode & 0o077:
        raise ProtocolError("Credentials file must have mode 0600")
    credentials = json.loads(path.read_text())
    if not isinstance(credentials, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in credentials.items()
    ):
        raise ProtocolError("Credentials must be a string-to-string object")
    config = json.loads(Path(request["config_path"]).read_text())
    validate_desktop_policy(config["harness"], request["desktop"])
    config, credentials = apply_model_endpoint(config, credentials, request.get("model_endpoint"))
    config, credentials = resolve_config_models(config, credentials)
    harness = execution_harness(config["harness"], request["remaining_budget"]["seconds"])
    orchestration = harness["orchestration"]
    original_limits = dict(config["harness"]["orchestration"])
    for wire, internal in (
        ("cycles", "max_cycles"),
        ("model_calls", "max_model_calls"),
        ("tool_calls", "max_tool_calls"),
    ):
        external = request["remaining_budget"][wire]
        value = orchestration[internal] if external is None else min(orchestration[internal], external)
        orchestration[internal] = max(1, value) if wire in {"cycles", "model_calls"} else value
    cycle_limit = request["remaining_budget"]["cycles"]
    if cycle_limit is None:
        cycle_limit = orchestration["max_cycles"]
    from jevduo.subagents.registry import prepare_desktop

    harness = prepare_desktop(harness, request["desktop"])
    parsed = urlsplit(request["desktop"]["endpoint"])
    if (
        parsed.scheme != "http"
        or not parsed.hostname
        or not parsed.port
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
    ):
        raise ProtocolError("Unsupported OSWorld endpoint")
    directory = Path(request["config_path"]).parent
    app_config = write_configs(
        directory,
        model=config["model"],
        harness=harness,
        vm_ip=parsed.hostname,
        server_port=parsed.port,
        # The application schema requires a positive construction limit. Resume
        # restores the real remaining quota after hydrating durable accounting.
        max_steps=max(1, cycle_limit),
        artifact_root=Path(request["artifact_root"]),
    )
    environment_changes: dict[str, str | None] = dict(credentials)
    environment_changes["JEVDUO_TOOL_API"] = (
        json.dumps(request["tool_api"]) if request.get("tool_api") else None
    )
    if config["model"].get("direct_api", False):
        for name in os.environ.keys() | environment_changes.keys():
            if name.lower().endswith("_proxy"):
                environment_changes[name] = None
    previous = {key: os.environ.get(key) for key in environment_changes}
    for name, value in environment_changes.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    return argparse.Namespace(
        app_config=str(app_config),
        log_dir=request["artifact_root"],
        session_id=request["session_id"],
        query=request["query"],
        max_steps=cycle_limit,
        credential_previous=previous,
        resume=request["mode"] == "resume",
        remaining_budget=request["remaining_budget"],
        original_limits=original_limits,
        no_budget=any(
            request["remaining_budget"][key] == 0
            for key in ("cycles", "model_calls", "tool_calls", "rounds_left")
        ),
    )


def _session_guard(request):
    if request["session_id"] in {".", ".."} or Path(request["session_id"]).name != request["session_id"]:
        raise ProtocolError("Session identity must be a single path component")
    root = Path(request["artifact_root"]) / request["session_id"]
    marker = root / "execution_identity.json"
    identity = {key: request[key] for key in IDENTITY_KEYS}
    identity["desktop_instance_id"] = request["desktop"]["instance_id"]
    identity["desktop_tool_path"] = request["desktop"]["agent_desktop_path"]
    identity["state_version"] = 2
    identity["configuration"] = json.loads(Path(request["config_path"]).read_text())
    identity["desktop_tool_version"] = request["desktop"].get("tool_version")
    identity["query"] = request["query"]
    if marker.exists():
        previous = json.loads(marker.read_text())
        if previous.get("state_version") != 2:
            raise ProtocolError(
                "Unsupported state version; resume across the namespace rename is not supported"
            )
        if request["mode"] != "resume" or previous != identity:
            raise ProtocolError(
                "Session identity mismatch or already created; explicit compatible resume required"
            )
    elif request["mode"] == "resume":
        raise ProtocolError("Unsupported session: execution identity absent (including pre-rename sessions)")
    else:
        if root.exists():
            raise ProtocolError("Session directory already exists without an execution identity")
        root.mkdir(parents=True)
        atomic_write(marker, identity)
    if (root / "execution_result.json").exists():
        raise ProtocolError("Terminated sessions cannot execute again")
    return root


async def run_request(request: dict, result_path: Path, *, handle_signals: bool = False) -> dict:
    """Execute one invocation, publishing heartbeats and an atomic final Result.

    Cancellation is drained for at most 15 seconds. An incomplete drain is marked
    explicitly and never grants Infra permission to dispatch a terminal VM action.
    """
    validate("request", request)
    identity = {key: request[key] for key in IDENTITY_KEYS}
    progress = ProgressWriter(request)
    info = {}
    reason = "runtime_error"
    cleanup_complete = False
    session_root = None
    child = None
    args = None
    stopper = None
    shutdown = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous_signals = {}

    def install_signal_handlers():
        # Harness owns termination through Result publication. The shared SDK
        # initializer prevents first-Agent registration from stealing these handlers.
        for sig in (signal.SIGTERM, signal.SIGINT) if handle_signals else ():
            previous_signals.setdefault(sig, signal.getsignal(sig))
            signal.signal(sig, lambda _signum, _frame: loop.call_soon_threadsafe(shutdown.set))

    try:
        session_root = _session_guard(request)
        progress.sample()
        args = _prepare(request)
        if args.no_budget and not args.resume:
            reason, cleanup_complete = "budget_exhausted", True
        else:
            args.install_signal_handlers = install_signal_handlers if handle_signals else None
            install_signal_handlers()
            child = asyncio.create_task(run_application(args, progress=progress))
            try:
                stopper = asyncio.create_task(shutdown.wait())
                completed, _ = await asyncio.wait({child, stopper}, return_when=asyncio.FIRST_COMPLETED)
                if child not in completed:
                    raise asyncio.CancelledError()
                info = child.result()
                cleanup_complete = True
                reason = _reason(info)
            except asyncio.CancelledError:
                child.cancel()
                drain_deadline = loop.time() + 15
                while not child.done() and loop.time() < drain_deadline:
                    try:
                        await asyncio.wait_for(asyncio.shield(child), timeout=drain_deadline - loop.time())
                    except asyncio.CancelledError:
                        continue
                    except TimeoutError:
                        break
                cleanup_complete = child.done()
                if child.done():
                    with suppress(asyncio.CancelledError):
                        child.result()
                reason = "cancelled"
    except Exception as error:
        info["error"] = _redact(f"{type(error).__name__}: {error}")[:2000]
        cleanup_complete = child is None or child.done()
    finally:
        if stopper is not None:
            stopper.cancel()
    usage = info.get("usage", progress.usage)
    steps = max(info.get("step_count", 0), progress.steps)
    exports = {"trajectory_path": None, "llm_calls_path": None, "usage_path": None, "view_path": None}
    if session_root is not None and cleanup_complete:
        try:
            exports = export_session(
                session_root / "export",
                session_root,
                {
                    **info,
                    "usage": usage,
                    "episode_root": os.path.commonpath(
                        [str(Path(request["config_path"]).parent.parent), request["artifact_root"]]
                    ),
                },
            )
        except Exception as error:
            reason = "runtime_error"
            info["error"] = _redact(
                f"{info.get('error', '')} export failed: {type(error).__name__}: {error}"
            )[:2000]
    result = {
        **identity,
        "stop_reason_version": 1,
        "stop_reason": reason,
        "stop_detail": str(info.get("terminal_decision", {}).get("reason") or reason),
        "step_count": steps,
        "usage": usage,
        "cleanup_complete": cleanup_complete,
        "exports": exports,
        "error": info.get("error")
        or (info.get("terminal_decision", {}).get("final_answer") if reason == "runtime_error" else None),
    }
    try:
        if session_root is not None:
            atomic_write(session_root / "execution_result.json", result, kind="result")
        atomic_write(result_path, result, kind="result")
    finally:
        if args is not None:
            for key, previous in args.credential_previous.items():
                if previous is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = previous
        for sig, previous in previous_signals.items():
            signal.signal(sig, previous)
    return result


def execute(request_path: Path, result_path: Path) -> dict:
    return asyncio.run(run_request(read(request_path, "request"), result_path, handle_signals=True))
