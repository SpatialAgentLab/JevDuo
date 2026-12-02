"""Ensure comparison keeps semantic changes and identity correlations visible."""

from __future__ import annotations

import copy
import unittest

from tests.replay.transcript import normalize


class TranscriptTest(unittest.TestCase):
    def test_identity_aliases_and_nested_json_paths_are_stable(self):
        left = {
            "observation_id": "first",
            "attempt_id": "attempt",
            "evidence_refs": ["first"],
            "summary": '{"screenshot_path":"/old/first.png","elapsed_seconds":0.01}',
        }
        right = {
            "observation_id": "second",
            "attempt_id": "other",
            "evidence_refs": ["second"],
            "summary": '{"screenshot_path":"/new/second.png","elapsed_seconds":0.02}',
        }
        self.assertEqual(normalize(left, "/old", "http://one"), normalize(right, "/new", "http://two"))
        right["evidence_refs"] = ["unrelated"]
        self.assertNotEqual(normalize(left, "/old", ""), normalize(right, "/new", ""))

    def test_prompt_command_model_and_budget_changes_remain_visible(self):
        original = {
            "prompt": "Keep exact content",
            "command": ["set-value", "@s1:e1", "text"],
            "model": "selected-model",
            "budget": {"max_model_calls": 10, "max_seconds": 30},
        }
        for key, value in (
            ("prompt", "Changed"),
            ("command", ["set-value", "@s1:e1", "other"]),
            ("model", "other"),
            ("budget", {"max_model_calls": 9, "max_seconds": 30}),
        ):
            with self.subTest(key=key):
                changed = copy.deepcopy(original)
                changed[key] = value
                self.assertNotEqual(
                    normalize(original, "/tmp/root", "http://one"),
                    normalize(changed, "/tmp/root", "http://one"),
                )
