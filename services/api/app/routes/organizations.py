import uuid
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, joinedload

from app import billing
from app.audit import record
from app.auth.permissions import Action, allowed, may_change_member, may_grant, require_membership
from app.auth.sessions import CurrentUser
from app.auth.tokens import hash_token, new_token
from app.db import Db
from app.mail import link, send_mail
from app.models import Invitation, Membership, Organization, Role, User, utcnow
from app.rate_limit import limit
from app.schemas import (
    InvitationIn,
    InvitationOut,
    MemberOut,
    OrganizationIn,
    OrganizationOut,
    Page,
    RoleIn,
    TokenIn,
)

router = APIRouter(tags=["organizations"])


def describe(membership: Membership) -> OrganizationOut:
    return OrganizationOut(
        id=membership.organization_id, name=membership.organization.name, role=membership.role
    )


def describe_member(member: Membership) -> MemberOut:
    return MemberOut(user_id=member.user_id, name=member.user.name, email=member.user.email, role=member.role)


@router.post("/organizations", status_code=201)
def create(body: OrganizationIn, db: Db, user: CurrentUser) -> OrganizationOut:
    limit(f"create-organization:{user.id}", 20, 3600)
    organization = Organization(name=body.name)
    db.add(organization)
    db.flush()
    db.add(Membership(organization_id=organization.id, user_id=user.id, role=Role.OWNER))
    record(db, user, "organization.created", organization.id, organization.id, name=organization.name)
    return OrganizationOut(id=organization.id, name=organization.name, role=Role.OWNER)


