import uuid
from collections import defaultdict
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app import jobs
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.comparison import (
    MEASURES,
    READ,
    USUAL_GOALS,
    ComparisonSettings,
    amounts,
    beaten_by,
    check,
    cost,
    lived_in,
    plot_shape,
)
from app.db import Db
from app.models import (
    ACTIVE,
    Design,
    DesignRevision,
    Engine,
    JobStatus,
    SimulationJob,
    Validation,
    WeatherDataset,
)
from app.rate_limit import limit
from app.routes.designs import find_design, in_metres, latest_revision, load_library
from app.routes.projects import require_active
from app.routes.simulations import start
from app.scene import Scene
from app.schemas import (
    ComparedDesignOut,
    ComparedRunOut,
    ComparedStudyOut,
    DesignsComparedOut,
    MeasureOut,
    RunsIn,
    RunState,
    SimulationIn,
    SimulationOut,
    StudyName,
)

router = APIRouter(prefix="/projects/{project_id}/comparison", tags=["comparison"])
MOST_DESIGNS = 6
MOST_ROOMS = 40  # in one daylight study

STUDIES: dict[StudyName, tuple[Engine, str]] = {
    "energy": (Engine.ENERGY, "Heat in rooms"),
    "daylight": (Engine.DAYLIGHT, "Daylight through a year"),
    "outdoor": (Engine.OUTDOOR, "Heat outdoors"),
    "solar": (Engine.SOLAR, "Sun and shadows"),
}
SETTINGS = {
    "weather_id": "weather",
    "hours": "hours rooms are used",
    "closed": "days closed",
    "hvac_hours": "hours of heating and cooling",
    "cooling_cop": "efficiency of cooling",
    "heating_cop": "efficiency of heating",
    "windows_ach": "opening of windows",
    "too_hot_c": "what counts as too hot",
    "terrain": "terrain",
    "ground_reflectance": "light reflected by the ground",
    "include_surroundings": "whether surroundings are included",
    "dates": "dates",
    "date": "date",
    "step_minutes": "time step",
    "cell_m": "spacing of points",
    "ground_margin_m": "ground around the plot",
    "other_ground": "ground where nothing is drawn",
    "plane_m": "height of the points",
    "quality": "quality",
    "reflectance": "light reflected by surfaces",
    "occupied_from": "start of the working day",
    "occupied_to": "end of the working day",
}


@router.get("")
def compare(
    project_id: uuid.UUID,
    db: Db,
    user: CurrentUser,
    design: Annotated[list[uuid.UUID], Query(min_length=1, max_length=MOST_DESIGNS)],
    goal: Annotated[list[str] | None, Query(max_length=10)] = None,
) -> DesignsComparedOut:
    project, _ = require_project(db, user, project_id, Action.VIEW)
    limit(f"compare-designs:{user.id}", 60, 60)
    if len(set(design)) != len(design):
        raise HTTPException(422, "Choose each design once.")
    can_be_goals = {m.key: m for m in MEASURES if m.better}
    if any(key not in can_be_goals for key in goal or []):
        raise HTTPException(422, "One of these goals isn't known, or more of it isn't always better.")
    found = [find_design(db, project_id, id) for id in design]
    revisions = [latest_revision(db, d.id) for d in found]
    scenes = [Scene.model_validate(r.scene) for r in revisions]
    settings = ComparisonSettings.model_validate(project.comparison)
    names = {c.id: c.name for c in load_library(db, project.organization_id).constructions}

    contents = [amounts(s, plot_shape(in_metres(db, project_id, s.origin).plot), names) for s in scenes]
    money = [cost(c, settings.prices) for c in contents]
    checks = [check(c, m, settings.limits) for c, m in zip(contents, money, strict=True)]

    values: list[dict[str, float | None]] = [
        {
            "floor_m2": c.floor_m2, "coverage_percent": c.coverage_percent, "green_percent": c.green_percent,
            "trees": c.trees, "build_cost": m.build, "upkeep_cost": m.upkeep,
        }
        for c, m in zip(contents, money, strict=True)
    ]  # fmt: skip
    studies = []
    for study in STUDIES:
        described, chosen = _study(db, project_id, study, found, revisions)
        studies.append(described)
        for n, job in enumerate(chosen):
            if job:
                values[n] |= READ[study](job.summary, set(lived_in(scenes[n])))
    if settings.electricity_price is not None:
        for row in values:
            used = row.get("electricity_kwh")
            row["running_cost"] = None if used is None else round(used * settings.electricity_price, 2)

    if goal is None:
        goal = [k for k in USUAL_GOALS if all(row.get(k) is not None for row in values)]
    within = [all(c.kept is not False for c in found) for found in checks]
    goals = [can_be_goals[k] for k in goal]
    beaten = beaten_by([[row.get(k) for k in goal] for row in values], goals, within)
    return DesignsComparedOut(
        designs=[
            ComparedDesignOut(
                id=d.id, name=d.name, revision=r.revision, amounts=c, cost=m, limits=k,
                beaten_by=None if b is None else [found[n].id for n in b],
            )
            for d, r, c, m, k, b in zip(found, revisions, contents, money, checks, beaten, strict=True)
        ],
        studies=studies,
        measures=[
            MeasureOut(
                key=m.key, label=m.label, unit=m.unit.replace("money", settings.currency), better=m.better,
                study=m.study, values=[row.get(m.key) for row in values],
            )
            for m in MEASURES
        ],
        goals=goal,
        settings=settings,
    )  # fmt: skip


