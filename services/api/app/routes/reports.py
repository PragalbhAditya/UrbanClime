"""Reports: a PDF and its data, about one project's site, designs and results."""

import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from app import jobs, storage
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.db import Db
from app.file_types import clean_filename
from app.models import Engine, Organization, SimulationJob
from app.rate_limit import limit
from app.reports import gather
from app.routes.designs import find_design
from app.routes.projects import require_active
from app.routes.simulations import JOB, check_room, facts, find_job, queue, repeat, stop
from app.schemas import ReportIn, ReportOut, ReportsOut

router = APIRouter(prefix="/projects/{project_id}/reports", tags=["reports"])


def _describe(job: SimulationJob) -> ReportOut:
    return ReportOut(**facts(job), title=job.settings["title"])


@router.get("")
def index(project_id: uuid.UUID, db: Db, user: CurrentUser) -> ReportsOut:
    require_project(db, user, project_id, Action.VIEW)
    mine = [SimulationJob.project_id == project_id, SimulationJob.engine == Engine.REPORT]
    rows = db.scalars(JOB.where(*mine).order_by(SimulationJob.created_at.desc()).limit(50)).all()
    total = db.scalar(select(func.count()).select_from(SimulationJob).where(*mine)) or 0
    working = jobs.engines()[Engine.REPORT]
    return ReportsOut(items=[_describe(job) for job in rows], total=total, working=working)


@router.post("", status_code=201)
def create(project_id: uuid.UUID, body: ReportIn, db: Db, user: CurrentUser) -> ReportOut:
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    limit(f"report:{user.id}", 30, 3600)
    if "comparison" in body.parts and len(body.design_ids) < 2:
        raise HTTPException(422, "Choose at least two designs to compare.")
    designs = [find_design(db, project_id, id) for id in body.design_ids]
    check_room(db, project, user.id, report=True)
    organization = db.get_one(Organization, project.organization_id).name
    given = gather(db, project, organization, user, body, designs)
    settings = {
        **body.model_dump(mode="json", exclude={"design_ids", "introduction"}),
        "designs": [{k: d[k] for k in ("id", "name", "revision")} for d in given["designs"]],
    }
    job = jobs.create_report(db, project, settings, user.id, given)
    record(db, user, "report.started", project.organization_id, project.id, name=body.title)
    return _describe(queue(db, job))


@router.get("/{job_id}")
def read(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> ReportOut:
    require_project(db, user, project_id, Action.VIEW)
    return _describe(find_job(db, project_id, job_id, Engine.REPORT))


@router.post("/{job_id}/cancel")
def cancel(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> ReportOut:
    require_project(db, user, project_id, Action.SIMULATE)
    return _describe(stop(db, find_job(db, project_id, job_id, Engine.REPORT)))


@router.post("/{job_id}/retry", status_code=201)
def retry(project_id: uuid.UUID, job_id: uuid.UUID, db: Db, user: CurrentUser) -> ReportOut:
    """The same report from the same input, to replace a failed one or to check that nothing differs."""
    project, _ = require_project(db, user, project_id, Action.SIMULATE)
    require_active(project)
    limit(f"report:{user.id}", 30, 3600)
    return _describe(repeat(db, project, find_job(db, project_id, job_id, Engine.REPORT), user))


@router.get("/{job_id}/download/{name}", status_code=307, response_class=RedirectResponse)
def download(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    name: Literal["report.pdf", "data.zip"],
    db: Db,
    user: CurrentUser,
) -> RedirectResponse:
    require_project(db, user, project_id, Action.VIEW)
    job = find_job(db, project_id, job_id, Engine.REPORT)
    found = next((o for o in job.outputs if o.name == name), None)
    if found is None:
        raise HTTPException(404, "This report isn't finished.")
    title = job.settings["title"].replace("/", "-").replace("\\", "-")
    shown = clean_filename(f"{title}{'' if name == 'report.pdf' else ', data'}.{name[-3:]}")
    link = storage.download_link(found.storage_key, shown)
    return RedirectResponse(link, 307, {"Cache-Control": "no-store"})
