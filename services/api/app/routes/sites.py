import math
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from app import external
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.config import settings
from app.db import Db
from app.geometry import MAX_AREA_M2, MIN_AREA_M2, Measurements, measure, problem, rectangle
from app.models import FeatureKind, FeatureOrigin, HeightSource, Project, Site, SiteFeature, utcnow
from app.rate_limit import limit, one_at_a_time
from app.routes.projects import require_active
from app.schemas import (
    BoundaryIn,
    FeatureIn,
    FeatureOut,
    FeaturePatch,
    ImportIn,
    ImportOut,
    MapConfigOut,
    Page,
    PlaceOut,
    RectangleIn,
    RectangleOut,
    SiteIn,
    SiteOut,
    SiteRevisionOut,
)

router = APIRouter(tags=["plots and surroundings"])

LINES = {FeatureKind.ROAD, FeatureKind.FOOTPATH}
POINTS = {FeatureKind.TREE, FeatureKind.ELEVATION}
AREAS = {FeatureKind.BUILDING, FeatureKind.ADJACENT_PLOT, FeatureKind.VEGETATION}


def checked(db: Session, body: BoundaryIn) -> tuple[dict[str, Any], Measurements]:
    boundary = body.boundary.model_dump()
    longitudes = [point[0] for point in boundary["coordinates"][0]]
    if max(longitudes) - min(longitudes) > 180:
        raise HTTPException(422, "Plots that cross the 180° meridian aren't supported.")
    if reason := problem(db, boundary):
        raise HTTPException(422, reason)
    measurements = measure(db, boundary)
    if measurements.area_m2 < MIN_AREA_M2:
        raise HTTPException(422, "This plot is smaller than one square metre.")
    if measurements.area_m2 > MAX_AREA_M2:
        raise HTTPException(422, "This plot is larger than 100 square kilometres.")
    return boundary, measurements


def current_site(db: Session, project_id: uuid.UUID) -> Site | None:
    return db.scalar(
        select(Site)
        .where(Site.project_id == project_id)
        .options(joinedload(Site.author))
        .order_by(Site.revision.desc())
        .limit(1)
    )


def describe(site: Site, measurements: Measurements) -> SiteOut:
    return SiteOut(
        revision=site.revision,
        boundary=site.boundary,
        origin=site.origin,
        saved_by=site.author.name if site.author else None,
        created_at=site.created_at,
        measurements=measurements,
    )


# Tools that don't belong to a project


@router.get("/geo/config")
def map_config(user: CurrentUser) -> MapConfigOut:
    return MapConfigOut(
        imagery_tiles_url=settings.imagery_tiles_url or None, imagery_attribution=settings.imagery_attribution
    )


@router.get("/geo/search")
def search(
    q: Annotated[str, Query(min_length=2, max_length=200, pattern=r"\S.*\S")], db: Db, user: CurrentUser
) -> Page[PlaceOut]:
    limit(f"geo-search:{user.id}", 30, 60)
    db.commit()  # nothing to save: this frees the connection while we wait
    try:
        places = external.search_places(" ".join(q.split()).lower())
    except external.SourceUnavailable as error:
        raise HTTPException(502, str(error)) from error
    return Page(items=[PlaceOut(**p) for p in places], total=len(places))


@router.post("/geo/measure")
def measure_boundary(body: BoundaryIn, db: Db, user: CurrentUser) -> Measurements:
    return checked(db, body)[1]


@router.post("/geo/rectangle")
def make_rectangle(body: RectangleIn, db: Db, user: CurrentUser) -> RectangleOut:
    boundary = rectangle(db, body.longitude, body.latitude, body.width_m, body.depth_m, body.bearing_deg)
    return RectangleOut(boundary=boundary, measurements=measure(db, boundary))


# The plot


@router.get("/projects/{project_id}/site")
def read(project_id: uuid.UUID, db: Db, user: CurrentUser) -> SiteOut | None:
    require_project(db, user, project_id, Action.VIEW)
    site = current_site(db, project_id)
    return describe(site, measure(db, site.boundary)) if site else None


