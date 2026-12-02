"""Compare complete requests after explicit runtime-identity normalization."""

from __future__ import annotations

import json

IDENTITIES = {"observation_id", "attempt_id", "cycle_id"}
CLOCKS = {"seconds_left", "elapsed_seconds"}


def structured(value):
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return value
        if isinstance(parsed, (dict, list)):
            return {"$json": structured(parsed)}
        return value
    if isinstance(value, list):
        return [structured(item) for item in value]
    if isinstance(value, dict):
        return {key: structured(item) for key, item in value.items()}
    return value


def normalize(requests, root, endpoint):
    """Keep prompts, schemas, images, budgets, tool names and arguments intact.

    Decode nested JSON without discarding content. Replace only identities discovered
    in named contract fields, the disposable root/endpoint, and named clock samples.
    The same identity always maps to the same token, including embedded path refs.
    """
    value = structured(requests)
    replacements = {str(root): "<artifact-root>", endpoint: "<endpoint>"}
    replacements = {key: value for key, value in replacements.items() if key}
    identities = {}

    def collect(item):
        if isinstance(item, dict):
            for key, child in item.items():
                if key in IDENTITIES and isinstance(child, str) and child:
                    if child not in identities:
                        identities[child] = f"<identity-{len(identities) + 1}>"
                collect(child)
        elif isinstance(item, list):
            for child in item:
                collect(child)

    collect(value)
    replacements.update(identities)

    def project(item):
        if isinstance(item, str):
            for old, new in replacements.items():
                item = item.replace(old, new)
            return item
        if isinstance(item, list):
            return [project(child) for child in item]
        if isinstance(item, dict):
            return {key: "<clock-sample>" if key in CLOCKS else project(child) for key, child in item.items()}
        return item

    return project(value)
