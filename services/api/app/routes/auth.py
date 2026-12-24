from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record
from app.auth.passwords import hash_password, verify_password
from app.auth.sessions import COOKIE, CurrentSession, CurrentUser, issue_token, start_session, use_token
from app.config import settings
from app.db import Db
from app.mail import link, send_mail
from app.models import AuthSession, Membership, Organization, Role, TokenPurpose, User, utcnow
from app.rate_limit import limit
from app.schemas import (
    ChangePasswordIn,
    EmailIn,
    LoginIn,
    MeOut,
    OrganizationOut,
    ProfileIn,
    RegisterIn,
    ResetPasswordIn,
    TokenIn,
)

router = APIRouter(prefix="/auth", tags=["accounts"])
HOUR = 3600


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def describe(db: Session, user: User) -> MeOut:
    rows = db.execute(
        select(Organization.id, Organization.name, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user.id)
        .order_by(Membership.created_at, Membership.id)
    )
    return MeOut(
        id=user.id,
        email=user.email,
        name=user.name,
        email_verified=user.email_verified_at is not None,
        is_platform_admin=user.is_platform_admin,
        organizations=[OrganizationOut(id=id, name=name, role=role) for id, name, role in rows],
    )


def mail_verification(db: Session, background: BackgroundTasks, user: User) -> None:
    token = issue_token(db, user, TokenPurpose.VERIFY_EMAIL, timedelta(days=2))
    background.add_task(
        send_mail,
        user.email,
        "Verify your email for UrbanClime",
        f"Hello {user.name},\n\nOpen this link to verify your email address:\n"
        f"{link('verify-email', token)}\n\nIt works once, for two days, while you're signed in. If you "
        "didn't create an UrbanClime account, don't open it. Someone may have used your address.\n",
    )


@router.post("/register", status_code=201)
def register(
    body: RegisterIn, request: Request, response: Response, db: Db, background: BackgroundTasks
) -> MeOut:
    limit(f"register:{client_ip(request)}", settings.signups_per_hour, HOUR)
    user = User(email=body.email, name=body.name, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        raise HTTPException(409, "An account with this email already exists. Sign in instead.") from error
    organization = Organization(name=f"{body.name}'s workspace"[:120])
    db.add(organization)
    db.flush()
    db.add(Membership(organization_id=organization.id, user_id=user.id, role=Role.OWNER))
    record(db, user, "organization.created", organization.id, organization.id, name=organization.name)
    mail_verification(db, background, user)
    start_session(db, response, user)
    db.flush()
    return describe(db, user)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Db) -> MeOut:
    limit(f"login-ip:{client_ip(request)}", 100, 900)
    limit(f"login:{body.email}", 10, 900)
    user = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        raise HTTPException(401, "That email and password don't match.")
    start_session(db, response, user)
    return describe(db, user)


@router.post("/logout", status_code=204)
def logout(db: Db, session: CurrentSession, response: Response) -> None:
    db.delete(session)
    response.delete_cookie(COOKIE)


@router.get("/me")
def me(db: Db, user: CurrentUser) -> MeOut:
    return describe(db, user)


@router.patch("/me")
def update_profile(body: ProfileIn, db: Db, user: CurrentUser) -> MeOut:
    user.name = body.name
    return describe(db, user)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, db: Db, user: CurrentUser, session: CurrentSession) -> None:
    limit(f"change-password:{user.id}", 10, 900)
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(400, "Your current password isn't right.")
    user.password_hash = hash_password(body.password)
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != session.id))


@router.post("/resend-verification", status_code=202)
def resend_verification(db: Db, user: CurrentUser, background: BackgroundTasks) -> None:
    limit(f"verify:{user.id}", 5, HOUR)
    if user.email_verified_at is None:
        mail_verification(db, background, user)


@router.post("/verify-email", status_code=204)
def verify_email(body: TokenIn, db: Db, user: CurrentUser) -> None:
    """Needs the account's own session. Otherwise someone could register an address they don't own and
    have its real owner verify it for them. The owner can take the account back by resetting the password."""
    if use_token(db, body.token, TokenPurpose.VERIFY_EMAIL) != user.id:
        raise HTTPException(403, "This link is for a different account. Sign in to that one first.")
    user.email_verified_at = user.email_verified_at or utcnow()


@router.post("/forgot-password", status_code=202)
def forgot_password(body: EmailIn, request: Request, db: Db, background: BackgroundTasks) -> None:
    """Answers the same way whether or not the account exists."""
    limit(f"forgot-ip:{client_ip(request)}", 20, HOUR)
    limit(f"forgot:{body.email}", 5, HOUR)
    user = db.scalar(select(User).where(User.email == body.email))
    if user is None:
        return
    token = issue_token(db, user, TokenPurpose.RESET_PASSWORD, timedelta(hours=1))
    background.add_task(
        send_mail,
        user.email,
        "Reset your UrbanClime password",
        f"Hello {user.name},\n\nOpen this link to choose a new password:\n"
        f"{link('reset-password', token)}\n\nIt works once, for one hour. If you didn't ask for this, "
        "you can ignore this message. Your password hasn't changed.\n",
    )


@router.post("/reset-password", status_code=204)
def reset_password(body: ResetPasswordIn, db: Db) -> None:
    user = db.get_one(User, use_token(db, body.token, TokenPurpose.RESET_PASSWORD))
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or utcnow()  # the link proved they own the address
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
