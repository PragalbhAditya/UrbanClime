from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.auth.permissions import require_platform_admin
from app.auth.sessions import CurrentUser
from app.db import Db
from app.models import Membership, Organization, Project, ProjectFile
from app.schemas import OrganizationUsageOut, Page

router = APIRouter(prefix="/admin", tags=["platform administration"])


@router.get("/organizations")
def organizations(
    db: Db,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Page[OrganizationUsageOut]:
    """Usage figures only. Platform administrators get no access to customers' projects."""
    require_platform_admin(user)
    members = select(func.count()).where(Membership.organization_id == Organization.id).scalar_subquery()
    projects = select(func.count()).where(Project.organization_id == Organization.id).scalar_subquery()
    stored = (
        select(func.coalesce(func.sum(ProjectFile.size_bytes), 0))
        .join(Project, Project.id == ProjectFile.project_id)
        .where(Project.organization_id == Organization.id)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Organization.id, Organization.name, Organization.created_at, members, projects, stored)
        .order_by(Organization.created_at.desc(), Organization.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = [
        OrganizationUsageOut(id=i, name=n, created_at=c, members=m, projects=p, storage_bytes=int(s))
        for i, n, c, m, p, s in rows
    ]
    return Page(items=items, total=db.scalar(select(func.count()).select_from(Organization)) or 0)
