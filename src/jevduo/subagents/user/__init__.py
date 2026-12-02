"""Clarification plugin enabled by the injected ask_user capability."""

from pydantic import BaseModel, ConfigDict

from jevduo.subagents.protocol import BaseSubagentPlugin


class UserConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserClarificationPlugin(BaseSubagentPlugin):
    name = "user"
    config_model = UserConfig

    def is_enabled(self, config, ctx):
        return bool(ctx.tool_api and "ask_user" in ctx.tool_api.get("methods", []))

    def build(self, config, ctx):
        from .subagent import UserClarificationSubagent

        return UserClarificationSubagent(ctx.tool_api)


plugin = UserClarificationPlugin()
