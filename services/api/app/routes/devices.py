import json
import tempfile
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime
from sqlalchemy import Select, and_, func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.orm import Session
from tzfpy import get_tz

from app import monitoring, storage
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.auth.tokens import hash_token, new_token
from app.db import Db
from app.external import SourceUnavailable, power_hours
from app.models import (
    Device,
    Engine,
    JobStatus,
    Placement,
    Project,
    SimulationJob,
    SimulationOutput,
    WeatherDataset,
    utcnow,
)
from app.models import sensor_readings as readings
from app.rate_limit import limit
from app.routes.projects import require_active
from app.routes.weather import NASA_CREDIT
from app.schemas import (
    CalibrationIn,
    ComparisonOut,
    DeviceIn,
    DeviceKeyOut,
    DeviceOut,
    LatestOut,
    Page,
    ReadingsIn,
    RefusedReading,
    SensorVariable,
    SeriesOut,
    StoredOut,
)
from app.weather import read_epw

router = APIRouter(tags=["monitoring"])
DEVICES = "/projects/{project_id}/devices"
MAX_DEVICES = 200  # in one project
MIN_COVER = 0.5  # the share of an hour that must be measured before it is compared
MAX_COMPARED = timedelta(days=366)
VALUE = readings.c.value + readings.c.correction
USED = readings.c.problem.is_(None)

# Our name: NASA's name and the room results' file. Wind isn't here: NASA's is for 10 m above open country.
NASA = {"air_temperature": "T2M", "relative_humidity": "RH2M", "solar_irradiance": "ALLSKY_SFC_SW_DWN"}
ROOMS = {"air_temperature": "zone_air_temperature.json", "relative_humidity": "relative_humidity.json"}


# From stations


def _station(db: Db, authorization: Annotated[str, Header()] = "") -> Device:
    scheme, _, key = authorization.partition(" ")
    device = None
    if scheme.lower() == "bearer" and key:
        device = db.scalar(
            select(Device).where(Device.key_hash == hash_token(key.strip()), Device.retired_at.is_(None))
        )
    if device is None:
        raise HTTPException(401, "This key doesn't belong to a station in use.")
    return device


@router.post("/readings")
def receive(body: ReadingsIn, db: Db, device: Annotated[Device, Depends(_station)]) -> StoredOut:
    """Where stations send what they measured. A reading sent twice is stored once."""
    limit(f"readings:{device.id}", 600, 3600)
    require_active(db.get_one(Project, device.project_id))
    now = utcnow()
    rows, refused = [], []
    for reading in body.readings:
        if reason := monitoring.clock_problem(reading.at, now):
            refused.append(RefusedReading(at=reading.at, reason=reason))
            continue
        rows += [
            {
                "device_id": device.id, "variable": name, "observed_at": reading.at.replace(microsecond=0),
                "value": value, "correction": device.offsets.get(name, 0),
                "problem": monitoring.value_problem(name, value),
            }
            for name, value in reading.values.items()
        ]  # fmt: skip
    stored = 0
    if rows:
        kept = insert(readings).values(rows).on_conflict_do_nothing().returning(readings.c.observed_at)
        stored = len(db.execute(kept).all())
    device.last_seen_at = now
    if body.status:
        device.status = body.status.model_dump(exclude={"firmware"}, exclude_none=True)
        device.firmware = body.status.firmware or device.firmware
    return StoredOut(stored=stored, refused=refused)


# For people


def _device(db: Session, project_id: uuid.UUID, device_id: uuid.UUID) -> Device:
    device = db.scalar(select(Device).where(Device.id == device_id, Device.project_id == project_id))
    if device is None:
        raise HTTPException(404, "Station not found.")
    return device


def _editable(db: Session, user: CurrentUser, project_id: uuid.UUID, device_id: uuid.UUID):
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    return project, _device(db, project_id, device_id)


def _log(
    db: Session, user: CurrentUser, project: Project, device: Device, action: str, **detail: str
) -> None:
    record(
        db, user, action, project.organization_id, device.id, name=device.name, project=project.name, **detail
    )


