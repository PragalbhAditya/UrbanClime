import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app import billing, jobs, storage
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.db import Db
from app.models import (
    ACTIVE,
    Design,
    DesignRevision,
    Engine,
    JobStatus,
    Organization,
    Project,
    SimulationJob,
    SimulationOutput,
    User,
    utcnow,
)
from app.rate_limit import limit
from app.routes.designs import find_design, latest_revision
from app.routes.projects import require_active
from app.routes.weather import find_weather
from app.schemas import JobOut, OutputOut, SimulationIn, SimulationOut, SimulationsOut

router = APIRouter(prefix="/projects/{project_id}/simulations", tags=["simulations"])
log = logging.getLogger("urbanclime.simulations")
MAX_ACTIVE = 10  # waiting or running, per organization
# These jobs have no design. They live at their own address and are never found at another.
ELSEWHERE = {Engine.CITY: "Study", Engine.REPORT: "Report"}
TYPES = {
    "json": "application/json",
    "geojson": "application/geo+json",
    "png": "image/png",
    "jpg": "image/jpeg",
    "csv": "text/csv; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}
SHOWN = ("json", "png", "jpg")  # the app reads these itself. Others are for saving

JOB = select(SimulationJob).options(
    joinedload(SimulationJob.design_revision),
    joinedload(SimulationJob.author),
    selectinload(SimulationJob.outputs),
)


def facts(job: SimulationJob) -> dict[str, Any]:
    """What every kind of job has to show."""
    return {
        **{f: getattr(job, f) for f in JobOut.model_fields if f in SimulationJob.__table__.columns},
        "asked_by": job.author.name if job.author else None,
        "outputs": [OutputOut(name=o.name, size_bytes=o.size_bytes, sha256=o.sha256) for o in job.outputs],
    }


def _describe(db: Session, found: list[SimulationJob]) -> list[SimulationOut]:
    revisions = {job.id: job.design_revision for job in found if job.design_revision}
    ids = {revision.design_id for revision in revisions.values()}
    names = {id: name for id, name in db.execute(select(Design.id, Design.name).where(Design.id.in_(ids)))}
    return [
        SimulationOut(
            **facts(job),
            design_id=revisions[job.id].design_id,
            design_name=names[revisions[job.id].design_id],
            design_revision=revisions[job.id].revision,
        )
        for job in found
    ]


def find_job(
    db: Session, project_id: uuid.UUID, job_id: uuid.UUID, kind: Engine | None = None
) -> SimulationJob:
    """`kind` is for the jobs that aren't simulations of a design."""
    job = db.scalar(JOB.where(SimulationJob.id == job_id, SimulationJob.project_id == project_id))
    if job is None or (job.engine if job.engine in ELSEWHERE else None) != kind:
        raise HTTPException(404, f"{ELSEWHERE.get(kind, 'Simulation')} not found.")  # type: ignore[arg-type]
    return job


def check_room(db: Session, project: Project, user_id: uuid.UUID, *, report: bool = False) -> None:
    limit(f"simulate:{user_id}", 60, 3600)
    # Others in this organization wait here until our job is saved, so two can't both take the last place.
    mine = select(Organization.id).where(Organization.id == project.organization_id)
    db.execute(mine.with_for_update(key_share=True))
    active = db.scalar(
        select(func.count())
        .select_from(SimulationJob)
        .join(Project)
        .where(Project.organization_id == project.organization_id, SimulationJob.status.in_(ACTIVE))
    )
    if (active or 0) >= MAX_ACTIVE:
        raise HTTPException(429, f"{MAX_ACTIVE} simulations are already waiting or running. Let one finish.")
    if not report:  # reports only write down what was calculated
        billing.check(db, project.organization_id, "runs")


def queue(db: Session, job: SimulationJob) -> SimulationJob:
    """The row is saved first, so a worker can never pick up a job that isn't there."""
    db.commit()
    try:
        jobs.enqueue(job)
    except (RedisError, OSError) as problem:
        log.exception("could not queue %s", job.id)
        job.status, job.error, job.finished_at = JobStatus.FAILED, "It could not be queued.", utcnow()
        db.commit()
        raise HTTPException(503, "The simulation queue isn't reachable. Try again in a minute.") from problem
    return find_job(db, job.project_id, job.id, job.engine if job.engine in ELSEWHERE else None)


def stop(db: Session, job: SimulationJob) -> SimulationJob:
    stopped = db.execute(
        update(SimulationJob)
        .where(SimulationJob.id == job.id, SimulationJob.status.in_(ACTIVE))
        .values(status=JobStatus.CANCELLED, finished_at=utcnow())
        .returning(SimulationJob.id)
    ).one_or_none()
    if stopped is None:
        raise HTTPException(409, "This has already finished.")
    db.refresh(job)
    return job


def repeat(db: Session, project: Project, old: SimulationJob, user: User) -> SimulationJob:
    """A new job with exactly the same input. The old one stays as it was."""
    if old.status in ACTIVE:
        raise HTTPException(409, "This hasn't finished yet.")
    check_room(db, project, user.id, report=old.engine == Engine.REPORT)
    job = SimulationJob(
        project_id=old.project_id,
        design_revision_id=old.design_revision_id,
        engine=old.engine,
        settings=old.settings,
        input_key=old.input_key,
        input_sha256=old.input_sha256,
        conditions_sha256=old.conditions_sha256,
        retry_of=old.id,
        created_by=user.id,
        outputs=[
            SimulationOutput(name=o.name, storage_key=o.storage_key, size_bytes=o.size_bytes, sha256=o.sha256)
            for o in old.outputs
            if o.name == "input.json"
        ],
    )
    db.add(job)
    db.flush()
    return queue(db, job)


def send(job: SimulationJob, name: str) -> StreamingResponse:
    found = next((o for o in job.outputs if o.name == name), None)
    if found is None:
        raise HTTPException(404, "There is no such file.")
    ending = name.rsplit(".", 1)[-1]
    headers = {"Cache-Control": "private, max-age=86400", "Content-Length": str(found.size_bytes)}
    if ending not in SHOWN:
        headers["Content-Disposition"] = f'attachment; filename="{name}"'
    kind = TYPES.get(ending, "application/octet-stream")
    return StreamingResponse(storage.get(found.storage_key).iter_chunks(), media_type=kind, headers=headers)


@router.get("")
def index(
    project_id: uuid.UUID, db: Db, user: CurrentUser, design_id: uuid.UUID | None = None
) -> SimulationsOut:
    require_project(db, user, project_id, Action.VIEW)
    mine = [SimulationJob.project_id == project_id, SimulationJob.engine.not_in(ELSEWHERE)]
    if design_id:
        revisions = select(DesignRevision.id).where(DesignRevision.design_id == design_id)
        mine.append(SimulationJob.design_revision_id.in_(revisions))
    rows = db.scalars(JOB.where(*mine).order_by(SimulationJob.created_at.desc()).limit(100)).all()
    total = db.scalar(select(func.count()).select_from(SimulationJob).where(*mine)) or 0
    return SimulationsOut(items=_describe(db, list(rows)), total=total, engines=jobs.engines())


@router.post("", status_code=201)
def create(project_id: uuid.UUID, body: SimulationIn, db: Db, user: CurrentUser) -> SimulationOut:
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    return start(db, user, project, body)


def start(db: Session, user: User, project: Project, body: SimulationIn) -> SimulationOut:
    project_id = project.id
    design = find_design(db, project_id, body.design_id)
    check_room(db, project, user.id)
    settings = body.settings.model_dump(mode="json", exclude={"engine"})
    revision = latest_revision(db, design.id)
    wanted = settings.get("weather_id")
    weather = find_weather(db, project_id, wanted) if wanted else None
    job = jobs.create(db, project, revision, Engine(body.settings.engine), settings, user.id, weather)
    record(db, user, "simulation.started", project.organization_id, project.id, name=design.name)
    return _describe(db, [queue(db, job)])[0]


@router.get("/{job_id}")
def read(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> SimulationOut:
    require_project(db, user, project_id, Action.VIEW)
    return _describe(db, [find_job(db, project_id, job_id)])[0]


@router.post("/{job_id}/cancel")
def cancel(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> SimulationOut:
    require_project(db, user, project_id, Action.SIMULATE)
    return _describe(db, [stop(db, find_job(db, project_id, job_id))])[0]


@router.post("/{job_id}/retry", status_code=201)
def retry(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> SimulationOut:
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    return _describe(db, [repeat(db, project, find_job(db, project_id, job_id), user)])[0]


OutputName = Annotated[str, Path(pattern=r"^[\w.-]{1,100}$")]


@router.get("/{job_id}/outputs/{name}", response_class=StreamingResponse)
def output(
    project_id: uuid.UUID, job_id: uuid.UUID, name: OutputName, db: Db, user: CurrentUser
) -> StreamingResponse:
    require_project(db, user, project_id, Action.VIEW)
    return send(find_job(db, project_id, job_id), name)
