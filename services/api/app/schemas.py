import datetime as dt
import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    StringConstraints,
    field_validator,
    model_validator,
)

from app import comparison, library, monitoring, scene
from app.auth.permissions import Action
from app.geometry import Measurements, Polygon, Shape
from app.models import (
    BillingKind,
    Engine,
    FeatureKind,
    FeatureOrigin,
    HeightSource,
    InterventionKind,
    JobStatus,
    Placement,
    PlanInterval,
    PlotOrigin,
    ProjectType,
    Role,
    Validation,
)

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$"),
]
ProjectName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00-\x1f\x7f]+$"),
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000, pattern=r"^[^\x00]*$")]
Email = Annotated[EmailStr, AfterValidator(str.lower)]
NewPassword = Annotated[str, StringConstraints(min_length=10, max_length=128)]
OldPassword = Annotated[str, StringConstraints(max_length=128)]
Token = Annotated[str, StringConstraints(max_length=100)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int


# Accounts


class RegisterIn(BaseModel):
    name: Name
    email: Email
    password: NewPassword


class LoginIn(BaseModel):
    email: Email
    password: OldPassword


class ProfileIn(BaseModel):
    name: Name


class EmailIn(BaseModel):
    email: Email


class TokenIn(BaseModel):
    token: Token


class ResetPasswordIn(BaseModel):
    token: Token
    password: NewPassword


class ChangePasswordIn(BaseModel):
    current_password: OldPassword
    password: NewPassword


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    role: Role


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    email_verified: bool
    is_platform_admin: bool
    organizations: list[OrganizationOut]


# Organizations


class OrganizationIn(BaseModel):
    name: Name


class RoleIn(BaseModel):
    role: Role


class InvitationIn(BaseModel):
    email: Email
    role: Role


class MemberOut(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str
    role: Role


class InvitationOut(Out):
    id: uuid.UUID
    email: str
    role: Role
    created_at: datetime
    expires_at: datetime


# Projects


class ProjectIn(BaseModel):
    name: ProjectName
    type: ProjectType
    description: Description = ""


class ProjectPatch(BaseModel):
    name: ProjectName | None = None
    description: Description | None = None


class ProjectOut(Out):
    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    type: ProjectType
    description: str
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class ProjectDetailOut(ProjectOut):
    permissions: list[Action]


class FileOut(BaseModel):
    id: uuid.UUID
    name: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: str | None
    created_at: datetime


# Plots and what surrounds them


class BoundaryIn(BaseModel):
    boundary: Polygon


class RectangleIn(BaseModel):
    longitude: Annotated[float, Field(ge=-180, le=180)]
    latitude: Annotated[float, Field(ge=-85, le=85)]
    width_m: Annotated[float, Field(ge=1, le=10_000)]
    depth_m: Annotated[float, Field(ge=1, le=10_000)]
    bearing_deg: Annotated[float, Field(ge=0, lt=360)] = 0


class RectangleOut(BaseModel):
    boundary: dict[str, Any]
    measurements: Measurements


class SiteIn(BoundaryIn):
    origin: PlotOrigin
    base_revision: Annotated[int, Field(ge=0)]  # the revision this change started from; 0 for a first plot


class SiteOut(BaseModel):
    revision: int
    boundary: dict[str, Any]
    origin: PlotOrigin
    crs: str = "EPSG:4326"
    saved_by: str | None
    created_at: datetime
    measurements: Measurements


class SiteRevisionOut(BaseModel):
    revision: int
    boundary: dict[str, Any]
    origin: PlotOrigin
    saved_by: str | None
    created_at: datetime


FeatureName = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=160, pattern=r"^[^\x00-\x1f\x7f]*$")
]
HeightM = Annotated[float, Field(gt=0, le=1000)]
WidthM = Annotated[float, Field(gt=0, le=200)]
ElevationM = Annotated[float, Field(ge=-500, le=9000)]


