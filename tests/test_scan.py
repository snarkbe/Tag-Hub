from __future__ import annotations

import os
import sqlite3

from .conftest import AUTH, PARTNER_AUTH


def _count(settings, tag_id: str) -> int:
    with sqlite3.connect(settings.db_path) as conn:
        return conn.execute("SELECT COUNT(*) FROM scans WHERE tag_id = ?", (tag_id,)).fetchone()[0]


def test_scan_runs_handlers_and_records(client, settings):
    response = client.post("/scan/pillbox", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == "pillbox: Logged"
    with sqlite3.connect(settings.db_path) as conn:
        row = conn.execute("SELECT device, result, status, ts FROM scans").fetchone()
    assert row[:3] == ("gilles", "pillbox: Logged", "ok")
    assert row[3].endswith("+00:00")


def test_unknown_tag_returns_404(client):
    response = client.post("/scan/nope", headers=AUTH)
    assert response.status_code == 404
    assert response.text == "Unknown tag: nope"
    assert client.get("/last/nope", headers=AUTH).status_code == 404


def test_cooldown_ignores_second_scan(client, settings, clock):
    assert client.post("/scan/pillbox", headers=AUTH).text == "pillbox: Logged"
    clock.advance(10)
    second = client.post("/scan/pillbox", headers=PARTNER_AUTH)
    assert second.status_code == 200
    assert second.text == "Ignored (cooldown)"
    assert _count(settings, "pillbox") == 1


def test_cooldown_expires(client, settings, clock):
    client.post("/scan/pillbox", headers=AUTH)
    clock.advance(3600)
    assert client.post("/scan/pillbox", headers=AUTH).text == "pillbox: Logged"
    assert _count(settings, "pillbox") == 2


def test_default_cooldown_is_30s(client, settings, clock):
    client.post("/scan/default_cd", headers=AUTH)
    clock.advance(29)
    assert client.post("/scan/default_cd", headers=AUTH).text == "Ignored (cooldown)"
    clock.advance(1)
    assert client.post("/scan/default_cd", headers=AUTH).text == "default_cd: Logged"
    assert _count(settings, "default_cd") == 2


def test_cooldown_is_per_tag(client, settings):
    client.post("/scan/pillbox", headers=AUTH)
    assert client.post("/scan/default_cd", headers=AUTH).text == "default_cd: Logged"


def test_last(client, clock):
    assert client.get("/last/pillbox", headers=AUTH).text == "No scan yet for pillbox"
    client.post("/scan/pillbox", headers=AUTH)
    # 06:40 UTC -> 07:40 Europe/Brussels
    assert client.get("/last/pillbox", headers=AUTH).text == "Last scan: 2026-12-11 07:40 (gilles)"


def test_handler_failure_does_not_crash(client, settings):
    # unraid_status is a stub that raises; notify fails fast without network.
    settings.apprise_url = ""
    response = client.post("/scan/server", headers=AUTH)
    assert response.status_code == 200
    assert response.text == (
        "server: unraid_status failed: not implemented yet"
        " | notify failed: Apprise not configured (APPRISE_URL / APPRISE_KEY)"
    )
    with sqlite3.connect(settings.db_path) as conn:
        assert conn.execute("SELECT status FROM scans").fetchone()[0] == "error"


def test_tags_file_is_reloaded(client, settings):
    settings.tags_file.write_text("tags:\n  new_tag:\n    handlers: [log]\n")
    stat = settings.tags_file.stat()
    os.utime(settings.tags_file, (stat.st_atime, stat.st_mtime + 5))
    assert client.post("/scan/new_tag", headers=AUTH).text == "new_tag: Logged"


def test_invalid_tags_file_keeps_previous_config(client, settings):
    settings.tags_file.write_text("tags:\n  broken:\n    handlers: [does_not_exist]\n")
    stat = settings.tags_file.stat()
    os.utime(settings.tags_file, (stat.st_atime, stat.st_mtime + 5))
    assert client.post("/scan/pillbox", headers=AUTH).status_code == 200
    assert client.post("/scan/broken", headers=AUTH).status_code == 404


def test_concurrent_scans_record_only_one(tmp_path, clock):
    from concurrent.futures import ThreadPoolExecutor

    from tag_hub.db import Database

    db = Database(tmp_path / "race.db")
    db.init()
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(lambda _: db.reserve_scan("pillbox", "gilles", {}, 30, clock()), range(8)))
    assert sum(1 for scan_id in ids if scan_id is not None) == 1
