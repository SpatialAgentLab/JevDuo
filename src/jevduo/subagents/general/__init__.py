"""General screenshot and shell executor plugin."""

from jevduo.subagents.protocol import BaseSubagentPlugin

from .config import GeneralSubagentConfig


class GeneralPlugin(BaseSubagentPlugin):
    name = "general"
    budget_key = "general"
    config_model = GeneralSubagentConfig

    def build(self, config, ctx):
        from .subagent import GeneralSubagent

        return GeneralSubagent(config, ctx.desktop)


plugin = GeneralPlugin()
