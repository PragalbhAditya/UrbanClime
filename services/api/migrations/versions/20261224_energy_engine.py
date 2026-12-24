"""energy engine

Revision ID: 5d1c3e7a9b20
Revises: 890dd44bf9df
Create Date: 2026-12-24 21:40:00
"""

from alembic import op

revision = "5d1c3e7a9b20"
down_revision = "890dd44bf9df"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE engine ADD VALUE IF NOT EXISTS 'ENERGY'")


def downgrade() -> None:
    """PostgreSQL can't take a value out of a type, and an unused one does no harm."""
