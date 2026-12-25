"""city heat studies

Revision ID: 2b9d5e7c1a40
Revises: 7a1f0d94be63
Create Date: 2026-12-25 17:00:00
"""

from alembic import op

revision = "2b9d5e7c1a40"
down_revision = "7a1f0d94be63"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():  # a new value can only be used once it is committed
        op.execute("ALTER TYPE engine ADD VALUE IF NOT EXISTS 'CITY'")
    op.alter_column("simulation_jobs", "design_revision_id", nullable=True)
    op.create_check_constraint(
        "design", "simulation_jobs", "(engine = 'CITY') = (design_revision_id IS NULL)"
    )


def downgrade() -> None:
    """Fails while there are studies: they have no design, and must not be deleted silently. PostgreSQL can't
    take a value out of a type, and an unused one does no harm."""
    op.drop_constraint("design", "simulation_jobs", type_="check")
    op.alter_column("simulation_jobs", "design_revision_id", nullable=False)
