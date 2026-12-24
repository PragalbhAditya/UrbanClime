import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Response
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.auth.tokens import hash_token, new_token
from app.config import settings
from app.db import Db
from app.models import AuthSession, AuthToken, TokenPurpose, User, utcnow

COOKIE = "uc_session"


def start_session(db: Session, response: Response, user: User) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at <= utcnow()))
    token = new_token()
    lifetime = timedelta(days=settings.session_days)
    db.add(AuthSession(token_hash=hash_token(token), user_id=user.id, expires_at=utcnow() + lifetime))
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
    )


def current_session(db: Db, uc_session: Annotated[str | None, Cookie()] = None) -> AuthSession:
    session = uc_session and db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == hash_token(uc_session), AuthSession.expires_at > utcnow()
        )
    )
    if not session:
        raise HTTPException(401, "Sign in to continue.")
    return session


CurrentSession = Annotated[AuthSession, Depends(current_session)]


def current_user(db: Db, session: CurrentSession) -> User:
    return db.get_one(User, session.user_id)


CurrentUser = Annotated[User, Depends(current_user)]


def issue_token(db: Session, user: User, purpose: TokenPurpose, valid_for: timedelta) -> str:
    """Only the newest link of each kind works."""
    db.execute(delete(AuthToken).where(AuthToken.user_id == user.id, AuthToken.purpose == purpose))
    token = new_token()
    db.add(
        AuthToken(
            token_hash=hash_token(token), user_id=user.id, purpose=purpose, expires_at=utcnow() + valid_for
        )
    )
    return token


def use_token(db: Session, token: str, purpose: TokenPurpose) -> uuid.UUID:
    """Marks the token used in the same statement that checks it, so two requests can't both succeed."""
    user_id = db.scalar(
        update(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(token),
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > utcnow(),
        )
        .values(used_at=utcnow())
        .returning(AuthToken.user_id)
    )
    if user_id is None:
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    return user_id
