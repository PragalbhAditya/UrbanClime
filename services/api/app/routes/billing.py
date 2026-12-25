"""An organization's own view of its plan, and the platform's side: plans, customers and records of money."""

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app import billing
from app.audit import record
from app.auth.permissions import Action, require_membership, require_platform_admin
from app.auth.sessions import CurrentUser
from app.config import settings
from app.db import Db
from app.mail import send_mail
from app.models import (
    BillingKind,
    BillingRecord,
    Membership,
    Organization,
    Plan,
    Role,
    Subscription,
    User,
    utcnow,
)
from app.rate_limit import limit
from app.schemas import (
    BalanceOut,
    BillingRecordIn,
    BillingRecordOut,
    CustomerOut,
    ManagedPlanOut,
    OrganizationUsageOut,
    Page,
    PersonOut,
    PlanChangeIn,
    PlanIn,
    PlanOut,
    SubscriptionIn,
    SubscriptionOut,
    SubscriptionRequestIn,
    VoidIn,
)

router = APIRouter(tags=["subscriptions"])


def describe(db: Session, organization_id: uuid.UUID) -> SubscriptionOut:
    now = billing.standing(db, organization_id)
    asked = now.subscription and now.subscription.requested
    own = now.subscription and now.subscription.plan
    offered = db.scalars(select(Plan).where(Plan.retired_at.is_(None)).order_by(Plan.currency, Plan.price))
    mine = BillingRecord.organization_id == organization_id
    records = db.scalars(
        select(BillingRecord)
        .where(mine)
        .order_by(BillingRecord.issued_on.desc(), BillingRecord.id.desc())
        .limit(100)
    )
    signed = case((BillingRecord.kind == BillingKind.INVOICE, 1), else_=-1) * BillingRecord.amount
    due = func.sum(signed)
    balance = db.execute(
        select(BillingRecord.currency, due)
        .where(mine, BillingRecord.voided_at.is_(None))
        .group_by(BillingRecord.currency)
        .having(due != 0)
        .order_by(BillingRecord.currency)
    )
    return SubscriptionOut(
        plan=PlanOut.model_validate(now.plan) if now.plan else None,
        ends_on=now.subscription.ends_on if now.subscription else None,
        ended=now.ended,
        ended_plan=own.name if own and now.ended else None,
        requested=PlanOut.model_validate(asked) if asked else None,
        usage=billing.usage(db, organization_id),
        offered=[PlanOut.model_validate(p) for p in offered],
        records=[BillingRecordOut.model_validate(r) for r in records],
        balance=[BalanceOut(currency=c, due=d) for c, d in balance],
    )


