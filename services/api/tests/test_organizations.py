import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.models import AuditLog, Invitation, Role, utcnow
from tests.conftest import inbox, mailed_token

NOT_ADMINS = [Role.PROJECT_MANAGER, Role.DESIGNER, Role.ANALYST, Role.VIEWER]


def url(person, *parts):
    return "/".join(["/api/v1/organizations", person.organization_id, *parts])


def role_of(viewer, organization, member):
    members = viewer.http.get(url(organization, "members")).json()["items"]
    return next((m["role"] for m in members if m["user_id"] == member.id), None)


def test_creating_an_organization_makes_you_its_owner(person):
    asha = person()
    response = asha.http.post("/api/v1/organizations", json={"name": "Patna Architects"})
    assert response.status_code == 201
    assert response.json()["role"] == "owner"
    assert len(asha.http.get("/api/v1/auth/me").json()["organizations"]) == 2


def test_outsiders_cannot_tell_an_organization_exists(person):
    asha, outsider = person("Asha"), person("Outsider")
    calls = [
        outsider.http.get(url(asha)),
        outsider.http.patch(url(asha), json={"name": "Mine"}),
        outsider.http.get(url(asha, "members")),
        outsider.http.get(url(asha, "invitations")),
        outsider.http.post(url(asha, "invitations"), json={"email": "x@example.com", "role": "viewer"}),
        outsider.http.delete(url(asha, "members", asha.id)),
        outsider.http.get(url(asha, "projects")),
        outsider.http.get(url(asha, "dashboard")),
    ]
    assert [c.status_code for c in calls] == [404] * len(calls)


def test_invitation_by_email(person, browser, db):
    asha, ravi = person("Asha"), person("Ravi", verified=False)
    sent = asha.http.post(url(asha, "invitations"), json={"email": ravi.email.upper(), "role": "designer"})
    assert sent.status_code == 201
    assert "token" not in sent.text

    token = mailed_token(ravi.email, "accept-invitation")
    accepted = ravi.http.post("/api/v1/invitations/accept", json={"token": token})
    assert accepted.status_code == 200
    assert accepted.json()["id"] == asha.organization_id
    assert role_of(asha, asha, ravi) == "designer"
    assert ravi.http.get("/api/v1/auth/me").json()["email_verified"] is True

    assert ravi.http.post("/api/v1/invitations/accept", json={"token": token}).status_code == 400
    actions = db.scalars(
        select(AuditLog.action).where(AuditLog.organization_id == asha.organization_id)
    ).all()
    assert {"invitation.created", "invitation.accepted"} <= set(actions)


def test_an_invitation_only_works_for_the_invited_address(person):
    asha, ravi, thief = person("Asha"), person("Ravi"), person("Thief")
    asha.http.post(url(asha, "invitations"), json={"email": ravi.email, "role": "admin"})
    token = mailed_token(ravi.email, "accept-invitation")
    assert thief.http.post("/api/v1/invitations/accept", json={"token": token}).status_code == 403
    assert role_of(asha, asha, thief) is None


def test_expired_and_revoked_invitations_are_refused(person, db):
    asha, ravi, mira = person("Asha"), person("Ravi"), person("Mira")
    asha.http.post(url(asha, "invitations"), json={"email": ravi.email, "role": "viewer"})
    db.execute(update(Invitation).values(expires_at=utcnow() - timedelta(seconds=1)))
    db.commit()
    token = mailed_token(ravi.email, "accept-invitation")
    assert ravi.http.post("/api/v1/invitations/accept", json={"token": token}).status_code == 400

    sent = asha.http.post(url(asha, "invitations"), json={"email": mira.email, "role": "viewer"}).json()
    assert asha.http.delete(url(asha, "invitations", sent["id"])).status_code == 204
    token = mailed_token(mira.email, "accept-invitation")
    assert mira.http.post("/api/v1/invitations/accept", json={"token": token}).status_code == 400


def test_inviting_again_replaces_the_first_invitation(person):
    asha, ravi = person("Asha"), person("Ravi")
    asha.http.post(url(asha, "invitations"), json={"email": ravi.email, "role": "admin"})
    first = mailed_token(ravi.email, "accept-invitation")
    asha.http.post(url(asha, "invitations"), json={"email": ravi.email, "role": "viewer"})
    assert len(asha.http.get(url(asha, "invitations")).json()["items"]) == 1
    assert ravi.http.post("/api/v1/invitations/accept", json={"token": first}).status_code == 400


def test_existing_members_cannot_be_invited(person, join):
    asha = person("Asha")
    ravi = join(person("Ravi"), asha.organization_id, Role.VIEWER)
    body = {"email": ravi.email, "role": "admin"}
    assert asha.http.post(url(asha, "invitations"), json=body).status_code == 409


