"""devices and sensor readings

Revision ID: 4c0e21c3312d
Revises: 8e4b6f2d1c57
Create Date: 2026-12-25 13:06:38.351082
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.geometry import Geometry

revision = "4c0e21c3312d"
down_revision = "8e4b6f2d1c57"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "placement",
            sa.Enum(
                "outdoors", "indoors", name="placement", native_enum=False, create_constraint=True, length=32
            ),
            nullable=False,
        ),
        sa.Column("location", Geometry("Point"), nullable=False),
        sa.Column("height_m", sa.Double(), nullable=False),
        sa.Column("hardware", sa.String(length=200), server_default="", nullable=False),
        sa.Column("shielded", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("interval_s", sa.Integer(), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "offsets",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("calibrated_on", sa.Date(), nullable=True),
        sa.Column("calibration_note", sa.String(length=300), server_default="", nullable=False),
        sa.Column("firmware", sa.String(length=40), server_default="", nullable=False),
        sa.Column(
            "status",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_devices_created_by"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_devices_project_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_devices")),
        sa.UniqueConstraint("key_hash", name=op.f("uq_devices_key_hash")),
    )
    op.create_index("ix_devices_location", "devices", ["location"], unique=False, postgresql_using="gist")
    op.create_index(op.f("ix_devices_project_id"), "devices", ["project_id"], unique=False)
    op.create_table(
        "sensor_readings",
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("variable", sa.String(length=32), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.Column("correction", sa.Double(), server_default="0", nullable=False),
        sa.Column("problem", sa.String(length=32), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], name=op.f("fk_sensor_readings_device_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("device_id", "variable", "observed_at", name=op.f("pk_sensor_readings")),
    )


def downgrade() -> None:
    op.drop_table("sensor_readings")
    op.drop_index(op.f("ix_devices_project_id"), table_name="devices")
    op.drop_index("ix_devices_location", table_name="devices", postgresql_using="gist")
    op.drop_table("devices")
