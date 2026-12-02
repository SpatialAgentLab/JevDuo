"""Crash recovery retains uncertain effects independently of diagnostic trajectories."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from jevduo.agentkit.orchestration.recovery import interrupted_delivery, unresolved_history
from jevduo.agentkit.orchestration.runtime import Journal, RunBudget, ScopedRuntime, read_records
from jevduo.core.config_base import OrchestrationConfig
from jevduo.subagents.protocol import OrchestrationState, SubagentRequest
from tests import test_orchestration as fixtures


class DeliveryRecoveryTest(unittest.IsolatedAsyncioTestCase):
    async def test_redacted_tool_intent_survives_unclean_interruption_before_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = OrchestrationState(round_num=1, started_at=time.time())
            journal = Journal(Path(tmp) / "journal.jsonl")
            entered = asyncio.Event()

            async def deliver(name, arguments):
                entered.set()
                await asyncio.Event().wait()

            request = SubagentRequest(
                session_id="test",
                round_num=1,
                attempt_id="attempt",
                task="test",
                contract=fixtures.contract(allowed_tools=["write"]),
                observation={},
            )
            scoped = ScopedRuntime(
                request, RunBudget(OrchestrationConfig(), state, journal), AsyncMock(), deliver, AsyncMock()
            )
            task = asyncio.create_task(scoped.execute("write", {"text": "private value"}, sensitive=True))
            await asyncio.wait_for(entered.wait(), 2)
            summary = interrupted_delivery(read_records(journal.path), "attempt")
            self.assertTrue(summary["unresolved_delivery"])
            self.assertNotIn("private value", journal.path.read_text())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await scoped.close()

    async def test_sensitive_confirmed_receipt_keeps_delivery_without_private_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = OrchestrationState(round_num=1, started_at=time.time())
            journal = Journal(Path(tmp) / "journal.jsonl")
            request = SubagentRequest(
                session_id="test",
                round_num=1,
                attempt_id="attempt",
                task="test",
                contract=fixtures.contract(allowed_tools=["write"]),
                observation={},
            )
            result = {
                "ok": True,
                "data": {"value": "private value", "disposition": {"delivery": "delivered_verified"}},
            }
            scoped = ScopedRuntime(
                request,
                RunBudget(OrchestrationConfig(), state, journal),
                AsyncMock(),
                AsyncMock(return_value=result),
                AsyncMock(),
            )
            self.assertEqual(await scoped.execute("write", {}, sensitive=True), result)
            records = list(read_records(journal.path))
            self.assertEqual(records[-1]["result"]["delivery"], "delivered_verified")
            self.assertFalse(interrupted_delivery(iter(records), "attempt")["unresolved_delivery"])
            self.assertNotIn("private value", journal.path.read_text())
            await scoped.close()

    def test_readonly_queries_and_explicit_non_delivery_do_not_authorize_mutation_replay(self):
        for readonly, delivery, unresolved in (
            (True, None, False),
            (False, "not_delivered", False),
            (False, "delivery_uncertain", True),
            (False, "delivered_unverified", True),
        ):
            with self.subTest(readonly=readonly, delivery=delivery):
                records = [{"attempt_id": "test", "event": "tool_started", "readonly": readonly}]
                if delivery is not None:
                    records.append(
                        {
                            "attempt_id": "test",
                            "event": "tool_finished",
                            "result": {"redacted": True, "delivery": delivery},
                        }
                    )
                self.assertEqual(interrupted_delivery(records, "test")["unresolved_delivery"], unresolved)

    def test_unresolved_history_requires_an_explicit_boolean_delivery_flag(self):
        for summary, unresolved in (
            ({"unresolved_delivery": True}, True),
            ({"unresolved_delivery": False, "unsafe_to_replay": [{"operation": "CLICK"}]}, False),
            ({"unsafe_to_replay": True}, False),
            ({"unresolved_delivery": "false"}, False),
            ({"unresolved_delivery": 1}, False),
            ([], False),
        ):
            with self.subTest(summary=summary):
                history = [{"subagent_result": {"summary": json.dumps(summary)}}]
                self.assertEqual(unresolved_history(history), unresolved)
        self.assertFalse(unresolved_history([{"subagent_result": {"summary": "not JSON"}}]))
