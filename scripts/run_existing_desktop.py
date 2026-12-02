"""Run one bounded instruction against an existing OSWorld HTTP desktop."""

import argparse
import json
from pathlib import Path

from jevduo.execution.api import execute
from jevduo.execution.requests import create_request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--desktop-instance-id", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=300)
    parser.add_argument("--agent-desktop-path")
    args = parser.parse_args()
    path = create_request(
        args.output,
        endpoint=args.endpoint,
        desktop_instance_id=args.desktop_instance_id,
        query=args.query,
        config=json.loads(args.config.read_text()) if args.config else None,
        cycles=args.cycles,
        seconds=args.seconds,
        agent_desktop_path=args.agent_desktop_path,
    )
    result = execute(path, path.with_name("result.json"))
    print(json.dumps({key: result[key] for key in ("stop_reason", "step_count", "usage", "error")}))
    return 0 if result["cleanup_complete"] and not result["error"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
