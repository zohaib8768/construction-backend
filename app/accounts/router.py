from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.accounts.models import Membership, Organization, Session, User
from app.accounts.schemas import AccountRead, Credentials, MemberRead, Registration
from app.accounts.security import (
    Auth,
    check_origin,
    dummy_hash,
    hash_password,
    issue_session,
    require_admin,
    verify_password,
)
from app.audit.models import AuditEvent
from app.audit.service import record
from app.core.db import DB
from app.core.limits import limit_auth_attempts

router = APIRouter(prefix="/auth", tags=["accounts"])


def account_read(user: User, organization: Organization, role: str) -> AccountRead:
    return AccountRead(
        id=user.id,
        email=user.email,
        organization_id=organization.id,
        organization_name=organization.name,
        role=role,
    )


@router.post("/register", response_model=AccountRead, status_code=201)
async def register(payload: Registration, request: Request, response: Response, db: DB):
    check_origin(request)
    await limit_auth_attempts(request)
    organization = Organization(name=payload.organization_name)
    user = User(email=str(payload.email), password_hash=await hash_password(payload.password))
    db.add_all([organization, user])
    try:
        await db.flush()
        db.add(Membership(user_id=user.id, organization_id=organization.id, role="admin"))
        db.add(
            AuditEvent(
                actor_id=user.id,
                organization_id=organization.id,
                action="account.registered",
                object_id=user.id,
                details={},
            )
        )
        await issue_session(db, user, response)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Email already registered") from exc
    return account_read(user, organization, "admin")


@router.post("/login", response_model=AccountRead)
async def login(payload: Credentials, request: Request, response: Response, db: DB):
    check_origin(request)
    await limit_auth_attempts(request)
    user = await db.scalar(select(User).where(User.email == str(payload.email)))
    valid = await verify_password(payload.password, user.password_hash if user else dummy_hash)
    if not user or not valid:
        raise HTTPException(401, "Invalid email or password")
    membership = (await db.scalars(select(Membership).where(Membership.user_id == user.id))).one()
    organization = await db.get(Organization, membership.organization_id)
    # Rotate the browser's previous session without revoking other devices.
    old_token = request.cookies.get("session")
    if old_token:
        from app.accounts.security import digest

        await db.execute(delete(Session).where(Session.token_hash == digest(old_token)))
    await issue_session(db, user, response)
    db.add(
        AuditEvent(
            actor_id=user.id,
            organization_id=organization.id,
            action="account.login",
            object_id=user.id,
            details={},
        )
    )
    await db.commit()
    return account_read(user, organization, membership.role)


@router.get("/me", response_model=AccountRead)
async def me(auth: Auth):
    return account_read(auth.user, auth.organization, auth.membership.role)


@router.post("/logout", status_code=204)
async def logout(auth: Auth, db: DB, response: Response):
    record(db, auth, "account.logout", auth.user.id)
    await db.delete(auth.session)
    await db.commit()
    response.delete_cookie("session", path="/")
    response.delete_cookie("csrf", path="/")


@router.get("/members", response_model=list[MemberRead])
async def members(auth: Auth, db: DB):
    require_admin(auth)
    rows = (
        await db.execute(
            select(User, Membership.role)
            .join(Membership)
            .where(Membership.organization_id == auth.organization.id)
            .order_by(User.email)
        )
    ).all()
    return [MemberRead(id=user.id, email=user.email, role=role) for user, role in rows]


@router.post("/members", response_model=MemberRead, status_code=201)
async def add_member(payload: Credentials, auth: Auth, db: DB):
    require_admin(auth)
    user = User(email=str(payload.email), password_hash=await hash_password(payload.password))
    db.add(user)
    try:
        await db.flush()
        db.add(Membership(user_id=user.id, organization_id=auth.organization.id, role="member"))
        record(db, auth, "account.member_created", user.id)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Email already registered") from exc
    return MemberRead(id=user.id, email=user.email, role="member")
