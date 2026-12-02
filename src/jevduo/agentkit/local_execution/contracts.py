"""Callback contract shared with verification capture."""
from collections.abc import Awaitable, Callable
from jevduo.core.json_types import JsonObject
from .result_blocks import RemoteToolDispatchResult

ExternalToolDispatcher = Callable[[list[JsonObject]], Awaitable[RemoteToolDispatchResult]]