def _study(
    db: Session,
    project_id: uuid.UUID,
    study: StudyName,
    designs: list[Design],
    revisions: list[DesignRevision],
) -> tuple[ComparedStudyOut, list[SimulationJob | None]]:
    """The runs of one study that can be compared: finished, for the design as it is now, and all under the
    same conditions. When there are several sets of conditions, the one that covers most designs counts."""
    engine, title = STUDIES[study]
    found = db.execute(
        select(SimulationJob, DesignRevision)
        .join(DesignRevision, SimulationJob.design_revision)
        .where(
            SimulationJob.project_id == project_id,
            SimulationJob.engine == engine,
            SimulationJob.status.in_([JobStatus.COMPLETED, *ACTIVE]),
            DesignRevision.design_id.in_([d.id for d in designs]),
        )
        .options(defer(SimulationJob.summary))
        .order_by(SimulationJob.created_at.desc(), SimulationJob.id)
    ).all()
    rows = [job for job, _ in found]
    made_from = {job.id: revision for job, revision in found}
    if engine == Engine.DAYLIGHT:
        rows = [j for j in rows if j.settings.get("mode") == "year"]
    current = {r.id: n for n, r in enumerate(revisions)}
    position = {d.id: n for n, d in enumerate(designs)}

    sets: dict[tuple[str, str], dict[int, SimulationJob]] = defaultdict(dict)
    for one in rows:  # the newest first
        if one.status == JobStatus.COMPLETED and one.design_revision_id in current and one.conditions_sha256:
            alike = sets[one.conditions_sha256, one.engine_version]
            alike.setdefault(current[one.design_revision_id], one)
    chosen = max(sets.values(), key=len, default={})  # of equals the first, which is the newest
    like = max(chosen.values(), key=lambda j: j.created_at, default=None)

    runs = []
    for n, (design, revision) in enumerate(zip(designs, revisions, strict=True)):
        mine = [j for j in rows if position[made_from[j.id].design_id] == n]
        done = [j for j in mine if j.status == JobStatus.COMPLETED]
        now = [j for j in done if j.design_revision_id == revision.id]
        job: SimulationJob | None = None
        state: RunState = "none"
        differs: list[str] = []
        if n in chosen:
            job, state = chosen[n], "used"
        elif any(j.status in ACTIVE for j in mine):
            job, state = next(j for j in mine if j.status in ACTIVE), "running"
        elif now:
            job, state = now[0], "other_conditions"
            differs = _differences(now[0], like)
        elif done:
            job, state = done[0], "older_version"
        runs.append(
            ComparedRunOut(
                design_id=design.id,
                state=state,
                job_id=job.id if job else None,
                revision=made_from[job.id].revision if job else None,
                finished_at=job.finished_at if job else None,
                differs=differs,
            )
        )
    described = ComparedStudyOut(
        study=study,
        title=title,
        runs=runs,
        like=like.id if like else None,
        again=like is not None and _conditions_now(db, project_id, like) != like.conditions_sha256,
        settings=like.settings if like else {},
        engine_name=like.engine_name if like else "",
        engine_version=like.engine_version if like else "",
        validation=like.validation if like else Validation.UNVALIDATED,
    )
    return described, [chosen.get(n) for n in range(len(designs))]


def _conditions_now(db: Session, project_id: uuid.UUID, like: SimulationJob) -> str:
    used = like.settings.get("weather_id")
    weather = db.get(WeatherDataset, uuid.UUID(used)) if used else None
    return jobs.conditions(db, project_id, like.engine, like.settings, weather)


def _differences(job: SimulationJob, like: SimulationJob | None) -> list[str]:
    if job.conditions_sha256 is None or like is None:
        return ["run before conditions were recorded"]
    mine, theirs = job.settings, like.settings
    found = [
        SETTINGS.get(key, key)
        for key in SETTINGS.keys() | mine.keys() | theirs.keys()
        if key != "room_ids" and mine.get(key) != theirs.get(key)
    ]
    if not found and job.conditions_sha256 != like.conditions_sha256:
        found.append("the plot or its surroundings")
    if job.engine_version != like.engine_version:
        found.append("version of the simulation program")
    return sorted(found)


@router.put("/settings")
def change_settings(
    project_id: uuid.UUID, body: ComparisonSettings, db: Db, user: CurrentUser
) -> ComparisonSettings:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    project.comparison = body.model_dump(mode="json", exclude_none=True)
    record(db, user, "comparison.settings_changed", project.organization_id, project.id)
    return body


@router.post("/runs", status_code=201)
def run_the_same(project_id: uuid.UUID, body: RunsIn, db: Db, user: CurrentUser) -> list[SimulationOut]:
    """The study of one design, again for others, with exactly the same settings."""
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    limit(f"compare:{user.id}", 30, 3600)
    like = db.get(SimulationJob, body.like)
    if like is None or like.project_id != project_id:
        raise HTTPException(404, "Simulation not found.")
    wanted = []
    for id in body.design_ids:
        design = find_design(db, project_id, id)
        settings: dict[str, Any] = {**like.settings, "engine": like.engine.value}
        if like.engine == Engine.DAYLIGHT:
            scene = Scene.model_validate(latest_revision(db, design.id).scene)
            settings["room_ids"] = _rooms_like(scene, like.settings["room_ids"], design.name)
        wanted.append(SimulationIn.model_validate({"design_id": id, "settings": settings}))
    return [start(db, user, project, each) for each in wanted]


def _rooms_like(scene: Scene, wanted: list[str], name: str) -> list[str]:
    """The same rooms, when the design has any of them. Otherwise all the rooms people spend time in."""
    there = {r.id for b in scene.buildings for s in b.storeys for r in s.rooms}
    rooms = [id for id in wanted if id in there] or lived_in(scene)
    if not rooms:
        raise HTTPException(409, f"{name} has no rooms to study yet.")
    return rooms[:MOST_ROOMS]
