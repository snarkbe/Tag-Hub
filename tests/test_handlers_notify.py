from __future__ import annotations

import json

import httpx
import pytest
import respx
from httpx import Response

from tag_hub.config import Settings
from tag_hub.handlers import HandlerContext, HandlerError
from tag_hub.handlers import log as log_handler
from tag_hub.handlers import notify

pytestmark = pytest.mark.anyio

URL = "http://apprise.test/notify/tag-hub"


def _ctx(settings: Settings, previous: list[str] | None = None) -> HandlerContext:
    return HandlerContext(
        tag_id="c5_fuel",
        device="gilles",
        payload={},
        settings=settings,
        db=None,  # type: ignore[arg-type]
        previous=previous or [],
    )


async def test_log_handler():
    ctx = _ctx(Settings(_env_file=None))
    assert await log_handler.handle(ctx) == "Logged"
    ctx.payload = {"liters": 40.0}
    assert await log_handler.handle(ctx) == "Logged (liters=40.0)"


@respx.mock
async def test_notify_posts_to_apprise(settings):
    route = respx.post(URL).mock(return_value=Response(200))
    assert await notify.handle(_ctx(settings, ["Logged (liters=40.0)"])) == "Notified"
    assert route.called
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"title": "c5_fuel", "body": "Logged (liters=40.0) (by gilles)", "type": "info"}


@respx.mock
async def test_notify_sends_tag_and_warning_type(settings):
    settings.apprise_tag = "discord"
    route = respx.post(URL).mock(return_value=Response(200))
    await notify.handle(_ctx(settings, ["unraid_status failed: boom"]))
    sent = json.loads(route.calls.last.request.content)
    assert sent["tag"] == "discord"
    assert sent["type"] == "warning"


@respx.mock
async def test_notify_trailing_slash_in_url(settings):
    settings.apprise_url = "http://apprise.test/"
    route = respx.post(URL).mock(return_value=Response(200))
    await notify.handle(_ctx(settings))
    assert route.called


@respx.mock
@pytest.mark.parametrize("code", [400, 404, 424, 500])
async def test_notify_error_status(settings, code):
    respx.post(URL).mock(return_value=Response(code))
    with pytest.raises(HandlerError, match=f"Apprise returned HTTP {code}"):
        await notify.handle(_ctx(settings))


@respx.mock
async def test_notify_unreachable(settings):
    respx.post(URL).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(HandlerError, match="Apprise unreachable"):
        await notify.handle(_ctx(settings))


async def test_notify_not_configured():
    with pytest.raises(HandlerError, match="Apprise not configured"):
        await notify.handle(_ctx(Settings(_env_file=None)))


@respx.mock
def test_notify_failure_is_reported_in_scan_response(client):
    respx.post(URL).mock(return_value=Response(424))
    response = client.post(
        "/scan/c5_fuel",
        headers={"Authorization": "Bearer token-gilles"},
        json={"liters": 40, "amount": 70, "km": 1000},
    )
    assert response.status_code == 200
    assert response.text.endswith("| notify failed: Apprise returned HTTP 424")
