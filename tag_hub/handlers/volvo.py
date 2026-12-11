"""`volvo_climate` handler: start climatization via Volvo Connected Vehicle API v2.

Placeholder until phase 2.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from tag_hub.handlers import HandlerError

if TYPE_CHECKING:
    from tag_hub.handlers import HandlerContext


async def handle(ctx: HandlerContext) -> str:
    raise HandlerError("not implemented yet")