@router.put("/projects/{project_id}/site")
def save(project_id: uuid.UUID, body: SiteIn, db: Db, user: CurrentUser) -> SiteOut:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    boundary, measurements = checked(db, body)
    latest = db.scalar(select(func.max(Site.revision)).where(Site.project_id == project_id)) or 0
    if latest != body.base_revision:
        raise HTTPException(409, "Someone else saved this plot after you opened it. Reload to see theirs.")
    site = Site(
        project_id=project_id, revision=latest + 1, boundary=boundary, origin=body.origin, created_by=user.id
    )
    db.add(site)
    record(db, user, "project.plot_saved", project.organization_id, project.id, name=project.name)
    project.updated_at = utcnow()
    db.flush()  # two people saving at once: the unique revision number turns the second into a 409
    db.refresh(site)
    return describe(site, measurements)


@router.get("/projects/{project_id}/site/revisions")
def revisions(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[SiteRevisionOut]:
    require_project(db, user, project_id, Action.VIEW)
    rows = db.scalars(
        select(Site)
        .where(Site.project_id == project_id)
        .options(joinedload(Site.author))
        .order_by(Site.revision.desc())
        .limit(100)
    ).all()
    items = [
        SiteRevisionOut(
            revision=s.revision,
            boundary=s.boundary,
            origin=s.origin,
            saved_by=s.author.name if s.author else None,
            created_at=s.created_at,
        )
        for s in rows
    ]
    return Page(items=items, total=len(items))


# What surrounds it


def _editable(db: Session, user: CurrentUser, project_id: uuid.UUID) -> Project:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    return project


def _feature(db: Session, project_id: uuid.UUID, feature_id: uuid.UUID) -> SiteFeature:
    feature = db.scalar(
        select(SiteFeature).where(SiteFeature.id == feature_id, SiteFeature.project_id == project_id)
    )
    if feature is None:
        raise HTTPException(404, "This isn't on the map any more.")
    return feature


@router.get("/projects/{project_id}/site/features")
def features(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[FeatureOut]:
    require_project(db, user, project_id, Action.VIEW)
    rows = db.scalars(
        select(SiteFeature)
        .where(SiteFeature.project_id == project_id)
        .order_by(SiteFeature.created_at, SiteFeature.id)
    ).all()
    return Page(items=[FeatureOut.model_validate(f) for f in rows], total=len(rows))


@router.post("/projects/{project_id}/site/features", status_code=201)
def add_feature(project_id: uuid.UUID, body: FeatureIn, db: Db, user: CurrentUser) -> FeatureOut:
    project = _editable(db, user, project_id)
    shape = body.geometry.type
    needed = "LineString" if body.kind in LINES else "Point" if body.kind in POINTS else None
    if (needed and shape != needed) or (body.kind in AREAS and shape != "Polygon"):
        raise HTTPException(422, "That shape doesn't suit this kind of object.")
    geometry = body.geometry.model_dump()
    if reason := problem(db, geometry):
        raise HTTPException(422, reason)
    feature = SiteFeature(
        project_id=project_id,
        **body.model_dump(exclude={"geometry"}),
        geometry=geometry,
        height_source=HeightSource.USER if body.height_m else None,
        origin=FeatureOrigin.USER,
        source=f"Added by {user.name}",
    )
    db.add(feature)
    record(db, user, "project.surroundings_changed", project.organization_id, project.id, name=project.name)
    db.flush()
    db.refresh(feature)
    return FeatureOut.model_validate(feature)


@router.patch("/projects/{project_id}/site/features/{feature_id}")
def edit_feature(
    project_id: uuid.UUID, feature_id: uuid.UUID, body: FeaturePatch, db: Db, user: CurrentUser
) -> FeatureOut:
    project = _editable(db, user, project_id)
    feature = _feature(db, project_id, feature_id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = changes["name"] or ""
    if "height_m" in changes:
        changes["height_source"] = HeightSource.USER if changes["height_m"] else None
    for field, value in changes.items():
        setattr(feature, field, value)
    feature.edited_at = utcnow()
    record(db, user, "project.surroundings_changed", project.organization_id, project.id, name=project.name)
    db.flush()
    return FeatureOut.model_validate(feature)


@router.delete("/projects/{project_id}/site/features/{feature_id}", status_code=204)
def remove_feature(project_id: uuid.UUID, feature_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    project = _editable(db, user, project_id)
    db.delete(_feature(db, project_id, feature_id))
    record(db, user, "project.surroundings_changed", project.organization_id, project.id, name=project.name)


def _box_around(boundary: dict[str, Any], radius_m: int) -> tuple[float, float, float, float]:
    """West, south, east, north. Rounded outwards to about 100 m, so it doesn't give away the exact plot."""
    outline = boundary["coordinates"][0]
    longitudes, latitudes = [p[0] for p in outline], [p[1] for p in outline]
    up = radius_m / 110_574
    across = radius_m / (111_320 * max(math.cos(math.radians(max(map(abs, latitudes)))), 0.01))
    west, south = (math.floor(n * 1000) / 1000 for n in (min(longitudes) - across, min(latitudes) - up))
    east, north = (math.ceil(n * 1000) / 1000 for n in (max(longitudes) + across, max(latitudes) + up))
    return west, south, east, north


@router.post("/projects/{project_id}/site/features/import")
def import_features(project_id: uuid.UUID, body: ImportIn, db: Db, user: CurrentUser) -> ImportOut:
    """Bring in OpenStreetMap features and ground heights. Anything a person added or corrected is kept."""
    _editable(db, user, project_id)
    site = current_site(db, project_id)
    if site is None:
        raise HTTPException(409, "Save the plot first, so we know where to look.")
    limit(f"surroundings:{user.id}", 20, 3600)
    outline = site.boundary["coordinates"][0]
    corners = outline[:-1][:: max(1, math.ceil((len(outline) - 1) / 50))]
    points = [*corners, measure(db, site.boundary).center]
    box, revision = _box_around(site.boundary, body.radius_m), site.revision

    busy = "You're already bringing in surroundings. Wait for that to finish."
    with one_at_a_time(f"surroundings:{user.id}", 120, busy):
        db.commit()  # frees the connection while we wait
        problems: list[str] = []
        try:
            found, skipped = external.surroundings(*box)
        except external.SourceUnavailable as error:
            raise HTTPException(502, str(error)) from error
        try:
            heights = external.elevations(points)
        except external.SourceUnavailable as error:
            problems.append(str(error))
            points, heights = [], []

        # Minutes may have passed: check access and the plot again before changing anything.
        project = _editable(db, user, project_id)
        latest = current_site(db, project_id)
        if latest is None or latest.revision != revision:
            raise HTTPException(409, "The plot changed while we were looking. Try again.")
        _replace_imported(db, project_id, found, list(zip(points, heights, strict=True)))
        record(
            db, user, "project.surroundings_changed", project.organization_id, project.id, name=project.name
        )
        db.commit()  # before the way is clear for another import
    return ImportOut(added=len(found), elevations=len(heights), skipped=skipped, problems=problems)


def _replace_imported(
    db: Session, project_id: uuid.UUID, found: list[dict[str, Any]], ground: list[tuple[list[float], float]]
) -> None:
    now = utcnow()
    replaced = [FeatureOrigin.OPENSTREETMAP, *([FeatureOrigin.TERRAIN_TILES] if ground else [])]
    db.execute(
        delete(SiteFeature).where(
            SiteFeature.project_id == project_id,
            SiteFeature.origin.in_(replaced),
            SiteFeature.edited_at.is_(None),
        )
    )
    imported: list[dict[str, Any]] = [
        {
            **feature,
            "project_id": project_id,
            "origin": FeatureOrigin.OPENSTREETMAP,
            "source": external.OSM_SOURCE,
            "licence": external.OSM_LICENCE,
            "acquired_at": now,
        }
        for feature in found
    ]
    heights: list[dict[str, Any]] = [
        {
            "project_id": project_id,
            "kind": FeatureKind.ELEVATION,
            "geometry": {"type": "Point", "coordinates": point},
            "elevation_m": height,
            "external_id": f"terrain/{number}",
            "origin": FeatureOrigin.TERRAIN_TILES,
            "source": external.TERRAIN_SOURCE,
            "licence": external.TERRAIN_LICENCE,
            "resolution_m": external.TERRAIN_RESOLUTION_M,
            "acquired_at": now,
        }
        for number, (point, height) in enumerate(ground)
    ]
    for batch in (imported, heights):
        if batch:
            db.execute(insert(SiteFeature).on_conflict_do_nothing(), batch)
