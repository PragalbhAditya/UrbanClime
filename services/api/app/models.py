import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.geometry import Geometry


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    PROJECT_MANAGER = "project_manager"
    DESIGNER = "designer"
    ANALYST = "analyst"
    VIEWER = "viewer"


class ProjectType(StrEnum):
    SITE_ANALYSIS = "site_analysis"
    BUILDING_DESIGN = "building_design"
    EXISTING_BUILDING = "existing_building"
    URBAN_HEAT_STUDY = "urban_heat_study"
    IOT_MONITORING = "iot_monitoring"


class PlotOrigin(StrEnum):
    DRAWN = "drawn"
    GEOJSON = "geojson"
    DIMENSIONS = "dimensions"


class FeatureKind(StrEnum):
    BUILDING = "building"
    ROAD = "road"
    FOOTPATH = "footpath"
    TREE = "tree"
    VEGETATION = "vegetation"
    WATER = "water"
    ADJACENT_PLOT = "adjacent_plot"
    INFRASTRUCTURE = "infrastructure"
    ELEVATION = "elevation"


class FeatureOrigin(StrEnum):
    USER = "user"
    OPENSTREETMAP = "openstreetmap"
    TERRAIN_TILES = "terrain_tiles"


class HeightSource(StrEnum):
    USER = "user"
    TAGGED = "tagged"
    ESTIMATED_FROM_LEVELS = "estimated_from_levels"


class TokenPurpose(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"  # noqa: S105 - a purpose, not a password


class PlanInterval(StrEnum):
    MONTH = "month"
    YEAR = "year"


class BillingKind(StrEnum):
    INVOICE = "invoice"
    PAYMENT = "payment"


def text_enum(enum: type[StrEnum], name: str) -> Enum:
    """Stored as text with a CHECK constraint, which is easier to migrate than a PostgreSQL enum."""
    return Enum(
        enum, name=name, native_enum=False, create_constraint=True, length=32,
        values_callable=lambda members: [m.value for m in members],
    )  # fmt: skip


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[dict[str, Any]]: JSONB,
        list[str]: JSONB,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("uuidv7()"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class User(Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True)  # always lower case
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    email_verified_at: Mapped[datetime | None]
    is_platform_admin: Mapped[bool] = mapped_column(server_default=text("false"))


class AuthSession(Base):
    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]


class AuthToken(Base):
    __tablename__ = "auth_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[TokenPurpose] = mapped_column(text_enum(TokenPurpose, "purpose"))
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class Organization(Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(120))


class Plan(Base):
    """What a customer may use, and for how much. An empty limit means there is none."""

    __tablename__ = "plans"
    __table_args__ = (
        Index("uq_plans_default", "is_default", unique=True, postgresql_where=text("is_default")),
        CheckConstraint("NOT (is_default AND retired_at IS NOT NULL)", name="default_is_offered"),
    )

    name: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(String(500), server_default="")
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3))
    interval: Mapped[PlanInterval] = mapped_column(text_enum(PlanInterval, "interval"))
    max_members: Mapped[int | None]
    max_projects: Mapped[int | None]
    max_runs_a_month: Mapped[int | None]
    max_storage_mb: Mapped[int | None]
    is_default: Mapped[bool] = mapped_column(server_default=text("false"))  # for everybody without one
    retired_at: Mapped[datetime | None]


class Subscription(Base):
    """The plan an organization is on, and the one it asks for. The audit log has its history."""

    __tablename__ = "subscriptions"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), unique=True
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plans.id", ondelete="RESTRICT"))
    ends_on: Mapped[date | None]  # the last day
    requested_plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    requested_at: Mapped[datetime | None]

    plan: Mapped[Plan | None] = relationship(foreign_keys=plan_id)
    requested: Mapped[Plan | None] = relationship(foreign_keys=requested_plan_id)


