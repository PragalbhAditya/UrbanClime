from sqlalchemy import select

from app.cli import main
from app.models import Role, User


def test_counts_are_real(person, project):
    asha = person()
    url = f"/api/v1/organizations/{asha.organization_id}/dashboard"
    assert asha.http.get(url).json()["projects_active"] == 0

    first, _ = project(asha, "First"), project(asha, "Second")
    asha.http.post(f"/api/v1/projects/{first['id']}/files", files={"file": ("a.csv", b"a,b\n")})
    asha.http.post(f"/api/v1/projects/{first['id']}/archive")
    asha.http.post(
        f"/api/v1/organizations/{asha.organization_id}/invitations",
        json={"email": "guest-of-asha@example.com", "role": "viewer"},
    )
    board = asha.http.get(url).json()
    assert (board["projects_active"], board["projects_archived"], board["members"]) == (1, 1, 1)
    assert (board["storage_bytes"], board["pending_invitations"]) == (4, 1)
    assert [p["name"] for p in board["recent_projects"]] == ["Second"]
    assert board["recent_activity"][0]["action"] == "invitation.created"


def test_people_only_see_figures_for_their_own_projects(person, join, project, assign):
    asha = person("Asha")
    project(asha, "Secret tower")
    shared = project(asha, "Shared park")
    viewer = join(person("Ravi"), asha.organization_id, Role.VIEWER)
    assign(viewer, shared)
    response = viewer.http.get(f"/api/v1/organizations/{asha.organization_id}/dashboard")
    board = response.json()
    assert board["projects_active"] == 1
    assert board["pending_invitations"] is None
    assert "Secret tower" not in response.text


def test_platform_admins_see_usage_but_not_projects(person, project, db, monkeypatch, connection):
    asha, staff = person("Asha"), person("Staff")
    campus = project(asha, "Confidential")
    assert staff.http.get("/api/v1/admin/organizations").status_code == 403

    user = db.scalar(select(User).where(User.email == staff.email))
    user.is_platform_admin = True
    db.commit()
    usage = staff.http.get("/api/v1/admin/organizations")
    row = next(o for o in usage.json()["items"] if o["id"] == asha.organization_id)
    assert (row["members"], row["projects"]) == (1, 1)
    assert "Confidential" not in usage.text
    assert staff.http.get(f"/api/v1/projects/{campus['id']}").status_code == 404


def test_command_line_reports_an_unknown_user(database, capsys):
    assert main(["grant-platform-admin", "nobody@example.com"]) == 1
    assert "No user" in capsys.readouterr().err


def test_health(browser):
    assert browser().get("/api/v1/health").json() == {"status": "ok"}
    ready = browser().get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"database": True, "redis": True, "storage": True}


def test_every_response_can_be_traced(browser):
    first, second = browser().get("/api/v1/health"), browser().get("/api/v1/health")
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
