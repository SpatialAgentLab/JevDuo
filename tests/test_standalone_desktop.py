"""Standalone CLI acceptance against an existing HTTP desktop substitute."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jevduo.execution import requests as standalone
from tests.replay.server import ReplayServer


class StandaloneDesktopTest(unittest.TestCase):
    def test_cli_fills_the_existing_desktop_without_importing_infra(self):
        with tempfile.TemporaryDirectory() as temporary, ReplayServer(agent="gui_jev") as server:
            root = Path(temporary)
            config = json.loads(Path(standalone.__file__).with_name("desktop_example.json").read_text())
            config["model"] = {
                "model": "replay-slow",
                "base_url": server.url + "/v1",
                "api_key": "fixture",
                "max_retries": 0,
                "timeout_seconds": 10,
                "direct_api": True,
            }
            config["harness"]["orchestration"].update(
                max_cycles=3,
                max_seconds=100,
                max_model_calls=50,
                max_tool_calls=200,
                subagent_steps_per_cycle=10,
            )
            config["harness"]["orchestration"]["subagents"]["gui_jev"]["decision"].update(
                backend="chat_completions",
                model="replay-jev",
                base_url=server.url + "/v1",
                max_retries=0,
            )
            path = root / "config.json"
            path.write_text(json.dumps(config))
            guard = root / "guard"
            guard.mkdir()
            (guard / "sitecustomize.py").write_text(
                "import importlib.abc, sys\n"
                "class Block(importlib.abc.MetaPathFinder):\n"
                " def find_spec(self, fullname, path=None, target=None):\n"
                "  if fullname.split('.')[0]=='jevduo_infra':\n"
                "   raise AssertionError('Standalone CLI imported Infra')\n"
                "sys.meta_path.insert(0,Block())\n"
            )
            script = Path(__file__).resolve().parents[1] / "scripts/run_existing_desktop.py"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--endpoint",
                    server.url,
                    "--desktop-instance-id",
                    "existing",
                    "--query",
                    "Fill Body with replay text",
                    "--output",
                    str(root / "invocation"),
                    "--config",
                    str(path),
                    "--cycles",
                    "3",
                    "--seconds",
                    "100",
                    "--agent-desktop-path",
                    "/vm/agent-desktop",
                ],
                env={**os.environ, "PYTHONPATH": str(guard), "JEVDUO_JEV_CHAT_API_KEY": "fixture"},
                cwd=root,
                capture_output=True,
                text=True,
                timeout=100,
            )
            self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-3000:])
            value = json.loads((root / "invocation/result.json").read_text())
            self.assertEqual(value["stop_reason"], "completed", value)
            self.assertTrue(value["cleanup_complete"])
            self.assertEqual(server.errors, [])
            self.assertEqual(server.writes, 1)
            self.assertEqual(server.desktop.value, "replay text")
