"""Startup repair tests migrated with Harness ownership; no hosted gateway calls."""

import unittest

from jevduo.execution import initialization as task_run


class ToolPairRepairTest(unittest.TestCase):
    """出站前的 tool 回执补齐：位置必须紧跟所属 assistant 轮次。

    真网关已验证：补齐后紧跟轮次 → 200；追加到列表末尾 → 400。
    """

    @staticmethod
    def _shapes(messages):
        out = []
        for message in messages:
            role = message.get("role")
            if role == "assistant":
                out.append(("assistant", tuple(c["id"] for c in message.get("tool_calls") or [])))
            elif role == "tool":
                out.append(("tool", message.get("tool_call_id")))
            else:
                out.append((role, None))
        return out

    def test_missing_result_inserted_after_turn(self):
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "tool_calls": [{"id": "a"}, {"id": "b"}]},
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {"role": "user", "content": "continue"},
        ]
        fixed, count = task_run._repair_tool_pairs(messages)
        self.assertEqual(count, 1)
        self.assertEqual(self._shapes(fixed), [
            ("user", None), ("assistant", ("a", "b")),
            ("tool", "a"), ("tool", "b"), ("user", None)])

    def test_whole_turn_missing(self):
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "tool_calls": [{"id": "x"}, {"id": "y"}]},
            {"role": "user", "content": "continue"},
        ]
        fixed, count = task_run._repair_tool_pairs(messages)
        self.assertEqual(count, 2)
        self.assertEqual(self._shapes(fixed), [
            ("user", None), ("assistant", ("x", "y")),
            ("tool", "x"), ("tool", "y"), ("user", None)])

    def test_misplaced_result_is_moved_back(self):
        # 回执存在但错位（网关按紧邻校验，仍会 400）：必须搬回所属轮次
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "tool_calls": [{"id": "a"}, {"id": "b"}]},
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {"role": "user", "content": "interrupt"},
            {"role": "tool", "tool_call_id": "b", "content": "late"},
        ]
        fixed, count = task_run._repair_tool_pairs(messages)
        self.assertEqual(count, 1)
        self.assertEqual(self._shapes(fixed), [
            ("user", None), ("assistant", ("a", "b")),
            ("tool", "a"), ("tool", "b"), ("user", None)])
        # 搬走的原件不能留在原地
        self.assertEqual(sum(1 for m in fixed if m.get("tool_call_id") == "b"), 1)

    def test_complete_history_untouched(self):
        messages = [{"role": "assistant", "tool_calls": [{"id": "z"}]},
                    {"role": "tool", "tool_call_id": "z"}]
        fixed, count = task_run._repair_tool_pairs(messages)
        self.assertEqual(count, 0)
        self.assertIs(fixed, messages)

    def test_idempotent(self):
        messages = [{"role": "assistant", "tool_calls": [{"id": "q"}]},
                    {"role": "user", "content": "next"}]
        fixed, _ = task_run._repair_tool_pairs(messages)
        _, count = task_run._repair_tool_pairs(fixed)
        self.assertEqual(count, 0)
