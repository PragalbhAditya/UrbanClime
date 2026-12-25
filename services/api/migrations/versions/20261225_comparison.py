"""comparison

Revision ID: 7a1f0d94be63
Revises: 4c0e21c3312d
Create Date: 2026-12-25 14:30:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "7a1f0d94be63"
down_revision = "4c0e21c3312d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("simulation_jobs", sa.Column("conditions_sha256", sa.String(64), nullable=True))
    op.add_column(
        "projects",
        sa.Column("comparison", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("projects", "comparison")
    op.drop_column("simulation_jobs", "conditions_sha256")
