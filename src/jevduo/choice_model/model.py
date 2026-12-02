"""Compatibility exports for the TypeSafe client and endpoint helpers."""

from .backends.typesafe import (
    TypeSafeModel,
    model_endpoint,
    post_model_json,
    resolve_model,
)

__all__ = ["TypeSafeModel", "model_endpoint", "post_model_json", "resolve_model"]
