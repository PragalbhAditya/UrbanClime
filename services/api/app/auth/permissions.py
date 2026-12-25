"""The only place that decides who may do what. Routes call these functions and never compare roles."""

import uuid
from enum import StrEnum

from fastapi import HTTPException
from sqlalchemy import Select, exists, select
from sqlalchemy.orm import Session

from app.models import Membership, Project, ProjectMember, Role, User


class Action(StrEnum):
    VIEW = "view"
    EDIT = "edit"
    SIMULATE = "simulate"
    CREATE = "create"
    ASSIGN = "assign"
    ARCHIVE = "archive"
    MANAGE_MEMBERS = "manage_members"
    MANAGE_BILLING = "manage_billing"


_ALL = frozenset(Action)
_MANAGER = frozenset({Action.VIEW, Action.EDIT, Action.SIMULATE, Action.CREATE, Action.ASSIGN})

EVERY_PROJECT = {Role.OWNER: _ALL, Role.ADMIN: _ALL, Role.PROJECT_MANAGER: _MANAGER}
ASSIGNED_ONLY = {
    Role.DESIGNER: frozenset({Action.VIEW, Action.EDIT, Action.SIMULATE}),
    Role.ANALYST: frozenset({Action.VIEW, Action.SIMULATE}),
    Role.VIEWER: frozenset({Action.VIEW}),
}


def allowed(role: Role, action: Action, *, assigned: bool = False) -> bool:
    if role in EVERY_PROJECT:
        return action in EVERY_PROJECT[role]
    return assigned and action in ASSIGNED_ONLY[role]


def require_membership(
    db: Session, user: User, organization_id: uuid.UUID, action: Action | None = None
) -> Membership:
    membership = db.scalar(
        select(Membership).where(Membership.organization_id == organization_id, Membership.user_id == user.id)
    )
    if membership is None:
        raise HTTPException(404, "Organization not found.")
    if action is not None and not allowed(membership.role, action):
        raise HTTPException(403, "Your role in this organization doesn't allow that.")
    return membership


def _assigned(user_id: uuid.UUID):
    return exists().where(ProjectMember.project_id == Project.id, ProjectMember.user_id == user_id)


def require_project(
    db: Session, user: User, project_id: uuid.UUID, action: Action
) -> tuple[Project, set[Action]]:
    """Return the project and everything this user may do with it."""
    row = db.execute(
        select(Project, Membership.role, _assigned(user.id))
        .join(Membership, Membership.organization_id == Project.organization_id)
        .where(Project.id == project_id, Membership.user_id == user.id)
    ).one_or_none()
    rights = {a for a in Action if row and allowed(row[1], a, assigned=row[2])}
    if row is None or Action.VIEW not in rights:
        raise HTTPException(404, "Project not found.")
    if action not in rights:
        raise HTTPException(403, "Your role doesn't allow that on this project.")
    return row[0], rights


def visible_projects(membership: Membership) -> Select[Project]:
    query = select(Project).where(Project.organization_id == membership.organization_id)
    if membership.role not in EVERY_PROJECT:
        query = query.where(_assigned(membership.user_id))
    return query


def may_change_member(actor: Role, target: Role) -> bool:
    return actor == Role.OWNER or target != Role.OWNER


def may_grant(actor: Role, role: Role) -> bool:
    return actor == Role.OWNER or role != Role.OWNER


def require_platform_admin(user: User) -> None:
    if not user.is_platform_admin:
        raise HTTPException(403, "Only platform administrators can see this.")