@router.get("/organizations/{organization_id}/subscription")
def read(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> SubscriptionOut:
    require_membership(db, user, organization_id, Action.MANAGE_BILLING)
    return describe(db, organization_id)


@router.post("/organizations/{organization_id}/subscription/request")
def ask(
    organization_id: uuid.UUID,
    body: SubscriptionRequestIn,
    db: Db,
    user: CurrentUser,
    background: BackgroundTasks,
) -> SubscriptionOut:
    """Ask for a plan. The people who run the platform agree the payment and make the change."""
    membership = require_membership(db, user, organization_id, Action.MANAGE_BILLING)
    limit(f"plan-request:{user.id}", 10, 3600)
    plan = db.scalar(select(Plan).where(Plan.id == body.plan_id, Plan.retired_at.is_(None)))
    if plan is None:
        raise HTTPException(404, "This plan isn't offered.")
    found = billing.for_change(db, organization_id)
    found.requested, found.requested_at = plan, utcnow()
    db.flush()
    name = membership.organization.name
    record(db, user, "subscription.requested", organization_id, found.id, name=plan.name)
    for address in db.scalars(select(User.email).where(User.is_platform_admin)):
        background.add_task(
            send_mail,
            address,
            f"{name} asks for the plan {plan.name}",
            f"{user.name} ({user.email}) asks for the plan {plan.name} for {name}.\n\n"
            f"Agree the payment with them, then change their plan here:\n"
            f"{settings.web_origin}/platform/organizations/{organization_id}\n",
        )
    return describe(db, organization_id)


@router.delete("/organizations/{organization_id}/subscription/request")
def withdraw(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> SubscriptionOut:
    require_membership(db, user, organization_id, Action.MANAGE_BILLING)
    found = billing.for_change(db, organization_id)
    found.requested, found.requested_at = None, None
    db.flush()
    return describe(db, organization_id)


# For the people who run the platform. They see figures and money, and no customer's projects.


def _describe_plan(plan: Plan, customers: int) -> ManagedPlanOut:
    known = PlanOut.model_validate(plan).model_dump()
    return ManagedPlanOut(
        **known, is_default=plan.is_default, retired=plan.retired_at is not None, customers=customers
    )


def _customers(db: Session, plan: Plan) -> int:
    return db.scalar(select(func.count()).where(Subscription.plan_id == plan.id)) or 0


def _name_is_free(db: Session, name: str, but: uuid.UUID | None = None) -> None:
    if db.scalar(select(Plan.id).where(Plan.name == name, Plan.id.is_distinct_from(but))):
        raise HTTPException(409, f"There is already a plan called {name}.")


@router.get("/admin/plans")
def plans(db: Db, user: CurrentUser) -> Page[ManagedPlanOut]:
    require_platform_admin(user)
    rows = db.scalars(select(Plan).order_by(Plan.retired_at.is_not(None), Plan.currency, Plan.price, Plan.id))
    items = [_describe_plan(p, _customers(db, p)) for p in rows]
    return Page(items=items, total=len(items))


def _only_default(db: Session) -> None:
    db.execute(update(Plan).where(Plan.is_default).values(is_default=False))


@router.post("/admin/plans", status_code=201)
def add_plan(body: PlanIn, db: Db, user: CurrentUser) -> ManagedPlanOut:
    require_platform_admin(user)
    _name_is_free(db, body.name)
    if body.is_default:
        _only_default(db)
    plan = Plan(**body.model_dump())
    db.add(plan)
    db.flush()
    record(db, user, "plan.added", None, plan.id, name=plan.name)
    return _describe_plan(plan, 0)


@router.patch("/admin/plans/{plan_id}")
def change_plan(plan_id: uuid.UUID, body: PlanChangeIn, db: Db, user: CurrentUser) -> ManagedPlanOut:
    """Applies at once to everyone who is on it."""
    require_platform_admin(user)
    plan = db.scalar(select(Plan).where(Plan.id == plan_id).with_for_update())
    if plan is None:
        raise HTTPException(404, "Plan not found.")
    wanted = body.model_dump(exclude_unset=True)
    if "name" in wanted:
        _name_is_free(db, body.name, plan.id)
    retired = wanted.pop("retired", plan.retired_at is not None)
    if retired and wanted.get("is_default", plan.is_default):
        raise HTTPException(409, "Everybody without a plan has this one. Choose another for them first.")
    if wanted.get("is_default") and not plan.is_default:
        _only_default(db)
    plan.retired_at = (plan.retired_at or utcnow()) if retired else None
    for key, value in wanted.items():
        setattr(plan, key, value)
    db.flush()
    record(db, user, "plan.changed", None, plan.id, name=plan.name, changed=", ".join(body.model_fields_set))
    return _describe_plan(plan, _customers(db, plan))


@router.get("/admin/organizations")
def organizations(
    db: Db,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=320, pattern=r"^[^\x00]*$")] = "",
    requests: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Page[OrganizationUsageOut]:
    """Usage figures only. `q` is part of a name or of a member's email address."""
    require_platform_admin(user)
    where = []
    if q:
        people = select(Membership.organization_id).join(User).where(User.email.icontains(q, autoescape=True))
        where.append(or_(Organization.name.icontains(q, autoescape=True), Organization.id.in_(people)))
    if requests:
        asking = select(Subscription.organization_id).where(Subscription.requested_plan_id.is_not(None))
        where.append(Organization.id.in_(asking))
    known = billing.counts(Organization.id)
    rows = db.execute(
        select(Organization, Subscription, *known.values())
        .outerjoin(Subscription, Subscription.organization_id == Organization.id)
        .options(joinedload(Subscription.plan), joinedload(Subscription.requested))
        .where(*where)
        .order_by(Organization.created_at.desc(), Organization.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    everybody = billing.default_plan(db)
    items = []
    for organization, subscription, *figures in rows:
        now = billing.decide(subscription, everybody)
        items.append(
            OrganizationUsageOut(
                id=organization.id,
                name=organization.name,
                created_at=organization.created_at,
                plan=now.plan.name if now.plan else None,
                ends_on=subscription.ends_on if subscription else None,
                ended=now.ended,
                requested=subscription.requested.name if subscription and subscription.requested else None,
                **dict(zip(known, map(int, figures), strict=True)),
            )
        )
    total = db.scalar(select(func.count()).select_from(Organization).where(*where)) or 0
    return Page(items=items, total=total)


def _find(db: Session, organization_id: uuid.UUID) -> Organization:
    organization = db.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(404, "Organization not found.")
    return organization


def _owners(db: Session, organization_id: uuid.UUID) -> list[User]:
    query = select(User).join(Membership, Membership.user_id == User.id)
    mine = (Membership.organization_id == organization_id, Membership.role == Role.OWNER)
    return list(db.scalars(query.where(*mine).order_by(Membership.created_at, User.id)))


@router.get("/admin/organizations/{organization_id}")
def customer(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> CustomerOut:
    require_platform_admin(user)
    organization = _find(db, organization_id)
    return CustomerOut(
        id=organization.id,
        name=organization.name,
        created_at=organization.created_at,
        owners=[PersonOut(name=o.name, email=o.email) for o in _owners(db, organization_id)],
        subscription=describe(db, organization_id),
    )


@router.put("/admin/organizations/{organization_id}/subscription")
def change_subscription(
    organization_id: uuid.UUID, body: SubscriptionIn, db: Db, user: CurrentUser, background: BackgroundTasks
) -> SubscriptionOut:
    require_platform_admin(user)
    organization = _find(db, organization_id)
    plan = db.get(Plan, body.plan_id)
    if plan is None:
        raise HTTPException(404, "Plan not found.")
    before = billing.standing(db, organization_id).subscription
    if plan.retired_at and not (before and before.plan_id == plan.id):
        raise HTTPException(409, f"{plan.name} is no longer offered.")
    billing.apply(db, user, organization_id, plan, body.ends_on)
    until = f", until {body.ends_on:%d %B %Y}" if body.ends_on else ""
    for owner in _owners(db, organization_id):
        background.add_task(
            send_mail,
            owner.email,
            f"{organization.name} is on the plan {plan.name}",
            f"{organization.name} is now on the plan {plan.name}{until}.\n\n"
            f"See what it includes and what you use:\n"
            f"{settings.web_origin}/o/{organization_id}/subscription\n",
        )
    return describe(db, organization_id)


@router.post("/admin/organizations/{organization_id}/billing-records", status_code=201)
def add_record(
    organization_id: uuid.UUID, body: BillingRecordIn, db: Db, user: CurrentUser
) -> BillingRecordOut:
    require_platform_admin(user)
    _find(db, organization_id)
    same = select(BillingRecord.id).where(
        BillingRecord.kind == BillingKind.INVOICE, BillingRecord.number == body.number
    )
    if body.kind == BillingKind.INVOICE and db.scalar(same):
        raise HTTPException(409, f"There is already an invoice {body.number}.")
    saved = BillingRecord(organization_id=organization_id, recorded_by=user.id, **body.model_dump())
    db.add(saved)
    db.flush()
    record(db, user, f"billing.{body.kind}_recorded", organization_id, saved.id, number=body.number)
    return BillingRecordOut.model_validate(saved)


@router.post("/admin/organizations/{organization_id}/billing-records/{record_id}/void")
def void_record(
    organization_id: uuid.UUID, record_id: uuid.UUID, body: VoidIn, db: Db, user: CurrentUser
) -> BillingRecordOut:
    """Records are never erased. One made by mistake stays in the list, and stops counting."""
    require_platform_admin(user)
    mine = (BillingRecord.id == record_id, BillingRecord.organization_id == organization_id)
    found = db.scalar(select(BillingRecord).where(*mine).with_for_update())
    if found is None:
        raise HTTPException(404, "Record not found.")
    if found.voided_at is not None:
        raise HTTPException(409, "This record is already void.")
    found.voided_at, found.void_reason = utcnow(), body.reason
    db.flush()
    record(db, user, "billing.record_voided", organization_id, found.id, number=found.number)
    return BillingRecordOut.model_validate(found)