class FeatureIn(BaseModel):
    kind: FeatureKind
    geometry: Shape
    name: FeatureName = ""
    height_m: HeightM | None = None
    width_m: WidthM | None = None
    elevation_m: ElevationM | None = None


class FeaturePatch(BaseModel):
    """Leave a field out to keep it. Send null to say it's unknown."""

    name: FeatureName | None = None
    height_m: HeightM | None = None
    width_m: WidthM | None = None
    elevation_m: ElevationM | None = None


class FeatureOut(Out):
    id: uuid.UUID
    kind: FeatureKind
    name: str
    geometry: dict[str, Any]
    height_m: float | None
    height_source: HeightSource | None
    width_m: float | None
    elevation_m: float | None
    properties: dict[str, Any]
    origin: FeatureOrigin
    external_id: str | None
    source: str
    licence: str
    crs: str = "EPSG:4326"
    acquired_at: datetime
    data_date: datetime | None
    resolution_m: float | None
    edited_at: datetime | None


class ImportIn(BaseModel):
    radius_m: Annotated[int, Field(ge=50, le=1000)] = 250


class ImportOut(BaseModel):
    added: int
    elevations: int
    skipped: int
    problems: list[str]


class PlaceOut(BaseModel):
    name: str
    detail: str
    longitude: float
    latitude: float
    box: list[float] | None  # west, south, east, north. A single address has none


class MapConfigOut(BaseModel):
    imagery_tiles_url: str | None
    imagery_attribution: str


# Dashboard and platform administration


class ActivityOut(BaseModel):
    id: uuid.UUID
    action: str
    user_name: str | None
    detail: dict[str, Any]
    created_at: datetime


class DashboardOut(BaseModel):
    organization: OrganizationOut
    projects_active: int
    projects_archived: int
    members: int
    storage_bytes: int
    simulations_completed: int
    stations: int  # in use
    stations_online: int
    pending_invitations: int | None  # None when your role can't see invitations
    recent_projects: list[ProjectOut]
    recent_reports: list["RecentReportOut"]
    recent_activity: list[ActivityOut]


# Plans, and what was billed and paid

Written = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
Sum = Annotated[Decimal, Field(max_digits=12, decimal_places=2, allow_inf_nan=False)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=r"^[^\x00]*$")]
PlanName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Most = Annotated[int, Field(ge=0, le=1_000_000)] | None  # None: no limit


class PlanIn(BaseModel):
    name: PlanName
    description: Note = ""
    price: Annotated[Sum, Field(ge=0)]
    currency: Currency
    interval: PlanInterval
    max_members: Annotated[int, Field(ge=1, le=1_000_000)] | None
    max_projects: Most
    max_runs_a_month: Most
    max_storage_mb: Most
    is_default: bool = False


class PlanChangeIn(BaseModel):
    """Only what is sent is changed."""

    name: PlanName = ""
    description: Note = ""
    price: Annotated[Sum, Field(ge=0)] = Decimal(0)
    currency: Currency = ""
    interval: PlanInterval = PlanInterval.MONTH
    max_members: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    max_projects: Most = None
    max_runs_a_month: Most = None
    max_storage_mb: Most = None
    is_default: bool = False
    retired: bool = False


class PlanOut(Out):
    id: uuid.UUID
    name: str
    description: str
    price: Written
    currency: str
    interval: PlanInterval
    max_members: int | None
    max_projects: int | None
    max_runs_a_month: int | None
    max_storage_mb: int | None


class ManagedPlanOut(PlanOut):
    is_default: bool
    retired: bool
    customers: int


class UsageOut(BaseModel):
    members: int
    projects: int  # not archived
    runs_this_month: int
    storage_bytes: int


class BillingRecordIn(BaseModel):
    kind: BillingKind
    number: PlanName
    amount: Annotated[Sum, Field(gt=0)]
    currency: Currency
    issued_on: date
    due_on: date | None = None
    note: Note = ""

    @model_validator(mode="after")
    def in_order(self) -> Self:
        if self.due_on and (self.kind == BillingKind.PAYMENT or self.due_on < self.issued_on):
            raise ValueError("Only an invoice has a day it is due, and not before it was sent.")
        return self


