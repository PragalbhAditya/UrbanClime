import hashlib
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app import billing, storage
from app.audit import record
from app.auth.permissions import Action, require_project
from app.auth.sessions import CurrentUser
from app.config import settings
from app.db import Db
from app.file_types import FileRejected, clean_filename, identify
from app.models import ProjectFile
from app.routes.projects import require_active
from app.schemas import FileOut, Page

router = APIRouter(prefix="/projects/{project_id}/files", tags=["files"])


def describe(file: ProjectFile) -> FileOut:
    return FileOut(
        id=file.id,
        name=file.name,
        content_type=file.content_type,
        size_bytes=file.size_bytes,
        sha256=file.sha256,
        uploaded_by=file.uploader.name if file.uploader else None,
        created_at=file.created_at,
    )


def find_file(db: Session, project_id: uuid.UUID, file_id: uuid.UUID) -> ProjectFile:
    file = db.scalar(
        select(ProjectFile).where(ProjectFile.id == file_id, ProjectFile.project_id == project_id)
    )
    if file is None:
        raise HTTPException(404, "File not found.")
    return file


@router.get("")
def index(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Page[FileOut]:
    require_project(db, user, project_id, Action.VIEW)
    rows = db.scalars(
        select(ProjectFile)
        .where(ProjectFile.project_id == project_id)
        .options(joinedload(ProjectFile.uploader))
        .order_by(ProjectFile.created_at.desc(), ProjectFile.id.desc())
    ).all()
    return Page(items=[describe(f) for f in rows], total=len(rows))


@router.post("", status_code=201)
def upload(project_id: uuid.UUID, file: UploadFile, db: Db, user: CurrentUser) -> FileOut:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    size = file.size or 0
    if size > settings.max_upload_bytes:
        raise HTTPException(413, f"Files can be up to {settings.max_upload_bytes // 1024**2} MB.")
    name = clean_filename(file.filename or "")
    try:
        content_type = identify(name, file.file)
    except FileRejected as error:
        raise HTTPException(415, str(error)) from error

    billing.check(db, project.organization_id, "storage", size)
    digest = hashlib.file_digest(file.file, "sha256").hexdigest()  # type: ignore[call-overload]
    file.file.seek(0)
    saved = ProjectFile(
        project_id=project.id,
        name=name,
        content_type=content_type,
        size_bytes=size,
        sha256=digest,
        storage_key=f"projects/{project.id}/{uuid.uuid4()}",
        uploaded_by=user.id,
    )
    db.add(saved)
    db.flush()
    record(db, user, "file.uploaded", project.organization_id, saved.id, name=name, project=project.name)
    # Stored last: if this fails, the rows above are rolled back.
    storage.put(saved.storage_key, file.file, size, content_type)
    return describe(saved)


@router.get("/{file_id}/download", status_code=307, response_class=RedirectResponse)
def download(project_id: uuid.UUID, file_id: uuid.UUID, db: Db, user: CurrentUser) -> RedirectResponse:
    require_project(db, user, project_id, Action.VIEW)
    file = find_file(db, project_id, file_id)
    return RedirectResponse(
        storage.download_link(file.storage_key, file.name), 307, {"Cache-Control": "no-store"}
    )


@router.delete("/{file_id}", status_code=204)
def remove(
    project_id: uuid.UUID, file_id: uuid.UUID, db: Db, user: CurrentUser, background: BackgroundTasks
) -> None:
    project, _ = require_project(db, user, project_id, Action.EDIT)
    require_active(project)
    file = find_file(db, project_id, file_id)
    record(db, user, "file.deleted", project.organization_id, file.id, name=file.name, project=project.name)
    db.delete(file)
    background.add_task(storage.delete, file.storage_key)  # after the commit, so a rollback loses nothing
