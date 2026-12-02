"""Durable per-session provider receipts; no scoring or benchmark ownership."""

from __future__ import annotations

import json

METRICS = (
    "input_tokens",
    "output_tokens",
    "cache_input_tokens",
    "uncached_input_tokens",
    "total_tokens",
    "reasoning_tokens",
)


def collect(run, filename="model_usage.jsonl"):
    calls, warnings = [], []
    for path in sorted(run.rglob(filename)):
        records = {}
        with path.open(encoding="utf-8") as source:
            for number, line in enumerate(source, 1):
                try:
                    record = json.loads(line)
                    if (
                        not isinstance(record, dict)
                        or record.get("schema_version") != 1
                        or record.get("event") not in {"request", "response", "failure"}
                    ):
                        raise ValueError("unsupported receipt")
                    call_id = record["call_id"]
                    item = records.setdefault(call_id, {"responses": [], "failures": []})
                    if record["event"] == "request":
                        if "request" in item:
                            raise ValueError("duplicate request id")
                        item["request"] = record
                    else:
                        item["responses" if record["event"] == "response" else "failures"].append(record)
                except (ValueError, KeyError, TypeError) as error:
                    warnings.append(f"{path.relative_to(run)}:{number}: {error}")
                    break  # Preserve a readable prefix; never guess past a torn tail.
        parts = path.relative_to(run).parts
        task = parts[parts.index("episodes") + 1] if "episodes" in parts else "unknown"
        for call_id, item in records.items():
            request = item.get("request")
            if request is None:
                warnings.append(f"{path.relative_to(run)}: orphan receipt {call_id}")
                continue
            responses = item["responses"]
            response = responses[0] if len(responses) == 1 else {}
            if len(responses) > 1:
                warnings.append(f"{path.relative_to(run)}: ambiguous multiple responses for {call_id}")
            calls.append(
                {
                    **request,
                    "task_id": task,
                    "receipt_path": str(path.relative_to(run)),
                    "response_count": len(responses),
                    "failure_count": len(item["failures"]),
                    "status": (
                        "response"
                        if responses
                        else "failure"
                        if item["failures"]
                        else "pending_or_interrupted"
                    ),
                    "tokens": response.get("tokens") or {key: None for key in METRICS},
                    "raw_usage": response.get("raw_usage"),
                    "response_id": response.get("response_id"),
                    "response_model": response.get("response_model"),
                    "http_status": response.get("http_status"),
                    "error_types": [event["error_type"] for event in item["failures"]],
                    "seconds": (
                        max([response.get("at", request["at"]), *(r["at"] for r in item["failures"])])
                        - request["at"]
                    )
                    if responses or item["failures"]
                    else None,
                }
            )
    return calls, warnings
