"""reports

Revision ID: b1f0c7d25e93
Revises: 9e4c6a2f7b18
Create Date: 2026-12-25 20:00:00
"""

from alembic import op

revision = "b1f0c7d25e93"
down_revision = "9e4c6a2f7b18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():  # a new value can only be used once it is committed
        op.execute("ALTER TYPE engine ADD VALUE IF NOT EXISTS 'REPORT'")
    op.drop_constraint("design", "simulation_jobs", type_="check")
    op.create_check_constraint(
        "design", "simulation_jobs", "(engine IN ('CITY', 'REPORT')) = (design_revision_id IS NULL)"
    )


def downgrade() -> None:
    """Fails while there are reports, which must not be deleted silently."""
    op.drop_constraint("design", "simulation_jobs", type_="check")
    op.create_check_constraint(
        "design", "simulation_jobs", "(engine = 'CITY') = (design_revision_id IS NULL)"
    )
