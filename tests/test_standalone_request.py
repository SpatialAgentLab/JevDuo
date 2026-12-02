import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cua_contracts.protocol import read

from jevduo.execution.requests import create_request


class StandaloneRequestTest(unittest.TestCase):
    def test_injected_slow_endpoint_preserves_native_jev_backend(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=True):
            root = Path(temporary) / "invocation"
            endpoint = {"default": {"base_url": "http://gateway.test/v1/sessions/example",
                                    "route": "test-route", "api_key": ""}}
            path = create_request(root, endpoint="http://127.0.0.1:5000", desktop_instance_id="desktop",
                                  query="fixture", model_endpoint=endpoint)
            request = read(path, "request")
            config = json.loads(Path(request["config_path"]).read_text())
            credentials = json.loads(Path(request["credentials_path"]).read_text())
            self.assertEqual(request["protocol_version"], "1.1")
            self.assertEqual(request["model_endpoint"], endpoint)
            self.assertEqual(config["model"]["base_url"], endpoint["default"]["base_url"])
            self.assertEqual(config["model"]["model"], "test-route")
            self.assertEqual(credentials["JEVDUO_API_KEY"], "")
            self.assertNotIn("JEVDUO_JEV_CHAT_API_KEY", credentials)
            decision = config["harness"]["orchestration"]["subagents"]["gui_jev"]["decision"]
            self.assertEqual(decision["backend"], "typesafe")

    def test_default_registry_uses_private_environment_keys_and_clamps_budget(self):
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.dict(os.environ, {
                "JEVDUO_KIMI_API_KEY": "fixture-private-key",
                "TYPESAFE_API_KEY": "fixture-native-key",
            }, clear=True),
        ):
            root = Path(temporary) / "invocation"
            path = create_request(
                root,
                endpoint="http://127.0.0.1:5000",
                desktop_instance_id="desktop",
                query="fixture",
                cycles=2,
                seconds=90,
            )
            request = read(path, "request")
            config = json.loads(Path(request["config_path"]).read_text())
            credentials = Path(request["credentials_path"])
            private = json.loads(credentials.read_text())
            self.assertEqual(credentials.stat().st_mode & 0o777, 0o600)
            self.assertEqual(private["JEVDUO_API_KEY"], "fixture-private-key")
            self.assertNotIn("JEVDUO_JEV_CHAT_API_KEY", private)
            self.assertEqual(private["TYPESAFE_API_KEY"], "fixture-native-key")
            self.assertNotIn("fixture-private-key", json.dumps(config))
            self.assertNotIn("fixture-native-key", json.dumps(config))
            self.assertEqual(config["model"]["model"], "k3.1-pro")
            self.assertEqual(request["desktop"]["agent_desktop_path"],
                             "/opt/jev/agent-desktop/bin/agent-desktop")
            self.assertEqual(config["harness"]["orchestration"]["subagents"]["gui_jev"]["desktop"]["binary"],
                             request["desktop"]["agent_desktop_path"])
            self.assertEqual(request["remaining_budget"]["cycles"], 2)
            self.assertEqual(request["remaining_budget"]["seconds"], 90)
            self.assertFalse(config["harness"]["orchestration"]["fast_router"]["enabled"])
            with self.assertRaises(FileExistsError):
                create_request(
                    root, endpoint="http://127.0.0.1:5000", desktop_instance_id="desktop", query="other"
                )
