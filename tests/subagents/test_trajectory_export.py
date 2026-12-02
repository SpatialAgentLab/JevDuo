"""New plugins export declared evidence without a built-in agent name or fixed layout."""

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from jevduo.execution.exports import export_session
from jevduo.execution.history_export import load_subagent_trajectories
from jevduo.reporting.trajectories import Images, add_frames, jev_evidence
from jevduo.subagents.protocol import TrajectorySession, TrajectorySource
from tests import test_orchestration as fixtures
from tests.subagents.test_plugins import DummyConfig, DummyPlugin, DummySubagent


class EvidenceSubagent(DummySubagent):
    @contextmanager
    def open_trajectory(self, ctx):
        with super().open_trajectory(ctx) as common:
            ctx.directory.mkdir(parents=True)
            path = ctx.directory / "private-evidence.jsonl"
            Image.new("RGB", (2, 2), "white").save(ctx.directory / "screen.png")
            events = [
                ("action_started", {
                    "action_id": "write", "operation": "echo", "arguments": {"text": "hello"}
                }),
                ("action_finished", {
                    "action_id": "write", "operation": "echo", "result": {"ok": True}
                }),
                ("screenshot", {"action_id": "write", "phase": "after_action", "observation": {
                    "observation_id": "archived", "screenshot_path": str(ctx.directory / "screen.png")
                }}),
            ]
            with path.open("w") as stream:
                for sequence, (event, payload) in enumerate(events, 1):
                    stream.write(json.dumps({
                        **ctx.metadata, "schema_version": 1, "sequence": sequence, "event": event, **payload
                    }) + "\n")
            yield TrajectorySession(sources=(
                *common.sources, TrajectorySource(format="events-v1", path=str(path))
            ))


class EvidencePlugin(DummyPlugin):
    def build(self, config, ctx):
        return EvidenceSubagent(config)


class PluginTrajectoryExportTest(unittest.IsolatedAsyncioTestCase):
    async def test_custom_plugin_declaration_survives_runtime_journal_and_public_export(self):
        from jevduo.subagents import BUILTIN_PLUGINS

        harness = fixtures.OrchestrationTest()
        await harness.asyncSetUp()
        self.addCleanup(harness.doCleanups)
        harness.config.orchestration.subagents = {"dummy": DummyConfig(with_tool=True).model_dump()}
        contract = fixtures.contract(agent_id="dummy", allowed_tools=["echo"])
        with patch("jevduo.subagents.BUILTIN_PLUGINS", (*BUILTIN_PLUGINS, EvidencePlugin())):
            result = await harness.run_script([
                {"action": "CONTINUE", "contract": contract.model_dump()}, {"action": "SUCCESS"}
            ])
        self.assertEqual(result.status.value, "success")
        exports = export_session(harness.root / "export", harness.root, {
            "episode_root": str(harness.root), "step_log_path": str(harness.store.step_log_path),
            "usage": harness.rounds.state.orchestration.usage.model_dump(),
        })
        view = json.loads(Path(exports["view_path"]).read_text())
        self.assertEqual(view["warnings"], [])
        attempt = view["attempts"][0]
        self.assertEqual(attempt["contract"]["agent_id"], "dummy")
        self.assertTrue(attempt["trajectory"]["source"].endswith("/private-evidence.jsonl"))
        action = attempt["trajectory"]["turns"][0]
        self.assertEqual(action["execution_record"], "receipt_recorded")
        self.assertEqual(action["result"], {"ok": True})
        self.assertEqual(action["screenshots"][0]["observation"]["observation_id"], "archived")
        self.assertEqual(jev_evidence({}, "dummy", [attempt])["turns"][0]["operation"], "echo")
        images = Images(harness.root / "viewer.html", embed=True)
        frames = add_frames(harness.root, view["cycles"][0], images, [attempt])
        archived = next(frame for frame in frames if (frame.get("context") or {}).get(
            "observation_id"
        ) == "archived")
        self.assertTrue(images.items[archived["image"]]["src"].startswith("data:image/png;base64,"))


class DeclaredTrajectoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "evidence.jsonl"

    def attempt(self, name="paint", aid="a", fmt="events-v1"):
        return {"id": aid, "cycle_id": "c", "contract": {"agent_id": name}, "warnings": [],
                "trajectory_sources": [{"format": fmt, "path": str(self.path),
                                        "agent_path": f"subagents/{name}/{aid}"}]}

    def write(self, rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def event(self, **overrides):
        return {"schema_version": 1, "sequence": 1, "attempt_id": "a", "cycle_id": "c",
                "agent_id": "paint", "event": "action_started", "action_id": "one",
                "operation": "draw", **overrides}

    def test_unknown_plugin_model_observations_match_only_declared_selector_and_latest_image(self):
        attempt = self.attempt(fmt="model-observations-v1")
        def model(path, observation):
            return {"agent_path": path, "llm_trace": {"request": {"messages": [{
                "role": "user", "content": json.dumps({"observation": {"screenshot_path": "old.png"}})
            }, {
                "role": "user", "content": json.dumps({"observation": observation})
            }]}, "assistant_text": "proposal", "assistant_tool_calls": [{"name": "draw"}]}}
        self.write([
            model("subagents/other/a", {"screenshot_path": "wrong.png"}),
            model("subagents/paint/a", {"observation_id": "one", "screenshot_path": "one.png"}),
        ])
        warnings = []
        load_subagent_trajectories(self.root, [attempt], warnings)
        self.assertEqual(warnings, [])
        self.assertEqual(len(attempt["observations"]), 1)
        self.assertEqual(attempt["observations"][0]["observation"]["observation_id"], "one")
        self.assertEqual(attempt["observations"][0]["tool_calls"], [{"name": "draw"}])

    def test_event_identity_conflict_is_rejected_even_after_a_readable_prefix(self):
        for field, value in (("attempt_id", "other"), ("cycle_id", "other"), ("agent_id", "other")):
            with self.subTest(field=field):
                self.write([self.event(), self.event(sequence=2, **{field: value})])
                attempt, warnings = self.attempt(), []
                load_subagent_trajectories(self.root, [attempt], warnings)
                self.assertNotIn("trajectory", attempt)
                self.assertTrue(warnings)

    def test_torn_tail_preserves_start_without_claiming_delivery(self):
        self.write([self.event()])
        with self.path.open("a") as stream:
            stream.write('{"torn":')
        attempt, warnings = self.attempt(), []
        load_subagent_trajectories(self.root, [attempt], warnings)
        self.assertEqual(attempt["trajectory"]["turns"][0]["execution_record"], "start_without_receipt")
        self.assertTrue(attempt["trajectory"]["notes"])

    def test_escaping_path_and_unknown_format_are_not_read(self):
        for source in ({"format": "events-v1", "path": str(self.root.parent / "outside.jsonl")},
                       {"format": "plugin-specific", "path": str(self.path)}):
            with self.subTest(source=source):
                attempt, warnings = self.attempt(), []
                attempt["trajectory_sources"] = [source]
                load_subagent_trajectories(self.root, [attempt], warnings)
                self.assertNotIn("trajectory", attempt)
                self.assertTrue(warnings)
