"""Process-level interruption: real HTTP, persistent state, no VM or hosted model."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cua_contracts import harness_client
from cua_contracts import harness_client as launch
from cua_contracts.protocol import atomic_write, read

import tests.test_refactor_replay as fixtures
from tests.protocol_fixtures import limits, write_request
from tests.replay.server import ReplayServer


class ProtocolRecoveryTest(unittest.TestCase):
    def prepare(self, root, server):
        harness, model = fixtures.RefactorReplayTest().configuration(server)
        path = write_request(
            root,
            model=model,
            harness=harness,
            query="Fill Body with replay text",
            session_id="recovery-session",
            log_dir=root / "agent",
            endpoint=server.url,
            desktop_instance_id="recovery-desktop",
            budget=limits(harness),
            credentials={"JEVDUO_JEV_CHAT_API_KEY": "fixture"},
        )
        return path

    def launch(self, root, server, request, result_name):
        real_popen = subprocess.Popen

        def capture(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            server.actor_pid = process.pid
            return process

        with patch.object(harness_client.subprocess, "Popen", capture):
            return launch.run_agent(
                query="Fill Body with replay text",
                session_id="recovery-session",
                app_config=request,
                request_path=request,
                log_dir=root / "agent",
                result_path=root / (result_name + ".json"),
                stdout_path=root / (result_name + ".log"),
                max_steps=3,
                timeout_seconds=100,
                runtime=fixtures.actor_runtime(),
                api_key="fixture",
                direct_api=True,
            )

    def test_crash_after_effect_and_resume_never_replays_unresolved_write(self):
        with tempfile.TemporaryDirectory() as tmp, ReplayServer("gui_jev", "crash_after_write") as server:
            root = Path(tmp)
            request = self.prepare(root, server)
            first = self.launch(root, server, request, "crashed")
            self.assertEqual(first["returncode"], -signal.SIGKILL)
            self.assertEqual(server.writes, 1)
            self.assertFalse((root / "agent/recovery-session/execution_result.json").exists())
            resumed = read(request, "request")
            resumed["mode"] = "resume"
            atomic_write(root / "resume.json", resumed, kind="request")
            server.fault = None
            server.force_next_dispatch = True
            server.next_subgoal_id = "retry-body"
            server.target_writes = 2
            final = self.launch(root, server, root / "resume.json", "resumed")
            if server.writes != 1:
                debug = (
                    Path(__file__).resolve().parents[1]
                    / "runs"
                    / "refactor-recovery-debug"
                    / str(time.time_ns())
                )
                shutil.copytree(root, debug)
                (debug / "http.json").write_text(json.dumps(server.requests, ensure_ascii=False, indent=2))
            self.assertEqual(server.writes, 1, final)
            self.assertGreaterEqual(server.blocked_targets, 1)
            self.assertEqual(final["returncode"], 0, final)
            self.assertEqual(final["stop_reason"], "completed", final)
            self.assertGreater(final["usage"]["model_calls"], first.get("usage", {}).get("model_calls", 0))
            self.assertEqual(server.errors, [])

    def test_sigterm_waits_for_delivery_and_writes_atomic_cancelled_result(self):
        with tempfile.TemporaryDirectory() as tmp, ReplayServer("gui_jev", "cancel_after_write") as server:
            root = Path(tmp)
            request = self.prepare(root, server)
            controller_errors = []

            def controller():
                if not server.write_started.wait(timeout=60):
                    controller_errors.append("actor did not submit write")
                    return
                status = Path(f"/proc/{server.actor_pid}/status").read_text()
                caught = next(line.split()[1] for line in status.splitlines() if line.startswith("SigCgt:"))
                if not int(caught, 16) & (1 << (signal.SIGTERM - 1)):
                    controller_errors.append("actor has no SIGTERM handler at delivery")
                os.kill(server.actor_pid, signal.SIGTERM)
                time.sleep(0.1)
                if (root / "cancelled.json").exists():
                    controller_errors.append("Result preceded delivery drain")
                server.release_write.set()

            thread = threading.Thread(target=controller, daemon=True)
            thread.start()
            result = self.launch(root, server, request, "cancelled")
            thread.join(timeout=2)
            if result["returncode"] != 0:
                debug = (
                    Path(__file__).resolve().parents[1]
                    / "runs"
                    / "refactor-sigterm-debug"
                    / str(time.time_ns())
                )
                shutil.copytree(root, debug)
            self.assertEqual(controller_errors, [])
            self.assertEqual(server.writes, 1)
            self.assertEqual(result["returncode"], 0, result)
            self.assertEqual(result["stop_reason"], "cancelled", result)
            self.assertTrue(result["cleanup_complete"])
            self.assertEqual(server.errors, [])
            self.assertEqual(read(root / "cancelled.json", "result")["stop_reason"], "cancelled")

    def test_zero_cycle_resume_preserves_crash_journal_usage_without_new_calls(self):
        with tempfile.TemporaryDirectory() as tmp, ReplayServer("gui_jev", "crash_after_write") as server:
            root = Path(tmp)
            path = self.prepare(root, server)
            first = self.launch(root, server, path, "crashed")
            self.assertEqual(first["returncode"], -signal.SIGKILL)
            self.assertEqual(server.writes, 1)
            request = read(path, "request")
            request["mode"] = "resume"
            request["remaining_budget"]["cycles"] = 0
            resumed = root / "resume.json"
            atomic_write(resumed, request, kind="request")
            calls = len(server.requests)
            result = self.launch(root, server, resumed, "exhausted")
            self.assertEqual(result["stop_reason"], "budget_exhausted", result)
            self.assertTrue(result["cleanup_complete"], result)
            self.assertEqual(result["returncode"], 0, result)
            self.assertEqual(len(server.requests), calls)
            self.assertEqual(server.writes, 1)
            self.assertGreater(result["usage"]["model_calls"], 0)
            self.assertGreater(result["usage"]["tool_calls"], 0)
            for kind, usage in first.get("usage", {}).items():
                self.assertGreaterEqual(result["usage"][kind], usage)
