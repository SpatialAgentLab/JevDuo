"""Validate configured desktop requirements through plugin preparation."""

from jevduo.subagents.registry import prepare_desktop


def validate_desktop_policy(harness: dict, desktop: dict) -> None:
    prepare_desktop(harness, desktop)
