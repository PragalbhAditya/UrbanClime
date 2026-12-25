"""interventions

Revision ID: 9e4c6a2f7b18
Revises: 2b9d5e7c1a40
Create Date: 2026-12-25 18:30:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.geometry import Geometry

revision = "9e4c6a2f7b18"
down_revision = "2b9d5e7c1a40"
branch_labels = None
depends_on = None

KINDS = ("tree_planting", "cool_roof", "green_roof", "shade_structure", "reflective_surface", "permeable_paving", "garden", "parking_shade")  # fmt: skip # noqa: E501


def upgrade() -> None:
    op.create_table(
        "interventions",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(*KINDS, name="kind", native_enum=False, create_constraint=True, length=32),
            nullable=False,
        ),
        sa.Column("location", Geometry("Point"), nullable=False),
        sa.Column("note", sa.String(length=1000), server_default="", nullable=False),
        sa.Column("before_from", sa.Date(), nullable=False),
        sa.Column("works_from", sa.Date(), nullable=False),
        sa.Column("works_to", sa.Date(), nullable=False),
        sa.Column("after_to", sa.Date(), nullable=True),
        sa.Column("variable", sa.String(length=32), nullable=False),
        sa.Column("measure", sa.String(length=16), nullable=False),
        sa.Column("prediction", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("cost", sa.Double(), nullable=True),
        sa.Column("yearly_saving", sa.Double(), nullable=True),
        sa.Column("yearly_upkeep", sa.Double(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_interventions_created_by"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_interventions_project_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interventions")),
    )
    op.create_index(op.f("ix_interventions_project_id"), "interventions", ["project_id"], unique=False)
    op.create_table(
        "intervention_devices",
        sa.Column("intervention_id", sa.Uuid(), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("control", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], name=op.f("fk_intervention_devices_device_id"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["intervention_id"],
            ["interventions.id"],
            name=op.f("fk_intervention_devices_intervention_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_intervention_devices")),
        sa.UniqueConstraint(
            "intervention_id", "device_id", name=op.f("uq_intervention_devices_intervention_id_device_id")
        ),
    )
    op.create_index(
        op.f("ix_intervention_devices_device_id"), "intervention_devices", ["device_id"], unique=False
    )


def downgrade() -> None:
    op.drop_table("intervention_devices")
    op.drop_table("interventions")
