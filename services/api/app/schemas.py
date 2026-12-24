import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.auth.permissions import Action
from app.geometry import Measurements, Polygon, Shape
from app.models import FeatureKind, FeatureOrigin, HeightSource, PlotOrigin, ProjectType, Role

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
    pending_invitations: int | None  # None when your role can't see invitations
    recent_projects: list[ProjectOut]
    recent_activity: list[ActivityOut]


class OrganizationUsageOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    members: int
    projects: int
    storage_bytes: int
