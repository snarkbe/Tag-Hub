from __future__ import annotations

import pytest

from tag_hub.config import parse_device_tokens

from .conftest import AUTH, PARTNER_AUTH


def test_health_needs_no_auth(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.text == "OK"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": "token-gilles"},
        {"Authorization": "Basic token-gilles"},
        {"Authorization": "Bearer "},
    ],
)
def test_scan_rejects_missing_or_invalid_token(client, headers):
    response = client.post("/scan/pillbox", headers=headers)
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("path", ["/last/pillbox", "/stats/pillbox"])
def test_read_endpoints_require_auth(client, path):
    assert client.get(path).status_code == 401


def test_unknown_tag_is_401_before_404_without_token(client):
    # Tag names are not disclosed to unauthenticated callers.
    assert client.post("/scan/nope").status_code == 401


def test_device_is_recorded(client):
    client.post("/scan/quick", headers=PARTNER_AUTH)
    assert client.get("/last/quick", headers=AUTH).text.endswith("(partner)")


def test_parse_device_tokens():
    assert parse_device_tokens(" gilles:a , partner:b ,") == {"a": "gilles", "b": "partner"}
    assert parse_device_tokens("") == {}
    with pytest.raises(ValueError):
        parse_device_tokens("gilles")
    with pytest.raises(ValueError):
        parse_device_tokens("gilles:a,partner:a")
