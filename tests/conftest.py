from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tag_hub.config import Settings
from tag_hub.main import create_app

TAGS_YAML = """
tags:
  pillbox:
    handlers: [log]
    cooldown: 3600
  quick:
    handlers: [log]
    cooldown: 0
  metered:
    handlers: [log, notify]
    cooldown: 0
    fields: {value: float, amount: float, count: int}
  server:
    handlers: [unraid_status, notify]
    cooldown: 0
  default_cd:
    handlers: [log]
"""

TOKEN = "token-gilles"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PARTNER_AUTH = {"Authorization": "Bearer token-partner"}


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def clock() -> FakeClock:
    # 2026-12-11 07:40 in Brussels (UTC+1).
    return FakeClock(datetime(2026, 12, 11, 6, 40, tzinfo=UTC))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    tags_file = tmp_path / "tags.yaml"
    tags_file.write_text(TAGS_YAML)
    return Settings(
        _env_file=None,
        device_tokens=f"gilles:{TOKEN},partner:token-partner",
        tags_file=tags_file,
        db_path=tmp_path / "data" / "tag-hub.db",
        apprise_url="http://apprise.test",
        apprise_key="tag-hub",
    )


@pytest.fixture
def client(settings: Settings, clock: FakeClock) -> Iterator[TestClient]:
    app = create_app(settings, clock=clock)
    with TestClient(app) as test_client:
        yield test_client
