"""plots and surroundings

Revision ID: 9e60f4b52dad
Revises: d0806a687cf5
Create Date: 2026-12-24 18:37:14.699404
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.geometry import Geometry

revision = "9e60f4b52dad"
down_revision = "d0806a687cf5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site_features",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "building",
                "road",
                "footpath",
                "tree",
                "vegetation",
                "water",
                "adjacent_plot",
                "infrastructure",
                "elevation",
                name="kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=160), server_default="", nullable=False),
        sa.Column("geometry", Geometry(), nullable=False),
        sa.Column("height_m", sa.Double(), nullable=True),
        sa.Column(
            "height_source",
            sa.Enum(
                "user",
                "tagged",
                "estimated_from_levels",
                name="height_source",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("width_m", sa.Double(), nullable=True),
        sa.Column("elevation_m", sa.Double(), nullable=True),
        sa.Column(
            "properties",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "origin",
            sa.Enum(
                "user",
                "openstreetmap",
                "terrain_tiles",
                name="origin",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(length=64), nullable=True),
        sa.Column("source", sa.String(length=200), nullable=False),
        sa.Column("licence", sa.String(length=100), server_default="", nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("data_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_m", sa.Double(), nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_site_features_project_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_features")),
        sa.UniqueConstraint(
            "project_id", "external_id", name=op.f("uq_site_features_project_id_external_id")
        ),
    )
    op.create_index(
        "ix_site_features_geometry", "site_features", ["geometry"], unique=False, postgresql_using="gist"
    )
    op.create_table(
        "sites",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("boundary", Geometry(kind="Polygon"), nullable=False),
        sa.Column(
            "origin",
            sa.Enum(
                "drawn",
                "geojson",
                "dimensions",
                name="origin",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_sites_created_by"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_sites_project_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sites")),
        sa.UniqueConstraint("project_id", "revision", name=op.f("uq_sites_project_id_revision")),
    )
    op.create_index("ix_sites_boundary", "sites", ["boundary"], unique=False, postgresql_using="gist")


def downgrade() -> None:
    op.drop_index("ix_sites_boundary", table_name="sites", postgresql_using="gist")
    op.drop_table("sites")
    op.drop_index("ix_site_features_geometry", table_name="site_features", postgresql_using="gist")
    op.drop_table("site_features")
