import json
import tempfile
import unittest
from pathlib import Path

from jevduo.reporting import legacy_trajectory as recorder


class LegacyTrajectoryTest(unittest.TestCase):
    def test_discovery_prefers_shallow_logs_then_lexical_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, records in (("z/steps.jsonl", 3), ("a/steps.jsonl", 2), ("a/child/steps.jsonl", 7)):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{"session_step":1}\n' * records)
            self.assertEqual(recorder.count_steps(root), 2)
            recorder.write_trajectory(root, root, llm_calls=False)
            self.assertEqual(len((root / "traj.jsonl").read_text().splitlines()), 2)

    def test_live_recovery_ignores_legacy_logs_while_historical_export_remains_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase = root / "agent/phase-01"
            phase.mkdir(parents=True)
            (phase / "steps.jsonl").write_text('{"session_step":99}\n')
            selected = phase / "session/steps.jsonl"
            selected.parent.mkdir()
            selected.write_text('{"session_step":1}\n{"session_step":2}\n{"torn":')
            local = root / "phases/phase-01"
            local.mkdir(parents=True)
            result = local / "agent_result.json"
            result.write_text(json.dumps({"step_log_path": str(selected)}, indent=2))
            recorder.write_trajectory(root, root / "agent", llm_calls=False)
            rows = [json.loads(line) for line in (root / "traj.jsonl").read_text().splitlines()]
            self.assertEqual([row["step"] for row in rows], [1, 2])
            selected.unlink()
            # A missing explicit log must never fall back to the unrelated step 99.
            recorder.write_trajectory(root, root / "agent", llm_calls=False)
            self.assertEqual((root / "traj.jsonl").read_text(), "")
