"""Scripted desktop shared by unit tests and the loopback replay server.

Extracted unchanged from the cf264a7 Jev integration fixture.
"""

from __future__ import annotations

import copy
import json

import httpx

from jevduo.subagents.gui_jev.jev_desktop.desktop import CATALOG


def success(data=None):
    return {"ok": True, "data": {"disposition": {"delivery": "delivered_verified"}, **(data or {})}}


def failure(*, safe=False):
    return {
        "ok": False,
        "error": {
            "code": "ACTION_FAILED",
            "disposition": {
                "delivery": "not_delivered" if safe else "delivery_uncertain",
                "retry": "safe" if safe else "unsafe",
            },
        },
    }


class ScriptedHTTP:
    def __init__(self):
        self.commands, self.decisions, self.urls = [], [], []
        self.raw_commands = []
        self.capabilities = ["SetValue"]
        self.choices = iter(["1", "TYPE_TEXT", "DONE"])
        self.application_choices = iter(["app_0"])
        self.window = {
            "id": "w1",
            "title": "Document",
            "app_name": "Fixture",
            "pid": 100,
            "process_instance": "fixture:1",
        }
        self.windows = [copy.deepcopy(self.window)]
        self.apps = [{"name": "Fixture", "pid": 100, "process_instance": "fixture:1"}]
        self.catalog = [{"id": "fixture.desktop", "name": "Fixture"}]
        self.launch_data = {
            "app": "Fixture",
            "pid": 100,
            "process_instance": "fixture:1",
            "window": self.window,
        }
        self.launch_failure = self.after_launch_windows = self.after_launch_apps = None
        self.focus_failure = None
        self.window_refreshes = None
        self.launched = False
        self.launch_ready = self.launch_release = None
        self.model_pause_after = 3
        self.value, self.clipboard = "private-old-value", "original clipboard"
        self.focused = False
        self.set_failure, self.bad_snapshot = None, False
        self.model_ready = self.model_release = self.write_ready = self.write_release = None
        self.paste_ready = self.paste_release = None
        self.statuses = []
        self.cleanup_failure = False
        self.no_window = False
        self.snapshot_tree = None
        self.chat_requests = []
        self.chat_finish_reason = "stop"
        self.chat_usage = None

    async def __call__(self, request):
        body = json.loads(request.content)
        self.urls.append(str(request.url))
        if request.url.host in {"jev.example", "chat.example"}:
            chat = request.url.host == "chat.example"
            if chat:
                self.chat_requests.append(copy.deepcopy(body))
                body = {**json.loads(body["messages"][1]["content"]), "model": body["model"]}
            self.decisions.append(body)
            if self.statuses:
                return httpx.Response(self.statuses.pop(0), json={})
            question = next(iter(body["questions"]))
            if self.model_ready is not None and len(self.decisions) >= self.model_pause_after:
                self.model_ready.set()
                await self.model_release.wait()
            if body["questions"][question]["type"] == "noul":
                answer = {"type": "noul", "noul": 0.0}
            else:
                choice = next(self.application_choices if question == "application" else self.choices)
                answer = {"type": "choice", "choice": choice, "confidence": 0, "probabilities": {choice: 1}}
            result = {"answers": {question: answer}}
            if chat:
                result = {
                    "choices": [
                        {
                            "finish_reason": self.chat_finish_reason,
                            "message": {"role": "assistant", "content": json.dumps(result)},
                        }
                    ]
                }
                if self.chat_usage is not None:
                    result["usage"] = self.chat_usage
            return httpx.Response(200, json=result)
        assert request.url.host == "current-vm"
        assert body["shell"] is False
        argv = body["command"]
        if argv[0] == "python3":
            self.commands.append(["catalog"])
            assert argv[1:] == ["-c", CATALOG]
            result = success({"apps": self.catalog})
            return httpx.Response(200, json={"output": json.dumps(result), "returncode": 0})
        assert argv[0] == "/vm/agent-desktop"
        self.raw_commands.append(copy.deepcopy(argv))
        args = argv[1:]
        headed = False
        while args:
            if args[0] in ("--session", "--agent-id"):
                args = args[2:]
            elif args[0] == "--headed":
                headed = True
                args = args[1:]
            else:
                break
        self.commands.append(copy.deepcopy(args))
        command = args[0]
        result = success()
        if command == "snapshot":
            result = success(
                {
                    "app": "Fixture",
                    "window": {
                        "id": args[args.index("--window-id") + 1] if "--window-id" in args else "w1",
                        "title": "Document",
                    },
                    "complete": True,
                    "tree": {
                        "role": "window",
                        "children": [
                            {
                                "ref_id": "@s1:e1",
                                "role": "textfield",
                                "name": "Body",
                                "available_actions": self.capabilities,
                                "value": self.value,
                                "states": ["focused"] if self.focused else [],
                                "bounds": {"x": 1, "y": 2, "width": 10, "height": 20},
                            }
                        ],
                    },
                }
            )
            if self.snapshot_tree is not None:
                result["data"]["tree"] = copy.deepcopy(self.snapshot_tree)
            if self.bad_snapshot:
                result["data"]["tree"]["children"][0]["name"] = "Different field"
        elif command == "list-surfaces":
            result = success({"surfaces": []})
        elif command == "set-value":
            if self.write_ready is not None:
                self.write_ready.set()
                await self.write_release.wait()
            if self.set_failure is not None:
                result = self.set_failure
            else:
                self.value = args[2]
                if headed and "SetValue" not in self.capabilities:
                    result = success({"details": {"route": "physical_text_replacement"}})
        elif command == "cursor-overlay" and args[1] == "disable" and self.cleanup_failure:
            result = failure()
        elif command == "clipboard-get":
            result = success({"type": "text", "text": self.clipboard})
        elif command == "clipboard-clear":
            self.clipboard = ""
        elif command == "clipboard-set":
            if self.cleanup_failure and args[1] == "original clipboard":
                result = failure()
            else:
                self.clipboard = args[2] if args[1] == "--" else args[1]
        elif command == "focus":
            self.focused = True
        elif command == "press":
            if args[1] == "ctrl+c":
                self.clipboard = self.value
            elif args[1] == "ctrl+v":
                self.value = self.clipboard
                if self.paste_ready is not None:
                    self.paste_ready.set()
                    await self.paste_release.wait()
        elif command == "get":
            result = success({"value": self.value})
        elif command == "session":
            result = success({"session_id": "cursor-session"})
        elif command == "status":
            result = success({"platform": "linux"})
        elif command == "list-apps":
            result = success({"apps": self.apps})
        elif command == "list-windows":
            if self.launched and self.window_refreshes is not None:
                self.windows = next(self.window_refreshes)
            result = {"ok": True, "data": self.windows}
        elif command == "focus-window":
            result = self.focus_failure or success()
        elif command == "launch":
            if self.launch_ready is not None:
                self.launch_ready.set()
                await self.launch_release.wait()
            self.no_window = False
            self.launched = True
            if self.after_launch_windows is not None:
                self.windows = self.after_launch_windows
            if self.after_launch_apps is not None:
                self.apps = self.after_launch_apps
            result = self.launch_failure or success(self.launch_data)
        if command == "snapshot" and self.no_window:
            result = {"ok": False, "error": {"code": "WINDOW_NOT_FOUND"}}
        return httpx.Response(
            200, json={"output": json.dumps(result), "returncode": 0 if result["ok"] else 1}
        )
