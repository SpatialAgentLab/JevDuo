"""Built-in decision wire protocols; retry policy belongs to each caller."""

from .backends.chat_completions import ChatCompletionsBackend
from .backends.typesafe import TypeSafeBackend
from .protocol import DecisionBackend

BACKENDS: dict[str, DecisionBackend] = {
    "typesafe": TypeSafeBackend(),
    "chat_completions": ChatCompletionsBackend(),
}


def get_backend(name: str) -> DecisionBackend:
    return BACKENDS[name]
