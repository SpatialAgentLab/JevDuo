"""Pinned SDK cleanup registration must not steal the caller's signal handlers."""

import signal
import unittest
from unittest.mock import Mock, patch

from jevduo.execution.initialization import _prepare_cleanup_registration


class HarnessInitializationTest(unittest.TestCase):
    def test_sdk_first_agent_keeps_harness_signal_ownership_and_registers_exit_cleanup_once(self):
        from nexau.archs.main_sub.utils.cleanup_manager import CleanupManager

        original = signal.getsignal(signal.SIGTERM)

        def owned_signal(_signum, _frame):
            pass

        try:
            signal.signal(signal.SIGTERM, owned_signal)
            with patch.object(CleanupManager, "_instance", None), patch("atexit.register") as register:
                _prepare_cleanup_registration()
                self.assertIs(signal.getsignal(signal.SIGTERM), owned_signal)
                manager = CleanupManager()
                self.assertTrue(manager._cleanup_registered)
                agent = Mock()
                manager.register_agent(agent)
                self.assertIs(signal.getsignal(signal.SIGTERM), owned_signal)
                calls = register.call_count
                self.assertEqual(calls, 2)
                _prepare_cleanup_registration()
                self.assertEqual(register.call_count, calls)
        finally:
            signal.signal(signal.SIGTERM, original)
