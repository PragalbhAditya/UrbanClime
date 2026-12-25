"""Putting simulations in the queue. The API never runs an engine and never imports one."""

import hashlib
import io
import json
import uuid
from typing import Any

from rq import Queue, Worker
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import storage
from app.config import settings as services
from app.models import DesignRevision, Engine, Project, SimulationJob, SimulationOutput, WeatherDataset
from app.rate_limit import redis
from app.routes.designs import in_metres, load_library
from app.routes.sites import current_site
from app.scene import Scene, used_constructions

TIME_LIMIT_S = {
    Engine.SOLAR: 900,
    Engine.DAYLIGHT: 3600,
    Engine.ENERGY: 1800,
    Engine.OUTDOOR: 900,
    Engine.CITY: 1200,
    Engine.REPORT: 300,
}


def freeze(
    db: Session,
    project: Project,
    revision: DesignRevision,
    settings: dict[str, Any],
    weather: WeatherDataset | None = None,
) -> dict[str, Any]:
    """Everything an engine may use, copied, so later edits to the design or library can't alter a result."""
    scene = Scene.model_validate(revision.scene)
    around = in_metres(db, project.id, scene.origin)
    known = load_library(db, project.organization_id)
    used = used_constructions(scene).keys()
    constructions = [c for c in known.constructions if c.id in used]
    wanted = {layer.material_id for c in constructions for layer in c.layers}
    wanted |= {o.material_id for o in scene.objects if o.shape != "tree"}
    nearby = around.features if settings.get("include_surroundings") else []
    return {
        "format": 1,
        "scene": scene.model_dump(mode="json"),
        "constructions": {str(c.id): c.model_dump(mode="json") for c in constructions},
        "materials": {str(m.id): m.model_dump(mode="json") for m in known.materials if m.id in wanted},
        "plot": around.plot["coordinates"] if around.plot else None,
        "neighbours": [f.model_dump(mode="json") for f in nearby],
        "time_zone": around.time_zone,
        # The file itself is never changed or deleted, so its checksum is enough.
        "weather": weather
        and {
            "id": str(weather.id),
            "name": weather.name,
            "source": weather.source,
            "key": weather.storage_key,
            "sha256": weather.sha256,
        },
        "parameters": settings,
    }


def conditions(
    db: Session,
    project_id: uuid.UUID,
    engine: Engine,
    settings: dict[str, Any],
    weather: WeatherDataset | None,
) -> str:
    """A checksum of everything but the design itself: results are only compared when theirs are equal.
    The version of the engine isn't in it, because only the worker knows that."""
    site = current_site(db, project_id)
    around = None
    if settings.get("include_surroundings"):
        around = db.scalar(
            text(
                "SELECT md5(string_agg(part, '' ORDER BY part)) FROM (SELECT md5(ROW(kind, "
                "ST_AsEWKT(geometry), height_m, width_m, elevation_m)::text) AS part "
                "FROM site_features WHERE project_id = :project) AS parts"
            ),
            {"project": project_id},
        )
    asked = {
        # Rooms belong to a design, and weather is known by its content.
        **{k: v for k, v in settings.items() if k not in ("room_ids", "weather_id")},
        "engine": engine.value,
        "weather": weather.sha256 if weather else None,
        "plot": site.boundary if site else None,
        "surroundings": around,
    }
    return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()


def create(
    db: Session,
    project: Project,
    revision: DesignRevision,
    engine: Engine,
    settings: dict[str, Any],
    user_id: uuid.UUID,
    weather: WeatherDataset | None = None,
) -> SimulationJob:
    given = freeze(db, project, revision, settings, weather)
    alike = conditions(db, project.id, engine, settings, weather)
    return _save(db, project, engine, settings, user_id, given, revision.id, alike)


def create_study(
    db: Session, project: Project, settings: dict[str, Any], user_id: uuid.UUID, time_zone: str
) -> SimulationJob:
    """A study of a city needs no design. Where its data comes from is frozen with it."""
    given = {
        "format": 1,
        "parameters": settings,
        "time_zone": time_zone,
        "sources": {
            "catalogue": services.landsat_catalogue_url,
            "token": services.landsat_token_url,
            "files": services.landsat_files_url,
            "land_cover": services.land_cover_url,
            "population": services.population_url,
            "user_agent": services.external_user_agent,
        },
    }
    return _save(db, project, Engine.CITY, settings, user_id, given)


def create_report(
    db: Session, project: Project, settings: dict[str, Any], user_id: uuid.UUID, given: dict[str, Any]
) -> SimulationJob:
    """`given` holds all there is to know, and names the result files to draw from, with their checksums."""
    return _save(db, project, Engine.REPORT, settings, user_id, given)


def _save(
    db: Session,
    project: Project,
    engine: Engine,
    settings: dict[str, Any],
    user_id: uuid.UUID,
    given: dict[str, Any],
    revision_id: uuid.UUID | None = None,
    conditions_sha256: str | None = None,
) -> SimulationJob:
    content = json.dumps(given, separators=(",", ":")).encode()
    job_id = uuid.uuid4()
    key = f"simulations/{job_id}/input.json"
    storage.put(key, io.BytesIO(content), len(content), "application/json")
    digest = hashlib.sha256(content).hexdigest()
    job = SimulationJob(
        id=job_id,
        project_id=project.id,
        design_revision_id=revision_id,
        engine=engine,
        settings=settings,
        input_key=key,
        input_sha256=digest,
        conditions_sha256=conditions_sha256,
        created_by=user_id,
    )
    job.outputs = [
        SimulationOutput(name="input.json", storage_key=key, size_bytes=len(content), sha256=digest)
    ]
    db.add(job)
    return job


def enqueue(job: SimulationJob) -> None:
    Queue(job.engine.value, connection=redis).enqueue(
        "worker.run.run",
        str(job.id),
        job_id=str(job.id),
        job_timeout=TIME_LIMIT_S[job.engine] + 120,  # the worker stops the engine itself, before this
        result_ttl=0,
        failure_ttl=24 * 3600,
    )


def engines() -> dict[Engine, bool]:
    """Which engines have a worker running now."""
    return {e: Worker.count(queue=Queue(e.value, connection=redis)) > 0 for e in Engine}
