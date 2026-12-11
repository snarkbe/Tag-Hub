"""Scan statistics over calendar periods in the local timezone."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from tag_hub.db import Scan

Period = Literal["week", "month", "year"]


def period_start(period: Period, now: datetime, tz: ZoneInfo) -> datetime:
    """Start of the current calendar week (Monday), month or year, returned in UTC."""
    local = now.astimezone(tz)
    day = local.date()
    if period == "week":
        day -= timedelta(days=day.weekday())
    elif period == "month":
        day = day.replace(day=1)
    else:
        day = day.replace(month=1, day=1)
    return datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(UTC)


def _fmt(value: float) -> str:
    text = f"{value:.2f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def summarize(tag_id: str, period: Period, start: datetime, tz: ZoneInfo, scans: list[Scan]) -> str:
    """One-line summary: scan count, plus sum and average of each numeric payload field."""
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for scan in scans:
        for key, value in scan.payload.items():
            if isinstance(value, bool) or not isinstance(value, int | float):
                continue
            sums[key] = sums.get(key, 0.0) + value
            counts[key] = counts.get(key, 0) + 1

    since = start.astimezone(tz).strftime("%Y-%m-%d")
    noun = "scan" if len(scans) == 1 else "scans"
    parts = [f"{tag_id}, {period} since {since}: {len(scans)} {noun}"]
    for key in sums:
        parts.append(f"{key}: sum {_fmt(sums[key])}, avg {_fmt(sums[key] / counts[key])}")
    return " | ".join(parts)