def test_you_must_verify_your_email_before_inviting(person):
    asha = person("Asha", verified=False)
    friend = f"friend-{uuid.uuid4().hex}@example.com"  # the mailbox outlives a test run
    body = {"email": friend, "role": "viewer"}
    assert asha.http.post(url(asha, "invitations"), json=body).status_code == 403
    assert inbox(friend) == []


@pytest.mark.parametrize("role", NOT_ADMINS)
def test_only_owners_and_admins_manage_people(person, join, role):
    asha = person("Asha")
    member = join(person("Ravi"), asha.organization_id, role)
    other = join(person("Mira"), asha.organization_id, Role.VIEWER)
    calls = [
        member.http.patch(url(asha), json={"name": "Renamed"}),
        member.http.get(url(asha, "invitations")),
        member.http.post(url(asha, "invitations"), json={"email": "x@example.com", "role": "viewer"}),
        member.http.patch(url(asha, "members", member.id), json={"role": "owner"}),
        member.http.patch(url(asha, "members", other.id), json={"role": "admin"}),
        member.http.delete(url(asha, "members", other.id)),
    ]
    assert [c.status_code for c in calls] == [403] * len(calls)
    assert role_of(asha, asha, member) == role
    assert role_of(asha, asha, other) == "viewer"


def test_admins_cannot_touch_or_create_owners(person, join):
    asha = person("Asha")
    admin = join(person("Ravi"), asha.organization_id, Role.ADMIN)
    viewer = join(person("Mira"), asha.organization_id, Role.VIEWER)
    calls = [
        admin.http.patch(url(asha, "members", asha.id), json={"role": "viewer"}),
        admin.http.delete(url(asha, "members", asha.id)),
        admin.http.patch(url(asha, "members", admin.id), json={"role": "owner"}),
        admin.http.patch(url(asha, "members", viewer.id), json={"role": "owner"}),
        admin.http.post(url(asha, "invitations"), json={"email": "x@example.com", "role": "owner"}),
    ]
    assert [c.status_code for c in calls] == [403] * len(calls)
    assert admin.http.patch(url(asha, "members", viewer.id), json={"role": "analyst"}).status_code == 200


def test_the_last_owner_cannot_leave_or_step_down(person, join):
    asha = person("Asha")
    assert asha.http.delete(url(asha, "members", asha.id)).status_code == 409
    assert asha.http.patch(url(asha, "members", asha.id), json={"role": "admin"}).status_code == 409

    ravi = join(person("Ravi"), asha.organization_id, Role.ADMIN)
    assert asha.http.patch(url(asha, "members", ravi.id), json={"role": "owner"}).status_code == 200
    assert asha.http.delete(url(asha, "members", asha.id)).status_code == 204
    assert asha.http.get(url(asha)).status_code == 404


def test_removing_someone_ends_their_access_and_assignments(person, join, project, assign):
    asha = person("Asha")
    ravi = join(person("Ravi"), asha.organization_id, Role.DESIGNER)
    campus = project(asha)
    assign(ravi, campus)
    assert ravi.http.get(f"/api/v1/projects/{campus['id']}").status_code == 200

    assert asha.http.delete(url(asha, "members", ravi.id)).status_code == 204
    assert ravi.http.get(f"/api/v1/projects/{campus['id']}").status_code == 404

    join(ravi, asha.organization_id, Role.DESIGNER)
    assert ravi.http.get(f"/api/v1/projects/{campus['id']}").status_code == 404


def test_any_member_can_leave(person, join):
    asha = person("Asha")
    ravi = join(person("Ravi"), asha.organization_id, Role.VIEWER)
    assert ravi.http.delete(url(asha, "members", ravi.id)).status_code == 204
    assert role_of(asha, asha, ravi) is None


@pytest.mark.parametrize("change", ["removed", "demoted"])
def test_an_invitation_dies_with_its_senders_right_to_send_it(person, join, change):
    asha, friend = person("Asha"), person("Friend")
    admin = join(person("Ravi"), asha.organization_id, Role.ADMIN)
    admin.http.post(url(asha, "invitations"), json={"email": friend.email, "role": "admin"})
    token = mailed_token(friend.email, "accept-invitation")

    if change == "removed":
        assert asha.http.delete(url(asha, "members", admin.id)).status_code == 204
    else:
        demoted = asha.http.patch(url(asha, "members", admin.id), json={"role": "viewer"})
        assert demoted.status_code == 200
    assert friend.http.post("/api/v1/invitations/accept", json={"token": token}).status_code == 400
    assert role_of(asha, asha, friend) is None
