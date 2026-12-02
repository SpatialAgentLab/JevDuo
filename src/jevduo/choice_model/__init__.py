"""Shared finite-choice decision clients for routing and GUI selection."""

from .model import TypeSafeModel, resolve_model
from .registry import BACKENDS, get_backend

__all__ = ["BACKENDS", "TypeSafeModel", "get_backend", "resolve_model"]
