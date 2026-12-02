"""Native accessibility executor and its model/desktop preparation hooks."""

import os
from copy import deepcopy

from jevduo.subagents.protocol import BaseSubagentPlugin

from .config import GuiJevConfig


class GuiJevPlugin(BaseSubagentPlugin):
    name = "gui_jev"
    budget_key = "gui_jev"
    config_model = GuiJevConfig

    def build(self, config, ctx):
        from .subagent import JevSubagent

        return JevSubagent(config, ctx.desktop)

    def desktop_tools(self, config):
        return ("agent-desktop",) if config.get("enabled") else ()

    def prepare_desktop(self, config, desktop):
        from cua_contracts.protocol import ProtocolError

        config = deepcopy(config)
        follow = config.get("options", {}).get("follow_owned_dialogs", False)
        if type(follow) is not bool:
            raise ProtocolError("follow_owned_dialogs must be true or false")
        version = desktop.get("tool_version")
        capabilities = version.get("capabilities", []) if version is not None else []
        if not isinstance(capabilities, list) or any(not isinstance(c, str) for c in capabilities):
            raise ProtocolError("Desktop tool capabilities must be strings")
        if config.get("enabled", False) and follow and "list-windows --owned-by" not in capabilities:
            raise ProtocolError("follow_owned_dialogs requires CLI capability: list-windows --owned-by")
        path = desktop.get("agent_desktop_path")
        if path is not None:
            config.setdefault("desktop", {})["binary"] = path
        return config

    def prepare_models(self, config, *, registry, credentials, model_endpoint):
        from jevduo.execution.bindings import _key, select_model
        from jevduo.execution.model_endpoint import endpoint_role

        config, credentials = deepcopy(config), dict(credentials)
        for name in ("TYPESAFE_API_KEY", "TYPESAFE_MODEL", "TYPESAFE_BASE_URL", "TYPESAFE_ALLOW_HTTP"):
            if name not in credentials and name in os.environ:
                credentials[name] = os.environ[name]
        decision = config.get("decision", {})
        key_name = decision.get("api_key_env", "JEVDUO_JEV_CHAT_API_KEY")
        if key_name not in credentials and key_name in os.environ:
            credentials[key_name] = os.environ[key_name]
        # A default Chat endpoint must not change the TypeSafe wire protocol.
        # An explicit role binding can still deliberately replace this backend.
        endpoint_override = model_endpoint and (
            decision.get("backend", "typesafe") == "chat_completions"
            or self.name in model_endpoint.get("roles", {})
        )
        if config.get("enabled") and endpoint_override:
            selected = endpoint_role(model_endpoint, self.name)
            decision = {
                **decision,
                "backend": "chat_completions",
                "base_url": selected["base_url"],
                "model": selected["route"],
                "api_key_env": "JEVDUO_JEV_CHAT_API_KEY",
            }
            credentials["JEVDUO_JEV_CHAT_API_KEY"] = selected.get("api_key", "")
            config["decision"] = decision
        if config.get("enabled") and decision.get("backend", "typesafe") == "chat_completions":
            if not decision.get("base_url") and registry is not None:
                _, api = select_model({"models": registry}, decision.get("model"))
                decision = {
                    "timeout_seconds": float(api.get("timeout_seconds", 60)),
                    "max_retries": int(api.get("max_retries", 0)),
                    "reasoning_effort": api.get("reasoning_effort"),
                    "direct_api": bool(api.get("direct_api", False)),
                    **decision,
                    "model": api["model"],
                    "base_url": api["base_url"],
                    "api_key_env": "JEVDUO_JEV_CHAT_API_KEY",
                }
                credentials["JEVDUO_JEV_CHAT_API_KEY"] = credentials.get("JEVDUO_JEV_CHAT_API_KEY") or _key(
                    api, {**os.environ, **credentials}
                )
                config["decision"] = decision
            if decision.get("base_url"):
                return (
                    config,
                    credentials,
                    {
                        self.name: {
                            "base_url": decision["base_url"],
                            "route": decision["model"],
                            "api_key": credentials.get(
                                decision.get("api_key_env", "JEVDUO_JEV_CHAT_API_KEY"), ""
                            ),
                            "direct_api": decision.get("direct_api", True),
                        }
                    },
                )
        return config, credentials, {}


plugin = GuiJevPlugin()
