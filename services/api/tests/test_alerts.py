import logging
import uuid

import pytest
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisIsDown

from app import alerts
from app.config import Settings, settings

REQUEST = "0f3c9a5e7b1d4c2f8e6a0b9d7c5f3e1a"
SAFE = {
    "environment": "production",
    "web_origin": "https://urbanclime.example",
    "s3_public_url": "https://files.urbanclime.example",
    "database_url": "postgresql+psycopg://urbanclime:7f3a@db/urbanclime",
    "s3_access_key": "a81c",
    "s3_secret_key": "99e0",
}


@pytest.fixture
def mailed(monkeypatch, app):
    """What is mailed, with the handler that production uses."""
    sent = []
    monkeypatch.setattr(settings, "error_emails_to", "ops@example.com, second@example.com")
    monkeypatch.setattr(alerts, "send_mail", lambda *mail: sent.append(mail))
    log = logging.getLogger("urbanclime")
    before = list(log.handlers)
    alerts.watch(wait=True)
    yield sent
    log.handlers = before


def crash(secret: str) -> None:
    raise ValueError(f"nobody should read {secret}")


def fail(name="urbanclime.http", secret="Asha lives at 12 Station Road"):
    try:
        crash(secret)
    except ValueError:
        logging.getLogger(name).exception("request failed id=%s", REQUEST)


def test_an_error_is_mailed_with_its_place_but_without_personal_details(mailed):
    fail()
    assert [to for to, _, _ in mailed] == ["ops@example.com", "second@example.com"]
    _, subject, body = mailed[0]
    assert subject == "UrbanClime error: ValueError in urbanclime.http"
    assert f"request failed id={REQUEST}" in body and "test_alerts.py" in body and "in crash" in body
    assert "Station Road" not in subject + body


def test_the_same_error_is_mailed_once_an_hour(mailed):
    fail()
    fail()
    assert len(mailed) == 2  # one for each address
    logging.getLogger("urbanclime.worker").error("job=%s its process was killed", 7)
    logging.getLogger("urbanclime.worker").error("job=%s its process was killed", 8)
    assert len(mailed) == 4 and "job=7" in mailed[2][2]


def test_what_an_engine_said_stays_in_the_log(mailed):
    job, said = uuid.uuid4(), "Asha's bedroom has no window"
    logging.getLogger("urbanclime.worker").error("job=%s engine said: %s", job, said)
    body = mailed[0][2]
    assert f"job={job} engine said: …" in body and "bedroom" not in body


def test_without_redis_it_still_mails_and_only_once(mailed, monkeypatch):
    def down(*_, **__):
        raise RedisIsDown("no route")

    monkeypatch.setattr(alerts.redis, "set", down)
    monkeypatch.setattr(alerts, "_seen", {})
    fail()
    fail()
    assert len(mailed) == 2


def test_warnings_and_failing_mail_are_not_mailed(mailed):
    logging.getLogger("urbanclime.http").warning("conflicting change")
    fail("urbanclime.mail")  # or a broken mail server would mail about itself for ever
    assert mailed == []


def test_nothing_is_mailed_without_an_address(monkeypatch):
    monkeypatch.setattr(settings, "error_emails_to", "")
    log = logging.getLogger("urbanclime")
    before = list(log.handlers)
    alerts.watch()
    assert log.handlers == before


def test_a_failing_request_is_mailed(mailed, person, monkeypatch):
    asha = person()
    monkeypatch.setattr("app.routes.dashboard.require_membership", lambda *_: crash("a secret"))
    answer = asha.http.get(f"/api/v1/organizations/{asha.organization_id}/dashboard")
    assert answer.status_code == 500 and "secret" not in answer.text
    assert answer.headers["X-Request-ID"] in mailed[0][2]


def test_production_accepts_safe_settings():
    assert Settings(**SAFE).environment == "production"


@pytest.mark.parametrize(
    ("unsafe", "said"),
    [
        ({"web_origin": "http://urbanclime.example"}, "WEB_ORIGIN has to start with https"),
        ({"s3_public_url": "http://files.example"}, "S3_PUBLIC_URL has to start with https"),
        ({"database_url": "postgresql+psycopg://urbanclime:urbanclime-dev@db/x"}, "DATABASE_URL"),
        ({"s3_access_key": "urbanclime-dev"}, "S3_ACCESS_KEY"),
        ({"s3_secret_key": "urbanclime-dev-secret"}, "S3_SECRET_KEY"),
    ],
)
def test_production_refuses_unsafe_settings(unsafe, said):
    with pytest.raises(ValidationError, match=said) as refused:
        Settings(**{**SAFE, **unsafe})
    assert "input_value" not in str(refused.value), "passwords stay out of the logs"
    Settings(**{**SAFE, **unsafe, "environment": "development"})
