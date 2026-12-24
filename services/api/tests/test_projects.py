import uuid

import pytest

from app.models import ProjectType, Role
from tests.conftest import PASSWORD

ROLES = list(Role)


def test_a_project_can_be_created_and_reopened_after_signing_in_again(person, project, browser):
    """The Phase 1 acceptance criterion."""
    asha = person("Asha")
    created = project(asha, "Patna campus")
    asha.http.post("/api/v1/auth/logout")
    assert asha.http.get(f"/api/v1/projects/{created['id']}").status_code == 401

    later = browser()
    later.post("/api/v1/auth/login", json={"email": asha.email, "password": PASSWORD})
    listed = later.get(f"/api/v1/organizations/{asha.organization_id}/projects").json()
    assert [p["id"] for p in listed["items"]] == [created["id"]]
    reopened = later.get(f"/api/v1/projects/{created['id']}").json()
    assert (reopened["name"], reopened["type"]) == ("Patna campus", "building_design")


@pytest.mark.parametrize("type", list(ProjectType))
def test_every_project_type_can_be_created(person, project, type):
    assert project(person(), type=type)["type"] == type


@pytest.mark.parametrize("bad", [{"type": "castle"}, {"name": "  "}, {"name": "x" * 161}])
def test_bad_projects_are_rejected(person, bad):
    asha = person()
    body = {"name": "Campus", "type": "site_analysis", **bad}
    response = asha.http.post(f"/api/v1/organizations/{asha.organization_id}/projects", json=body)
    assert response.status_code == 422


@pytest.mark.parametrize("assigned", [False, True])
@pytest.mark.parametrize("role", ROLES)
def test_what_each_role_can_do(person, join, project, assign, role, assigned):
    asha = person("Asha")
    member = join(person("Ravi"), asha.organization_id, role)
    other = join(person("Mira"), asha.organization_id, Role.VIEWER)
    campus = project(asha)
    if assigned:
        assign(member, campus)
    base = f"/api/v1/projects/{campus['id']}"

    runs_organization = role in (Role.OWNER, Role.ADMIN)
    manages = runs_organization or role == Role.PROJECT_MANAGER
    sees = manages or assigned
    edits = manages or (assigned and role == Role.DESIGNER)

    def expected(permitted, success):
        return success if permitted else (403 if sees else 404)

    listed = member.http.get(f"/api/v1/organizations/{asha.organization_id}/projects").json()
    assert listed["total"] == (1 if sees else 0)
    created = member.http.post(
        f"/api/v1/organizations/{asha.organization_id}/projects",
        json={"name": "New", "type": "site_analysis"},
    )
    assert created.status_code == (201 if manages else 403)
    assert member.http.get(base).status_code == expected(sees, 200)
    assert member.http.get(f"{base}/files").status_code == expected(sees, 200)
    assert member.http.patch(base, json={"name": "Renamed"}).status_code == expected(edits, 200)
    assert member.http.put(f"{base}/members/{other.id}").status_code == expected(manages, 204)
    assert member.http.delete(f"{base}/members/{other.id}").status_code == expected(manages, 204)
    assert member.http.post(f"{base}/archive").status_code == expected(runs_organization, 200)
    assert member.http.post(f"{base}/restore").status_code == expected(runs_organization, 200)

    if sees:
        rights = set(member.http.get(base).json()["permissions"])
        assert ("edit" in rights, "assign" in rights, "archive" in rights) == (
            edits,
            manages,
            runs_organization,
        )


def test_other_organizations_cannot_tell_a_project_exists(person, project):
    asha, outsider = person("Asha"), person("Outsider")
    base = f"/api/v1/projects/{project(asha)['id']}"
    missing = f"/api/v1/projects/{uuid.uuid4()}"
    for path in (base, missing):
        calls = [
            outsider.http.get(path),
            outsider.http.patch(path, json={"name": "Mine"}),
            outsider.http.post(f"{path}/archive"),
            outsider.http.post(f"{path}/restore"),
            outsider.http.get(f"{path}/members"),
            outsider.http.put(f"{path}/members/{outsider.id}"),
            outsider.http.get(f"{path}/files"),
            outsider.http.post(f"{path}/files", files={"file": ("a.csv", b"a,b")}),
        ]
        assert {(c.status_code, c.text) for c in calls} == {(404, '{"detail":"Project not found."}')}


def test_assigning_and_unassigning(person, join, project):
    asha = person("Asha")
    ravi = join(person("Ravi"), asha.organization_id, Role.VIEWER)
    base = f"/api/v1/projects/{project(asha)['id']}"
    assert asha.http.put(f"{base}/members/{ravi.id}").status_code == 204
    assert asha.http.put(f"{base}/members/{ravi.id}").status_code == 204  # repeating it is harmless
    assert [m["user_id"] for m in asha.http.get(f"{base}/members").json()["items"]] == [ravi.id]
    assert ravi.http.get(base).status_code == 200
    assert asha.http.delete(f"{base}/members/{ravi.id}").status_code == 204
    assert ravi.http.get(base).status_code == 404


def test_people_outside_the_organization_cannot_be_assigned(person, project):
    asha, outsider = person("Asha"), person("Outsider")
    base = f"/api/v1/projects/{project(asha)['id']}"
    assert asha.http.put(f"{base}/members/{outsider.id}").status_code == 404
    assert outsider.http.get(base).status_code == 404


def test_archived_projects_are_read_only_until_restored(person, project):
    asha = person()
    campus = project(asha)
    base, listing = (
        f"/api/v1/projects/{campus['id']}",
        f"/api/v1/organizations/{asha.organization_id}/projects",
    )
    assert asha.http.post(f"{base}/archive").json()["archived_at"] is not None
    assert asha.http.get(listing).json()["total"] == 0
    assert asha.http.get(listing, params={"archived": True}).json()["total"] == 1
    assert asha.http.patch(base, json={"name": "New"}).status_code == 409
    assert asha.http.post(f"{base}/files", files={"file": ("a.csv", b"a,b")}).status_code == 409
    assert asha.http.post(f"{base}/restore").json()["archived_at"] is None
    assert asha.http.patch(base, json={"name": "New"}).json()["name"] == "New"


def test_listing_searches_filters_and_pages(person, project):
    asha = person()
    for name, type in [
        ("Patna 100%", "site_analysis"),
        ("Gaya", "site_analysis"),
        ("Patna mall", "building_design"),
    ]:
        project(asha, name, type)
    listing = f"/api/v1/organizations/{asha.organization_id}/projects"

    def names(**params):
        return [p["name"] for p in asha.http.get(listing, params=params).json()["items"]]

    assert names() == ["Patna mall", "Gaya", "Patna 100%"]
    assert names(q="patna") == ["Patna mall", "Patna 100%"]
    assert names(q="0%") == ["Patna 100%"]
    assert names(q="_") == []
    assert names(type="site_analysis") == ["Gaya", "Patna 100%"]
    assert names(limit=1, offset=1) == ["Gaya"]
    assert asha.http.get(listing, params={"limit": 1}).json()["total"] == 3
    assert asha.http.get(listing, params={"limit": 101}).status_code == 422


def test_editing_moves_a_project_to_the_top(person, project):
    asha = person()
    first = project(asha, "First")
    project(asha, "Second")
    asha.http.patch(f"/api/v1/projects/{first['id']}", json={"description": "Changed"})
    items = asha.http.get(f"/api/v1/organizations/{asha.organization_id}/projects").json()["items"]
    assert [p["name"] for p in items] == ["First", "Second"]
