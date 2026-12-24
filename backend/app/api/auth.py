"""Multi-user registration, login, session revocation, and identity endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes import current_user, db_session
from app.core.auth import create_session_token, hash_password, verify_password
from app.models.entities import AuditEvent, User, UserSession

auth_router = APIRouter(prefix="/auth", tags=["authentication"])


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=10, max_length=200)
    display_name: str = Field(min_length=1, max_length=160)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=1, max_length=200)


def _normalize_email(email: str) -> str:
    cleaned = email.strip().casefold()
    if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
        raise HTTPException(
            422,
            detail={"code": "INVALID_EMAIL", "message": "Provide a valid email address."},
        )
    return cleaned


@auth_router.post("/register", status_code=201)
def register_user(
    payload: RegisterRequest,
    session: Session = Depends(db_session),
) -> dict:
    email = _normalize_email(payload.email)
    existing = session.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            409,
            detail={"code": "EMAIL_EXISTS", "message": "An account with this email already exists."},
        )
    user = User(
        email=email,
        display_name=payload.display_name.strip(),
        role="recruiter",  # Always assign standard non-admin role on self-registration.
        password_hash=hash_password(payload.password),
        is_active=True,
        token_version=1,
    )
    session.add(user)
    session.flush()
    user_session = UserSession(
        user_id=user.id,
        revoked=False,
        expires_at=datetime.now(timezone.utc),
    )
    session.add(user_session)
    session.flush()
    token, expires_at = create_session_token(
        user_id=user.id,
        session_id=user_session.id,
        role=user.role,
        token_version=user.token_version,
    )
    user_session.expires_at = expires_at
    session.add(
        AuditEvent(
            actor_id=user.id,
            action="user_registered",
            details={"role": user.role},
        )
    )
    session.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expires_at.isoformat(),
        "user": {
            "id": str(user.id),
            "email": user.email,
            "display_name": user.display_name,
            "role": user.role,
        },
    }


@auth_router.post("/login")
def login_user(
    payload: LoginRequest,
    session: Session = Depends(db_session),
) -> dict:
    email = _normalize_email(payload.email)
    user = session.scalar(select(User).where(User.email == email))
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            401,
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "Invalid email or password.",
            },
        )
    user_session = UserSession(
        user_id=user.id,
        revoked=False,
        expires_at=datetime.now(timezone.utc),
    )
    session.add(user_session)
    session.flush()
    token, expires_at = create_session_token(
        user_id=user.id,
        session_id=user_session.id,
        role=user.role,
        token_version=user.token_version,
    )
    user_session.expires_at = expires_at
    session.add(
        AuditEvent(
            actor_id=user.id,
            action="user_logged_in",
            details={"session_id": str(user_session.id)},
        )
    )
    session.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expires_at.isoformat(),
        "user": {
            "id": str(user.id),
            "email": user.email,
            "display_name": user.display_name,
            "role": user.role,
        },
    }


@auth_router.get("/me")
def get_me(request: Request, user: User = Depends(current_user)) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "auth_type": getattr(request.state, "auth_type", "unknown"),
    }


@auth_router.post("/logout")
def logout_session(
    request: Request,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    sid = getattr(request.state, "session_id", None)
    if sid:
        row = session.get(UserSession, UUID(str(sid)))
        if row and row.user_id == user.id:
            row.revoked = True
            session.commit()
    return {"revoked": True}


@auth_router.post("/logout-all")
def logout_all_sessions(
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    user.token_version = (user.token_version or 1) + 1
    session.commit()
    return {"revoked_all": True}
