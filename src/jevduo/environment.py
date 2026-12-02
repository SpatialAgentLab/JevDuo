# Modified for the standalone JevDuo distribution.
"""Read explicitly configured environment values for the standalone runtime."""

from __future__ import annotations

import os
from collections.abc import Mapping


def getenv(name: str, default=None, *, environment: Mapping | None = None):
    values = os.environ if environment is None else environment
    return values.get(name, default)