class VoidIn(BaseModel):
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]+$")
    ]


class BillingRecordOut(Out):
    id: uuid.UUID
    kind: BillingKind
    number: str
    amount: Written
    currency: str
    issued_on: date
    due_on: date | None
    note: str
    void_reason: str | None


class BalanceOut(BaseModel):
    currency: str
    due: Written  # below zero when more was paid than billed


class SubscriptionOut(BaseModel):
    plan: PlanOut | None  # None: no plan was set up, so nothing is limited
    ends_on: date | None
    ended: bool
    ended_plan: str | None
    requested: PlanOut | None
    usage: UsageOut
    offered: list[PlanOut]
    records: list[BillingRecordOut]  # the newest hundred
    balance: list[BalanceOut]


class SubscriptionRequestIn(BaseModel):
    plan_id: uuid.UUID


class SubscriptionIn(BaseModel):
    plan_id: uuid.UUID
    ends_on: date | None = None  # the last day


class OrganizationUsageOut(UsageOut):
    id: uuid.UUID
    name: str
    created_at: datetime
    plan: str | None
    ends_on: date | None
    ended: bool
    requested: str | None


class PersonOut(BaseModel):
    name: str
    email: str


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    owners: list[PersonOut]
    subscription: SubscriptionOut


# Designs


class DesignIn(BaseModel):
    name: ProjectName
    copy_of: uuid.UUID | None = None  # another design in the same project, to start from its latest version


class DesignPatch(BaseModel):
    name: ProjectName | None = None
    archived: bool | None = None


class DesignOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    revision: int
    note: str
    saved_by: str | None
    saved_at: datetime
    created_at: datetime
    archived_at: datetime | None


class DesignDetailOut(DesignOut):
    scene: scene.Scene


class SceneIn(BaseModel):
    scene: scene.Scene
    base_revision: Annotated[int, Field(ge=1)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\x00]*$")] = ""


class RevisionOut(BaseModel):
    revision: int
    note: str
    saved_by: str | None
    created_at: datetime


class NearbyOut(BaseModel):
    id: uuid.UUID
    kind: FeatureKind
    name: str
    geometry: dict[str, Any]  # GeoJSON shape, but in metres east and north of the design's origin
    height_m: float | None
    width_m: float | None
    elevation_m: float | None


class SurroundingsOut(BaseModel):
    """The plot and what is around it, in the design's own metres."""

    plot: dict[str, Any] | None
    features: list[NearbyOut]
    time_zone: str


Source = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]


class MaterialIn(BaseModel):
    name: Name
    category: Annotated[str, StringConstraints(pattern=r"^[a-z]{3,40}$")]
    conductivity: Annotated[float, Field(ge=0.001, le=500)]
    density: Annotated[float, Field(ge=1, le=25_000)]
    specific_heat: Annotated[float, Field(ge=100, le=10_000)]
    solar_absorptance: Annotated[float, Field(ge=0.01, le=0.99)]
    thermal_emittance: Annotated[float, Field(ge=0.01, le=0.99)]
    source: Source
    color: Color


class LayerIn(BaseModel):
    material_id: uuid.UUID
    thickness_m: Annotated[float, Field(ge=0.0005, le=3)]


class OpaqueIn(BaseModel):
    kind: Literal["opaque"]
    name: Name
    layers: Annotated[list[LayerIn], Field(min_length=1, max_length=10)]
    color: Color


class GlazingIn(BaseModel):
    kind: Literal["glazing"]
    name: Name
    u_value: Annotated[float, Field(ge=0.1, le=7)]
    shgc: Annotated[float, Field(gt=0, lt=1)]
    visible_transmittance: Annotated[float, Field(gt=0, lt=1)]
    source: Source
    color: Color


