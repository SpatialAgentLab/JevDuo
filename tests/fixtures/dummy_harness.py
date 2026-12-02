"""Protocol-only actor: deliberately no Harness imports or internal log files."""

import argparse
import json
import signal
import time
from pathlib import Path

from cua_contracts.protocol import atomic_write, read

parser = argparse.ArgumentParser()
parser.add_argument("--request", required=True)
parser.add_argument("--result", required=True)
args = parser.parse_args()
request = read(Path(args.request), "request")
identity = {key: request[key] for key in ("protocol_version", "invocation_id", "session_id", "task_round")}
config = json.loads(Path(request["config_path"]).read_text())
scenario = config["model"].get("dummy_scenario", "success")
usage = {"model_calls": 2, "tool_calls": 1, "cleanup_tool_calls": 0}
stopped = False


def stop(*args):
    global stopped
    if scenario == "terminate_without_result":
        raise SystemExit(0)
    stopped = True


signal.signal(signal.SIGTERM, stop)
atomic_write(
    Path(request["progress_path"]),
    {
        **identity,
        "sequence": 1,
        "heartbeat_at": time.time(),
        "step_count": 1,
        "usage": usage,
    },
    kind="progress",
)
if scenario == "crash":
    raise SystemExit(7)
if scenario in {"stall", "wall", "terminate_without_result"}:
    while not stopped:
        time.sleep(0.01)
reason = "cancelled" if stopped else "completed"
atomic_write(
    Path(args.result),
    {
        **identity,
        "stop_reason_version": 1,
        "stop_reason": reason,
        "stop_detail": reason,
        "step_count": 0 if scenario == "regressed_result" else 1,
        "usage": {key: 0 for key in usage} if scenario == "regressed_result" else usage,
        "cleanup_complete": True,
        "error": None,
        "exports": {
            "trajectory_path": None,
            "llm_calls_path": None,
            "usage_path": None,
            "view_path": None,
        },
    },
    kind="result",
)
