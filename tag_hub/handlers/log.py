"""`log` handler: the scan itself is recorded by the endpoint; this only reports it."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tag_hub.handlers import HandlerContext


async def handle(ctx: HandlerContext) -> str:
    if not ctx.payload:
        return "Logged"
    details = ", ".join(f"{key}={value}" for key, value in ctx.payload.items())
    return f"Logged ({details})"
