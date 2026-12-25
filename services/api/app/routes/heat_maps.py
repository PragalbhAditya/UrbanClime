"""City heat studies: satellite images of an area, not a simulation of a design."""

import uuid

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from tzfpy import get_tz

from app import jobs
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.db import Db
from app.models import Engine, SimulationJob
from app.rate_limit import limit
from app.routes.projects import require_active
from app.routes.simulations import JOB, OutputName, check_room, facts, find_job, queue, repeat, send, stop
from app.schemas import HeatMapIn, HeatMapOut, HeatMapsOut

router = APIRouter(prefix="/projects/{project_id}/heat-maps", tags=["city heat"])
MOST_AN_HOUR = 20  # for each person: every study reads a few hundred parts of files from free services


def _describe(job: SimulationJob) -> HeatMapOut:
    return HeatMapOut(**facts(job), name=job.settings["name"])


@router.get("")
def index(project_id: uuid.UUID, db: Db, user: CurrentUser) -> HeatMapsOut:
    require_project(db, user, project_id, Action.VIEW)
    mine = [SimulationJob.project_id == project_id, SimulationJob.engine == Engine.CITY]
    rows = db.scalars(JOB.where(*mine).order_by(SimulationJob.created_at.desc()).limit(50)).all()
    total = db.scalar(select(func.count()).select_from(SimulationJob).where(*mine)) or 0
    working = jobs.engines()[Engine.CITY]
    return HeatMapsOut(items=[_describe(job) for job in rows], total=total, working=working)


@router.post("", status_code=201)
def create(project_id: uuid.UUID, body: HeatMapIn, db: Db, user: CurrentUser) -> HeatMapOut:
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    limit(f"heat-map:{user.id}", MOST_AN_HOUR, 3600)
    check_room(db, project, user.id)
    west, south, east, north = body.box
    zone = get_tz((west + east) / 2, (south + north) / 2) or "UTC"
    job = jobs.create_study(db, project, body.model_dump(mode="json"), user.id, zone)
    record(db, user, "heat_map.started", project.organization_id, project.id, name=body.name)
    return _describe(queue(db, job))


@router.get("/{job_id}")
def read(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> HeatMapOut:
    require_project(db, user, project_id, Action.VIEW)
    return _describe(find_job(db, project_id, job_id, of_city=True))


@router.post("/{job_id}/cancel")
def cancel(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> HeatMapOut:
    require_project(db, user, project_id, Action.SIMULATE)
    return _describe(stop(db, find_job(db, project_id, job_id, of_city=True)))


@router.post("/{job_id}/retry", status_code=201)
def retry(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> HeatMapOut:
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    limit(f"heat-map:{user.id}", MOST_AN_HOUR, 3600)
    return _describe(repeat(db, project, find_job(db, project_id, job_id, of_city=True), user))


@router.get("/{job_id}/outputs/{name}", response_class=StreamingResponse)
def output(
    project_id: uuid.UUID, job_id: uuid.UUID, name: OutputName, db: Db, user: CurrentUser
) -> StreamingResponse:
    require_project(db, user, project_id, Action.VIEW)
    return send(find_job(db, project_id, job_id, of_city=True), name)
