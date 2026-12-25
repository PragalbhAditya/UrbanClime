"""Everything a report says, copied when it is asked for. The worker that writes it sees nothing else, so the
same input always gives the same report, whatever happens to the project later."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.geometry import measure
from app.models import (
    Design,
    DesignRevision,
    Project,
    SimulationJob,
    SiteFeature,
    User,
    WeatherDataset,
    utcnow,
)
from app.routes.comparison import compared
from app.routes.designs import in_metres, latest_revision, load_library
from app.routes.sites import current_site
from app.scene import Scene, used_constructions
from app.schemas import DesignsComparedOut, ReportIn

# The maps each study is drawn from. A name that isn't there is a map this run didn't make
MAPS = {
    "solar": ["surfaces.json"],
    "daylight": ["surfaces.json"],
    "outdoor": ["utci.json", "strong_heat_stress.json"],
}


def gather(
    db: Session, project: Project, organization: str, user: User, body: ReportIn, designs: list[Design]
) -> dict[str, Any]:
    revisions = [latest_revision(db, d.id) for d in designs]
    scenes = [Scene.model_validate(r.scene) for r in revisions]
    comparison = compared(db, project, designs)
    runs, files = _runs(db, comparison)
    wanted = {uuid.UUID(run["weather_id"]) for run in runs if run["weather_id"]}
    weather = db.scalars(select(WeatherDataset).where(WeatherDataset.id.in_(wanted)))
    around = in_metres(db, project.id, scenes[0].origin)
    return {
        "format": 1,
        "report": {
            **body.model_dump(mode="json", exclude={"design_ids"}),
            "made_at": utcnow().isoformat(timespec="seconds"),
            "made_by": user.name,
            "organization": organization,
        },
        "project": {"name": project.name, "type": project.type.value, "description": project.description},
        "time_zone": around.time_zone,
        "site": _site(db, project.id, around.plot, {f.id: f.geometry for f in around.features}),
        "designs": [_design(d, r, s) for d, r, s in zip(designs, revisions, scenes, strict=True)],
        **_library(db, project, scenes),
        "comparison": comparison.model_dump(mode="json"),
        "runs": runs,
        "files": files,
        "weather_years": [
            {
                "id": str(w.id),
                **{f: getattr(w, f) for f in ("name", "origin", "source", "licence", "notes", "summary")},
                **{f: getattr(w, f) for f in ("latitude", "longitude", "elevation_m", "sha256")},
            }
            for w in weather
        ],
    }


def _design(design: Design, revision: DesignRevision, scene: Scene) -> dict[str, Any]:
    return {
        "id": str(design.id),
        "name": design.name,
        "revision": revision.revision,
        "saved_at": revision.created_at.isoformat(timespec="seconds"),
        "saved_by": revision.author.name if revision.author else None,
        "scene": scene.model_dump(mode="json"),
    }


def _library(db: Session, project: Project, scenes: list[Scene]) -> dict[str, Any]:
    known = load_library(db, project.organization_id)
    used = {id for scene in scenes for id in used_constructions(scene)}
    constructions = [c for c in known.constructions if c.id in used]
    layers = {layer.material_id for c in constructions for layer in c.layers}
    layers |= {o.material_id for scene in scenes for o in scene.objects if o.shape != "tree"}
    return {
        "constructions": {str(c.id): c.model_dump(mode="json") for c in constructions},
        "materials": {str(m.id): m.model_dump(mode="json") for m in known.materials if m.id in layers},
    }


def _site(
    db: Session, project_id: uuid.UUID, plot: dict[str, Any] | None, shapes: dict[uuid.UUID, dict[str, Any]]
) -> dict[str, Any] | None:
    """The plot and what is around it. `shape` is in metres from the origin of the main design."""
    site = current_site(db, project_id)
    if site is None:
        return None
    rows = db.scalars(select(SiteFeature).where(SiteFeature.id.in_(shapes)).order_by(SiteFeature.id))
    fields = ("name", "height_m", "width_m", "elevation_m", "source", "licence", "resolution_m")
    return {
        "boundary": site.boundary,
        "plot": plot,
        "origin": site.origin.value,
        "revision": site.revision,
        "measurements": measure(db, site.boundary).model_dump(mode="json"),
        "features": [
            {
                **{f: getattr(row, f) for f in fields},
                "kind": row.kind.value,
                "origin": row.origin.value,
                "height_source": row.height_source and row.height_source.value,
                "acquired_at": row.acquired_at.isoformat(timespec="seconds"),
                "edited": row.edited_at is not None,
                "shape": shapes[row.id],
            }
            for row in rows
        ],
    }


def _runs(
    db: Session, comparison: DesignsComparedOut
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    """The finished results of each design as it is now. Those made under other conditions are marked, so
    that they're described but never set against the rest."""
    chosen = [
        (n, study.study, run.state == "used", run.job_id)
        for study in comparison.studies
        for n, run in enumerate(study.runs)
        if run.state in ("used", "other_conditions")
    ]
    ids = [id for _, _, _, id in chosen]
    query = (
        select(SimulationJob).where(SimulationJob.id.in_(ids)).options(selectinload(SimulationJob.outputs))
    )
    found = {job.id: job for job in db.scalars(query)}
    runs, files = [], {}
    for design, study, alike, id in chosen:
        job = found[id]  # type: ignore[index]
        maps = {}
        for output in job.outputs:
            if output.name in MAPS.get(study, []):
                name = maps[output.name] = f"{study}-{design}-{output.name}"
                files[name] = {"key": output.storage_key, "sha256": output.sha256}
        runs.append(
            {
                "design": design,
                "study": study,
                "compared": alike,
                "id": str(job.id),
                "engine_name": job.engine_name,
                "engine_version": job.engine_version,
                "validation": job.validation.value,
                "settings": job.settings,
                "assumptions": job.assumptions,
                "warnings": job.warnings,
                "summary": job.summary,
                "input_sha256": job.input_sha256,
                "finished_at": job.finished_at and job.finished_at.isoformat(timespec="seconds"),
                "weather_id": job.settings.get("weather_id"),
                "outputs": [{"name": o.name, "sha256": o.sha256} for o in job.outputs],
                "maps": maps,
            }
        )
    return runs, files
