"""Cumulative heartbeat snapshots, independent of durable pre-dispatch accounting."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from cua_contracts.protocol import ProgressReader, atomic_write, read

IDENTITY_KEYS = ("protocol_version", "invocation_id", "session_id", "task_round")


class ProgressWriter:
    def __init__(self, request: dict):
        self.path = Path(request["progress_path"])
        self.identity = {key: request[key] for key in IDENTITY_KEYS}
        self.sequence = 0
        self.steps = 0
        self.usage = {"model_calls": 0, "tool_calls": 0, "cleanup_tool_calls": 0}
        if request["mode"] == "resume" and self.path.exists():
            previous = read(self.path, "progress")
            ProgressReader(
                request["invocation_id"],
                session_id=request["session_id"],
                task_round=request["task_round"],
                protocol_version=request["protocol_version"],
            ).accept(previous)
            self.sequence, self.steps, self.usage = (
                previous["sequence"],
                previous["step_count"],
                previous["usage"],
            )

    def sample(self, app=None) -> None:
        if app is not None:
            state = app.facade.rounds.state
            if state.orchestration is not None:
                self.usage = state.orchestration.usage.model_dump()
                self.steps = sum(
                    1
                    for step in state.step_logs
                    if step.round_num == state.round_num
                    and step.orchestration is not None
                    and not step.orchestration.synthetic
                )
        self.sequence += 1
        atomic_write(
            self.path,
            {
                **self.identity,
                "sequence": self.sequence,
                "heartbeat_at": time.time(),
                "step_count": self.steps,
                "usage": self.usage,
            },
            kind="progress",
        )

    async def heartbeat(self, application, interval: float = 1) -> None:
        while True:
            self.sample(application())
            await asyncio.sleep(interval)
