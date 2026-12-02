"""Infra reports remain usable after every actor-internal JSONL is unavailable."""

from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cua_contracts.protocol import atomic_write, validate

ROOT = Path(__file__).resolve().parents[1]


def script(name):
    modules = {"export_jevduo_trajectories": "trajectories", "summarize_model_usage": "model_usage"}
    return importlib.import_module("jevduo.reporting." + modules[name])


class PublicExportsTest(unittest.TestCase):
    def fixture(self, root, *, protocol_version=1):
        episode = root / "episodes/001"
        exported = episode / "agent/session/export"
        exported.mkdir(parents=True)
        view = {
            "schema_version": 1,
            "cycles": [
                {
                    "session_step": 1,
                    "status": "finish",
                    "orchestration": {"cycle_id": "cycle-one", "decision": {"action": "SUCCESS"}},
                    "_source": "session:cycle-one",
                    "_phase": None,
                }
            ],
            "attempts": [],
            "warnings": [],
        }
        atomic_write(exported / "view.json", view, kind="session_view")
        call = {
            "call_id": "model-one",
            "agent_id": "slow",
            "purpose": "decision",
            "model": "fixture",
            "at": 1,
            "status": "response",
            "response_count": 1,
            "failure_count": 0,
            "seconds": 0.5,
            "tokens": {"input_tokens": 10, "output_tokens": 5},
        }
        usage = {
            "schema_version": 1,
            "usage": {"model_calls": 1, "tool_calls": 0, "cleanup_tool_calls": 0},
            "provider_calls": [call],
            "external_services": [],
            "warnings": [],
        }
        atomic_write(exported / "usage.json", usage, kind="session_usage")
        atomic_write(
            episode / "agent_result.json",
            {
                "protocol_version": protocol_version,
                "exports": {
                    "view_path": str(exported / "view.json"),
                    "usage_path": str(exported / "usage.json"),
                },
            },
        )
        atomic_write(
            episode / "episode.json",
            {"task_id": "001", "status": "scored", "score": 0.5, "steps": 1, "stop_reason": "done"},
        )
        atomic_write(episode / "evaluation.json", {"score": 0.5})
        atomic_write(episode / "task.json", {"id": "001", "instruction": "fixture"})
        return episode, exported

    def test_viewer_never_calls_legacy_parsers_for_protocol_episodes(self):
        viewer = script("export_jevduo_trajectories")
        for version in (1, "1.1"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.fixture(root, protocol_version=version)
                with (
                    patch.object(viewer, "load_cycles", side_effect=AssertionError("internal cycles")),
                    patch.object(viewer, "load_attempts", side_effect=AssertionError("internal journal")),
                    patch.object(
                        viewer, "load_model_observations", side_effect=AssertionError("internal model")
                    ),
                    patch.object(viewer, "load_jev_trajectories", side_effect=AssertionError("internal Jev")),
                ):
                    result = viewer.collect(root, root / "viewer.html")
                self.assertEqual(result["tasks"][0]["score"], 0.5)
                self.assertEqual(result["tasks"][0]["entries"][0]["cycle_id"], "cycle-one")

    def test_usage_report_reads_public_export_and_ignores_poisoned_internal_receipts(self):
        usage = script("summarize_model_usage")
        for version in (1, "1.1"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                episode, _ = self.fixture(root, protocol_version=version)
                (episode / "agent/model_usage.jsonl").write_text("poisoned internal data")
                calls, warnings = usage.collect(root)
                self.assertEqual(warnings, [])
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0]["task_id"], "001")
                self.assertEqual(usage.aggregate(calls)["tokens"]["input_tokens"]["reported_sum"], 10)

    def test_missing_export_is_reported_without_falling_back_to_private_logs(self):
        viewer = script("export_jevduo_trajectories")
        with tempfile.TemporaryDirectory() as tmp:
            episode, exported = self.fixture(Path(tmp))
            (exported / "view.json").unlink()
            warnings = []
            self.assertEqual(viewer.load_public_views(episode, warnings), ([], []))
            self.assertTrue(warnings)

    def test_schema_rejects_incomplete_provider_call(self):
        with self.assertRaises(ValueError):
            validate(
                "session_usage",
                {
                    "schema_version": 1,
                    "usage": {"model_calls": 1, "tool_calls": 0, "cleanup_tool_calls": 0},
                    "provider_calls": [{"call_id": "missing-tokens"}],
                    "external_services": [],
                    "warnings": [],
                },
            )
