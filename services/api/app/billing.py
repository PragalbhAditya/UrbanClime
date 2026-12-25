"""Plans, and the limits that come with them. Nothing here takes money: invoices and payments made elsewhere
are written down, and `apply` is the one place that puts a customer on a plan."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import ScalarSelect, func, select
from sqlalchemy.orm import Session, joinedload

from app.audit import record
from app.models import (
    Engine,
    Invitation,
    JobStatus,
    Membership,
    Organization,
    Plan,
    Project,
    ProjectFile,
    SimulationJob,
    Subscription,
    User,
    utcnow,
)
from app.schemas import UsageOut

Thing = Literal["members", "projects", "runs", "storage"]
MB = 1024 * 1024
FREE_AGAIN = "have an owner ask for another plan on the Subscription page."


@dataclass(frozen=True)
class Standing:
    """What an organization has now. No plan: nothing is limited."""

    plan: Plan | None
    subscription: Subscription | None
    ended: bool  # the subscription is over, so this is the plan for everybody, if there is one


def _this_month() -> datetime:
    return utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def counts(organization_id: Any) -> dict[str, ScalarSelect[int]]:
    """What is in use, for one organization or for each row of a list of them. Runs that failed or were
    cancelled don't count, and neither do reports."""
    return {
        "members": select(func.count())
        .select_from(Membership)
        .where(Membership.organization_id == organization_id)
        .scalar_subquery(),
        "projects": select(func.count())
        .select_from(Project)
        .where(Project.organization_id == organization_id, Project.archived_at.is_(None))
        .scalar_subquery(),
        "runs_this_month": select(func.count())
        .select_from(SimulationJob)
        .join(Project, Project.id == SimulationJob.project_id)
        .where(
            Project.organization_id == organization_id,
            SimulationJob.created_at >= _this_month(),
            SimulationJob.status.not_in((JobStatus.FAILED, JobStatus.CANCELLED)),
            SimulationJob.engine != Engine.REPORT,
        )
        .scalar_subquery(),
        "storage_bytes": select(func.coalesce(func.sum(ProjectFile.size_bytes), 0))
        .join(Project, Project.id == ProjectFile.project_id)
        .where(Project.organization_id == organization_id)
        .scalar_subquery(),
    }


def usage(db: Session, organization_id: uuid.UUID) -> UsageOut:
    known = counts(organization_id)
    return UsageOut(**dict(zip(known, map(int, db.execute(select(*known.values())).one()), strict=True)))


def default_plan(db: Session) -> Plan | None:
    return db.scalar(select(Plan).where(Plan.is_default))


def decide(subscription: Subscription | None, everybody: Plan | None) -> Standing:
    own = subscription.plan if subscription else None
    if subscription is None or own is None:
        return Standing(everybody, subscription, False)
    ended = subscription.ends_on is not None and subscription.ends_on < utcnow().date()
    # With nothing to fall back to, its limits stay: an ended subscription must not become an unlimited one
    return Standing(everybody or own if ended else own, subscription, ended)


def standing(db: Session, organization_id: uuid.UUID) -> Standing:
    query = select(Subscription).where(Subscription.organization_id == organization_id)
    found = db.scalar(query.options(joinedload(Subscription.plan), joinedload(Subscription.requested)))
    return decide(found, default_plan(db))


def _invited(db: Session, organization_id: uuid.UUID, but: str) -> int:
    query = select(func.count()).where(
        Invitation.organization_id == organization_id,
        Invitation.accepted_at.is_(None),
        Invitation.expires_at > utcnow(),
        Invitation.email != but,
    )
    return db.scalar(query) or 0


def check(
    db: Session, organization_id: uuid.UUID, thing: Thing, more: int = 1, inviting: str | None = None
) -> None:
    """Refuse what the plan doesn't include. Only new things: a smaller plan takes nothing away.
    `inviting`: people who were invited hold a place too, except for this address."""
    plan = standing(db, organization_id).plan
    if plan is None:
        return
    most = {
        "members": plan.max_members,
        "projects": plan.max_projects,
        "runs": plan.max_runs_a_month,
        "storage": None if plan.max_storage_mb is None else plan.max_storage_mb * MB,
    }[thing]
    if most is None:
        return
    # Others wait here until our change is saved, so two can't both take the last place.
    mine = select(Organization.id).where(Organization.id == organization_id)
    db.execute(mine.with_for_update(key_share=True))
    now = usage(db, organization_id)
    used = {
        "members": now.members + (_invited(db, organization_id, inviting) if inviting else 0),
        "projects": now.projects,
        "runs": now.runs_this_month,
        "storage": now.storage_bytes,
    }[thing]
    if used + more <= most:
        return
    s = "" if most == 1 else "s"
    said = {
        "members": f"{most} {'people' if s else 'person'}, and every place is taken, counting invitations. "
        "Remove someone, or",
        "projects": f"{most} active project{s}, and {used} in use. Archive one, or",
        "runs": f"{most} simulation{s} a month, and {used} used. The count starts again next month, or",
        "storage": f"{most // MB} MB of files, and {used / MB:.1f} MB is in use. Delete some, or",
    }[thing]
    raise HTTPException(402, f"Your plan, {plan.name}, includes {said} {FREE_AGAIN}")


def for_change(db: Session, organization_id: uuid.UUID) -> Subscription:
    """The organization's row, made when it is first needed. The organization is locked, so there is one."""
    db.execute(select(Organization.id).where(Organization.id == organization_id).with_for_update())
    query = select(Subscription).where(Subscription.organization_id == organization_id)
    found = db.scalar(query.execution_options(populate_existing=True))
    if found is None:
        found = Subscription(organization_id=organization_id)
        db.add(found)
    return found


def apply(db: Session, user: User, organization_id: uuid.UUID, plan: Plan, ends_on: date | None) -> None:
    """Put an organization on a plan. An online payment service would call this too, once there is one."""
    found = for_change(db, organization_id)
    found.plan, found.ends_on = plan, ends_on
    found.requested, found.requested_at = None, None
    db.flush()
    until = {"until": ends_on.isoformat()} if ends_on else {}
    record(db, user, "subscription.changed", organization_id, found.id, name=plan.name, **until)