ConstructionIn = Annotated[OpaqueIn | GlazingIn, Field(discriminator="kind")]


class LibraryOut(BaseModel):
    materials: list[library.Material]
    constructions: list[library.Construction]
    defaults: dict[str, uuid.UUID]  # constructions
    surfaces: dict[str, uuid.UUID]  # materials, by kind of site object
    hours: dict[scene.RoomUse, library.RoomHours]  # when each kind of room is in use, to start from


# Simulations


class NasaWeatherIn(BaseModel):
    source: Literal["nasa_power"]
    year: Annotated[int, Field(ge=2001, le=2100)]


class WeatherFileIn(BaseModel):
    source: Literal["file"]
    file_id: uuid.UUID


WeatherIn = Annotated[NasaWeatherIn | WeatherFileIn, Field(discriminator="source")]


class WeatherOut(BaseModel):
    id: uuid.UUID
    name: str
    origin: Literal["modelled", "user_supplied"]
    source: str
    licence: str
    latitude: float
    longitude: float
    elevation_m: float
    utc_offset_h: float
    distance_km: float | None  # from the plot
    notes: list[str]
    summary: dict[str, Any]
    created_at: datetime


# Monitoring

SensorVariable = Literal[
    "air_temperature", "relative_humidity", "surface_temperature", "wind_speed", "solar_irradiance"
]
Finite = Annotated[float, Field(allow_inf_nan=False)]


class DeviceIn(BaseModel):
    name: Name
    placement: Placement
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
    height_m: Annotated[float, Field(ge=0, le=300, allow_inf_nan=False)]
    hardware: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00]*$")
    ] = ""
    shielded: bool = False
    interval_s: Annotated[int, Field(ge=30, le=86400)] = 300


class CalibrationIn(BaseModel):
    offsets: dict[SensorVariable, Finite]
    calibrated_on: date
    note: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00]+$")
    ]  # what it was compared with

    @model_validator(mode="after")
    def believable(self) -> Self:
        for name, offset in self.offsets.items():
            if abs(offset) > monitoring.VARIABLES[name].most_correction:
                raise ValueError(f"a correction of {offset:g} is so large that the sensor should be replaced")
        if self.calibrated_on > datetime.now(UTC).date() + timedelta(days=1):  # it may be tomorrow there
            raise ValueError("the calibration can't be in the future")
        return self


class LatestOut(BaseModel):
    variable: SensorVariable
    unit: str
    value: float
    at: datetime


class DeviceOut(BaseModel):
    id: uuid.UUID
    name: str
    placement: Placement
    latitude: float
    longitude: float
    height_m: float
    hardware: str
    shielded: bool
    interval_s: int
    zone: str  # of its clock, such as Asia/Kolkata
    offsets: dict[SensorVariable, float]
    calibrated_on: date | None
    calibration_note: str
    firmware: str
    created_at: datetime
    last_seen_at: datetime | None
    state: Literal["waiting", "online", "silent", "retired"]
    problems: list[str]
    latest: list[LatestOut]


class DeviceKeyOut(DeviceOut):
    key: str  # shown this once: only its hash is kept


class SentReading(BaseModel):
    at: AwareDatetime
    values: Annotated[dict[SensorVariable, Finite], Field(min_length=1)]


class StationStatus(BaseModel):
    firmware: Annotated[str, StringConstraints(max_length=40, pattern=r"^[\w.+-]*$")] = ""
    battery_v: Annotated[float, Field(ge=0, le=60, allow_inf_nan=False)] | None = None
    signal_dbm: Annotated[int, Field(ge=-130, le=0)] | None = None
    sensor_errors: Annotated[int, Field(ge=0, le=1_000_000)] | None = None  # since it last sent
    uptime_s: Annotated[int, Field(ge=0)] | None = None


class ReadingsIn(BaseModel):
    readings: Annotated[list[SentReading], Field(max_length=500)]
    status: StationStatus | None = None

    @model_validator(mode="after")
    def says_something(self) -> Self:
        if not self.readings and self.status is None:
            raise ValueError("send readings, or the station's status")
        return self


