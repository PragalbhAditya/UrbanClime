import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import joinedload

from app import billing
from app.audit import record
from app.auth.permissions import Action, require_membership, require_project, visible_projects
from app.auth.sessions import CurrentUser
from app.db import Db
from app.models import Membership, Project, ProjectMember, ProjectType, utcnow
from app.routes.organizations import describe_member
from app.schemas import MemberOut, Page, ProjectDetailOut, ProjectIn, ProjectOut, ProjectPatch

router = APIRouter(tags=["projects"])


def describe(project: Project, rights: set[Action]) -> ProjectDetailOut:
    return ProjectDetailOut(**ProjectOut.model_validate(project).model_dump(), permissions=sorted(rights))


def require_active(project: Project) -> None:
    if project.archived_at is not None:
        raise HTTPException(409, "This project is archived. Restore it to make changes.")


@router.post("/organizations/{organization_id}/projects", status_code=201)
def create(organization_id: uuid.UUID, body: ProjectIn, db: Db, user: CurrentUser) -> ProjectDetailOut:
    require_membership(db, user, organization_id, Action.CREATE)
    billing.check(db, organization_id, "projects")
    project = Project(organization_id=organization_id, created_by=user.id, **body.model_dump())
    db.add(project)
    db.flush()
    record(db, user, "project.created", organization_id, project.id, name=project.name)
    return describe(*require_project(db, user, project.id, Action.VIEW))


@router.get("/organizations/{organization_id}/projects")
def index(
    organization_id: uuid.UUID,
    db: Db,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=160, pattern=r"^[^\x00]*$")] = "",
    type: ProjectType | None = None,
    archived: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Page[ProjectOut]:
    query = visible_projects(require_membership(db, user, organization_id)).where(
        Project.archived_at.is_not(None) if archived else Project.archived_at.is_(None)
    )
    if q:
        query = query.where(Project.name.icontains(q, autoescape=True))
    if type:
        query = query.where(Project.type == type)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Project.updated_at.desc(), Project.id.desc()).limit(limit).offset(offset)
    )
    return Page(items=[ProjectOut.model_validate(p) for p in rows], total=total)


@router.get("/projects/{project_id}")
def read(project_id: uuid.UUID, db: Db, user: CurrentUser) -> ProjectDetailOut:
    return describe(*require_project(db, user, project_id, Action.VIEW))


@router.patch("/projects/{project_id}")
def edit(project_id: uuid.UUID, body: ProjectPatch, db: Db, user: CurrentUser) -> ProjectDetailOut:
    project, rights = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(project, field, value)
    record(db, user, "project.edited", project.organization_id, project.id, name=project.name)
    db.flush()
    return describe(project, rights)


@router.post("/projects/{project_id}/archive")
def archive(project_id: uuid.UUID, db: Db, user: CurrentUser) -> ProjectDetailOut:
    project, rights = require_project(db, user, project_id, Action.ARCHIVE)
    if project.archived_at is None:
        project.archived_at = utcnow()
        record(db, user, "project.archived", project.organization_id, project.id, name=project.name)
        db.flush()
    return describe(project, rights)


@router.post("/projects/{project_id}/restore")
def restore(project_id: uuid.UUID, db: Db, user: CurrentUser) -> ProjectDetailOut:
    project, rights = require_project(db, user, project_id, Action.ARCHIVE)
    if project.archived_at is not None:
        billing.check(db, project.organization_id, "projects")
        project.archived_at = None
        record(db, user, "project.restored", project.organization_id, project.id, name=project.name)
        db.flush()
    return describe(project, rights)


@router.get("/projects/{project_id}/members")
def members(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[MemberOut]:
    """People assigned to the project. Owners, admins and project managers have access anyway."""
    project, _ = require_project(db, user, project_id, Action.VIEW)
    rows = db.scalars(
        select(Membership)
        .join(ProjectMember, ProjectMember.user_id == Membership.user_id)
        .where(ProjectMember.project_id == project.id, Membership.organization_id == project.organization_id)
        .options(joinedload(Membership.user))
        .order_by(ProjectMember.created_at, ProjectMember.id)
    ).all()
    return Page(items=[describe_member(m) for m in rows], total=len(rows))


@router.put("/projects/{project_id}/members/{user_id}", status_code=204)
def assign(project_id: uuid.UUID, user_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    project, _ = require_project(db, user, project_id, Action.ASSIGN)
    require_active(project)
    member = db.scalar(
        select(Membership)
        .where(Membership.organization_id == project.organization_id, Membership.user_id == user_id)
        .options(joinedload(Membership.user))
    )
    if member is None:
        raise HTTPException(404, "This person isn't in the organization.")
    added = db.scalar(
        insert(ProjectMember)
        .values(project_id=project.id, organization_id=project.organization_id, user_id=user_id)
        .on_conflict_do_nothing(index_elements=["project_id", "user_id"])
        .returning(ProjectMember.id)
    )
    if added:
        record(
            db, user, "project.member_added", project.organization_id, project.id,
            name=project.name, person=member.user.name,
        )  # fmt: skip


@router.delete("/projects/{project_id}/members/{user_id}", status_code=204)
def unassign(project_id: uuid.UUID, user_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    project, _ = require_project(db, user, project_id, Action.ASSIGN)
    removed = db.scalar(
        delete(ProjectMember)
        .where(ProjectMember.project_id == project.id, ProjectMember.user_id == user_id)
        .returning(ProjectMember.id)
    )
    if removed:
        record(db, user, "project.member_removed", project.organization_id, project.id, name=project.name)
