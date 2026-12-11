"""Bearer token authentication, one token per device."""

from __future__ import annotations

import hmac

from fastapi import HTTPException, Request, status


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Unauthorized: missing or invalid token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate(header: str | None, tokens: dict[str, str]) -> str | None:
    """Return the device name for a valid `Bearer <token>` header, else None."""
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    device = None
    # Compare against every token so timing does not depend on which one matches.
    for known, name in tokens.items():
        if hmac.compare_digest(known.encode(), token.encode()):
            device = name
    return device


def require_device(request: Request) -> str:
    """FastAPI dependency: return the authenticated device or raise 401."""
    device = authenticate(request.headers.get("authorization"), request.app.state.tokens)
    if device is None:
        raise _unauthorized()
    return device
