"""Clarification uses only the injected capability and the scoped parent runtime."""

import asyncio
import json
import os
import threading
import unittest
from unittest.mock import patch

from jevduo.core.config_base import FastRouterConfig
from jevduo.subagents.protocol import SubgoalIntent
from jevduo.subagents.user.subagent import UserClarificationSubagent
from tests import test_orchestration as fixtures

TARGET = "jevduo.subagents.user.subagent.call"


class UserServiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = fixtures.OrchestrationTest()
        await self.fixture.asyncSetUp()
        self.addCleanup(self.fixture.doCleanups)
        self.agent = UserClarificationSubagent({"methods": ["ask_user"]})
        self.answer = {"status": "ok", "result": {"answer": "An updated certificate is available."}}

    async def test_clarification_returns_answer_without_desktop_actions(self):
        self.fixture.factory.subagents.register(self.agent)
        contract = fixtures.contract(
            agent_id="user", allowed_tools=["ask_user"], agent_input={"question": "Which certificate?"}
        )
        with patch(TARGET, return_value=self.answer) as delivery:
            result = await self.fixture.run_script(
                [
                    {"action": "CONTINUE", "contract": contract.model_dump()},
                    {"action": "SUCCESS"},
                ]
            )
        self.assertEqual(result.status.value, "success")
        self.assertEqual(self.fixture.device.calls, [])
        self.assertEqual(self.fixture.rounds.state.orchestration.usage.tool_calls, 1)
        self.assertEqual(delivery.call_count, 1)
        self.assertIn("updated certificate", json.dumps(self.fixture.model.contexts[1]))

    async def test_router_clarifies_without_a_router_model_call(self):
        self.fixture.config.orchestration.fast_router = FastRouterConfig(
            enabled=True,
            verification_reserve_seconds=0,
        )
        self.fixture.config.orchestration.max_model_calls = 2
        self.fixture.factory.subagents.register(self.agent)
        intent = SubgoalIntent(
            subgoal_id="clarify",
            goal="Identify the certificate",
            success_criteria=["User identifies it"],
            budget={"max_model_calls": 0, "max_tool_calls": 1, "max_seconds": 10},
            user_question="Which certificate?",
        )
        with (
            patch(TARGET, return_value=self.answer),
            patch("jevduo.agents.desktop.runtime.fast_router.DecisionClient.from_env") as router,
        ):
            result = await self.fixture.run_script(
                [
                    {"action": "CONTINUE", "contract": intent.model_dump()},
                    {"action": "SUCCESS"},
                ]
            )
        self.assertEqual(result.status.value, "success")
        router.assert_not_called()
        self.assertEqual(result.steps[0].orchestration.routing[0].reason, "user_clarification")
        self.assertTrue(self.fixture.model.contexts[0]["can_ask_user"])

    async def test_error_reply_is_not_retried_or_fabricated(self):
        with patch(TARGET, return_value={"status": "error", "error": "service unavailable"}) as delivery:
            with self.assertRaisesRegex(RuntimeError, "service unavailable"):
                await self.agent.ask({"question": "Which file?"}, request=None)
        self.assertEqual(delivery.call_count, 1)

    async def test_cancellation_drains_the_original_question_without_resending(self):
        started, release, completed = threading.Event(), threading.Event(), threading.Event()

        def respond(*args, **kwargs):
            started.set()
            if not release.wait(5):
                raise TimeoutError("fixture stalled")
            completed.set()
            return self.answer

        with patch(TARGET, side_effect=respond) as delivery:
            task = asyncio.create_task(self.agent.ask({"question": "Which file?"}, request=None))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(completed.is_set())
        self.assertEqual(delivery.call_count, 1)

    async def test_expired_question_is_never_sent(self):
        with patch(TARGET) as delivery:
            with self.assertRaisesRegex(TimeoutError, "expired before dispatch"):
                await self.agent.ask({"question": "Which file?"}, request=None, max_seconds=0)
        delivery.assert_not_called()

    def test_service_requires_the_injected_capability(self):
        with patch.dict(os.environ, {}, clear=True):
            self.fixture.make_runtime([])
        self.assertNotIn("user", [spec.agent_id for spec in self.fixture.factory.subagents.specs()])
