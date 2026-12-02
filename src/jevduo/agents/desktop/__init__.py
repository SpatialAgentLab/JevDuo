# Modified for the standalone JevDuo distribution.
"""Desktop computer-use agent domain services and prompt/runtime helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jevduo.agents.desktop.application import DesktopApplication, JevDuoApplication
    from jevduo.agents.desktop.facade import JevDuoAgentFacade

    DesktopAgentFacade = JevDuoAgentFacade


def __getattr__(name: str) -> object:
    """Lazily expose common desktop agent classes without import-time cycles."""

    if name in {"DesktopApplication", "JevDuoApplication"}:
        from jevduo.agents.desktop.application import DesktopApplication, JevDuoApplication

        return {"DesktopApplication": DesktopApplication, "JevDuoApplication": JevDuoApplication}[name]
    if name in {"DesktopAgentFacade", "JevDuoAgentFacade"}:
        from jevduo.agents.desktop.facade import JevDuoAgentFacade

        return JevDuoAgentFacade
    raise AttributeError(name)


__all__ = [
    "DesktopAgentFacade",
    "DesktopApplication",
    "JevDuoAgentFacade",
    "JevDuoApplication",
]