class RefusedReading(BaseModel):
    at: datetime
    reason: str


class StoredOut(BaseModel):
    stored: int  # new values. Ones sent before are not counted
    refused: list[RefusedReading]  # sending these again won't help


class SeriesPoint(BaseModel):
    at: datetime  # when it begins
    mean: float
    low: float
    high: float
    count: int


class SeriesOut(BaseModel):
    variable: SensorVariable
    unit: str
    zone: str
    start: datetime
    end: datetime
    bucket_s: int
    points: list[SeriesPoint]
    left_out: int  # impossible values in this range


class ComparedPoint(BaseModel):
    at: datetime
    measured: float
    modelled: float


class AgreementOut(BaseModel):
    hours: int
    bias: float  # model minus measurement
    mean_absolute_error: float
    rmse: float
    r2: float | None


class ComparisonOut(BaseModel):
    variable: SensorVariable
    unit: str
    zone: str
    source: str
    credit: str
    points: list[ComparedPoint]
    agreement: AgreementOut | None
    notes: list[str]


class SolarSettings(BaseModel):
    """How long each surface can see the sun on each date, by geometry alone."""

    engine: Literal["solar"]
    dates: Annotated[list[date], Field(min_length=1, max_length=12)]
    step_minutes: Literal[5, 10, 15, 30, 60] = 10
    cell_m: Annotated[float, Field(ge=0.1, le=20, allow_inf_nan=False)] = 1
    ground_margin_m: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0
    include_surroundings: bool = True

    @field_validator("dates")
    @classmethod
    def different(cls, dates: list[date]) -> list[date]:
        if len(set(dates)) != len(dates):
            raise ValueError("Each date can be used once.")
        return sorted(dates)


class Reflectances(BaseModel):
    """The share of light each kind of surface reflects."""

    ceiling: Annotated[float, Field(ge=0, le=0.95)] = 0.7
    wall: Annotated[float, Field(ge=0, le=0.95)] = 0.5
    floor: Annotated[float, Field(ge=0, le=0.95)] = 0.2
    ground: Annotated[float, Field(ge=0, le=0.95)] = 0.2
    outside: Annotated[float, Field(ge=0, le=0.95)] = 0.3


class DaylightSettings(BaseModel):
    """Daylight on a level plane in chosen rooms, at one moment or through the working hours of a year."""

    engine: Literal["daylight"]
    mode: Literal["moment", "year"]
    room_ids: Annotated[list[scene.Id], Field(min_length=1, max_length=40)]
    cell_m: Annotated[float, Field(ge=0.1, le=5, allow_inf_nan=False)] = 0.5
    plane_m: Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)] = 0.8
    quality: Literal["quick", "standard", "fine"] = "standard"
    reflectance: Reflectances = Reflectances()
    include_surroundings: bool = True
    # For one moment
    date: dt.date | None = None
    time: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] | None = None
    sky: Literal["clear", "overcast"] = "clear"
    without_shading: bool = False  # calculate again without overhangs and fins
    glare: bool = False
    # For a year
    weather_id: uuid.UUID | None = None
    occupied_from: Annotated[int, Field(ge=0, le=23)] = 8
    occupied_to: Annotated[int, Field(ge=1, le=24)] = 18

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.mode == "moment" and (self.date is None or self.time is None):
            raise ValueError("Choose a date and a time.")
        if self.mode == "year" and self.weather_id is None:
            raise ValueError("Choose the weather to use.")
        if self.occupied_to <= self.occupied_from:
            raise ValueError("The working day must end after it starts.")
        return self


