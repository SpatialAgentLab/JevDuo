# Modified for the standalone JevDuo distribution.
"""Public adapter lifecycle, credentials, identity and cumulative resume accounting."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cua_contracts.protocol import read

from jevduo.execution import api
from jevduo.execution.configuration import public_profile
from tests.protocol_fixtures import write_request


class HarnessLifecycleTest(unittest.IsolatedAsyncioTestCase):
    async def test_nullable_v11_quotas_preserve_configured_harness_limits(self):
        dimensions = ("cycles", "model_calls", "tool_calls", "seconds", "rounds_left")
        for unlimited in [(key,) for key in dimensions] + [dimensions]:
            with self.subTest(unlimited=unlimited), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                request = self.request(root)
                request["protocol_version"] = "1.1"
                for key in unlimited:
                    request["remaining_budget"][key] = None
                api.validate("request", request)
                configurations = []

                async def application(args, *, progress, configurations=configurations):
                    configurations.append(json.loads(Path(args.app_config).read_text())["orchestration"])
                    self.assertEqual(args.max_steps, 4)
                    return {
                        "terminal_status": "finish",
                        "step_count": 1,
                        "usage": {"model_calls": 1, "tool_calls": 0, "cleanup_tool_calls": 0},
                    }

                with patch.object(api, "run_application", application):
                    result = await api.run_request(request, root / "result.json")
                self.assertEqual(result["stop_reason"], "completed", result)
                self.assertEqual(result["protocol_version"], "1.1")
                self.assertTrue(result["cleanup_complete"])
                self.assertEqual(len(configurations), 1)
                for key, value in {
                    "max_cycles": 4,
                    "max_model_calls": 20,
                    "max_tool_calls": 10,
                    "max_seconds": 20,
                }.items():
                    self.assertEqual(configurations[0][key], value)

    def test_nullable_resume_quotas_preserve_usage_and_original_caps(self):
        original = {"max_cycles": 10, "max_model_calls": 20, "max_tool_calls": 10, "max_seconds": 30}
        state = SimpleNamespace(
            round_num=1,
            step_logs=[SimpleNamespace(round_num=1, orchestration=SimpleNamespace(synthetic=False))],
            orchestration=SimpleNamespace(
                started_at=time.time() - 4, usage=SimpleNamespace(model_calls=7, tool_calls=4)
            ),
        )
        config = SimpleNamespace()
        api.restore_remaining_budget(
            config,
            state,
            original,
            {"cycles": None, "model_calls": None, "tool_calls": None, "seconds": None},
        )
        self.assertEqual(vars(config), original)
        self.assertEqual(
            (state.orchestration.usage.model_calls, state.orchestration.usage.tool_calls), (7, 4)
        )

    def request(self, root):
        harness = {
            "max_steps": 4,
            "orchestration": {
                "max_cycles": 4,
                "max_seconds": 20,
                "max_model_calls": 20,
                "max_tool_calls": 10,
            },
        }
        harness.update(public_profile(harness))
        path = write_request(
            root,
            model={"model": "fixture", "base_url": "http://unused", "api_key": "private"},
            harness=harness,
            query="fixture",
            session_id="fixture",
            log_dir=root / "agent",
            endpoint="http://127.0.0.1:5000",
            desktop_instance_id="desktop-one",
            budget=harness["actor_budget"],
            credentials={},
        )
        return read(path, "request")

    async def test_progress_write_failure_still_drains_application(self):
        from jevduo.agents.desktop.application import JevDuoApplication

        with tempfile.TemporaryDirectory() as tmp:
            app = SimpleNamespace(
                artifact_store=SimpleNamespace(root=Path(tmp)),
                stop=AsyncMock(),
                run_query=AsyncMock(side_effect=OSError("request failed")),
            )
            progress = SimpleNamespace(
                sample=lambda app: (_ for _ in ()).throw(OSError("disk full")), heartbeat=AsyncMock()
            )
            args = argparse.Namespace(
                log_dir=tmp,
                app_config="unused",
                session_id="test",
                query="test",
                max_steps=1,
                no_tool_pair_repair=True,
            )
            with patch.object(JevDuoApplication, "from_app_config", return_value=app):
                with self.assertRaisesRegex(OSError, "disk full"):
                    await api.run_application(args, progress=progress)
            app.stop.assert_awaited_once()

    async def test_cancel_waits_for_submitted_operation_before_writing_final_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            entered, draining, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
            deliveries = []

            async def submitted(args, *, progress):
                deliveries.append("write")
                entered.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    draining.set()
                    await release.wait()
                    raise

            with patch.object(api, "run_application", submitted):
                task = asyncio.create_task(api.run_request(request, root / "result.json"))
                await asyncio.wait_for(entered.wait(), 2)
                task.cancel()
                await asyncio.wait_for(draining.wait(), 2)
                self.assertFalse(task.done())
                self.assertFalse((root / "result.json").exists())
                release.set()
                result = await asyncio.wait_for(task, 2)
            self.assertEqual(deliveries, ["write"])
            self.assertEqual(result["stop_reason"], "cancelled")
            self.assertTrue(result["cleanup_complete"])
            self.assertEqual(read(root / "result.json", "result"), result)
            self.assertNotEqual(os.environ.get("JEVDUO_API_KEY"), "private")

    async def test_zero_remaining_budget_never_bootstraps_an_actor_or_dispatches(self):
        for dimension in ("cycles", "model_calls", "tool_calls", "rounds_left"):
            with self.subTest(dimension=dimension), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                request = self.request(root)
                request["remaining_budget"][dimension] = 0
                with patch.object(api, "run_application") as run:
                    result = await api.run_request(request, root / "result.json")
                    run.assert_not_called()
                self.assertEqual(result["stop_reason"], "budget_exhausted")
                self.assertEqual(result["usage"]["model_calls"], 0)
                self.assertEqual(result["step_count"], 0)

    async def test_zero_cycle_resume_hydrates_without_dispatch_after_identity_only_crash(self):
        from jevduo.agents.desktop.application import JevDuoApplication

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            session = api._session_guard(request)
            request["mode"] = "resume"
            request["remaining_budget"]["cycles"] = 0
            with patch.object(JevDuoApplication, "run_query", new_callable=AsyncMock) as run:
                result = await api.run_request(request, root / "result.json")
                run.assert_not_awaited()
            self.assertEqual(result["stop_reason"], "budget_exhausted", result)
            self.assertIsNone(result["error"])
            self.assertTrue(result["cleanup_complete"])
            self.assertEqual(result["step_count"], 0)
            self.assertEqual(result["usage"], {"model_calls": 0, "tool_calls": 0, "cleanup_tool_calls": 0})
            self.assertEqual(read(session / "execution_result.json", "result"), result)

    async def test_standalone_direct_api_scope_restores_the_callers_proxy_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            request["remaining_budget"]["model_calls"] = 0
            path = Path(request["config_path"])
            config = json.loads(path.read_text())
            config["model"]["direct_api"] = True
            path.write_text(json.dumps(config))
            export = api.export_session

            def scoped_export(*args, **kwargs):
                self.assertNotIn("HTTP_PROXY", os.environ)
                self.assertNotIn("NO_PROXY", os.environ)
                self.assertEqual(os.environ["UNRELATED"], "keep")
                return export(*args, **kwargs)

            with patch.dict(
                os.environ, {"HTTP_PROXY": "http://fixture:3128", "NO_PROXY": "keep", "UNRELATED": "keep"}
            ):
                with patch.object(api, "export_session", side_effect=scoped_export):
                    result = await api.run_request(request, root / "result.json")
                self.assertEqual(result["stop_reason"], "budget_exhausted")
                self.assertEqual(os.environ["HTTP_PROXY"], "http://fixture:3128")
                self.assertEqual(os.environ["NO_PROXY"], "keep")

    async def test_terminal_marker_survives_failure_to_publish_the_public_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            request["remaining_budget"]["model_calls"] = 0
            public_result = root / "result.json"
            write = api.atomic_write

            def failing_write(path, *args, **kwargs):
                if path == public_result:
                    raise OSError("public result volume unavailable")
                return write(path, *args, **kwargs)

            with patch.object(api, "atomic_write", side_effect=failing_write):
                with self.assertRaisesRegex(OSError, "volume unavailable"):
                    await api.run_request(request, public_result)
            self.assertTrue((root / "agent/fixture/execution_result.json").exists())
            result = await api.run_request({**request, "mode": "resume"}, root / "rejected.json")
            self.assertIn("Terminated", result["error"])

    async def test_different_desktop_and_terminated_session_are_rejected_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            session_root = api._session_guard(request)
            changed = {**request, "mode": "resume", "desktop": {**request["desktop"], "instance_id": "reset"}}
            with patch.object(api, "run_application") as run:
                result = await api.run_request(changed, root / "identity-error.json")
                self.assertEqual(result["stop_reason"], "runtime_error")
                run.assert_not_called()
                path_changed = {
                    **request,
                    "mode": "resume",
                    "desktop": {**request["desktop"], "agent_desktop_path": "/vm/different"},
                }
                result = await api.run_request(path_changed, root / "path-error.json")
                self.assertIn("identity mismatch", result["error"])
                run.assert_not_called()
                (session_root / "execution_result.json").write_text("{}")
                result = await api.run_request({**request, "mode": "resume"}, root / "terminal-error.json")
                self.assertIn("Terminated", result["error"])
                run.assert_not_called()

    async def test_legacy_session_and_world_protocol_mismatch_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            request["mode"] = "resume"
            result = await api.run_request(request, root / "error.json")
            self.assertIn("execution identity absent", result["error"])
            request["desktop"]["http_protocol_version"] = "other"
            with self.assertRaises(ValueError):
                await api.run_request(request, root / "another.json")

    async def test_pre_rename_state_is_rejected_without_modifying_its_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            session = api._session_guard(request)
            marker = session / "execution_identity.json"
            old = json.loads(marker.read_text())
            old["state_version"] = 1
            marker.write_text(json.dumps(old))
            before = marker.read_bytes()
            result = await api.run_request({**request, "mode": "resume"}, root / "rejected.json")
            self.assertIn("namespace rename", result["error"])
            self.assertEqual(marker.read_bytes(), before)

    async def test_resume_cannot_enlarge_limits_by_changing_the_bound_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = self.request(root)
            api._session_guard(request)
            path = Path(request["config_path"])
            config = json.loads(path.read_text())
            config["harness"]["orchestration"]["max_model_calls"] += 1
            path.write_text(json.dumps(config))
            result = await api.run_request({**request, "mode": "resume"}, root / "rejected.json")
            self.assertIn("identity mismatch", result["error"])

    def test_resume_quotas_add_persisted_consumption_without_enlarging_original_limits(self):
        state = SimpleNamespace(
            round_num=1,
            step_logs=[SimpleNamespace(round_num=1, orchestration=SimpleNamespace(synthetic=False))] * 2,
            orchestration=SimpleNamespace(
                started_at=time.time() - 4, usage=SimpleNamespace(model_calls=7, tool_calls=4)
            ),
        )
        config = SimpleNamespace()
        original = {"max_cycles": 10, "max_model_calls": 20, "max_tool_calls": 10, "max_seconds": 30}
        api.restore_remaining_budget(
            config, state, original, {"cycles": 3, "model_calls": 5, "tool_calls": 3, "seconds": 8}
        )
        self.assertEqual((config.max_cycles, config.max_model_calls, config.max_tool_calls), (5, 12, 7))
        self.assertTrue(12 <= config.max_seconds < 13)
        api.restore_remaining_budget(
            config, state, original, {"cycles": 100, "model_calls": 100, "tool_calls": 100, "seconds": 100}
        )
        self.assertEqual(vars(config), original)
