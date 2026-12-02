# Modified for the standalone JevDuo distribution.
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexau.core.messages import Message, Role, TextBlock

from jevduo.agentinfra.context.adapters.ump import UMPContextProjector
from jevduo.agentkernel.context.domain.enums import RetentionClass
from jevduo.agentkernel.working_memory import WorkingMemoryStore
from jevduo.environment import getenv


class NamespaceTest(unittest.TestCase):
    def test_environment_preserves_explicit_values_and_uses_defaults_only_when_absent(self):
        with patch.dict(os.environ, {"JEVDUO_MODEL_STEP_TIMEOUT_SECONDS": "30"}, clear=True):
            self.assertEqual(getenv("JEVDUO_MODEL_STEP_TIMEOUT_SECONDS"), "30")
            os.environ["JEVDUO_MODEL_STEP_TIMEOUT_SECONDS"] = ""
            self.assertEqual(getenv("JEVDUO_MODEL_STEP_TIMEOUT_SECONDS", "60"), "")
            del os.environ["JEVDUO_MODEL_STEP_TIMEOUT_SECONDS"]
            self.assertEqual(getenv("JEVDUO_MODEL_STEP_TIMEOUT_SECONDS", "60"), "60")

    def test_environment_mapping_is_read_without_falling_back_to_process_values(self):
        with patch.dict(os.environ, {"JEVDUO_MODEL_STEP_TIMEOUT_SECONDS": "30"}, clear=True):
            self.assertEqual(getenv("JEVDUO_MODEL_STEP_TIMEOUT_SECONDS", "60", environment={}), "60")
            self.assertEqual(getenv("JEVDUO_MODEL_STEP_TIMEOUT_SECONDS", environment={
                "JEVDUO_MODEL_STEP_TIMEOUT_SECONDS": "45",
            }), "45")

    def test_memory_and_checkpoint_flags_stay_pinned(self):
        for name in (
            "jevduo_working_memory",
            "jevduo_context_checkpoint",
        ):
            message = Message(role=Role.USER, content=[TextBlock(text="remember")], metadata={name: True})
            with self.subTest(name=name):
                projected = UMPContextProjector(policy_profile="desktop", recent_iterations=4).project(
                    [message]
                )
                self.assertEqual(projected[0].retention, RetentionClass.PINNED)
                self.assertEqual(message.metadata, {name: True})

    def test_memory_replacement_keeps_original_record_unchanged(self):
        old = Message(
            role=Role.USER, content=[TextBlock(text="old")], metadata={"jevduo_working_memory": True}
        )
        task = Message(role=Role.USER, content=[TextBlock(text="task")])
        with tempfile.TemporaryDirectory() as temporary:
            store = WorkingMemoryStore(Path(temporary))
            with patch.object(
                store,
                "active_entries",
                return_value=[
                    {
                        "key": "fixture",
                        "kind": "fact",
                        "text": "remember",
                        "reason": "fixture",
                    }
                ],
            ):
                messages = store.inject([task, old], round_num=1)
        self.assertEqual(len(messages), 2)
        self.assertTrue(messages[1].metadata["jevduo_working_memory"])
        self.assertEqual(old.metadata, {"jevduo_working_memory": True})
