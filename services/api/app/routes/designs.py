import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.orm import Session, joinedload
from tzfpy import get_tz

from app import library
from app.audit import record
from app.auth.permissions import Action, require_membership, require_project
from app.auth.sessions import CurrentUser
from app.db import Db
from app.models import Construction, Design, DesignRevision, Material, Project, SiteFeature, User, utcnow
from app.rate_limit import limit
from app.routes.projects import require_active
from app.routes.sites import current_site
from app.scene import Origin, Scene, Tree, problems, used_constructions
from app.schemas import (
    ConstructionIn,
    DesignDetailOut,
    DesignIn,
    DesignOut,
    DesignPatch,
    LibraryOut,
    MaterialIn,
    NearbyOut,
    Page,
    RevisionOut,
    SceneIn,
    SurroundingsOut,
)

router = APIRouter(tags=["designs"])

MAX_SCENE_BYTES = 5 * 1024 * 1024
MAX_DESIGNS = 200


def load_library(db: Session, organization_id: uuid.UUID) -> LibraryOut:
    own_materials = db.scalars(select(Material).where(Material.organization_id == organization_id))
    own_constructions = db.scalars(
        select(Construction).where(Construction.organization_id == organization_id)
    )
    return LibraryOut(
        materials=[
            *library.MATERIALS,
            *(
                library.Material.model_validate({**vars(m), "built_in": False}, extra="ignore")
                for m in own_materials
            ),
        ],
        constructions=[
            *library.CONSTRUCTIONS,
            *(
                library.Construction.model_validate({**vars(c), "built_in": False}, extra="ignore")
                for c in own_constructions
            ),
        ],
        defaults=library.DEFAULTS,
        surfaces=library.SURFACES,
        hours=library.HOURS,
    )


def check_scene(db: Session, project: Project, scene: Scene) -> dict[str, Any]:
    """The scene as it will be stored, or a refusal that says which part is wrong."""
    data = scene.model_dump(mode="json")
    if len(json.dumps(data)) > MAX_SCENE_BYTES:
        raise HTTPException(413, "This design is too large to save. Split it into several designs.")
    found = problems(scene)
    known = load_library(db, project.organization_id)
    kinds = {c.id: c.kind for c in known.constructions}
    materials = {m.id for m in known.materials}
    if any(thing.material_id not in materials for thing in scene.objects if not isinstance(thing, Tree)):
        raise HTTPException(422, "A material in this design isn't in your library.")
    needs = {"wall": {"opaque"}, "floor": {"opaque"}, "roof": {"opaque"}, "window": {"glazing"}}
    for construction_id, roles in used_constructions(scene).items():
        kind = kinds.get(construction_id)
        if kind is None or any(kind not in needs.get(role, {"opaque", "glazing"}) for role in roles):
            raise HTTPException(422, "A construction in this design isn't in your library or doesn't fit.")
    if found:
        more = f" There are {len(found) - 1} more problems." if len(found) > 1 else ""
        raise HTTPException(422, found[0].message + more)
    return data


def find_design(db: Session, project_id: uuid.UUID, design_id: uuid.UUID) -> Design:
    design = db.scalar(select(Design).where(Design.id == design_id, Design.project_id == project_id))
    if design is None:
        raise HTTPException(404, "Design not found.")
    return design


def latest_revision(db: Session, design_id: uuid.UUID) -> DesignRevision:
    return db.scalars(
        select(DesignRevision)
        .where(DesignRevision.design_id == design_id)
        .options(joinedload(DesignRevision.author))
        .order_by(DesignRevision.revision.desc())
        .limit(1)
    ).one()


def _summary(design: Design, revision: DesignRevision) -> dict[str, Any]:
    return {
        "id": design.id,
        "project_id": design.project_id,
        "name": design.name,
        "created_at": design.created_at,
        "archived_at": design.archived_at,
        "revision": revision.revision,
        "note": revision.note,
        "saved_by": revision.author.name if revision.author else None,
        "saved_at": revision.created_at,
    }


def _detail(design: Design, revision: DesignRevision) -> DesignDetailOut:
    return DesignDetailOut(**_summary(design, revision), scene=Scene.model_validate(revision.scene))


@router.get("/organizations/{organization_id}/library")
def read_library(organization_id: uuid.UUID, db: Db, user: CurrentUser) -> LibraryOut:
    require_membership(db, user, organization_id)
    return load_library(db, organization_id)


@router.post("/organizations/{organization_id}/materials", status_code=201)
def add_material(organization_id: uuid.UUID, body: MaterialIn, db: Db, user: CurrentUser) -> library.Material:
    require_membership(db, user, organization_id, Action.CREATE)
    material = Material(organization_id=organization_id, created_by=user.id, **body.model_dump())
    if any(m.name.lower() == body.name.lower() for m in load_library(db, organization_id).materials):
        raise HTTPException(409, "Your library already has a material with this name.")
    db.add(material)
    record(db, user, "library.material_added", organization_id, material.id, name=body.name)
    db.flush()
    return library.Material.model_validate({**vars(material), "built_in": False}, extra="ignore")


