"""Sender sessions: a random token per gift, kept in an HttpOnly cookie scoped to that gift's API path.

The database only stores its sha256 hash. No accounts or passwords; resuming on another device (magic link) comes later.
"""

import hashlib
import hmac
import secrets
from uuid import UUID

from fastapi import HTTPException, Request, Response

from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q

COOKIE = "yd_s"
MAX_AGE = 60 * 60 * 24 * 60   # 60 days


def new_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_session_cookie(response: Response, gift_id: UUID, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=MAX_AGE, path=f"/gifts/{gift_id}", httponly=True,
                        samesite="lax", secure=settings().cookie_secure)


async def require_sender(gift_id: UUID, request: Request) -> UUID:
    """FastAPI dependency: the request must carry this gift's session cookie."""
    token = request.cookies.get(COOKIE)
    stored = await db.fetchval(Q.gift_session_hash, gift_id)
    if not token or stored is None or not hmac.compare_digest(stored, hash_token(token)):
        raise HTTPException(status_code=404, detail="Gift not found.")   # don't reveal that it exists
    return gift_id
