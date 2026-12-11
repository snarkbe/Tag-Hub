"""Handler registry and shared types.

A handler is an async callable taking a `HandlerContext` and returning a short
result text. It raises `HandlerError` for expected failures (clean message) or
any other exception for unexpected ones; the scan endpoint catches both.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tag_hub.config import Settings
    from tag_hub.db import Database


class HandlerError(Exception):
    """Expected handler failure; its message is shown to the user as-is."""


@dataclass
class HandlerContext:
    tag_id: str
    device: str
    payload: dict[str, Any]
    settings: Settings
    db: Database
    previous: list[str] = field(default_factory=list)
    """Result texts of the handlers that already ran for this scan."""


Handler = Callable[[HandlerContext], Awaitable[str]]


def _build_registry() -> dict[str, Handler]:
    from tag_hub.handlers import log, notify, unraid, volvo

    return {
        "log": log.handle,
        "notify": notify.handle,
        "volvo_climate": volvo.handle,
        "unraid_status": unraid.handle,
    }


REGISTRY: dict[str, Handler] = _build_registry()