def _describe(db: Session, devices: Iterable[Device]) -> list[DeviceOut]:
    devices, now = list(devices), utcnow()

    def recent(*columns: Any) -> Select:
        """Only the last day before each station fell silent, so this stays quick however much there is."""
        day = and_(
            readings.c.device_id == Device.id,
            readings.c.observed_at > Device.last_seen_at - timedelta(days=1),
        )
        return select(Device.id, *columns).join(readings, day).where(Device.id.in_([d.id for d in devices]))

    latest = db.execute(
        recent(readings.c.variable, readings.c.observed_at, VALUE)
        .ext(distinct_on(Device.id, readings.c.variable))
        .where(USED)
        .order_by(Device.id, readings.c.variable, readings.c.observed_at.desc())
    ).all()
    impossible = {id: n for id, n in db.execute(recent(func.count()).where(~USED).group_by(Device.id))}
    lowest = func.min(readings.c.value)
    still = db.execute(
        recent(readings.c.variable, lowest)
        .where(USED, readings.c.observed_at > now - monitoring.STUCK)
        .group_by(Device.id, readings.c.variable)
        .having(
            func.count() >= monitoring.STUCK_READINGS,
            lowest == func.max(readings.c.value),
            func.max(readings.c.observed_at) - func.min(readings.c.observed_at) >= monitoring.STUCK / 2,
        )
    ).all()

    def about(device: Device) -> DeviceOut:
        stuck = [
            name for id, name, value in still if id == device.id and not monitoring.may_stay(name, value)
        ]
        longitude, latitude = device.location["coordinates"]
        return DeviceOut(
            **{f: getattr(device, f) for f in DeviceOut.model_fields if hasattr(Device, f)},
            latitude=latitude, longitude=longitude, zone=zone_of(device),
            state=monitoring.state(device.last_seen_at, device.retired_at, device.interval_s, now),  # type: ignore[arg-type]
            problems=[] if device.retired_at
            else monitoring.problems(device.status, impossible.get(device.id, 0), stuck),
            latest=[
                LatestOut(variable=name, unit=monitoring.VARIABLES[name].unit, value=round(value, 2), at=at)
                for id, name, at, value in latest if id == device.id
            ],
        )  # fmt: skip

    return [about(d) for d in devices]


def _with_key(db: Session, device: Device, key: str) -> DeviceKeyOut:
    return DeviceKeyOut(**_describe(db, [device])[0].model_dump(), key=key)