class BillingRecord(Base):
    """An invoice sent or a payment received outside UrbanClime. Never erased, only marked as void."""

    __tablename__ = "billing_records"
    __table_args__ = (
        Index("uq_billing_records_invoice", "number", unique=True, postgresql_where=text("kind = 'invoice'")),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint("(voided_at IS NULL) = (void_reason IS NULL)", name="void"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), index=True
    )
    kind: Mapped[BillingKind] = mapped_column(text_enum(BillingKind, "kind"))
    number: Mapped[str] = mapped_column(String(80))  # of the invoice, or the bank's for a payment
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3))
    issued_on: Mapped[date]
    due_on: Mapped[date | None]
    note: Mapped[str] = mapped_column(String(500), server_default="")
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    voided_at: Mapped[datetime | None]
    void_reason: Mapped[str | None] = mapped_column(String(500))


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[Role] = mapped_column(text_enum(Role, "role"))

    organization: Mapped[Organization] = relationship()
    user: Mapped[User] = relationship()


class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        Index(
            "uq_invitations_pending", "organization_id", "email",
            unique=True, postgresql_where=text("accepted_at IS NULL"),
        ),
    )  # fmt: skip

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[Role] = mapped_column(text_enum(Role, "role"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime]
    accepted_at: Mapped[datetime | None]


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),  # lets project_members prove both sides share a tenant
        Index("ix_projects_organization_id_updated_at", "organization_id", "updated_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(160))
    type: Mapped[ProjectType] = mapped_column(text_enum(ProjectType, "type"))
    description: Mapped[str] = mapped_column(Text, server_default="")
    comparison: Mapped[dict[str, Any]] = mapped_column(
        server_default=text("'{}'::jsonb")
    )  # prices and limits
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.clock_timestamp(), onupdate=func.clock_timestamp()
    )
    archived_at: Mapped[datetime | None]


class ProjectMember(Base):
    """An assignment. The two foreign keys make it impossible to assign someone outside the organization,
    and leaving the organization removes the assignment."""

    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id"),
        ForeignKeyConstraint(
            ["project_id", "organization_id"], ["projects.id", "projects.organization_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["memberships.organization_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        Index("ix_project_members_organization_id_user_id", "organization_id", "user_id"),
    )

    project_id: Mapped[uuid.UUID]
    organization_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]


class ProjectFile(Base):
    __tablename__ = "project_files"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    uploader: Mapped[User | None] = relationship()


class Site(Base):
    """One saved version of a project's plot. Rows never change: the highest revision is the current plot."""

    __tablename__ = "sites"
    __table_args__ = (
        UniqueConstraint("project_id", "revision"),
        Index("ix_sites_boundary", "boundary", postgresql_using="gist"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    revision: Mapped[int]
    boundary: Mapped[dict[str, Any]] = mapped_column(Geometry("Polygon"))
    origin: Mapped[PlotOrigin] = mapped_column(text_enum(PlotOrigin, "origin"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    author: Mapped[User | None] = relationship()


class SiteFeature(Base):
    """Something around the plot, with where it came from. Coordinates are always EPSG:4326."""

    __tablename__ = "site_features"
    __table_args__ = (
        UniqueConstraint("project_id", "external_id"),
        Index("ix_site_features_geometry", "geometry", postgresql_using="gist"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    kind: Mapped[FeatureKind] = mapped_column(text_enum(FeatureKind, "kind"))
    name: Mapped[str] = mapped_column(String(160), server_default="")
    geometry: Mapped[dict[str, Any]] = mapped_column(Geometry())
    height_m: Mapped[float | None]  # None means unknown. Never filled with a guess
    height_source: Mapped[HeightSource | None] = mapped_column(text_enum(HeightSource, "height_source"))
    width_m: Mapped[float | None]
    elevation_m: Mapped[float | None]
    properties: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))

    origin: Mapped[FeatureOrigin] = mapped_column(text_enum(FeatureOrigin, "origin"))
    external_id: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(200))
    licence: Mapped[str] = mapped_column(String(100), server_default="")
    acquired_at: Mapped[datetime] = mapped_column(server_default=func.now())
    data_date: Mapped[datetime | None]
    resolution_m: Mapped[float | None]
    edited_at: Mapped[datetime | None]  # someone corrected it, so importing again leaves it alone


class Design(Base):
    """One design alternative for a project. What it looks like is in its revisions."""

    __tablename__ = "designs"
    __table_args__ = (Index("ix_designs_project_id_updated_at", "project_id", "updated_at"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(160))
    copied_from: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("design_revisions.id", ondelete="SET NULL", use_alter=True)
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    archived_at: Mapped[datetime | None]


class DesignRevision(Base):
    """One saved version of a design. Rows never change, so a simulation can always be traced to its input."""

    __tablename__ = "design_revisions"
    __table_args__ = (UniqueConstraint("design_id", "revision"),)

    design_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("designs.id", ondelete="RESTRICT"))
    revision: Mapped[int]
    scene: Mapped[dict[str, Any]]  # see app/scene.py
    note: Mapped[str] = mapped_column(String(300), server_default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    author: Mapped[User | None] = relationship()


class Material(Base):
    """A material an organization added. Rows never change; the ones built in are in app/library.py."""

    __tablename__ = "materials"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    conductivity: Mapped[float | None]
    density: Mapped[float | None]
    specific_heat: Mapped[float | None]
    thermal_resistance: Mapped[float | None]
    solar_absorptance: Mapped[float]
    thermal_emittance: Mapped[float]
    source: Mapped[str] = mapped_column(String(500))
    color: Mapped[str] = mapped_column(String(7))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Construction(Base):
    """Layers of material, or a glazing product, that an organization added. Rows never change."""

    __tablename__ = "constructions"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))
    layers: Mapped[list[dict[str, Any]]] = mapped_column(server_default=text("'[]'::jsonb"))
    u_value: Mapped[float]
    shgc: Mapped[float | None]
    visible_transmittance: Mapped[float | None]
    source: Mapped[str] = mapped_column(String(500))
    color: Mapped[str] = mapped_column(String(7))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_organization_id_created_at", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[uuid.UUID | None]
    detail: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))

    user: Mapped[User | None] = relationship()