class EnergySettings(BaseModel):
    """Heat in every room, hour by hour through a year."""

    engine: Literal["energy"]
    weather_id: uuid.UUID
    hours: dict[scene.RoomUse, library.RoomHours] = {}  # those left out are as in the library
    closed: Literal["weekend", "sunday", "never"] = "weekend"  # for rooms not used every day
    hvac_hours: Literal["in_use", "always"] = "in_use"
    # Heat moved for each unit of electricity
    cooling_cop: Annotated[float, Field(ge=1, le=10, allow_inf_nan=False)] = 3
    heating_cop: Annotated[float, Field(ge=0.5, le=10, allow_inf_nan=False)] = 1
    windows_ach: Annotated[float, Field(gt=0, le=50, allow_inf_nan=False)] | None = 5  # None: kept shut
    too_hot_c: Annotated[float, Field(ge=20, le=45, allow_inf_nan=False)] = 30
    terrain: Literal["country", "suburbs", "city"] = "suburbs"
    ground_reflectance: Annotated[float, Field(ge=0, le=0.95, allow_inf_nan=False)] = 0.2
    include_surroundings: bool = True

    @model_validator(mode="after")
    def fill_in(self) -> Self:
        self.hours = library.HOURS | self.hours
        return self


class OutdoorSettings(BaseModel):
    """Heat outdoors for someone on the ground of the plot, hour by hour through one day."""

    engine: Literal["outdoor"]
    weather_id: uuid.UUID
    date: dt.date | None = None  # The weather has its own year. None: its hottest day
    cell_m: Annotated[float, Field(ge=0.5, le=10, allow_inf_nan=False)] = 1
    ground_margin_m: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0
    other_ground: Literal["soil", "grass", "paving", "asphalt"] = "soil"  # where nothing is drawn or known
    include_surroundings: bool = True


class SimulationIn(BaseModel):
    design_id: uuid.UUID
    settings: Annotated[
        SolarSettings | DaylightSettings | EnergySettings | OutdoorSettings, Field(discriminator="engine")
    ]


class OutputOut(BaseModel):
    name: str
    size_bytes: int
    sha256: str


class JobOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    engine: Engine
    status: JobStatus
    progress: float
    settings: dict[str, Any]
    engine_name: str
    engine_version: str
    validation: Validation
    assumptions: list[str]
    warnings: list[str]
    summary: dict[str, Any]
    error: str | None
    retry_of: uuid.UUID | None
    asked_by: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    outputs: list[OutputOut]


class SimulationOut(JobOut):
    design_id: uuid.UUID
    design_name: str
    design_revision: int


class SimulationsOut(Page[SimulationOut]):
    engines: dict[Engine, bool]  # whether a worker for it is running


# City heat

FIRST_YEAR = 2013  # of Landsat 8
Years = tuple[int, int]
Month = Annotated[int, Field(ge=1, le=12)]
Degrees = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


