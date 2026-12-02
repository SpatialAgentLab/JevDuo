import unittest

from cua_contracts.protocol import ProtocolError

from jevduo.execution.desktop_policy import validate_desktop_policy


class DesktopPolicyTest(unittest.TestCase):
    def harness(self, value):
        return {"orchestration": {"subagents": {
            "gui_jev": {"enabled": True, "options": {"follow_owned_dialogs": value}}
        }}}

    def test_available_capability_does_not_enable_policy(self):
        harness = self.harness(False)
        validate_desktop_policy(harness, {"tool_version": {"capabilities": ["list-windows --owned-by"]}})
        options = harness["orchestration"]["subagents"]["gui_jev"]["options"]
        self.assertIs(options["follow_owned_dialogs"], False)

    def test_enabled_policy_requires_exact_advertised_capability(self):
        for desktop in ({}, {"tool_version": {"capabilities": []}},
                        {"tool_version": {"capabilities": ["owned-by"]}}):
            with self.subTest(desktop=desktop), self.assertRaises(ProtocolError):
                validate_desktop_policy(self.harness(True), desktop)
        validate_desktop_policy(self.harness(True), {
            "tool_version": {"capabilities": ["list-windows --owned-by"]},
        })

    def test_auto_and_coerced_booleans_are_rejected(self):
        for value in ("auto", "false", "true", 0, 1, None):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                validate_desktop_policy(self.harness(value), {})
