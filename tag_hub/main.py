"""FastAPI application and routes."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from pydantic import ValidationError

from tag_hub import stats
from tag_hub.auth import require_device
from tag_hub.config import Settings, TagStore
from tag_hub.db import Database
from tag_hub.handlers import REGISTRY, HandlerContext, HandlerError

logger = logging.getLogger("tag_hub")

Device = Annotated[str, Depends(require_device)]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def create_app(settings: Settings | None = None, clock: Callable[[], datetime] = _utcnow) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            app.state.db.init()
        except (OSError, sqlite3.Error) as exc:
            logger.critical("Cannot open database %s (is /data writable by uid 99?): %s", settings.db_path, exc)
            raise
        try:
            app.state.tags.load()
        except FileNotFoundError:
            logger.critical("Tags file not found: %s (copy tags.example.yaml to it)", settings.tags_file)
            raise
        except Exception as exc:
            logger.critical("Invalid tags file %s: %s", settings.tags_file, exc)
            raise
        if not app.state.tokens:
            logger.warning("DEVICE_TOKENS is empty: every authenticated request will be rejected")
        yield

    app = FastAPI(title="tag-hub", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.tokens = settings.tokens()
    app.state.tz = ZoneInfo(settings.timezone)
    app.state.db = Database(settings.db_path)
    app.state.tags = TagStore(settings.tags_file, REGISTRY.keys())
    app.state.clock = clock

    @app.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> PlainTextResponse:
        return PlainTextResponse(str(exc.detail), status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> PlainTextResponse:
        return PlainTextResponse(f"Invalid request: {_format_errors(exc.errors())}", status_code=422)

    @app.get("/health", response_class=PlainTextResponse)
    async def health() -> str:
        return "OK"

    @app.post("/scan/{tag_id}", response_class=PlainTextResponse)
    async def scan(tag_id: str, request: Request, device: Device) -> str:
        tags: TagStore = app.state.tags
        tag = tags.get(tag_id)
        if tag is None:
            raise HTTPException(404, f"Unknown tag: {tag_id}")

        payload = _validate_payload(await request.body(), tags.payload_model(tag_id))
        cooldown = settings.default_cooldown if tag.cooldown is None else tag.cooldown

        db: Database = app.state.db
        scan_id = db.reserve_scan(tag_id, device, payload, cooldown, app.state.clock())
        if scan_id is None:
            logger.info("Scan of %s by %s ignored (cooldown)", tag_id, device)
            return "Ignored (cooldown)"

        ctx = HandlerContext(tag_id=tag_id, device=device, payload=payload, settings=settings, db=db)
        failures = 0
        for name in tag.handlers:
            try:
                text = await REGISTRY[name](ctx)
            except HandlerError as exc:
                failures += 1
                text = f"{name} failed: {exc}"
                logger.warning("Handler %s failed for %s: %s", name, tag_id, exc)
            except Exception as exc:
                failures += 1
                text = f"{name} failed: {type(exc).__name__}"
                logger.exception("Handler %s crashed for %s", name, tag_id)
            ctx.previous.append(text)

        if failures == 0:
            status = "ok"
        elif failures == len(tag.handlers):
            status = "error"
        else:
            status = "partial"
        result = f"{tag_id}: " + " | ".join(ctx.previous)
        db.finish_scan(scan_id, result, status)
        logger.info("Scan of %s by %s -> %s (%s)", tag_id, device, result, status)
        return result

    @app.get("/last/{tag_id}", response_class=PlainTextResponse)
    async def last(tag_id: str, device: Device) -> str:
        _require_tag(app, tag_id)
        scan = app.state.db.last_scan(tag_id)
        if scan is None:
            return f"No scan yet for {tag_id}"
        when = scan.ts.astimezone(app.state.tz).strftime("%Y-%m-%d %H:%M")
        return f"Last scan: {when} ({scan.device})"

    @app.get("/stats/{tag_id}", response_class=PlainTextResponse)
    async def get_stats(tag_id: str, device: Device, period: stats.Period = Query("month")) -> str:
        _require_tag(app, tag_id)
        start = stats.period_start(period, app.state.clock(), app.state.tz)
        scans = app.state.db.scans_since(tag_id, start)
        return stats.summarize(tag_id, period, start, app.state.tz, scans)

    return app


def _require_tag(app: FastAPI, tag_id: str) -> None:
    if app.state.tags.get(tag_id) is None:
        raise HTTPException(404, f"Unknown tag: {tag_id}")


def _validate_payload(body: bytes, model: type[Any]) -> dict[str, Any]:
    data: Any = {}
    if body.strip():
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise HTTPException(422, "Invalid payload: body is not valid JSON") from exc
    if not isinstance(data, dict):
        raise HTTPException(422, "Invalid payload: body must be a JSON object")
    try:
        return model.model_validate(data).model_dump()
    except ValidationError as exc:
        raise HTTPException(422, f"Invalid payload: {_format_errors(exc.errors())}") from exc


def _format_errors(errors: Any) -> str:
    parts = []
    for err in errors:
        loc = ".".join(str(item) for item in err.get("loc", ()) if item not in ("body", "query", "path"))
        parts.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
    return "; ".join(parts)

