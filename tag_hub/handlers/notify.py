"""`notify` handler: send a notification through Apprise API (stateful endpoint).

Endpoint (Apprise API README): POST {APPRISE_URL}/notify/{KEY} with a JSON body
holding `body`, and optionally `title`, `type` and `tag`. 200 means success;
424 means at least one notification failed or no tag matched.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from tag_hub.handlers import HandlerError

if TYPE_CHECKING:
    from tag_hub.handlers import HandlerContext


async def handle(ctx: HandlerContext) -> str:
    settings = ctx.settings
    if not settings.apprise_url or not settings.apprise_key:
        raise HandlerError("Apprise not configured (APPRISE_URL / APPRISE_KEY)")

    summary = " | ".join(ctx.previous) if ctx.previous else "Scanned"
    payload: dict[str, str] = {
        "title": ctx.tag_id,
        "body": f"{summary} (by {ctx.device})",
        "type": "warning" if any("failed" in text for text in ctx.previous) else "info",
    }
    if settings.apprise_tag:
        payload["tag"] = settings.apprise_tag

    url = f"{settings.apprise_url.rstrip('/')}/notify/{settings.apprise_key}"
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout) as client:
            response = await client.post(url, json=payload)
    except httpx.HTTPError as exc:
        raise HandlerError(f"Apprise unreachable ({type(exc).__name__})") from exc

    if response.status_code != 200:
        raise HandlerError(f"Apprise returned HTTP {response.status_code}")
    return "Notified"
