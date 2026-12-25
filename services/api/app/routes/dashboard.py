import uuid

from fastapi import APIRouter
from sqlalchemy import func, or_, select
from sqlalchemy.orm import joinedload

from app.auth.permissions import Action, allowed, require_membership, visible_projects
from app.auth.sessions import CurrentUser
from app.db import Db
from app.models import (
    AuditLog,
    Device,
    Engine,
    Invitation,
    JobStatus,
    Membership,
    Project,
    ProjectFile,
    SimulationJob,
    utcnow,
)
from app.routes.organizations import describe
from app.routes.simulations import ELSEWHERE
from app.schemas import ActivityOut, DashboardOut, ProjectOut, RecentReportOut

router = APIRouter(tags=["dashboard"])
ABOUT_PROJECTS = (
    "project",
    "file",
    "design",
    "library",
    "simulation",
    "heat_map",
    "device",
    "intervention",
    "report",
)


@router.get("/organizations/{organization_id}/dashboard")
def dashboard(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> DashboardOut:
    membership = require_membership(db, user, organization_id)
    visible = visible_projects(membership).subquery()
    total, active = db.execute(
        select(func.count(), func.count().filter(visible.c.archived_at.is_(None))).select_from(visible)
    ).one()
    storage_bytes = db.scalar(
        select(func.coalesce(func.sum(ProjectFile.size_bytes), 0)).where(
            ProjectFile.project_id.in_(select(visible.c.id))
        )
    )
    simulations = db.scalar(
        select(func.count()).where(
            SimulationJob.project_id.in_(select(visible.c.id)),
            SimulationJob.status == JobStatus.COMPLETED,
            SimulationJob.engine.not_in(ELSEWHERE),
        )
    )
    silent_after = func.make_interval(0, 0, 0, 0, 0, 0, 3 * Device.interval_s + 60)
    stations, online = db.execute(
        select(func.count(), func.count().filter(Device.last_seen_at >= func.now() - silent_after)).where(
            Device.project_id.in_(select(visible.c.id)), Device.retired_at.is_(None)
        )
    ).one()
    members = db.scalar(select(func.count()).where(Membership.organization_id == organization_id))

    pending = None
    activity = select(AuditLog).where(AuditLog.organization_id == organization_id)
    if allowed(membership.role, Action.MANAGE_MEMBERS):
        pending = db.scalar(
            select(func.count()).where(
                Invitation.organization_id == organization_id,
                Invitation.accepted_at.is_(None),
                Invitation.expires_at > utcnow(),
            )
        )
    elif allowed(membership.role, Action.VIEW):  # sees every project, but not changes to people
        activity = activity.where(
            or_(
                AuditLog.user_id == user.id,
                *(AuditLog.action.startswith(f"{kind}.") for kind in ABOUT_PROJECTS),
            )
        )
    else:
        activity = activity.where(AuditLog.user_id == user.id)

    recent = db.scalars(
        visible_projects(membership)
        .where(Project.archived_at.is_(None))
        .order_by(Project.updated_at.desc(), Project.id.desc())
        .limit(5)
    )
    reports = db.execute(
        select(SimulationJob, visible.c.name)
        .join(visible, visible.c.id == SimulationJob.project_id)
        .where(SimulationJob.engine == Engine.REPORT, SimulationJob.status == JobStatus.COMPLETED)
        .order_by(SimulationJob.finished_at.desc(), SimulationJob.id.desc())
        .limit(5)
    ).all()
    events = db.scalars(
        activity.options(joinedload(AuditLog.user))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(8)
    )
    return DashboardOut(
        organization=describe(membership),
        projects_active=active,
        projects_archived=total - active,
        members=members or 0,
        storage_bytes=int(storage_bytes or 0),
        simulations_completed=simulations or 0,
        stations=stations,
        stations_online=online,
        pending_invitations=pending,
        recent_projects=[ProjectOut.model_validate(p) for p in recent],
        recent_reports=[
            RecentReportOut(
                id=job.id,
                project_id=job.project_id,
                project_name=name,
                title=job.settings["title"],
                finished_at=job.finished_at,
            )
            for job, name in reports
            if job.finished_at
        ],
        recent_activity=[
            ActivityOut(
                id=e.id,
                action=e.action,
                user_name=e.user.name if e.user else None,
                detail=e.detail,
                created_at=e.created_at,
            )
            for e in events
        ],
    )