@router.post("/organizations/{organization_id}/constructions", status_code=201)
def add_construction(
    organization_id: uuid.UUID, body: ConstructionIn, db: Db, user: CurrentUser
) -> library.Construction:
    require_membership(db, user, organization_id, Action.CREATE)
    current = load_library(db, organization_id)
    if any(c.name.lower() == body.name.lower() for c in current.constructions):
        raise HTTPException(409, "Your library already has a construction with this name.")
    values = body.model_dump(mode="json")
    if body.kind == "opaque":
        materials = {m.id: m for m in current.materials}
        layers = [library.Layer(**layer.model_dump()) for layer in body.layers]
        if any(layer.material_id not in materials for layer in layers):
            raise HTTPException(422, "One of these materials isn't in your library.")
        try:
            values["u_value"] = library.u_value(layers, materials)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        values["source"] = "Calculated from its layers with ISO 6946 surface resistances for a wall"
    construction = Construction(organization_id=organization_id, created_by=user.id, **values)
    db.add(construction)
    record(db, user, "library.construction_added", organization_id, construction.id, name=body.name)
    db.flush()
    db.refresh(construction)
    return library.Construction.model_validate({**vars(construction), "built_in": False}, extra="ignore")


@router.get("/projects/{project_id}/designs")
def list_designs(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[DesignOut]:
    require_project(db, user, project_id, Action.VIEW)
    newest = (
        select(DesignRevision.design_id, func.max(DesignRevision.revision).label("revision"))
        .group_by(DesignRevision.design_id)
        .subquery()
    )
    rows = db.execute(
        select(Design, DesignRevision)
        .join(newest, newest.c.design_id == Design.id)
        .join(
            DesignRevision,
            (DesignRevision.design_id == Design.id) & (DesignRevision.revision == newest.c.revision),
        )
        .where(Design.project_id == project_id)
        .options(joinedload(DesignRevision.author))
        .order_by(Design.updated_at.desc(), Design.id)
    ).all()
    return Page(items=[DesignOut(**_summary(d, r)) for d, r in rows], total=len(rows))


@router.post("/projects/{project_id}/designs", status_code=201)
def create(project_id: uuid.UUID, body: DesignIn, db: Db, user: CurrentUser) -> DesignDetailOut:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    source = None
    if body.copy_of:
        source = latest_revision(db, find_design(db, project_id, body.copy_of).id)
        scene = source.scene
    else:
        site = current_site(db, project_id)
        if site is None:
            raise HTTPException(409, "Add the plot first. The design is placed on it.")
        x, y = db.execute(
            text("SELECT ST_X(c), ST_Y(c) FROM (SELECT ST_Centroid(ST_GeomFromGeoJSON(:g)) AS c) AS q"),
            {"g": json.dumps(site.boundary)},
        ).one()
        scene = Scene(origin=Origin(longitude=round(x, 9), latitude=round(y, 9))).model_dump(mode="json")
    return add(db, user, project, body.name, scene, source)


def add(
    db: Session,
    user: User,
    project: Project,
    name: str,
    scene: dict[str, Any],
    source: DesignRevision | None,
    note: str = "",
) -> DesignDetailOut:
    mine = Design.project_id == project.id
    if (db.scalar(select(func.count()).select_from(Design).where(mine)) or 0) >= MAX_DESIGNS:
        raise HTTPException(409, f"A project can have up to {MAX_DESIGNS} designs.")
    design = Design(
        project_id=project.id,
        name=name,
        copied_from=source.id if source else None,
        created_by=user.id,
    )
    db.add(design)
    db.flush()
    revision = DesignRevision(design_id=design.id, revision=1, scene=scene, note=note, created_by=user.id)
    db.add(revision)
    project.updated_at = utcnow()
    record(db, user, "design.created", project.organization_id, project.id, name=design.name)
    db.flush()
    db.refresh(design)
    db.refresh(revision)
    return _detail(design, revision)


@router.get("/projects/{project_id}/designs/{design_id}")
def read(project_id: uuid.UUID, design_id: uuid.UUID, db: Db, user: CurrentUser) -> DesignDetailOut:
    require_project(db, user, project_id, Action.VIEW)
    design = find_design(db, project_id, design_id)
    return _detail(design, latest_revision(db, design.id))


@router.put("/projects/{project_id}/designs/{design_id}")
def save(
    project_id: uuid.UUID, design_id: uuid.UUID, body: SceneIn, db: Db, user: CurrentUser
) -> DesignDetailOut:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    limit(f"design-save:{user.id}", 60, 60)
    design = find_design(db, project_id, design_id)
    if design.archived_at:
        raise HTTPException(409, "This design is archived. Restore it to make changes.")
    if latest_revision(db, design.id).revision != body.base_revision:
        raise HTTPException(409, "Someone else saved this design after you opened it. Reload to see theirs.")
    revision = DesignRevision(
        design_id=design.id,
        revision=body.base_revision + 1,
        scene=check_scene(db, project, body.scene),
        note=body.note,
        created_by=user.id,
    )
    db.add(revision)
    design.updated_at = project.updated_at = utcnow()
    record(db, user, "design.saved", project.organization_id, project.id, name=design.name)
    db.flush()  # two people saving at once: the unique revision number turns the second into a 409
    db.refresh(revision)
    return _detail(design, revision)


@router.patch("/projects/{project_id}/designs/{design_id}")
def change(
    project_id: uuid.UUID, design_id: uuid.UUID, body: DesignPatch, db: Db, user: CurrentUser
) -> DesignOut:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    design = find_design(db, project_id, design_id)
    if body.name is not None:
        design.name = body.name
    if body.archived is not None and body.archived != (design.archived_at is not None):
        design.archived_at = utcnow() if body.archived else None
        action = "design.archived" if body.archived else "design.restored"
        record(db, user, action, project.organization_id, project.id, name=design.name)
    db.flush()
    return DesignOut(**_summary(design, latest_revision(db, design.id)))


@router.get("/projects/{project_id}/designs/{design_id}/revisions")
def revisions(project_id: uuid.UUID, design_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[RevisionOut]:
    require_project(db, user, project_id, Action.VIEW)
    design = find_design(db, project_id, design_id)
    mine = DesignRevision.design_id == design.id
    rows = db.scalars(
        select(DesignRevision)
        .where(mine)
        .options(joinedload(DesignRevision.author))
        .order_by(DesignRevision.revision.desc())
        .limit(100)
    ).all()
    items = [
        RevisionOut(
            revision=r.revision,
            note=r.note,
            saved_by=r.author.name if r.author else None,
            created_at=r.created_at,
        )
        for r in rows
    ]
    total = db.scalar(select(func.count()).select_from(DesignRevision).where(mine)) or 0
    return Page(items=items, total=total)


@router.get("/projects/{project_id}/designs/{design_id}/revisions/{revision}")
def read_revision(
    project_id: uuid.UUID, design_id: uuid.UUID, revision: int, db: Db, user: CurrentUser
) -> DesignDetailOut:
    require_project(db, user, project_id, Action.VIEW)
    design = find_design(db, project_id, design_id)
    row = db.scalar(
        select(DesignRevision)
        .where(DesignRevision.design_id == design.id, DesignRevision.revision == revision)
        .options(joinedload(DesignRevision.author))
    )
    if row is None:
        raise HTTPException(404, "This design has no such version.")
    return _detail(design, row)


@router.get("/projects/{project_id}/designs/{design_id}/surroundings")
def surroundings(project_id: uuid.UUID, design_id: uuid.UUID, db: Db, user: CurrentUser) -> SurroundingsOut:
    require_project(db, user, project_id, Action.VIEW)
    scene = Scene.model_validate(latest_revision(db, find_design(db, project_id, design_id).id).scene)
    return in_metres(db, project_id, scene.origin)


def in_metres(db: Session, project_id: uuid.UUID, origin: Origin) -> SurroundingsOut:
    """The plot and its surroundings on a flat plane that touches the earth at the origin, y to true north.
    At 1 km from the origin its distances are off by far less than a millimetre."""
    plane = (
        f"+proj=aeqd +lat_0={origin.latitude:.9f} +lon_0={origin.longitude:.9f} "
        "+datum=WGS84 +units=m +no_defs"
    )
    site = current_site(db, project_id)
    plot = None
    if site:
        plot = db.scalar(
            text("SELECT ST_AsGeoJSON(ST_Transform(ST_GeomFromGeoJSON(:g), :plane), 4)"),
            {"g": json.dumps(site.boundary), "plane": plane},
        )
    rows = db.execute(
        select(
            SiteFeature.id,
            SiteFeature.kind,
            SiteFeature.name,
            SiteFeature.height_m,
            SiteFeature.width_m,
            SiteFeature.elevation_m,
            func.ST_AsGeoJSON(func.ST_Transform(SiteFeature.geometry, cast(plane, Text)), 4).label("shape"),
        )
        .where(SiteFeature.project_id == project_id)
        .order_by(SiteFeature.id)
    )
    return SurroundingsOut(
        plot=json.loads(plot) if plot else None,
        time_zone=get_tz(origin.longitude, origin.latitude) or "UTC",
        features=[
            NearbyOut(
                id=r.id,
                kind=r.kind,
                name=r.name,
                geometry=json.loads(r.shape),
                height_m=r.height_m,
                width_m=r.width_m,
                elevation_m=r.elevation_m,
            )
            for r in rows
        ],
    )
