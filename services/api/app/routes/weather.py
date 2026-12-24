import hashlib
import io
import math
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from shapely.geometry import Polygon
from sqlalchemy import select
from sqlalchemy.orm import Session
from tzfpy import get_tz

from app import storage
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.db import Db
from app.external import SourceUnavailable, power_year
from app.models import Project, User, WeatherDataset, utcnow
from app.rate_limit import limit
from app.routes.files import find_file
from app.routes.projects import require_active
from app.routes.sites import current_site
from app.schemas import Page, WeatherFileIn, WeatherIn, WeatherOut
from app.weather import BadWeather, Weather, from_power, read_epw, whole_hours

router = APIRouter(prefix="/projects/{project_id}/weather", tags=["weather"])
MAX_EPW_BYTES = 10 * 1024 * 1024
FAR_KM = 50
# Its own words: https://power.larc.nasa.gov/docs/referencing/
NASA_CREDIT = (
    "The data was obtained from National Aeronautics and Space Administration (NASA) Langley Research "
    "Center's Prediction Of Worldwide Energy Resources (POWER) project funded through the NASA Earth "
    "Science Division."
)


def _place(db: Session, project_id: uuid.UUID) -> tuple[float, float] | None:
    """The middle of the project's plot, as latitude and longitude."""
    site = current_site(db, project_id)
    if site is None:
        return None
    middle = Polygon(site.boundary["coordinates"][0]).centroid
    return middle.y, middle.x


def _distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (north, east), (south, west) = ([math.radians(n) for n in at] for at in (a, b))
    h = (
        math.sin((north - south) / 2) ** 2
        + math.cos(north) * math.cos(south) * math.sin((east - west) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(min(1, h)))


def _describe(row: WeatherDataset, place: tuple[float, float] | None) -> WeatherOut:
    away = _distance_km(place, (row.latitude, row.longitude)) if place else None
    out = WeatherOut.model_validate({**vars(row), "distance_km": away and round(away, 1)}, extra="ignore")
    if away and away > FAR_KM:
        out.notes = [*out.notes, f"This weather is for a place {away:,.0f} km from the plot."]
    return out


def find_weather(db: Session, project_id: uuid.UUID, weather_id: uuid.UUID) -> WeatherDataset:
    row = db.scalar(
        select(WeatherDataset).where(WeatherDataset.id == weather_id, WeatherDataset.project_id == project_id)
    )
    if row is None:
        raise HTTPException(404, "Weather not found.")
    return row


@router.get("")
def index(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[WeatherOut]:
    require_project(db, user, project_id, Action.VIEW)
    rows = db.scalars(
        select(WeatherDataset)
        .where(WeatherDataset.project_id == project_id)
        .order_by(WeatherDataset.created_at.desc())
    ).all()
    place = _place(db, project_id)
    return Page(items=[_describe(row, place) for row in rows], total=len(rows))


@router.post("", status_code=201)
def add(project_id: uuid.UUID, body: WeatherIn, db: Db, user: CurrentUser) -> WeatherOut:
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    limit(f"weather:{user.id}", 30, 3600)
    place = _place(db, project_id)
    if isinstance(body, WeatherFileIn):
        made, text = _from_file(db, project_id, body.file_id)
    else:
        if place is None:
            raise HTTPException(409, "Draw the plot on the site map first, so we know where it is.")
        made, text = _from_nasa(place, body.year)
    return _describe(_save(db, project, made, text, user), place)


def _from_file(db: Session, project_id: uuid.UUID, file_id: uuid.UUID) -> tuple[WeatherDataset, bytes]:
    file = find_file(db, project_id, file_id)
    if not file.name.lower().endswith(".epw") or file.size_bytes > MAX_EPW_BYTES:
        raise HTTPException(422, "Choose an EPW weather file.")
    content = storage.get(file.storage_key).read()
    try:
        found = read_epw(content.decode("utf-8", errors="replace"))
    except BadWeather as reason:
        raise HTTPException(422, str(reason)) from reason
    return _row(found, file.name, "user_supplied", found.source or "Not stated in the file", "", []), content


def _from_nasa(place: tuple[float, float], year: int) -> tuple[WeatherDataset, bytes]:
    if year >= utcnow().year:
        raise HTTPException(422, "Choose a year that has ended.")
    # Its cells are wider than this, so rounding loses nothing and keeps the exact plot to ourselves.
    latitude, longitude = (round(n, 1) for n in place)
    zone = ZoneInfo(get_tz(longitude, latitude) or "UTC")
    # The clock without daylight saving
    ahead = min((zone.utcoffset(datetime(year, month, 15)).total_seconds() / 3600) for month in (1, 7))  # type: ignore[union-attr]
    try:
        answer = power_year(latitude, longitude, year)
        text = from_power(answer, year, whole_hours(ahead))
        found = read_epw(text)
    except (SourceUnavailable, BadWeather) as reason:
        raise HTTPException(502, str(reason)) from reason
    notes = [
        "Modelled from satellites and weather reanalysis, not measured at the site. One value covers an area "
        "tens of kilometres across, so the extra heat of a city doesn't show.",
        f"One real year, {year}, not an average of many years.",
    ]
    if ahead != found.zone_h:
        notes.append(f"Its hours follow the clock UTC{found.zone_h:+.0f}, not local time.")
    version = str((answer.get("header") or {}).get("api", {}).get("version", "of unknown version"))[:20]
    source = f"NASA POWER Project's Hourly {version}, obtained {utcnow():%Y/%m/%d}"
    return _row(found, f"NASA POWER, {year}", "modelled", source, NASA_CREDIT, notes), text.encode()


def _row(found: Weather, name: str, origin: str, source: str, licence: str, notes: list[str]):
    return WeatherDataset(
        name=name, origin=origin, source=source[:300], licence=licence, notes=notes,
        latitude=found.latitude, longitude=found.longitude, elevation_m=found.elevation_m,
        utc_offset_h=found.zone_h, summary=found.summary(),
    )  # fmt: skip


def _save(db: Session, project: Project, made: WeatherDataset, text: bytes, user: User) -> WeatherDataset:
    digest = hashlib.sha256(text).hexdigest()
    same = db.scalar(
        select(WeatherDataset).where(WeatherDataset.project_id == project.id, WeatherDataset.sha256 == digest)
    )
    if same:
        return same
    made.id = uuid.uuid4()
    made.project_id, made.created_by = project.id, user.id
    made.sha256, made.size_bytes = digest, len(text)
    made.storage_key = f"projects/{project.id}/weather/{made.id}.epw"
    db.add(made)
    db.flush()
    storage.put(made.storage_key, io.BytesIO(text), len(text), "text/plain")
    return made
