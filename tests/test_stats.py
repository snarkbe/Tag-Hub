from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
import respx
from httpx import Response

from tag_hub.stats import period_start

from .conftest import AUTH

BRUSSELS = ZoneInfo("Europe/Brussels")


@pytest.fixture(autouse=True)
def apprise():
    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://apprise.test/notify/tag-hub").mock(return_value=Response(200))
        yield


def _record(client, clock, when: datetime, value: float, amount: float, count: int) -> None:
    clock.now = when
    body = {"value": value, "amount": amount, "count": count}
    assert client.post("/scan/metered", headers=AUTH, json=body).status_code == 200


def test_period_start_calendar_boundaries():
    now = datetime(2026, 12, 11, 6, 40, tzinfo=UTC)  # Friday
    assert period_start("week", now, BRUSSELS) == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)
    assert period_start("month", now, BRUSSELS) == datetime(2026, 11, 30, 23, 0, tzinfo=UTC)
    assert period_start("year", now, BRUSSELS) == datetime(2025, 12, 31, 23, 0, tzinfo=UTC)


def test_period_start_in_summer_time():
    now = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
    assert period_start("month", now, BRUSSELS) == datetime(2026, 6, 30, 22, 0, tzinfo=UTC)


def test_month_stats_sum_and_average(client, clock):
    _record(client, clock, datetime(2026, 11, 28, 10, 0, tzinfo=UTC), 50, 90, 120000)  # previous month
    _record(client, clock, datetime(2026, 11, 30, 23, 30, tzinfo=UTC), 40, 70, 121000)  # Dec 1st, Brussels
    _record(client, clock, datetime(2026, 12, 10, 8, 0, tzinfo=UTC), 42.5, 74.8, 121800)
    clock.now = datetime(2026, 12, 11, 6, 40, tzinfo=UTC)

    response = client.get("/stats/metered?period=month", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == (
        "metered, month since 2026-12-01: 2 scans"
        " | value: sum 82.5, avg 41.25"
        " | amount: sum 144.8, avg 72.4"
        " | count: sum 242800, avg 121400"
    )


def test_year_and_week(client, clock):
    _record(client, clock, datetime(2026, 3, 1, 10, 0, tzinfo=UTC), 30, 50, 100000)
    _record(client, clock, datetime(2026, 12, 10, 8, 0, tzinfo=UTC), 40, 70, 121000)
    clock.now = datetime(2026, 12, 11, 6, 40, tzinfo=UTC)

    assert client.get("/stats/metered?period=year", headers=AUTH).text.startswith(
        "metered, year since 2026-01-01: 2 scans | value: sum 70, avg 35"
    )
    assert client.get("/stats/metered?period=week", headers=AUTH).text.startswith(
        "metered, week since 2026-12-07: 1 scan | value: sum 40, avg 40"
    )


def test_stats_without_numeric_fields(client):
    client.post("/scan/pillbox", headers=AUTH)
    assert client.get("/stats/pillbox?period=week", headers=AUTH).text == (
        "pillbox, week since 2026-12-07: 1 scan"
    )


def test_stats_default_period_is_month(client):
    assert client.get("/stats/pillbox", headers=AUTH).text == "pillbox, month since 2026-12-01: 0 scans"


def test_stats_invalid_period(client):
    response = client.get("/stats/pillbox?period=decade", headers=AUTH)
    assert response.status_code == 422
    assert response.text.startswith("Invalid request: period:")
