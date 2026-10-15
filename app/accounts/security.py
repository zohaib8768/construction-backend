import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import APIKeyCookie
from pwdlib import PasswordHash
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.accounts.models import Membership, Organization, Session, User
from app.core.config import get_settings
from app.core.db import DB

password_hasher = PasswordHash.recommended()
dummy_hash = password_hasher.hash("not-a-real-account-password")
session_cookie = APIKeyCookie(name="session", auto_error=False)


def digest(value: str) -> str:
    return hmac.new(
        get_settings().app_secret_key.encode(), value.encode(), hashlib.sha256
    ).hexdigest()


def check_origin(request: Request) -> None:
    if request.headers.get("origin") not in get_settings().origins:
        raise HTTPException(403, "A trusted Origin header is required")


@dataclass
class Principal:
    user: User
    membership: Membership
    organization: Organization
    session: Session


async def current_principal(
    request: Request, db: DB, token: Annotated[str | None, Depends(session_cookie)]
) -> Principal:
    if not token:
        raise HTTPException(401, "Sign in required")
    result = (
        await db.execute(
            select(User, Membership, Organization, Session)
            .join(Membership, Membership.user_id == User.id)
            .join(Organization, Organization.id == Membership.organization_id)
            .join(Session, Session.user_id == User.id)
            .where(Session.token_hash == digest(token), Session.expires_at > datetime.now(UTC))
        )
    ).first()
    if not result:
        raise HTTPException(401, "Session expired or revoked")
    user, membership, organization, session = result
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request)
        csrf = request.headers.get("x-csrf-token", "")
        if not csrf or not secrets.compare_digest(digest(csrf), session.csrf_hash):
            raise HTTPException(403, "Invalid CSRF token")
    return Principal(user, membership, organization, session)


Auth = Annotated[Principal, Depends(current_principal)]


def require_admin(auth: Principal) -> None:
    if auth.membership.role != "admin":
        raise HTTPException(403, "Organization admin required")


async def issue_session(db, user: User, response: Response) -> None:
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    settings = get_settings()
    db.add(
        Session(
            user_id=user.id,
            token_hash=digest(token),
            csrf_hash=digest(csrf),
            expires_at=datetime.now(UTC) + timedelta(hours=settings.session_hours),
        )
    )
    await db.flush()
    for name, value, http_only in [("session", token, True), ("csrf", csrf, False)]:
        response.set_cookie(
            name,
            value,
            max_age=settings.session_hours * 3600,
            httponly=http_only,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )


async def hash_password(password: str) -> str:
    return await run_in_threadpool(password_hasher.hash, password)


async def verify_password(password: str, hashed: str) -> bool:
    return await run_in_threadpool(password_hasher.verify, password, hashed)
