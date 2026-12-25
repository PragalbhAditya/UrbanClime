"""Trees, roofs and shades that were really built, and what the stations beside them show."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import monitoring, verification
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.comparison import ComparisonSettings
from app.db import Db
from app.models import AuditLog, Device, Intervention, InterventionDevice, Placement, Project, utcnow
from app.models import sensor_readings as readings
from app.rate_limit import limit
from app.routes.devices import USED, VALUE, hourly, room_file, zone_of
from app.routes.projects import require_active
from app.schemas import (
    ComparedDay,
    DayShift,
    FinanceOut,
    InterventionIn,
    InterventionOut,
    MeasuredPeriod,
    Page,
    PlaceboOut,
    PredictedOut,
    StudyStation,
    VerificationOut,
    WeatherShift,
)

router = APIRouter(prefix="/projects/{project_id}/interventions", tags=["interventions"])
MOST = 200  # in one project
# These two are our own judgement, not from a standard.
FAR_M = 2000  # beyond this a control may have other weather
OTHER_WEATHER_C = 3.0
LIMITS = [
    "The interval covers how days differ. It doesn't cover a sensor that drifts, gets dirty or is moved.",
    "The control must feel the same weather and nothing else may change at either place: no new building, "
    "tree, pump or parked car.",
    "The change holds for the days that were measured. Trees grow, white roofs get dirty, and other seasons "
    "can give other results.",
    "A thermometer measures air or one surface. It doesn't measure how hot people feel in the sun.",
]


def _find(db: Session, project_id: uuid.UUID, intervention_id: uuid.UUID) -> Intervention:
    found = db.scalar(
        select(Intervention)
        .where(Intervention.id == intervention_id, Intervention.project_id == project_id)
        .options(selectinload(Intervention.stations).joinedload(InterventionDevice.device))
    )
    if found is None:
        raise HTTPException(404, "Intervention not found.")
    return found


def _describe(row: Intervention) -> InterventionOut:
    longitude, latitude = row.location["coordinates"]
    sides: dict[str, Any] = {
        name: [s.device_id for s in row.stations if s.control == control]
        for name, control in (("treated", False), ("control", True))
    }
    same = {name: getattr(row, name) for name in InterventionOut.model_fields if hasattr(row, name)}
    return InterventionOut(**same, latitude=latitude, longitude=longitude, **sides)


def _fill(db: Session, row: Intervention, body: InterventionIn) -> None:
    ids = [*body.treated, *body.control]
    devices = {
        d.id: d
        for d in db.scalars(select(Device).where(Device.id.in_(ids), Device.project_id == row.project_id))
    }
    if len(devices) < len(ids):
        raise HTTPException(404, "Station not found.")
    if len({d.placement for d in devices.values()}) > 1:
        raise HTTPException(422, "Compare stations that are all outdoors, or all indoors.")
    if body.prediction and body.prediction.source == "simulations":
        asked = body.prediction
        jobs = [
            room_file(db, row.project_id, body.variable, job_id, asked.room_id)[0]
            for job_id in (asked.before_job_id, asked.after_job_id)
        ]
        if not jobs[0].conditions_sha256 or jobs[0].conditions_sha256 != jobs[1].conditions_sha256:
            raise HTTPException(
                409, "Choose two studies with the same weather and settings, so that only the design differs."
            )
    plain = body.model_dump(exclude={"latitude", "longitude", "treated", "control", "prediction"})
    for name, value in plain.items():
        setattr(row, name, value)
    row.prediction = body.prediction.model_dump(mode="json") if body.prediction else None
    row.location = {"type": "Point", "coordinates": [body.longitude, body.latitude]}
    row.updated_at = utcnow()
    kept = {s.device_id: s for s in row.stations}
    row.stations = [
        kept.get(id_) or InterventionDevice(device_id=id_, control=id_ in body.control) for id_ in ids
    ]
    for station in row.stations:
        station.control = station.device_id in body.control


def _editable(db: Session, user: CurrentUser, project_id: uuid.UUID) -> Project:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    return project


def _log(db: Session, user: CurrentUser, project: Project, row: Intervention, action: str) -> None:
    record(db, user, action, project.organization_id, row.id, name=row.name, project=project.name)


@router.get("")
def index(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[InterventionOut]:
    require_project(db, user, project_id, Action.VIEW)
    rows = db.scalars(
        select(Intervention)
        .where(Intervention.project_id == project_id)
        .options(selectinload(Intervention.stations))
        .order_by(Intervention.works_from.desc(), Intervention.id)
    ).all()
    return Page(items=[_describe(row) for row in rows], total=len(rows))


@router.post("", status_code=201)
def add(project_id: uuid.UUID, body: InterventionIn, db: Db, user: CurrentUser) -> InterventionOut:
    project = _editable(db, user, project_id)
    if (db.scalar(select(func.count()).where(Intervention.project_id == project_id)) or 0) >= MOST:
        raise HTTPException(409, f"A project can have up to {MOST} interventions.")
    row = Intervention(project_id=project_id, created_by=user.id)
    _fill(db, row, body)
    db.add(row)
    db.flush()
    db.refresh(row)
    _log(db, user, project, row, "intervention.added")
    return _describe(row)


@router.put("/{intervention_id}")
def change(
    project_id: uuid.UUID, intervention_id: uuid.UUID, body: InterventionIn, db: Db, user: CurrentUser
) -> InterventionOut:
    project = _editable(db, user, project_id)
    row = _find(db, project_id, intervention_id)
    _fill(db, row, body)
    db.flush()
    _log(db, user, project, row, "intervention.changed")
    return _describe(row)


@router.delete("/{intervention_id}", status_code=204)
def delete(project_id: uuid.UUID, intervention_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    """The stations and everything they measured stay."""
    project = _editable(db, user, project_id)
    row = _find(db, project_id, intervention_id)
    _log(db, user, project, row, "intervention.deleted")
    db.delete(row)


# What the stations show


def _rounded(value: float | None, digits: int = 2) -> float | None:
    return None if value is None or not np.isfinite(value) else round(float(value), digits)


@router.get("/{intervention_id}/result")
def result(project_id: uuid.UUID, intervention_id: uuid.UUID, db: Db, user: CurrentUser) -> VerificationOut:
    """Worked out from the readings each time, so it is never older than they are."""
    project, _ = require_project(db, user, project_id, Action.VIEW)
    limit(f"verify:{user.id}", 120, 3600)
    row = _find(db, project_id, intervention_id)
    stations = sorted(row.stations, key=lambda s: (s.control, s.device.name))
    devices = [s.device for s in stations]
    treated = np.array([not s.control for s in stations])
    zone = zone_of(devices[0])
    clock = ZoneInfo(zone)

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time(), clock).astimezone(UTC)

    first, after_from = row.before_from, row.works_to + timedelta(days=1)
    today = utcnow().astimezone(clock).date()
    longest = row.works_to + timedelta(days=400)
    last = min(row.after_to or longest, longest, today - timedelta(days=1))  # today isn't whole yet
    days = max((last - first).days + 1, 1)
    dates = [first + timedelta(days=n) for n in range(days)]
    before = np.array([d < row.works_from for d in dates])
    after = np.array([d >= after_from for d in dates])

    start, end = midnight(first), midnight(first + timedelta(days=days))
    hours = [hourly(db, device, row.variable, start, end) for device in devices]
    found = verification.by_day(hours, zone, first, days)
    controlled = not treated.all()
    counted = np.isfinite(found[row.measure]).all(0)
    enough = min((counted & before).sum(), (counted & after).sum()) >= verification.FEWEST_DAYS

    def average(values: np.ndarray, side: np.ndarray, when: np.ndarray) -> float | None:
        chosen = values[side][:, counted & when]
        return _rounded(chosen.mean()) if chosen.size else None

    outdoors = devices[0].placement == Placement.OUTDOORS
    drift = verification.DRIFT.get(row.variable, {}) if outdoors else {}
    measures, shifts = [], {}
    for name in sorted(verification.MEASURES, key=lambda m: m != row.measure):
        values = found[name]
        gap = values[treated].mean(0) - (values[~treated].mean(0) if controlled else 0)
        shift = shifts[name] = verification.shift(gap[before], gap[after]) if controlled and enough else None
        both = (counted & before).any() and (counted & after).any()
        plain = np.nanmean(gap[after]) - np.nanmean(gap[before]) if both else None
        measures.append(
            DayShift(
                measure=name,  # type: ignore[arg-type]
                treated_before=average(values, treated, before),
                treated_after=average(values, treated, after),
                control_before=average(values, ~treated, before),
                control_after=average(values, ~treated, after),
                change=_rounded(plain), low=_rounded(shift.low if shift else None),
                high=_rounded(shift.high if shift else None),
                drift=drift.get(name),
            )
        )  # fmt: skip

    main = found[row.measure]
    ours = main[treated].mean(0)
    theirs = main[~treated].mean(0) if controlled else None
    placebo = None
    if theirs is not None and enough:
        quiet = (ours - theirs)[before]
        middle = int(np.searchsorted(np.cumsum(np.isfinite(quiet)), np.isfinite(quiet).sum() / 2)) + 1
        placebo = verification.shift(quiet[:middle], quiet[middle:])
    shift = shifts[row.measure]
    verdict = (
        "too_few_days" if not enough
        else "no_control" if not controlled
        else "already_moving" if placebo and placebo.clear
        else "unclear" if not shift or not shift.clear
        else "small" if abs(shift.change) < drift.get(row.measure, 0)
        else "clear"
    )  # fmt: skip

    measured = [d for d, whole in zip(dates, counted & after, strict=True) if whole]
    environment = _environment(db, [s.device for s in stations if s.control], row, midnight, last)
    return VerificationOut(
        verdict=verdict,  # type: ignore[arg-type]
        variable=row.variable,  # type: ignore[arg-type]
        unit=monitoring.VARIABLES[row.variable].unit,
        zone=zone,
        before=MeasuredPeriod(
            first=first, last=row.works_from - timedelta(days=1), days=int((counted & before).sum())
        ),
        after=MeasuredPeriod(first=after_from, last=max(last, after_from), days=len(measured)),
        measures=measures,
        placebo=placebo and PlaceboOut(
            change=round(placebo.change, 2), low=round(placebo.low, 2), high=round(placebo.high, 2)
        ),
        days=[
            ComparedDay(
                date=dates[n], treated=round(ours[n], 2),
                control=None if theirs is None else round(theirs[n], 2),
            )
            for n in np.flatnonzero(counted)
        ],
        stations=[
            StudyStation(
                id=s.device_id, name=s.device.name, control=s.control,
                days=verification.whole_days(h, zone, first, days),
            )
            for s, h in zip(stations, hours, strict=True)
        ],
        environment=environment,
        predicted=_predicted(db, row, measured),
        finance=_finance(project, row, shift.change if shift and verdict == "clear" else None),
        warnings=_warnings(db, row, stations, environment, start, end),
        limits=LIMITS,
        method=verification.METHOD,
    )  # fmt: skip


def _environment(
    db: Session, controls: list[Device], row: Intervention, midnight, last: date
) -> list[WeatherShift]:
    """What was measured where nothing was built. This is how much the weather itself differed."""
    at = readings.c.observed_at
    before = func.avg(VALUE).filter(at < midnight(row.works_from))
    after = func.avg(VALUE).filter(at >= midnight(row.works_to + timedelta(days=1)))
    rows = db.execute(
        select(readings.c.variable, before, after)
        .where(
            USED, readings.c.device_id.in_([d.id for d in controls]),
            at >= midnight(row.before_from), at < midnight(last + timedelta(days=1)),
        )
        .group_by(readings.c.variable).order_by(readings.c.variable)
    ).all()  # fmt: skip
    return [
        WeatherShift(
            variable=name, unit=monitoring.VARIABLES[name].unit,  # type: ignore[arg-type]
            before=round(old, 2), after=round(new, 2),
        )
        for name, old, new in rows if old is not None and new is not None
    ]  # fmt: skip


def _predicted(db: Session, row: Intervention, days: list[date]) -> PredictedOut | None:
    asked = row.prediction
    if not asked:
        return None
    if asked["source"] == "entered":
        return PredictedOut(change=asked["change"], source=asked["basis"])
    (job, old, room), (_, new, _) = (
        room_file(db, row.project_id, row.variable, uuid.UUID(asked[key]), asked["room_id"])
        for key in ("before_job_id", "after_job_id")
    )
    change = verification.predicted(old, new, asked["room_id"], days, row.measure)
    source = (
        f"The difference between two simulations of {room['name']} with {job.engine_name} "
        f"{job.engine_version}, on the same days of the year as were measured"
    )
    return PredictedOut(change=_rounded(change), source=source)


def _finance(project: Project, row: Intervention, change: float | None) -> FinanceOut | None:
    if row.cost is None and row.yearly_saving is None and row.yearly_upkeep is None:
        return None
    yearly = (row.yearly_saving or 0) - (row.yearly_upkeep or 0)
    cools = change is not None and change < 0 and monitoring.VARIABLES[row.variable].unit == "°C"
    return FinanceOut(
        currency=ComparisonSettings.model_validate(project.comparison).currency,
        cost=row.cost, yearly_saving=row.yearly_saving, yearly_upkeep=row.yearly_upkeep,
        payback_years=round(row.cost / yearly, 1) if row.cost is not None and yearly > 0 else None,
        cost_per_degree=round(row.cost / -change) if row.cost is not None and change and cools else None,
    )  # fmt: skip


def _warnings(
    db: Session,
    row: Intervention,
    stations: list[InterventionDevice],
    environment: list[WeatherShift],
    start: datetime,
    end: datetime,
) -> list[str]:
    """What could look like the effect of the intervention, or hide it."""
    ids = [s.device_id for s in stations]
    corrected = db.scalars(
        select(readings.c.device_id)
        .where(
            readings.c.device_id.in_(ids), readings.c.variable == row.variable,
            readings.c.observed_at >= start, readings.c.observed_at < end,
        )
        .group_by(readings.c.device_id)
        .having(func.min(readings.c.correction) < func.max(readings.c.correction))
    ).all()  # fmt: skip
    edited = db.scalars(
        select(AuditLog.target_id).where(
            AuditLog.action == "device.changed", AuditLog.target_id.in_(ids),
            AuditLog.created_at >= start, AuditLog.created_at < end,
        )
    ).all()  # fmt: skip
    found = []
    indoors = stations[0].device.placement == Placement.INDOORS
    if indoors or row.variable not in verification.DRIFT:
        found.append(
            f"How far two untouched {'rooms' if indoors else 'places'} drift apart in "
            f"{monitoring.VARIABLES[row.variable].title} hasn't been looked up, so a small change "
            "here may be nothing but that."
        )
    for station in stations:
        device = station.device
        if device.id in corrected:
            found.append(
                f"{device.name}: its correction changed during the study, which looks like a real change."
            )
        if device.id in edited:
            found.append(
                f"{device.name}: its details were changed during the study. If it moved, don't rely on this."
            )
        if device.placement == Placement.INDOORS:
            continue
        away = verification.metres_apart(row.location["coordinates"], device.location["coordinates"])
        if away > FAR_M:
            found.append(
                f"{device.name} is {away / 1000:.1f} km from the intervention, so it may have other weather."
            )
        if not device.shielded and row.variable == "air_temperature":
            found.append(
                f"{device.name} has no shield, so sun or shade on the sensor looks like warmer or cooler air."
            )
    for weather in environment:
        warmer = weather.after - weather.before
        if weather.variable == "air_temperature" and abs(warmer) >= OTHER_WEATHER_C:
            found.append(
                f"The control was {abs(warmer):.1f} °C {'warmer' if warmer > 0 else 'cooler'} after than "
                "before. An intervention can work differently in other weather."
            )
    return found
