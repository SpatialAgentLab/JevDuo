"""Configuration owned by the general plugin."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class GeneralSubagentConfig(BaseModel):
    """Screenshot/PyAutoGUI fallback, with optional shell access in the task VM."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    mode: Literal["gui", "hybrid"] = "hybrid"