class HeatMapIn(BaseModel):
    """A study of the surface heat of an area, from satellite images of the same months in some years."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    box: tuple[Degrees, Degrees, Degrees, Degrees]  # west, south, east, north
    months: tuple[Month, Month]  # from and to. The second may be in the next year
    years: Years
    earlier_years: Years | None = None  # to compare with
    cell_m: Literal[480, 960] = 480

    @field_validator("box")
    @classmethod
    def fits(cls, box: tuple[float, ...]) -> tuple[float, ...]:
        west, south, east, north = box
        if west >= east or south >= north:
            raise ValueError("The area must run from west to east and from south to north.")
        if max(abs(south), abs(north)) > 60:
            raise ValueError("Studies are possible between 60° south and 60° north.")
        km = 111.32
        width = (east - west) * km * math.cos(math.radians((south + north) / 2))
        height = (north - south) * km
        if min(width, height) < 2 or max(width, height) > 40:
            raise ValueError("Each side of the area must be between 2 km and 40 km.")
        return box

    @model_validator(mode="after")
    def in_order(self) -> Self:
        for first, last in filter(None, (self.years, self.earlier_years)):
            if first > last:
                raise ValueError("The first year must not be after the last.")
            if first < FIRST_YEAR:
                raise ValueError(f"The satellites used have only flown since {FIRST_YEAR}.")
            if last > dt.date.today().year:
                raise ValueError("The years can't be in the future.")
            if last - first >= 5:
                raise ValueError("A period can have at most 5 years.")
        if self.earlier_years and self.earlier_years[1] >= self.years[0]:
            raise ValueError("The earlier period must end before the other one starts.")
        return self


DayMeasure = Literal["mean", "hottest", "coolest"]


class EnteredPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["entered"]
    change: Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]
    basis: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00]+$")
    ]


class SimulatedPrediction(BaseModel):
    """The difference between two studies of heat in rooms, for the same room and conditions."""

    model_config = ConfigDict(extra="forbid")
    source: Literal["simulations"]
    before_job_id: uuid.UUID
    after_job_id: uuid.UUID
    room_id: Annotated[str, StringConstraints(min_length=1, max_length=40)]


Prediction = Annotated[EnteredPrediction | SimulatedPrediction, Field(discriminator="source")]
StudyDate = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))]
Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]


class InterventionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    kind: InterventionKind
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=r"^[^\x00]*$")] = (
        ""
    )
    before_from: StudyDate
    works_from: StudyDate
    works_to: StudyDate
    after_to: StudyDate | None = None  # None: until today
    variable: SensorVariable = "air_temperature"
    measure: DayMeasure = "mean"
    treated: Annotated[list[uuid.UUID], Field(min_length=1, max_length=5)]
    control: Annotated[list[uuid.UUID], Field(max_length=5)] = []
    prediction: Prediction | None = None
    cost: Money | None = None
    yearly_saving: Money | None = None
    yearly_upkeep: Money | None = None

    @model_validator(mode="after")
    def in_order(self) -> Self:
        if self.before_from >= self.works_from:
            raise ValueError("Measuring must start before the works do.")
        if self.works_to < self.works_from:
            raise ValueError("The works can't end before they start.")
        if self.after_to and self.after_to <= self.works_to:
            raise ValueError("Measuring must go on after the works end.")
        steps = [self.before_from, self.works_from, self.works_to, self.after_to or self.works_to]
        if any(b - a > timedelta(days=400) for a, b in zip(steps, steps[1:], strict=False)):
            raise ValueError("The time before, the works and the time after can have at most 400 days each.")
        both = [*self.treated, *self.control]
        if len(set(both)) < len(both):
            raise ValueError("A station can't be on both sides, or on one side twice.")
        return self


class InterventionOut(InterventionIn):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class MeasuredPeriod(BaseModel):
    first: date
    last: date
    days: int  # whole days that every station measured


class DayShift(BaseModel):
    """How the places with the intervention changed against those without. No control: how they changed."""

    measure: DayMeasure
    treated_before: float | None
    treated_after: float | None
    control_before: float | None
    control_after: float | None
    change: float | None
    low: float | None  # the 95% interval
    high: float | None
    drift: float | None  # how far two untouched places move apart by themselves, if that is known


class PlaceboOut(BaseModel):
    """The same comparison between two halves of the time before, when nothing had been built."""

    change: float
    low: float
    high: float


class ComparedDay(BaseModel):
    date: dt.date
    treated: float
    control: float | None


class StudyStation(BaseModel):
    id: uuid.UUID
    name: str
    control: bool
    days: int  # with enough hours


class WeatherShift(BaseModel):
    variable: SensorVariable
    unit: str
    before: float
    after: float


class PredictedOut(BaseModel):
    change: float | None  # None: there are no measured days to work it out for
    source: str


class FinanceOut(BaseModel):
    """Worked out from the user's own numbers. Nothing here was measured but the change in degrees."""

    currency: str
    cost: float | None
    yearly_saving: float | None
    yearly_upkeep: float | None
    payback_years: float | None
    cost_per_degree: float | None  # only when cooling was clearly measured


