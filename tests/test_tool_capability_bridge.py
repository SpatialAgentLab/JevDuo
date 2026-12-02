"""The injected bridge preserves argv and drains a single delivery on cancellation."""

import asyncio
import json
import os
import threading
import time
import unittest
from unittest.mock import patch

from jevduo.execution.tool_api import ToolDeliveryError, delivery_error_details, execute


class ToolCapabilityBridgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_argv_quotes_and_vm_response_survive_bridge(self):
        response = {"output": "receipt", "error": "", "returncode": 0}
        argv = ["/opt/jev/agent-desktop/bin/agent-desktop", "type", "quotes ' and spaces"]
        with (
            patch.dict(os.environ, {"JEVDUO_TOOL_API": json.dumps({"transport": "uds"})}),
            patch(
                "jevduo.execution.tool_api.call", return_value={"status": "ok", "result": response}
            ) as delivery,
        ):
            self.assertEqual(await execute(argv, timeout=30), response)
        arguments = delivery.call_args.args[2]
        import shlex

        self.assertEqual(shlex.split(arguments["command"]), argv)
        self.assertEqual(arguments["argv"], argv)
        self.assertEqual(delivery.call_count, 1)

    async def test_transport_and_validation_errors_keep_original_cause_without_resending(self):
        for error in (OSError("UDS connection reset"), ValueError("Tool response identity mismatch")):
            with (
                self.subTest(error=error),
                patch.dict(os.environ, {"JEVDUO_TOOL_API": "{}"}),
                patch("jevduo.execution.tool_api.call", side_effect=error) as delivery,
                self.assertRaises(ToolDeliveryError) as caught,
            ):
                await execute(["write", "private argument"], timeout=2)
            details = delivery_error_details(caught.exception)
            self.assertEqual(details["error_type"], type(error).__name__)
            self.assertIn(str(error), details["error_message"])
            self.assertNotIn("private argument", details["error_message"])
            self.assertIs(caught.exception.__cause__, error)
            self.assertEqual(delivery.call_count, 1)

    async def test_service_errors_keep_status_and_bounded_message_without_resending(self):
        for status in ("error", "delivery_uncertain"):
            with (
                self.subTest(status=status),
                patch.dict(os.environ, {"JEVDUO_TOOL_API": "{}"}),
                patch("jevduo.execution.tool_api.call", return_value={
                    "status": status, "error": "guest exec failed: " + "x" * 4000,
                    "result": {"output": "private output"},
                }) as delivery,
                self.assertRaises(ToolDeliveryError) as caught,
            ):
                await execute(["write"], timeout=2)
            details = delivery_error_details(caught.exception)
            self.assertEqual(details["tool_api_status"], status)
            self.assertEqual(details["error_type"], "ToolServiceError")
            self.assertIn("guest exec failed", details["error_message"])
            self.assertNotIn("private output", details["error_message"])
            self.assertLessEqual(len(details["error_message"]), 2000)
            self.assertEqual(delivery.call_count, 1)

    async def test_cancel_waits_for_original_delivery_without_resending(self):
        started, finished = threading.Event(), threading.Event()

        def deliver(*args, **kwargs):
            started.set()
            time.sleep(0.1)
            finished.set()
            return {"status": "ok", "result": {"returncode": 0}}

        with (
            patch.dict(os.environ, {"JEVDUO_TOOL_API": "{}"}),
            patch("jevduo.execution.tool_api.call", side_effect=deliver) as delivery,
        ):
            task = asyncio.create_task(execute(["true"], timeout=2))
            await asyncio.to_thread(started.wait, 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(finished.is_set())
        self.assertEqual(delivery.call_count, 1)
