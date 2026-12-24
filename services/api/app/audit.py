import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record(
    db: Session,
    user: User,
    action: str,
    organization_id: uuid.UUID | None,
    target_id: uuid.UUID,
    **detail: str,
) -> None:
    """Saved in the same transaction as the change, so there is never one without the other."""
    db.add(
        AuditLog(
            user_id=user.id,
            action=action,
            organization_id=organization_id,
            target_id=target_id,
            detail=detail,
        )
    )
