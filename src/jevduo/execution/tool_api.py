"""Optional injected desktop capabilities; the legacy direct transport stays readable."""

import asyncio
import json
import os
import shlex

from cua_contracts.tools import call


class ToolDeliveryError(ValueError):
    """Unconfirmed delivery with bounded diagnostics, never a retry instruction."""

    def __init__(self, message: str, *, cause_type: str, status: str | None = None):
        super().__init__(f"Desktop tool delivery is unconfirmed: {message[:2000]}")
        self.cause_type = cause_type
        self.status = status


def delivery_error_details(error: Exception) -> dict:
    details = {"error_type": type(error).__name__}
    if isinstance(error, ToolDeliveryError):
        details["error_type"] = error.cause_type
        details["error_message"] = str(error)[:2000]
        if error.status is not None:
            details["tool_api_status"] = error.status
    return details


def descriptor():
    value = os.environ.get("JEVDUO_TOOL_API")
    return json.loads(value) if value else None


async def execute(argv, *, timeout):
    capability = descriptor()
    if capability is None:
        return None
    pending = asyncio.create_task(
        asyncio.to_thread(
            call,
            capability,
            "exec",
            {"command": shlex.join(argv), "argv": argv, "timeout": min(300, timeout)},
            timeout=timeout + 2,
        )
    )
    try:
        reply = await asyncio.shield(pending)
    except asyncio.CancelledError:
        while not pending.done():
            try:
                await asyncio.shield(pending)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not pending.cancelled():
            pending.exception()
        raise
    except (OSError, ValueError) as error:
        raise ToolDeliveryError(str(error), cause_type=type(error).__name__) from error
    if reply["status"] != "ok":
        raise ToolDeliveryError(
            reply.get("error") or "Tool service returned no error detail",
            cause_type="ToolServiceError",
            status=reply["status"],
        )
    return reply["result"]