class VerificationOut(BaseModel):
    verdict: Literal["too_few_days", "no_control", "already_moving", "unclear", "small", "clear"]
    variable: SensorVariable
    unit: str
    zone: str
    before: MeasuredPeriod
    after: MeasuredPeriod
    measures: list[DayShift]  # the one that was chosen beforehand comes first
    placebo: PlaceboOut | None
    days: list[ComparedDay]  # of the first measure
    stations: list[StudyStation]
    environment: list[WeatherShift]  # at the control stations
    predicted: PredictedOut | None
    finance: FinanceOut | None
    warnings: list[str]
    limits: list[str]
    method: str


class HeatMapOut(JobOut):
    name: str


class HeatMapsOut(Page[HeatMapOut]):
    working: bool  # whether a worker for them is running


# Reports

ReportPart = Literal["site", "architecture", "climate", "comparison"]


class ReportIn(BaseModel):
    """What to write about. The first design is the main one."""

    title: Name
    prepared_for: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=120, pattern=r"^[^\x00-\x1f\x7f]*$")
    ] = ""
    introduction: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^[^\x00]*$")
    ] = ""
    design_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=6)]
    parts: Annotated[list[ReportPart], Field(min_length=1, max_length=4)] = [
        "site", "architecture", "climate", "comparison",
    ]  # fmt: skip

    @model_validator(mode="after")
    def each_once(self) -> Self:
        if len(set(self.design_ids)) != len(self.design_ids) or len(set(self.parts)) != len(self.parts):
            raise ValueError("Choose each design and each part once.")
        return self


class ReportOut(JobOut):
    title: str


class ReportsOut(Page[ReportOut]):
    working: bool  # whether the worker that writes them is running


class RecentReportOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    title: str
    finished_at: datetime


# Comparing designs

StudyName = Literal["energy", "daylight", "outdoor", "solar"]
RunState = Literal["used", "running", "other_conditions", "older_version", "none"]


class RunsIn(BaseModel):
    like: uuid.UUID  # the simulation whose settings to use
    design_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=6)]

    @field_validator("design_ids")
    @classmethod
    def once(cls, ids: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(ids)) != len(ids):
            raise ValueError("Choose each design once.")
        return ids


class ComparedDesignOut(BaseModel):
    id: uuid.UUID
    name: str
    revision: int
    amounts: comparison.Amounts
    cost: comparison.Cost
    limits: list[comparison.Check]
    # The designs that do at least as well on every goal and better on one. None: a result is missing
    beaten_by: list[uuid.UUID] | None


class ComparedRunOut(BaseModel):
    design_id: uuid.UUID
    state: RunState
    job_id: uuid.UUID | None
    revision: int | None  # of the design it was run for
    finished_at: datetime | None
    differs: list[str]  # how its conditions differ from the ones compared


class ComparedStudyOut(BaseModel):
    study: StudyName
    title: str
    runs: list[ComparedRunOut]  # one for each design, in the same order
    like: uuid.UUID | None  # a run whose conditions the others share
    again: bool  # the plot or its surroundings changed since, so a new run needs all of them again
    settings: dict[str, Any]
    engine_name: str
    engine_version: str
    validation: Validation


class MeasureOut(BaseModel):
    key: str
    label: str
    unit: str
    better: Literal["less", "more"] | None
    study: str | None
    values: list[float | None]  # one for each design. None: not known


class DesignsComparedOut(BaseModel):
    designs: list[ComparedDesignOut]
    studies: list[ComparedStudyOut]
    measures: list[MeasureOut]
    goals: list[str]
    settings: comparison.ComparisonSettings


class SuggestionOut(BaseModel):
    """Advice, not a result. Only a simulation of the design it makes can tell what it brings."""

    key: str
    title: str
    why: str
    expect: str
    trade_off: str
    confidence: Literal["well_known", "depends"]
    evidence: list[str]
    objects: list[str]  # IDs of the parts of the design it is about
    can_make: bool  # whether a design with this change can be made
    cost_change: float | None  # in the project's currency. None: a price is missing


class SuggestionsOut(BaseModel):
    revision: int  # of the design they are about
    items: list[SuggestionOut]
