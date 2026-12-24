import uuid

from sqlalchemy import delete, select, update

from app.cli import main
from app.db import SessionLocal
from app.models import JobStatus, Role, SimulationJob, User, utcnow
from tests.test_design import new_design
from tests.test_site import save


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


def test_finished_simulations_are_counted_where_you_can_see_them(person, project, join, db):
    asha, ravi = person("Asha"), person("Ravi")
    campus = project(asha)
    save(asha, campus)
    design = new_design(asha, campus)
    join(ravi, asha.organization_id, Role.VIEWER)
    ask = {"design_id": design["id"], "settings": {"engine": "solar", "dates": ["2026-06-21"]}}
    jobs = [asha.http.post(f"/api/v1/projects/{campus['id']}/simulations", json=ask).json() for _ in range(2)]
    db.get(SimulationJob, jobs[0]["id"]).status = JobStatus.COMPLETED
    db.commit()
    url = f"/api/v1/organizations/{asha.organization_id}/dashboard"
    assert asha.http.get(url).json()["simulations_completed"] == 1
    assert ravi.http.get(url).json()["simulations_completed"] == 0


def test_managers_see_design_and_simulation_activity(person, project, join):
    asha, mina = person("Asha"), person("Mina")
    campus = project(asha)
    save(asha, campus)
    new_design(asha, campus)
    join(mina, asha.organization_id, Role.PROJECT_MANAGER)
    board = mina.http.get(f"/api/v1/organizations/{asha.organization_id}/dashboard").json()
    assert "design.created" in [e["action"] for e in board["recent_activity"]]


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


def test_platform_admins_see_usage_but_not_projects(person, project, db):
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


def test_only_verified_accounts_become_platform_admins(database, capsys):
    """The command opens its own connection, so this account is really saved and then removed."""
    email = f"staff-{uuid.uuid4().hex}@example.com"

    def is_admin():
        with SessionLocal() as session:
            return session.scalar(select(User.is_platform_admin).where(User.email == email))

    assert main(["grant-platform-admin", email]) == 1
    assert "No verified user" in capsys.readouterr().err
    try:
        with SessionLocal() as session, session.begin():
            session.add(User(email=email, name="Staff", password_hash="unused"))
        assert main(["grant-platform-admin", email]) == 1
        assert is_admin() is False
        with SessionLocal() as session, session.begin():
            session.execute(update(User).where(User.email == email).values(email_verified_at=utcnow()))
        assert main(["grant-platform-admin", email.upper()]) == 0
        assert is_admin() is True
        assert main(["revoke-platform-admin", email]) == 0
        assert is_admin() is False
    finally:
        with SessionLocal() as session, session.begin():
            session.execute(delete(User).where(User.email == email))


def test_health(browser):
    assert browser().get("/api/v1/health").json() == {"status": "ok"}
    ready = browser().get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"database": True, "redis": True, "storage": True}


def test_every_response_can_be_traced(browser):
    first, second = browser().get("/api/v1/health"), browser().get("/api/v1/health")
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
