"""Application settings (.env) and tag configuration (tags.yaml)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

FieldType = Literal["int", "float", "str", "bool"]
_PY_TYPES: dict[str, type] = {"int": int, "float": float, "str": str, "bool": bool}


class Settings(BaseSettings):
    """Service settings, read from environment variables or a .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    device_tokens: str = ""
    """Comma-separated `device:token` pairs, e.g. `gilles:xxx,partner:yyy`."""

    tags_file: Path = Path("/config/tags.yaml")
    db_path: Path = Path("/data/tag-hub.db")
    default_cooldown: int = Field(default=30, ge=0)
    timezone: str = "Europe/Brussels"
    log_level: str = "INFO"
    http_timeout: float = Field(default=10.0, gt=0)

    apprise_url: str = ""
    """Base URL of the Apprise API instance, e.g. `http://192.168.0.8:8000`."""
    apprise_key: str = ""
    """Key of the saved Apprise configuration to notify through."""
    apprise_tag: str = ""
    """Optional Apprise tag; without one, Apprise only notifies untagged URLs."""

    def tokens(self) -> dict[str, str]:
        """Return a mapping of token -> device name."""
        return parse_device_tokens(self.device_tokens)


def parse_device_tokens(raw: str) -> dict[str, str]:
    """Parse `device:token,device:token` into a token -> device mapping."""
    result: dict[str, str] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        device, sep, token = item.partition(":")
        device, token = device.strip(), token.strip()
        if not sep or not device or not token:
            raise ValueError(f"Invalid DEVICE_TOKENS entry (expected device:token): {device or item!r}")
        if token in result:
            raise ValueError(f"Duplicate token in DEVICE_TOKENS (devices {result[token]!r} and {device!r})")
        result[token] = device
    return result


class TagConfig(BaseModel):
    """Configuration of a single tag."""

    model_config = ConfigDict(extra="forbid")

    handlers: list[str] = Field(default_factory=lambda: ["log"])
    cooldown: int | None = Field(default=None, ge=0)
    fields: dict[str, FieldType] = Field(default_factory=dict)

    @field_validator("handlers")
    @classmethod
    def _non_empty(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("at least one handler is required")
        return value

    def payload_model(self, tag_id: str) -> type[BaseModel]:
        """Build a Pydantic model validating the scan payload of this tag."""
        definitions: dict[str, Any] = {name: (_PY_TYPES[kind], ...) for name, kind in self.fields.items()}
        return create_model(  # type: ignore[call-overload]
            f"Payload_{tag_id}",
            __config__=ConfigDict(extra="forbid"),
            **definitions,
        )


class TagsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tags: dict[str, TagConfig]


class TagStore:
    """Holds the tag configuration and reloads it when the file changes."""

    def __init__(self, path: Path, known_handlers: Iterable[str]) -> None:
        self.path = path
        self.known_handlers = set(known_handlers)
        self._lock = threading.Lock()
        self._mtime: float | None = None
        self._tags: dict[str, TagConfig] = {}
        self._models: dict[str, type[BaseModel]] = {}

    def load(self) -> None:
        """Load the file; raise on any error. Used at startup."""
        mtime = self.path.stat().st_mtime
        tags = self._parse()
        with self._lock:
            self._tags = tags
            self._models = {tag_id: cfg.payload_model(tag_id) for tag_id, cfg in tags.items()}
            self._mtime = mtime
        logger.info("Loaded %d tag(s) from %s", len(tags), self.path)

    def refresh(self) -> None:
        """Reload if the file changed; keep the previous config if the new one is invalid."""
        try:
            mtime = self.path.stat().st_mtime
        except OSError as exc:
            logger.error("Cannot stat %s, keeping previous tag config: %s", self.path, exc)
            return
        if mtime == self._mtime:
            return
        try:
            self.load()
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            logger.error("Invalid %s, keeping previous tag config: %s", self.path, exc)
            self._mtime = mtime  # do not retry until the file changes again

    def get(self, tag_id: str) -> TagConfig | None:
        self.refresh()
        return self._tags.get(tag_id)

    def payload_model(self, tag_id: str) -> type[BaseModel]:
        return self._models[tag_id]

    def _parse(self) -> dict[str, TagConfig]:
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        parsed = TagsFile.model_validate(raw)
        for tag_id, cfg in parsed.tags.items():
            unknown = [name for name in cfg.handlers if name not in self.known_handlers]
            if unknown:
                raise ValueError(f"Tag {tag_id!r} uses unknown handler(s): {', '.join(unknown)}")
        return parsed.tags
