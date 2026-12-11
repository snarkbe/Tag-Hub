"""SQLite storage: scan history and a small key/value store."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_id  TEXT NOT NULL,
    device  TEXT NOT NULL,
    ts      TEXT NOT NULL,              -- ISO 8601, UTC
    payload TEXT NOT NULL DEFAULT '{}', -- JSON object
    result  TEXT NOT NULL DEFAULT '',
    status  TEXT NOT NULL               -- pending | ok | partial | error
);
CREATE INDEX IF NOT EXISTS idx_scans_tag_ts ON scans (tag_id, ts);

CREATE TABLE IF NOT EXISTS kv (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def to_db_ts(value: datetime) -> str:
    """Serialize a timezone-aware datetime as a fixed-width, sortable UTC string."""
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def from_db_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


@dataclass(frozen=True)
class Scan:
    id: int
    tag_id: str
    device: str
    ts: datetime
    payload: dict[str, Any]
    result: str
    status: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Scan:
        return cls(
            id=row["id"],
            tag_id=row["tag_id"],
            device=row["device"],
            ts=from_db_ts(row["ts"]),
            payload=json.loads(row["payload"]),
            result=row["result"],
            status=row["status"],
        )


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # Autocommit mode: transactions are explicit where they matter.
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # --- scans -------------------------------------------------------------

    def reserve_scan(
        self, tag_id: str, device: str, payload: dict[str, Any], cooldown: int, now: datetime
    ) -> int | None:
        """Atomically check the cooldown and insert a pending scan.

        Returns the new scan id, or None if the tag is still in cooldown.
        """
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if cooldown > 0:
                    row = conn.execute(
                        "SELECT ts FROM scans WHERE tag_id = ? ORDER BY ts DESC LIMIT 1", (tag_id,)
                    ).fetchone()
                    if row and now - from_db_ts(row["ts"]) < timedelta(seconds=cooldown):
                        conn.execute("ROLLBACK")
                        return None
                cur = conn.execute(
                    "INSERT INTO scans (tag_id, device, ts, payload, status) VALUES (?, ?, ?, ?, 'pending')",
                    (tag_id, device, to_db_ts(now), json.dumps(payload)),
                )
                conn.execute("COMMIT")
                return int(cur.lastrowid)  # type: ignore[arg-type]
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def finish_scan(self, scan_id: int, result: str, status: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE scans SET result = ?, status = ? WHERE id = ?", (result, status, scan_id))

    def last_scan(self, tag_id: str) -> Scan | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM scans WHERE tag_id = ? ORDER BY ts DESC LIMIT 1", (tag_id,)
            ).fetchone()
        return Scan.from_row(row) if row else None

    def scans_since(self, tag_id: str, since: datetime) -> list[Scan]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scans WHERE tag_id = ? AND ts >= ? ORDER BY ts",
                (tag_id, to_db_ts(since)),
            ).fetchall()
        return [Scan.from_row(row) for row in rows]

    # --- key/value ---------------------------------------------------------

    def kv_get(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def kv_set(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO kv (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, value, to_db_ts(datetime.now(UTC))),
            )
