"""`unraid_status` handler: array, disks and stopped containers.

Placeholder until phase 3.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from tag_hub.handlers import HandlerError

if TYPE_CHECKING:
    from tag_hub.handlers import HandlerContext


async def handle(ctx: HandlerContext) -> str:
    raise HandlerError("not implemented yet")
