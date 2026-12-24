import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.models import AuthSession, AuthToken, User, utcnow
from tests.conftest import PASSWORD, inbox, mailed_token

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


def test_registering_signs_in_and_creates_a_personal_organization(person):
    asha = person("Asha")
    me = asha.http.get(ME).json()
    assert me["email"] == asha.email
    assert [o["role"] for o in me["organizations"]] == ["owner"]


def test_email_is_case_insensitive_and_unique(person, browser):
    asha = person()
    again = {"name": "Other", "email": asha.email.upper(), "password": PASSWORD}
    assert browser().post("/api/v1/auth/register", json=again).status_code == 409
    login = browser().post(LOGIN, json={"email": asha.email.upper(), "password": PASSWORD})
    assert login.status_code == 200


@pytest.mark.parametrize(
    "bad", [{"password": "short"}, {"password": "x" * 129}, {"email": "nope"}, {"name": "   "}]
)
def test_registration_rejects_bad_input(browser, bad):
    body = {"name": "Asha", "email": "asha@example.com", "password": PASSWORD, **bad}
    assert browser().post("/api/v1/auth/register", json=body).status_code == 422


def test_wrong_password_and_unknown_account_look_the_same(person, browser):
    asha = person()
    wrong = browser().post(LOGIN, json={"email": asha.email, "password": "wrong wrong wrong"})
    unknown = browser().post(LOGIN, json={"email": "nobody@example.com", "password": "wrong wrong wrong"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_session_cookie_is_hidden_from_scripts(person, browser):
    asha = person()
    header = browser().post(LOGIN, json={"email": asha.email, "password": PASSWORD}).headers["set-cookie"]
    assert "HttpOnly" in header
    assert "samesite=lax" in header.lower()


def test_signing_out_ends_the_session_on_the_server(person, browser):
    asha = person()
    stolen = dict(asha.http.cookies)
    assert asha.http.post("/api/v1/auth/logout").status_code == 204
    replay = browser()
    replay.cookies.update(stolen)
    assert replay.get(ME).status_code == 401


def test_expired_session_is_refused(person, db):
    asha = person()
    db.execute(update(AuthSession).values(expires_at=utcnow() - timedelta(seconds=1)))
    db.commit()
    assert asha.http.get(ME).status_code == 401


def test_tokens_are_not_stored_in_readable_form(person, db):
    asha = person()
    cookie = asha.http.cookies["uc_session"]
    assert cookie not in db.scalars(select(AuthSession.token_hash)).all()


def test_email_verification_link_works_once(person):
    asha = person(verified=False)
    assert asha.http.get(ME).json()["email_verified"] is False
    token = mailed_token(asha.email, "verify-email")
    assert asha.http.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 204
    assert asha.http.get(ME).json()["email_verified"] is True
    assert asha.http.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 400


def test_a_verification_link_needs_the_account_it_was_sent_for(person, browser):
    """Otherwise someone could register your address with their own password and have you verify it."""
    asha, other = person("Asha", verified=False), person("Other", verified=False)
    body = {"token": mailed_token(asha.email, "verify-email")}
    assert browser().post("/api/v1/auth/verify-email", json=body).status_code == 401
    assert other.http.post("/api/v1/auth/verify-email", json=body).status_code == 403
    assert asha.http.get(ME).json()["email_verified"] is False
    assert other.http.get(ME).json()["email_verified"] is False
    assert asha.http.post("/api/v1/auth/verify-email", json=body).status_code == 204  # and it wasn't used up


def test_expired_verification_link_is_refused(person, db):
    asha = person(verified=False)
    db.execute(update(AuthToken).values(expires_at=utcnow() - timedelta(seconds=1)))
    db.commit()
    token = mailed_token(asha.email, "verify-email")
    assert asha.http.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 400


def test_resending_verification_replaces_the_old_link(person):
    asha = person(verified=False)
    old = mailed_token(asha.email, "verify-email")
    assert asha.http.post("/api/v1/auth/resend-verification").status_code == 202
    assert len(inbox(asha.email)) == 2
    assert asha.http.post("/api/v1/auth/verify-email", json={"token": old}).status_code == 400


def test_password_reset_ends_every_session(person, browser):
    asha = person(verified=False)
    assert browser().post("/api/v1/auth/forgot-password", json={"email": asha.email}).status_code == 202
    token = mailed_token(asha.email, "reset-password")
    new = "a brand new password"

    reset = browser().post("/api/v1/auth/reset-password", json={"token": token, "password": new})
    assert reset.status_code == 204
    assert asha.http.get(ME).status_code == 401
    assert browser().post(LOGIN, json={"email": asha.email, "password": PASSWORD}).status_code == 401
    signed_in = browser().post(LOGIN, json={"email": asha.email, "password": new})
    assert signed_in.status_code == 200
    assert signed_in.json()["email_verified"] is True  # the link proved they own the address

    again = browser().post(
        "/api/v1/auth/reset-password", json={"token": token, "password": "yet another one"}
    )
    assert again.status_code == 400


def test_asking_to_reset_an_unknown_address_reveals_nothing(browser):
    nobody = f"nobody-{uuid.uuid4().hex}@example.com"  # the mailbox outlives a test run
    response = browser().post("/api/v1/auth/forgot-password", json={"email": nobody})
    assert response.status_code == 202
    assert inbox(nobody) == []


def test_a_verification_link_cannot_reset_a_password(person, browser):
    asha = person(verified=False)
    token = mailed_token(asha.email, "verify-email")
    body = {"token": token, "password": "a brand new password"}
    assert browser().post("/api/v1/auth/reset-password", json=body).status_code == 400


def test_changing_password_needs_the_current_one_and_ends_other_sessions(person, browser):
    asha = person()
    other = browser()
    other.post(LOGIN, json={"email": asha.email, "password": PASSWORD})

    url, new = "/api/v1/auth/change-password", "a brand new password"
    refused = asha.http.post(url, json={"current_password": "not this one", "password": new})
    assert refused.status_code == 400
    assert other.get(ME).status_code == 200

    assert asha.http.post(url, json={"current_password": PASSWORD, "password": new}).status_code == 204
    assert asha.http.get(ME).status_code == 200
    assert other.get(ME).status_code == 401


def test_profile_name_can_be_changed_but_not_privileges(person, db):
    asha = person()
    response = asha.http.patch(ME, json={"name": "Asha Rao", "is_platform_admin": True})
    assert response.json()["name"] == "Asha Rao"
    assert db.scalar(select(User.is_platform_admin).where(User.email == asha.email)) is False


@pytest.mark.parametrize(
    "origin", [None, "null", "https://evil.example", "http://localhost:5173.evil.example"]
)
def test_changes_from_another_site_are_refused(person, origin):
    asha = person()
    del asha.http.headers["Origin"]
    headers = {"Origin": origin} if origin else {}
    assert asha.http.patch(ME, json={"name": "Hacked"}, headers=headers).status_code == 403
    assert asha.http.get(ME).json()["name"] == "Asha"


def test_password_guessing_is_limited(person, browser):
    asha = person()
    guesses = [browser().post(LOGIN, json={"email": asha.email, "password": "wrong"}) for _ in range(10)]
    assert {g.status_code for g in guesses} == {401}
    blocked = browser().post(LOGIN, json={"email": asha.email, "password": PASSWORD})
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["Retry-After"]) <= 900


def test_one_address_cannot_sign_up_endlessly(browser, monkeypatch):
    monkeypatch.setattr("app.routes.auth.settings.signups_per_hour", 2)
    replies = [
        browser()
        .post(
            "/api/v1/auth/register",
            json={"name": "Someone", "email": f"person-{n}@example.com", "password": "correct horse battery"},
        )
        .status_code
        for n in range(3)
    ]
    assert replies == [201, 201, 429]
