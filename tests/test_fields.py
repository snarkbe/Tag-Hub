from __future__ import annotations

import json
import sqlite3

import pytest
import respx
from httpx import Response

from .conftest import AUTH

FUEL = {"liters": 42.5, "amount": 74.8, "km": 123456}


@pytest.fixture
def apprise():
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post("http://apprise.test/notify/tag-hub").mock(return_value=Response(200))
        yield route


def test_valid_payload_is_stored(client, settings, apprise):
    response = client.post("/scan/c5_fuel", headers=AUTH, json=FUEL)
    assert response.status_code == 200
    assert response.text == "c5_fuel: Logged (liters=42.5, amount=74.8, km=123456) | Notified"
    with sqlite3.connect(settings.db_path) as conn:
        assert json.loads(conn.execute("SELECT payload FROM scans").fetchone()[0]) == FUEL


def test_numeric_strings_are_coerced(client, settings, apprise):
    # MacroDroid variables are often sent as strings.
    body = {"liters": "40", "amount": "70.5", "km": "1000"}
    assert client.post("/scan/c5_fuel", headers=AUTH, json=body).status_code == 200
    with sqlite3.connect(settings.db_path) as conn:
        stored = json.loads(conn.execute("SELECT payload FROM scans").fetchone()[0])
    assert stored == {"liters": 40.0, "amount": 70.5, "km": 1000}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"liters": 40, "amount": 70}, "Invalid payload: km: Field required"),
        ({**FUEL, "liters": "lots"}, "Invalid payload: liters: Input should be a valid number"),
        ({**FUEL, "km": 12.5}, "Invalid payload: km: Input should be a valid integer"),
        ({**FUEL, "extra": 1}, "Invalid payload: extra: Extra inputs are not permitted"),
    ],
)
def test_invalid_payload_is_rejected(client, settings, body, message):
    response = client.post("/scan/c5_fuel", headers=AUTH, json=body)
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text.startswith(message)
    with sqlite3.connect(settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM scans").fetchone()[0] == 0


def test_missing_body_with_declared_fields(client):
    response = client.post("/scan/c5_fuel", headers=AUTH)
    assert response.status_code == 422
    assert "liters: Field required" in response.text


def test_non_json_body(client):
    response = client.post("/scan/c5_fuel", headers=AUTH, content=b"not json")
    assert response.status_code == 422
    assert response.text == "Invalid payload: body is not valid JSON"


def test_non_object_body(client):
    response = client.post("/scan/c5_fuel", headers=AUTH, json=[1, 2])
    assert response.text == "Invalid payload: body must be a JSON object"


def test_tag_without_fields_accepts_empty_body(client):
    assert client.post("/scan/pillbox", headers=AUTH, json={}).status_code == 200


def test_tag_without_fields_rejects_unknown_keys(client):
    response = client.post("/scan/pillbox", headers=AUTH, json={"foo": 1})
    assert response.status_code == 422