class WeatherDataset(Base):
    """A year of hourly weather as an EPW file. Never changed or deleted, because results refer to it."""

    __tablename__ = "weather_datasets"
    __table_args__ = (UniqueConstraint("project_id", "sha256"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(200))
    origin: Mapped[str] = mapped_column(String(20))  # modelled or user_supplied
    source: Mapped[str] = mapped_column(String(300))
    licence: Mapped[str] = mapped_column(String(300))
    latitude: Mapped[float]
    longitude: Mapped[float]
    elevation_m: Mapped[float]
    utc_offset_h: Mapped[float]
    notes: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    summary: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    storage_key: Mapped[str] = mapped_column(String(200))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Placement(StrEnum):
    OUTDOORS = "outdoors"
    INDOORS = "indoors"


class Device(Base):
    """A monitoring station. Retiring it stops its key; what it measured stays."""

    __tablename__ = "devices"
    __table_args__ = (Index("ix_devices_location", "location", postgresql_using="gist"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    placement: Mapped[Placement] = mapped_column(text_enum(Placement, "placement"))
    location: Mapped[dict[str, Any]] = mapped_column(Geometry("Point"))
    height_m: Mapped[float]  # of the sensor above the ground or floor
    hardware: Mapped[str] = mapped_column(String(200), server_default="")
    shielded: Mapped[bool] = mapped_column(server_default=text("false"))  # from the sun
    interval_s: Mapped[int]  # between readings
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)

    offsets: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))  # added to readings
    calibrated_on: Mapped[date | None]
    calibration_note: Mapped[str] = mapped_column(String(300), server_default="")

    firmware: Mapped[str] = mapped_column(String(40), server_default="")
    status: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    last_seen_at: Mapped[datetime | None]
    retired_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# One row for each value. The key puts a station's readings of one kind side by side in order of time, and
# makes sending the same reading twice harmless.
# ponytail: one plain table. Split it by month when it passes some hundred million rows.
sensor_readings = Table(
    "sensor_readings",
    Base.metadata,
    Column("device_id", ForeignKey("devices.id", ondelete="RESTRICT"), primary_key=True),
    Column("variable", String(32), primary_key=True),
    Column("observed_at", DateTime(timezone=True), primary_key=True),
    Column("value", Double, nullable=False),  # as the station sent it
    Column("correction", Double, nullable=False, server_default="0"),
    Column("problem", String(32)),  # why it isn't used in charts and averages
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)


