"""Injected model transports preserve Gateway prefixes, including empty keys."""

import asyncio
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from openai import OpenAI

from jevduo.agentkit.orchestration.decisions import DecisionClient
from jevduo.choice_model.chat import ChatDecisionModel, ChatDecisionSettings
from jevduo.execution.model_endpoint import apply_model_endpoint
from jevduo.subagents.gui_jev.config import GuiJevDecisionConfig
from jevduo.subagents.gui_jev.subagent import _Bridge


class ModelEndpointTest(unittest.TestCase):
    def test_default_chat_endpoint_preserves_configured_typesafe_backend(self):
        original = {
            "model": {"model": "old", "base_url": "http://unused.invalid"},
            "harness": {"orchestration": {"subagents": {
                "gui_jev": {"enabled": True, "decision": {"backend": "typesafe"}},
            }}},
        }
        endpoint = {"default": {
            "base_url": "http://127.0.0.1:8080/v1/session", "route": "slow-route", "api_key": "",
        }}
        config, credentials = apply_model_endpoint(original, {"TYPESAFE_API_KEY": "fixture-key"}, endpoint)
        self.assertEqual(
            config["harness"]["orchestration"]["subagents"]["gui_jev"]["decision"],
            {"backend": "typesafe"},
        )
        self.assertEqual(credentials["TYPESAFE_API_KEY"], "fixture-key")
        self.assertEqual(config["model"]["model"], "slow-route")
        self.assertNotIn("JEVDUO_ROUTER_ENDPOINT", credentials)
        with patch.dict(os.environ, {
            **credentials, "TYPESAFE_BASE_URL": "http://127.0.0.1:8081/v1/systemone",
            "TYPESAFE_MODEL": "jev-latest",
        }, clear=True):
            router = DecisionClient.from_env()
            self.assertEqual(router.config.model, "jev-latest")
            self.assertEqual(router.config.endpoint, "http://127.0.0.1:8081/v1/systemone")
            self.assertEqual(getattr(router.config, "backend", "typesafe"), "typesafe")
        self.assertEqual(original["model"]["model"], "old")

    def test_configured_chat_backend_still_inherits_default_endpoint(self):
        original = {
            "harness": {"orchestration": {"subagents": {
                "gui_jev": {"enabled": True, "decision": {"backend": "chat_completions"}},
            }}},
        }
        endpoint = {"default": {
            "base_url": "http://127.0.0.1:8080/v1/session", "route": "chat-route", "api_key": "",
        }}
        config, credentials = apply_model_endpoint(original, {}, endpoint)
        decision = config["harness"]["orchestration"]["subagents"]["gui_jev"]["decision"]
        self.assertEqual(decision["backend"], "chat_completions")
        self.assertEqual(decision["model"], "chat-route")
        self.assertEqual(decision["base_url"], endpoint["default"]["base_url"])
        self.assertEqual(credentials["JEVDUO_JEV_CHAT_API_KEY"], "")

    def test_all_agent_roles_use_session_prefix_and_empty_key(self):
        calls = []
        answer = {"answers": {"ready": {"type": "noul", "noul": 1.0}}}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, body["model"], self.headers.get("Authorization")))
                response = {
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 1,
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": json.dumps(answer)},
                        }
                    ],
                }
                data = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        prefix = f"http://127.0.0.1:{server.server_port}/v1/sessions/fixture"
        endpoint = {
            "default": {"base_url": prefix, "route": "slow-route", "api_key": ""},
            "roles": {"gui_jev": {"route": "gui-route"}, "fast_router": {"route": "router-route"}},
        }
        original = {
            "model": {"model": "old", "base_url": "http://unused.invalid"},
            "harness": {"orchestration": {"subagents": {"gui_jev": {"enabled": True}}}},
        }
        config, credentials = apply_model_endpoint(original, {}, endpoint)
        request = {"questions": {"ready": {"type": "noul"}}}

        async def metered(model, callback):
            return await callback()

        async def post(spec, **kwargs):
            return await _Bridge.post_model(bridge, spec, **kwargs)

        bridge = SimpleNamespace(
            call=lambda callback: asyncio.run(callback()),
            post_model=post,
            runtime=SimpleNamespace(call_model=metered),
            decision_id="fixture",
            trajectory=None,
            record=lambda *a, **kw: None,
            wire_response=lambda *a, **kw: None,
        )
        try:
            with OpenAI(
                base_url=config["model"]["base_url"],
                api_key=credentials["JEVDUO_API_KEY"],
                http_client=httpx.Client(trust_env=False),
                max_retries=0,
            ) as client:
                client.chat.completions.create(
                    model=config["model"]["model"], messages=[{"role": "user", "content": "test"}]
                )
            with patch.dict(os.environ, credentials):
                gui = GuiJevDecisionConfig.model_validate(
                    config["harness"]["orchestration"]["subagents"]["gui_jev"]["decision"]
                )
                self.assertEqual(
                    ChatDecisionModel(bridge, ChatDecisionSettings.from_env(gui)).ask(request), answer
                )
                router = DecisionClient.from_env()
                self.assertEqual(asyncio.run(router.ask(request, metered)), answer)
            self.assertEqual(
                calls,
                [
                    ("/v1/sessions/fixture/chat/completions", name, None)
                    for name in ("slow-route", "gui-route", "router-route")
                ],
            )
            self.assertEqual(original["model"]["base_url"], "http://unused.invalid")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
