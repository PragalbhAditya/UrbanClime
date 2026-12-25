import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advice import Case, Suggestion, suggest
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.comparison import ComparisonSettings, amounts, cost, plot_shape
from app.db import Db
from app.models import Design, DesignRevision, JobStatus, Project, SimulationJob, User
from app.rate_limit import limit
from app.routes.designs import add, check_scene, find_design, in_metres, latest_revision, load_library
from app.routes.projects import require_active
from app.scene import Scene
from app.schemas import DesignDetailOut, SuggestionOut, SuggestionsOut

router = APIRouter(prefix="/projects/{project_id}/designs/{design_id}/suggestions", tags=["suggestions"])


def _case(db: Session, project: Project, design: Design, user: User) -> tuple[Case, DesignRevision]:
    limit(f"suggest:{user.id}", 60, 60)  # it can take a second for a very large design
    revision = latest_revision(db, design.id)
    scene = Scene.model_validate(revision.scene)
    known = load_library(db, project.organization_id)
    results = {}
    finished = select(SimulationJob).where(
        SimulationJob.design_revision_id == revision.id, SimulationJob.status == JobStatus.COMPLETED
    )
    for job in db.scalars(finished.order_by(SimulationJob.created_at)):  # so the newest stays
        if job.settings.get("mode") != "moment":
            results[job.engine.value] = job.summary
    case = Case(
        scene=scene,
        plot=plot_shape(in_metres(db, project.id, scene.origin).plot),
        constructions={c.id: c for c in known.constructions},
        materials={m.id: m for m in known.materials},
        surfaces=known.surfaces,
        results=results,
    )
    return case, revision


@router.get("")
def read(project_id: uuid.UUID, design_id: uuid.UUID, db: Db, user: CurrentUser) -> SuggestionsOut:
    project, _ = require_project(db, user, project_id, Action.VIEW)
    case, revision = _case(db, project, find_design(db, project_id, design_id), user)
    prices = ComparisonSettings.model_validate(project.comparison).prices
    names = {c.id: c.name for c in case.constructions.values()}

    def build_cost(scene: Scene) -> float | None:
        return cost(amounts(scene, case.plot, names), prices).build

    now = build_cost(case.scene)

    def describe(one: Suggestion) -> SuggestionOut:
        after = build_cost(one.scene) if one.scene and now is not None else None
        return SuggestionOut(
            key=one.key,
            title=one.title,
            why=one.why,
            expect=one.expect,
            trade_off=one.trade_off,
            confidence=one.confidence,
            evidence=one.evidence,
            objects=one.objects,
            can_make=one.scene is not None,
            cost_change=None if after is None or now is None else round(after - now, 2),
        )

    return SuggestionsOut(revision=revision.revision, items=[describe(s) for s in suggest(case)])


@router.post("/{key}", status_code=201)
def make(project_id: uuid.UUID, design_id: uuid.UUID, key: str, db: Db, user: CurrentUser) -> DesignDetailOut:
    """A new design with the change made. The one it is about stays as it was."""
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    design = find_design(db, project_id, design_id)
    case, revision = _case(db, project, design, user)
    chosen = next((s for s in suggest(case) if s.key == key), None)
    if chosen is None:
        raise HTTPException(404, "This suggestion doesn't fit the design any more.")
    if chosen.scene is None:
        raise HTTPException(409, "This one has to be drawn by hand.")
    name = f"{design.name[: 158 - len(chosen.short)]}, {chosen.short}"
    scene = check_scene(db, project, chosen.scene)
    return add(db, user, project, name, scene, revision, note=f"Suggested: {chosen.title}")
