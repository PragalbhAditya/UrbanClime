"""outdoor engine

Revision ID: 8e4b6f2d1c57
Revises: 5d1c3e7a9b20
Create Date: 2026-12-24 23:50:00
"""

from alembic import op

revision = "8e4b6f2d1c57"
down_revision = "5d1c3e7a9b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE engine ADD VALUE IF NOT EXISTS 'OUTDOOR'")


def downgrade() -> None:
    """PostgreSQL can't take a value out of a type, and an unused one does no harm."""