@router.get(DEVICES)
def index(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[DeviceOut]:
    require_project(db, user, project_id, Action.VIEW)
    found = db.scalars(
        select(Device)
        .where(Device.project_id == project_id)
        .order_by(Device.retired_at.is_not(None), Device.name, Device.id)
    ).all()
    return Page(items=_describe(db, found), total=len(found))


def _fill(device: Device, body: DeviceIn) -> None:
    for name, value in body.model_dump(exclude={"latitude", "longitude"}).items():
        setattr(device, name, value)
    device.location = {"type": "Point", "coordinates": [body.longitude, body.latitude]}


@router.post(DEVICES, status_code=201)
def register(project_id: uuid.UUID, body: DeviceIn, db: Db, user: CurrentUser) -> DeviceKeyOut:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    if (db.scalar(select(func.count()).where(Device.project_id == project_id)) or 0) >= MAX_DEVICES:
        raise HTTPException(409, f"A project can have up to {MAX_DEVICES} stations.")
    key = new_token()
    device = Device(project_id=project_id, key_hash=hash_token(key), created_by=user.id)
    _fill(device, body)
    db.add(device)
    db.flush()
    db.refresh(device)
    _log(db, user, project, device, "device.registered")
    return _with_key(db, device, key)


@router.put(DEVICES + "/{device_id}")
def change(
    project_id: uuid.UUID, device_id: uuid.UUID, body: DeviceIn, db: Db, user: CurrentUser
) -> DeviceOut:
    project, device = _editable(db, user, project_id, device_id)
    _fill(device, body)
    _log(db, user, project, device, "device.changed")
    db.flush()
    db.refresh(device)
    return _describe(db, [device])[0]


@router.post(DEVICES + "/{device_id}/key")
def renew(project_id: uuid.UUID, device_id: uuid.UUID, db: Db, user: CurrentUser) -> DeviceKeyOut:
    """A new key. The old one stops at once, and a retired station is back in use."""
    project, device = _editable(db, user, project_id, device_id)
    key = new_token()
    device.key_hash, device.retired_at = hash_token(key), None
    _log(db, user, project, device, "device.key_changed")
    db.flush()
    return _with_key(db, device, key)


@router.post(DEVICES + "/{device_id}/retire")
def retire(project_id: uuid.UUID, device_id: uuid.UUID, db: Db, user: CurrentUser) -> DeviceOut:
    project, device = _editable(db, user, project_id, device_id)
    if device.retired_at is None:
        device.retired_at = utcnow()
        _log(db, user, project, device, "device.retired")
        db.flush()
    return _describe(db, [device])[0]


@router.put(DEVICES + "/{device_id}/calibration")
def calibrate(
    project_id: uuid.UUID, device_id: uuid.UUID, body: CalibrationIn, db: Db, user: CurrentUser
) -> DeviceOut:
    """What to add to this station's values from now on. Earlier readings keep the correction they had."""
    project, device = _editable(db, user, project_id, device_id)
    device.offsets = {name: offset for name, offset in body.offsets.items() if offset}
    device.calibrated_on, device.calibration_note = body.calibrated_on, body.note
    _log(
        db,
        user,
        project,
        device,
        "device.calibrated",
        offsets=json.dumps(device.offsets),
        on=str(body.calibrated_on),
    )
    db.flush()
    return _describe(db, [device])[0]


# Reading back


def _range(start: AwareDatetime | None = None, end: AwareDatetime | None = None) -> tuple[datetime, datetime]:
    end = end or utcnow() + timedelta(seconds=1)
    start = start or end - timedelta(days=1)
    if not timedelta(0) < end - start <= monitoring.LONGEST:
        raise HTTPException(422, "Choose a start before the end, and at most three years.")
    return start.astimezone(UTC), end.astimezone(UTC)


Range = Annotated[tuple[datetime, datetime], Depends(_range)]


def zone_of(device: Device) -> str:
    longitude, latitude = device.location["coordinates"]
    return get_tz(longitude, latitude) or "UTC"


def _between[S: Select](query: S, device: Device, variable: str, start: datetime, end: datetime) -> S:
    return query.where(
        readings.c.device_id == device.id, readings.c.variable == variable,
        readings.c.observed_at >= start, readings.c.observed_at < end,
    )  # fmt: skip


@router.get(DEVICES + "/{device_id}/readings")
def series(
    project_id: uuid.UUID,
    device_id: uuid.UUID,
    variable: SensorVariable,
    between: Range,
    db: Db,
    user: CurrentUser,
) -> SeriesOut:
    require_project(db, user, project_id, Action.VIEW)
    device = _device(db, project_id, device_id)
    start, end = between
    zone, seconds = zone_of(device), monitoring.bucket(end - start, device.interval_s)
    # Counted from a midnight where the station is, so that a day is a day there.
    # ponytail: where clocks change for summer, days begin an hour off after the change.
    midnight = start.astimezone(ZoneInfo(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
    at = func.date_bin(timedelta(seconds=seconds), readings.c.observed_at, midnight).label("at")
    points = db.execute(
        _between(
            select(at, func.avg(VALUE), func.min(VALUE), func.max(VALUE), func.count()).where(USED),
            device, variable, start, end,
        ).group_by(at).order_by(at)
    ).all()  # fmt: skip
    left_out = db.scalar(_between(select(func.count()).where(~USED), device, variable, start, end))
    return SeriesOut(
        variable=variable, unit=monitoring.VARIABLES[variable].unit, zone=zone, start=start, end=end,
        bucket_s=seconds, left_out=left_out or 0,
        points=[
            {"at": when, "mean": round(mean, 2), "low": round(low, 2), "high": round(high, 2), "count": count}  # type: ignore[misc]
            for when, mean, low, high, count in points
        ],
    )  # fmt: skip


EXPORT = """COPY (
    SELECT to_char(observed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') AS time_utc,
           to_char(observed_at AT TIME ZONE %(zone)s, 'YYYY-MM-DD HH24:MI:SS') AS time_local,
           variable, %(units)s::jsonb ->> variable AS unit, value AS measured, correction,
           value + correction AS value, problem
    FROM sensor_readings
    WHERE device_id = %(device)s AND observed_at >= %(start)s AND observed_at < %(end)s
    ORDER BY observed_at, variable
) TO STDOUT WITH (FORMAT csv, HEADER)"""


@router.get(DEVICES + "/{device_id}/readings.csv", response_class=StreamingResponse)
def export(
    project_id: uuid.UUID, device_id: uuid.UUID, between: Range, db: Db, user: CurrentUser
) -> StreamingResponse:
    require_project(db, user, project_id, Action.VIEW)
    limit(f"export:{user.id}", 60, 3600)
    device = _device(db, project_id, device_id)
    start, end = between
    file = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115 -- closed after it is sent
    asked = {
        "zone": zone_of(device), "units": json.dumps({k: v.unit for k, v in monitoring.VARIABLES.items()}),
        "device": device.id, "start": start, "end": end,
    }  # fmt: skip
    driver = db.connection().connection.driver_connection
    with driver.cursor() as cursor, cursor.copy(EXPORT, asked) as rows:  # type: ignore[union-attr]
        for chunk in rows:
            file.write(chunk)
    file.seek(0)

    def content():
        with file:
            while chunk := file.read(64 * 1024):
                yield chunk

    name = quote(f"{device.name}.csv")
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{name}"}
    return StreamingResponse(content(), media_type="text/csv; charset=utf-8", headers=headers)


# Against models


@router.get(DEVICES + "/{device_id}/comparison")
def compare(
    project_id: uuid.UUID,
    device_id: uuid.UUID,
    variable: SensorVariable,
    between: Range,
    db: Db,
    user: CurrentUser,
    job_id: uuid.UUID | None = None,
    room_id: Annotated[str | None, Query(max_length=40)] = None,
) -> ComparisonOut:
    """Hourly averages beside a model of the same quantity for the same hours: NASA's outdoors, and a year of
    simulated heat for a room. Nothing else is comparable with a thermometer in the shade."""
    require_project(db, user, project_id, Action.VIEW)
    device = _device(db, project_id, device_id)
    start, end = between
    if end - start > MAX_COMPARED:
        raise HTTPException(422, "Compare at most one year at a time.")
    measured = hourly(db, device, variable, start, end)
    notes = []
    if job_id is None:
        source, credit, modelled = _nasa(db, device, variable, start, end, user)
        notes.append(
            "NASA's values are averages over an area tens of kilometres across, so they don't show the "
            "heat of a city or a courtyard. A difference isn't an error of the station."
        )
    else:
        source, credit, modelled = _room(db, device, variable, job_id, room_id)
        notes.append("The simulation assumes the hours of use and the weather that were entered for it.")
    if device.calibrated_on is None:
        notes.append("This station has not been calibrated, so some of the difference may be its own error.")
    if device.placement == Placement.OUTDOORS and not device.shielded:
        notes.append("This station has no shield from the sun, so it reads too warm in sunlight.")
    both = [at for at in measured if at in modelled]
    if missing := len(measured) - len(both):
        hours = "1 hour" if missing == 1 else f"{missing} hours"
        notes.append(f"The model has no values for {hours} of the measurements.")
    pairs = [(measured[at], modelled[at]) for at in both]
    return ComparisonOut(
        variable=variable, unit=monitoring.VARIABLES[variable].unit, zone=zone_of(device), source=source,
        credit=credit, notes=notes,
        points=[
            {"at": at, "measured": round(a, 2), "modelled": round(b, 2)}  # type: ignore[misc]
            for at, (a, b) in zip(both, pairs, strict=True)
        ],
        agreement=monitoring.agreement(*np.array(pairs, float).T) if pairs else None,  # type: ignore[arg-type]
    )  # fmt: skip


def hourly(
    db: Session, device: Device, variable: str, start: datetime, end: datetime
) -> dict[datetime, float]:
    """Averages over whole hours of UTC, for hours in which the station measured at least half the time."""
    hour = func.date_trunc("hour", readings.c.observed_at, "UTC").label("hour")
    enough = max(1, MIN_COVER * 3600 / device.interval_s)
    query = (
        select(hour, func.avg(VALUE)).where(USED).group_by(hour).having(func.count() >= enough).order_by(hour)
    )
    return {at: float(mean) for at, mean in db.execute(_between(query, device, variable, start, end))}


def _nasa(db: Session, device: Device, variable: str, start: datetime, end: datetime, user: CurrentUser):
    if device.placement != Placement.OUTDOORS:
        raise HTTPException(409, "This station is indoors. Compare it with the simulation of its room.")
    if variable not in NASA:
        raise HTTPException(409, f"There is no comparable model of {monitoring.VARIABLES[variable].title}.")
    limit(f"compare:{user.id}", 60, 3600)
    longitude, latitude = device.location["coordinates"]
    db.commit()  # hands the connection back while NASA answers
    try:
        # Its cells are wider than this, so rounding loses nothing and keeps the exact place to ourselves.
        answer = power_hours(round(latitude, 1), round(longitude, 1), start.date(), min(end, utcnow()).date())
    except SourceUnavailable as reason:
        raise HTTPException(502, str(reason)) from reason
    found = answer.get("properties", {}).get("parameter", {}).get(NASA[variable], {})
    hours = {
        datetime.strptime(f"{stamp}+0000", "%Y%m%d%H%z"): float(value)
        for stamp, value in found.items() if value is not None and value > -900
    }  # fmt: skip
    version = str((answer.get("header") or {}).get("api", {}).get("version", "of unknown version"))[:20]
    return f"NASA POWER Project's Hourly {version}, obtained {utcnow():%Y/%m/%d}", NASA_CREDIT, hours


def room_file(
    db: Session, project_id: uuid.UUID, variable: str, job_id: uuid.UUID, room_id: str | None
) -> tuple[SimulationJob, dict[str, Any], dict[str, Any]]:
    """A finished year of heat in rooms, its file for this variable, and the room in it."""
    if variable not in ROOMS:
        raise HTTPException(409, f"Room simulations don't include {monitoring.VARIABLES[variable].title}.")
    job = db.scalar(
        select(SimulationJob).where(SimulationJob.id == job_id, SimulationJob.project_id == project_id)
    )
    if job is None:
        raise HTTPException(404, "Simulation not found.")
    output = db.scalar(
        select(SimulationOutput).where(
            SimulationOutput.job_id == job.id, SimulationOutput.name == ROOMS[variable]
        )
    )
    if job.engine != Engine.ENERGY or job.status != JobStatus.COMPLETED or output is None:
        raise HTTPException(409, "Choose a finished study of heat in rooms.")
    file = json.loads(storage.get(output.storage_key).read())
    room = next((r for r in file["rooms"] if r["id"] == room_id), None)
    if room is None:
        raise HTTPException(404, "This study has no such room.")
    return job, file, room


def _room(db: Session, device: Device, variable: str, job_id: uuid.UUID, room_id: str | None):
    if device.placement != Placement.INDOORS:
        raise HTTPException(409, "This station is outdoors. Compare it with NASA's weather.")
    job, _, room = room_file(db, device.project_id, variable, job_id, room_id)
    weather = db.get_one(WeatherDataset, uuid.UUID(job.settings["weather_id"]))
    if weather.origin != "modelled":
        raise HTTPException(
            409,
            "This study used a weather file, which may mix months of different years. "
            "Run it again with NASA's weather for the real year.",
        )
    starts = read_epw(storage.get(weather.storage_key).read().decode()).real_hours()
    source = f"{job.engine_name} {job.engine_version}, {room['name']}, with {weather.name}"
    return source, "", dict(zip(starts, map(float, room["values"]), strict=True))