@router.get("/organizations/{organization_id}")
def read(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> OrganizationOut:
    return describe(require_membership(db, user, organization_id))


@router.patch("/organizations/{organization_id}")
def rename(organization_id: uuid.UUID, body: OrganizationIn, db: Db, user: CurrentUser) -> OrganizationOut:
    membership = require_membership(db, user, organization_id, Action.MANAGE_MEMBERS)
    membership.organization.name = body.name
    record(db, user, "organization.renamed", organization_id, organization_id, name=body.name)
    return describe(membership)


@router.get("/organizations/{organization_id}/members")
def members(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[MemberOut]:
    require_membership(db, user, organization_id)
    rows = db.scalars(
        select(Membership)
        .where(Membership.organization_id == organization_id)
        .options(joinedload(Membership.user))
        .order_by(Membership.created_at, Membership.id)
    ).all()
    return Page(items=[describe_member(m) for m in rows], total=len(rows))


def _member(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
    """Locks the organization first, so two simultaneous changes can't remove the last two owners."""
    db.execute(select(Organization.id).where(Organization.id == organization_id).with_for_update())
    member = db.scalar(
        select(Membership)
        .where(Membership.organization_id == organization_id, Membership.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if member is None:
        raise HTTPException(404, "This person isn't in the organization.")
    return member


def _keep_an_owner(db: Session, member: Membership) -> None:
    owners = db.scalar(
        select(func.count()).where(
            Membership.organization_id == member.organization_id, Membership.role == Role.OWNER
        )
    )
    if member.role == Role.OWNER and owners == 1:
        raise HTTPException(409, "An organization needs an owner. Make someone else an owner first.")


@router.patch("/organizations/{organization_id}/members/{user_id}")
def change_role(
    organization_id: uuid.UUID, user_id: uuid.UUID, body: RoleIn, db: Db, user: CurrentUser
) -> MemberOut:
    actor = require_membership(db, user, organization_id, Action.MANAGE_MEMBERS)
    member = _member(db, organization_id, user_id)
    if not may_change_member(actor.role, member.role) or not may_grant(actor.role, body.role):
        raise HTTPException(403, "Only an owner can do that.")
    if body.role != Role.OWNER:
        _keep_an_owner(db, member)
    record(
        db, user, "member.role_changed", organization_id, user_id,
        name=member.user.name, before=member.role, after=body.role,
    )  # fmt: skip
    member.role = body.role
    return describe_member(member)


@router.delete("/organizations/{organization_id}/members/{user_id}", status_code=204)
def remove(organization_id: uuid.UUID, user_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    """Anyone may remove themselves. Project assignments go with the membership (foreign key cascade)."""
    leaving = user_id == user.id
    actor = require_membership(db, user, organization_id, None if leaving else Action.MANAGE_MEMBERS)
    member = _member(db, organization_id, user_id)
    if not leaving and not may_change_member(actor.role, member.role):
        raise HTTPException(403, "Only an owner can do that.")
    _keep_an_owner(db, member)
    record(
        db,
        user,
        "member.left" if leaving else "member.removed",
        organization_id,
        user_id,
        name=member.user.name,
    )
    db.delete(member)


@router.get("/organizations/{organization_id}/invitations")
def invitations(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[InvitationOut]:
    require_membership(db, user, organization_id, Action.MANAGE_MEMBERS)
    rows = db.scalars(
        select(Invitation)
        .where(Invitation.organization_id == organization_id, Invitation.accepted_at.is_(None))
        .order_by(Invitation.created_at.desc(), Invitation.id.desc())
    ).all()
    return Page(items=[InvitationOut.model_validate(i) for i in rows], total=len(rows))


@router.post("/organizations/{organization_id}/invitations", status_code=201)
def invite(
    organization_id: uuid.UUID, body: InvitationIn, db: Db, user: CurrentUser, background: BackgroundTasks
) -> InvitationOut:
    actor = require_membership(db, user, organization_id, Action.MANAGE_MEMBERS)
    if not may_grant(actor.role, body.role):
        raise HTTPException(403, "Only an owner can do that.")
    if user.email_verified_at is None:
        raise HTTPException(403, "Verify your own email address before inviting people.")
    limit(f"invite:{user.id}", 50, 3600)
    member = select(Membership.id).join(User).where(
        Membership.organization_id == organization_id, User.email == body.email
    )  # fmt: skip
    if db.scalar(member):
        raise HTTPException(409, "This person is already in the organization.")
    billing.check(db, organization_id, "members", inviting=body.email)

    db.execute(
        delete(Invitation).where(
            Invitation.organization_id == organization_id,
            Invitation.email == body.email,
            Invitation.accepted_at.is_(None),
        )
    )
    token = new_token()
    invitation = Invitation(
        organization_id=organization_id,
        email=body.email,
        role=body.role,
        token_hash=hash_token(token),
        invited_by=user.id,
        expires_at=utcnow() + timedelta(days=7),
    )
    db.add(invitation)
    db.flush()
    record(db, user, "invitation.created", organization_id, invitation.id, email=body.email, role=body.role)
    background.add_task(
        send_mail,
        body.email,
        f"Join {actor.organization.name} on UrbanClime",
        f"{user.name} invited you to join {actor.organization.name} on UrbanClime.\n\n"
        f"Open this link to accept:\n{link('accept-invitation', token)}\n\n"
        f"Sign in or register with {body.email}. The link works once, for seven days.\n",
    )
    return InvitationOut.model_validate(invitation)


@router.delete("/organizations/{organization_id}/invitations/{invitation_id}", status_code=204)
def revoke(organization_id: uuid.UUID, invitation_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    require_membership(db, user, organization_id, Action.MANAGE_MEMBERS)
    invitation = db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.organization_id == organization_id,
            Invitation.accepted_at.is_(None),
        )
    )
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    record(db, user, "invitation.revoked", organization_id, invitation.id, email=invitation.email)
    db.delete(invitation)


@router.post("/invitations/accept")
def accept(body: TokenIn, db: Db, user: CurrentUser) -> OrganizationOut:
    invitation = db.scalar(
        select(Invitation)
        .where(
            Invitation.token_hash == hash_token(body.token),
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > utcnow(),
        )
        .with_for_update()
    )
    if invitation is None:
        raise HTTPException(400, "This invitation has expired or was withdrawn. Ask for a new one.")
    if invitation.email != user.email:
        raise HTTPException(403, "This invitation was sent to a different email address.")
    sender = db.scalar(
        select(Membership.role).where(
            Membership.organization_id == invitation.organization_id,
            Membership.user_id == invitation.invited_by,
        )
    )
    if sender is None or not allowed(sender, Action.MANAGE_MEMBERS) or not may_grant(sender, invitation.role):
        raise HTTPException(400, "This invitation is no longer valid. Ask for a new one.")
    try:
        billing.check(db, invitation.organization_id, "members")
    except HTTPException as full:
        detail = "There is no free place in this organization. Ask the person who invited you to make room."
        raise HTTPException(full.status_code, detail) from full
    invitation.accepted_at = utcnow()
    user.email_verified_at = user.email_verified_at or utcnow()  # the link proved they own the address
    db.add(Membership(organization_id=invitation.organization_id, user_id=user.id, role=invitation.role))
    record(
        db, user, "invitation.accepted", invitation.organization_id, invitation.id, name=user.name,
        role=invitation.role,
    )  # fmt: skip
    db.flush()
    return describe(require_membership(db, user, invitation.organization_id))
