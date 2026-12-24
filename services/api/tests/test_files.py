import time

import httpx2 as httpx
import pytest

from app.config import settings
from app.models import Role

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 40


@pytest.fixture
def campus(person, project):
    asha = person("Asha")
    return asha, f"/api/v1/projects/{project(asha)['id']}/files"


def test_a_file_comes_back_exactly_as_uploaded(campus):
    asha, files = campus
    uploaded = asha.http.post(files, files={"file": ("साइट plan.png", PNG, "text/html")})
    assert uploaded.status_code == 201
    body = uploaded.json()
    assert (body["name"], body["content_type"], body["size_bytes"]) == (
        "साइट plan.png",
        "image/png",
        len(PNG),
    )
    assert "storage_key" not in body
    assert [f["id"] for f in asha.http.get(files).json()["items"]] == [body["id"]]

    link = asha.http.get(f"{files}/{body['id']}/download", follow_redirects=False)
    assert link.status_code == 307
    assert link.headers["location"].startswith(settings.s3_public_url)
    download = httpx.get(link.headers["location"])
    assert download.content == PNG
    assert download.headers["content-disposition"].startswith("attachment")


def test_links_expire_and_storage_is_private(campus, monkeypatch):
    asha, files = campus
    file_id = asha.http.post(files, files={"file": ("a.png", PNG)}).json()["id"]
    monkeypatch.setattr(settings, "download_link_seconds", 1)
    link = asha.http.get(f"{files}/{file_id}/download", follow_redirects=False).headers["location"]
    assert httpx.get(link.split("?")[0]).status_code == 403
    time.sleep(2.1)
    assert httpx.get(link).status_code == 403


def test_viewers_can_download_but_not_change_files(campus, person, join, assign):
    asha, files = campus
    file_id = asha.http.post(files, files={"file": ("a.png", PNG)}).json()["id"]
    viewer = join(person("Ravi"), asha.organization_id, Role.VIEWER)
    download = f"{files}/{file_id}/download"
    assert viewer.http.get(download, follow_redirects=False).status_code == 404

    assign(viewer, {"id": files.split("/")[4], "organization_id": asha.organization_id})
    assert viewer.http.get(download, follow_redirects=False).status_code == 307
    assert viewer.http.post(files, files={"file": ("b.png", PNG)}).status_code == 403
    assert viewer.http.delete(f"{files}/{file_id}").status_code == 403


def test_a_file_is_only_reachable_through_its_own_project(campus, project):
    asha, files = campus
    file_id = asha.http.post(files, files={"file": ("a.png", PNG)}).json()["id"]
    other = f"/api/v1/projects/{project(asha, 'Other')['id']}/files/{file_id}"
    assert asha.http.get(f"{other}/download", follow_redirects=False).status_code == 404
    assert asha.http.delete(other).status_code == 404


def test_unsuitable_files_are_refused(campus, monkeypatch):
    asha, files = campus
    assert asha.http.post(files, files={"file": ("page.html", b"<script>")}).status_code == 415
    assert asha.http.post(files, files={"file": ("fake.png", b"<svg>")}).status_code == 415
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    assert asha.http.post(files, files={"file": ("big.png", PNG)}).status_code == 413
    assert asha.http.get(files).json()["total"] == 0


def test_deleting_removes_the_stored_object_too(campus):
    asha, files = campus
    file_id = asha.http.post(files, files={"file": ("a.png", PNG)}).json()["id"]
    link = asha.http.get(f"{files}/{file_id}/download", follow_redirects=False).headers["location"]
    assert asha.http.delete(f"{files}/{file_id}").status_code == 204
    assert asha.http.get(files).json()["total"] == 0
    assert httpx.get(link).status_code == 404
