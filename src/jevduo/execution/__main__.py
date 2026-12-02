"""Public CLI shared by the installed console script and module entry."""

import argparse
from pathlib import Path

from jevduo.execution.api import execute


def main():
    parser = argparse.ArgumentParser(prog="jevduo")
    subcommands = parser.add_subparsers(dest="command", required=True)
    run = subcommands.add_parser("run")
    run.add_argument("--request", required=True, type=Path)
    run.add_argument("--result", required=True, type=Path)
    preflight = subcommands.add_parser("preflight")
    preflight.add_argument("--config", type=Path)
    preflight.add_argument("--output", type=Path)
    preflight.add_argument("--bind-runtime", action="store_true")
    preflight.add_argument("--verify-runtime", type=Path)
    preflight.add_argument("--export-actor", type=Path)
    args = parser.parse_args()
    if args.command == "preflight":
        from jevduo.execution.preflight import run as check

        return check(args)
    result = execute(args.request, args.result)
    return 0 if result["cleanup_complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
