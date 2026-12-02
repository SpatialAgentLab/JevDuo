"""Trace imports in pytest and its Python children, removing the hook on exit.

Run with the target interpreter, for example:
    .venv/bin/python scripts/trace_runtime_imports.py --out runs/imports -- tests/test_refactor_replay.py
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

HOOK = '''import os, sys
_out = os.environ.get("JEVDUO_IMPORT_TRACE_DIR")
if _out:
    _prefixes = set(os.environ["JEVDUO_IMPORT_TRACE_PREFIXES"].split(","))
    def _record(name):
        if name.split(".")[0] in _prefixes:
            with open(os.path.join(_out, "imp-%s.txt" % os.getpid()), "a") as stream:
                stream.write(name + "\\n")
    def _audit(event, args):
        if event == "import" and args and isinstance(args[0], str):
            _record(args[0])
    sys.addaudithook(_audit)
    for _name in list(sys.modules):
        _record(_name)
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--module-prefix", action="append", default=[])
    parser.add_argument("tests", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    tests = args.tests[1:] if args.tests[:1] == ["--"] else args.tests
    prefixes = args.module_prefix or ["jevduo", "jevduo_protocol", "jevduo_runtime_shared", "jev_desktop"]
    env = {
        **os.environ,
        "JEVDUO_IMPORT_TRACE_DIR": str(out),
        "JEVDUO_IMPORT_TRACE_PREFIXES": ",".join(prefixes),
    }
    site = Path(sysconfig.get_path("purelib"))
    # Each invocation owns a unique hook. Other invocations' files are untouched.
    with tempfile.NamedTemporaryFile(
        mode="w", prefix="jevduo_import_trace_", suffix=".pth", dir=site
    ) as hook:
        hook.write("import builtins; exec(" + repr(HOOK) + ", {})\n")
        hook.flush()
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", *tests], env=env, check=False)
    records = list(out.glob("imp-*.txt"))
    modules = sorted({name for record in records for name in record.read_text().splitlines()})
    (out / "runtime_loaded.txt").write_text("\n".join(modules) + "\n")
    (out / "summary.json").write_text(json.dumps({
        "command": [sys.executable, "-m", "pytest", "-q", *tests],
        "processes": len(records), "modules": len(modules), "exit_code": result.returncode,
        "module_prefixes": prefixes,
        "scope": "Observed imports only; unexercised branches require separate static and runtime checks.",
    }, indent=2) + "\n")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