class InterventionKind(StrEnum):
    TREE_PLANTING = "tree_planting"
    COOL_ROOF = "cool_roof"
    GREEN_ROOF = "green_roof"
    SHADE_STRUCTURE = "shade_structure"
    REFLECTIVE_SURFACE = "reflective_surface"
    PERMEABLE_PAVING = "permeable_paving"
    GARDEN = "garden"
    PARKING_SHADE = "parking_shade"


class InterventionDevice(Base):
    """A station in the study of an intervention: where it was made, or where nothing was changed."""

    __tablename__ = "intervention_devices"
    __table_args__ = (UniqueConstraint("intervention_id", "device_id"),)

    intervention_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interventions.id", ondelete="CASCADE"))
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"), index=True)
    control: Mapped[bool]

    device: Mapped[Device] = relationship()


class Intervention(Base):
    """Something really built or planted to cool a place, and what would show whether it does."""

    __tablename__ = "interventions"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[InterventionKind] = mapped_column(text_enum(InterventionKind, "kind"))
    location: Mapped[dict[str, Any]] = mapped_column(Geometry("Point"))
    note: Mapped[str] = mapped_column(String(1000), server_default="")

    before_from: Mapped[date]
    works_from: Mapped[date]
    works_to: Mapped[date]
    after_to: Mapped[date | None]  # None: it is still being measured
    variable: Mapped[str] = mapped_column(String(32))
    measure: Mapped[str] = mapped_column(String(16))  # of each day. Chosen before the result is known

    prediction: Mapped[dict[str, Any] | None]  # as asked for. Never mixed with what was measured
    cost: Mapped[float | None]
    yearly_saving: Mapped[float | None]
    yearly_upkeep: Mapped[float | None]

    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    stations: Mapped[list[InterventionDevice]] = relationship(cascade="all, delete-orphan")


class Engine(StrEnum):
    SOLAR = "solar"
    DAYLIGHT = "daylight"
    ENERGY = "energy"
    OUTDOOR = "outdoor"
    CITY = "city"  # satellite images of an area, without a design
    REPORT = "report"  # not a simulation: it writes down what the others found


class JobStatus(StrEnum):
    QUEUED = "queued"
    VALIDATING = "validating"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE = (JobStatus.QUEUED, JobStatus.VALIDATING, JobStatus.RUNNING)


class Validation(StrEnum):
    """How far to trust a result. `benchmarked`: this engine setup reproduces a published reference case."""

    UNVALIDATED = "unvalidated"
    BENCHMARKED = "benchmarked"
    FIELD_VALIDATED = "field_validated"


class SimulationOutput(Base):
    __tablename__ = "simulation_outputs"
    __table_args__ = (UniqueConstraint("job_id", "name"),)

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("simulation_jobs.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(200))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))


class SimulationJob(Base):
    """One run of one engine. The exact input is a stored file, so the run can be repeated and checked."""

    __tablename__ = "simulation_jobs"
    __table_args__ = (
        Index("ix_simulation_jobs_project_id_created_at", "project_id", "created_at"),
        CheckConstraint("(engine IN ('CITY', 'REPORT')) = (design_revision_id IS NULL)", name="design"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    design_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("design_revisions.id", ondelete="RESTRICT")
    )
    engine: Mapped[Engine]
    status: Mapped[JobStatus] = mapped_column(server_default=JobStatus.QUEUED.name)
    settings: Mapped[dict[str, Any]]  # what was asked for
    input_key: Mapped[str] = mapped_column(String(200))
    input_sha256: Mapped[str] = mapped_column(String(64))
    # Equal when everything but the design was equal. None for runs from before this was recorded
    conditions_sha256: Mapped[str | None] = mapped_column(String(64))
    progress: Mapped[float] = mapped_column(server_default="0")
    engine_name: Mapped[str] = mapped_column(String(120), server_default="")
    engine_version: Mapped[str] = mapped_column(String(200), server_default="")
    validation: Mapped[Validation] = mapped_column(server_default=Validation.UNVALIDATED.name)
    assumptions: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    warnings: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    summary: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    retry_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("simulation_jobs.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    design_revision: Mapped[DesignRevision | None] = relationship()
    author: Mapped[User | None] = relationship()
    outputs: Mapped[list[SimulationOutput]] = relationship(order_by="SimulationOutput.name")
