import json
import os
import unittest
from unittest.mock import patch

from jevduo.subagents.gui_jev.jev_desktop import ChatTextModel, TextModelError, TextRequest
from jevduo.subagents.gui_jev.jev_desktop.text_model import read_text
from jevduo.subagents.gui_jev.jev_desktop.text_request import build_text_request

from .http_support import server
from .support import node


def completion(text="Generated title", **message):
    return {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": text, **message}}]
    }


class TextModelTests(unittest.TestCase):
    def test_http_payload_auth_and_exact_content(self):
        sent = []
        text = '  月球\n"未来"  '

        def dispatch(path, body, headers):
            sent.append((path, body, headers["Authorization"]))
            return 200, completion(text)

        request = TextRequest("write a title", {"what": "Title"}, {"app": "Fixture"}, [])
        with server(dispatch) as url:
            writer = ChatTextModel("text-key", model="writer-fixture", endpoint=url + "/v1/chat/completions")
            self.assertEqual(writer.generate(request), text)
        self.assertEqual(len(sent), 1)
        path, body, auth = sent[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer text-key")
        self.assertEqual(body["model"], "writer-fixture")
        self.assertFalse(body["stream"])
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        context = json.loads(body["messages"][1]["content"])
        self.assertEqual(
            context,
            {
                "goal": request.goal,
                "field": request.field,
                "screen": request.screen,
                "history": [],
                "operation": "TYPE_TEXT",
            },
        )
        self.assertNotIn("tools", body)

    def test_incomplete_refused_or_tool_responses_are_not_insertable_text(self):
        invalid = [
            None,
            [],
            {},
            {"choices": []},
            {"choices": [None]},
            completion(content=None),
            completion(tool_calls=[{"id": "tool"}]),
            completion(function_call={"name": "tool"}),
            completion(refusal="private refusal"),
            completion(content=[{"type": "text", "text": "partial"}]),
            {"choices": [completion()["choices"][0], completion()["choices"][0]]},
        ]
        for reason in (None, "length", "tool_calls", "function_call", "content_filter"):
            invalid.append(
                {
                    "choices": [
                        {
                            "finish_reason": reason,
                            "message": {"role": "assistant", "content": "private incomplete text"},
                        }
                    ]
                }
            )
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(TextModelError) as caught:
                    read_text(value)
                self.assertNotIn("private", str(caught.exception))
        for value in ("", " \n "):
            self.assertIsNone(read_text(completion(value)))

    def test_http_failures_keep_status_without_echoing_provider_content(self):
        for status, payload in ((401, b"private echoed request"), (302, {}), (200, b"private invalid JSON")):
            with self.subTest(status=status):
                calls = []

                def dispatch(*args, calls=calls, status=status, payload=payload):
                    calls.append(args)
                    return status, payload

                with server(dispatch) as url:
                    with self.assertRaises(TextModelError) as caught:
                        ChatTextModel("text-key", model="writer", endpoint=url).generate(
                            TextRequest("goal", {}, {}, [])
                        )
                self.assertEqual(len(calls), 1)
                self.assertNotIn("private", str(caught.exception))
                if status == 401:
                    self.assertIn("HTTP 401", str(caught.exception))

    def test_optional_configuration_and_explicit_overrides(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(ChatTextModel.from_env())
            with self.assertRaisesRegex(ValueError, "must name a model"):
                ChatTextModel.from_env(endpoint="http://localhost:9/chat/completions")
        with patch.dict(
            os.environ,
            {
                "TEXT_MODEL": "env-model",
                "TEXT_MODEL_API_KEY": "text-key",
                "TEXT_MODEL_BASE_URL": "invalid overridden endpoint",
            },
            clear=True,
        ):
            writer = ChatTextModel.from_env(
                model="explicit-model", endpoint="http://localhost:9/chat/completions"
            )
            self.assertEqual(writer.model, "explicit-model")
            self.assertEqual(writer.api_key, "text-key")
            with self.assertRaisesRegex(ValueError, "TEXT_MODEL_BASE_URL"):
                ChatTextModel.from_env()
        with self.assertRaisesRegex(ValueError, "TEXT_MODEL_API_KEY"):
            ChatTextModel(None, model="writer", endpoint="https://provider.example/chat/completions")

    def test_no_values_and_history_exclude_action_payloads(self):
        n = node(value="PRIVATE-FIELD-VALUE")
        screen = {"app": "Fixture", "context": [{"role": "textfield", "value": "PRIVATE-CONTEXT"}]}
        history = [
            {
                "step": 1,
                "operation": "TYPE_TEXT",
                "argv": ["private payload"],
                "details": {"value": "private payload"},
            }
        ]
        request = build_text_request("goal", screen, n, history, values=False)
        self.assertNotIn("PRIVATE", str(request))
        self.assertNotIn("private payload", str(request))
        self.assertEqual(request.history, [{"step": 1, "operation": "TYPE_TEXT"}])
