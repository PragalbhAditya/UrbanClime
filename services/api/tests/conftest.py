"""Tests run against the real PostgreSQL, Redis, storage and Mailpit from docker-compose.yml.

Each parallel worker gets its own database and Redis index. Each test runs inside a transaction that is
rolled back, so tests can't affect each other or the development data.
"""

import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx2 as httpx
import pytest
from dotenv import dotenv_values

# Set before anything from `app` is imported: importing it reads the settings.
ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
_worker = int(os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw"))
_env = {**dotenv_values(ROOT_ENV), **os.environ}
os.environ["DATABASE_URL"] = f"{_env['DATABASE_URL'].rsplit('/', 1)[0]}/urbanclime_test_{_worker}"
os.environ["REDIS_URL"] = f"{_env['REDIS_URL'].rsplit('/', 1)[0]}/{_worker + 1}"
_cache_url = _env.get("CACHE_URL", "redis://localhost:6381/0")
os.environ["CACHE_URL"] = f"{_cache_url.rsplit('/', 1)[0]}/{_worker + 1}"
os.environ["S3_BUCKET"] = "urbanclime-test"
os.environ.setdefault("ENGINE_ENERGYPLUS", str(Path(__file__).resolve().parents[1] / ".energyplus"))
os.environ.setdefault("ENGINE_SOLWEIG", str(Path(__file__).resolve().parents[2] / "solweig"))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text, update  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import engine, get_db  # noqa: E402
from app.models import Membership, ProjectMember, Role, User, utcnow  # noqa: E402

MAILPIT = f"http://{settings.smtp_host}:8025/api/v1"
PASSWORD = "correct horse battery"


def recreate_database() -> None:
    name = engine.url.database or ""
    if not name.startswith("urbanclime_test_"):
        raise RuntimeError(f"refusing to erase {name!r}: tests may only use their own databases")
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{engine.url.database}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{engine.url.database}"'))
    admin.dispose()


@pytest.fixture(scope="session")
def database():
    recreate_database()
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def connection(database):
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.fixture
def db(connection):
    with Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
        yield session


@pytest.fixture
def app(connection):
    from app.external import cache
    from app.main import app
    from app.rate_limit import redis
    from app.storage import ensure_bucket

    def one_request():
        with Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
            app.state.session = session
            yield session
            session.commit()

    ensure_bucket()
    redis.flushdb()
    cache.flushdb()
    app.dependency_overrides[get_db] = one_request
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
def browser(app):
    """A signed-out browser on our own site. Call it again for a second, separate browser."""

    def new() -> TestClient:
        return TestClient(app, base_url=settings.web_origin, headers={"Origin": settings.web_origin})

    return new


@dataclass
class Person:
    http: TestClient
    id: str
    email: str
    organization_id: str
    extra: dict = field(default_factory=dict)


@pytest.fixture
def person(browser, db):
    """Register someone through the API. Their email counts as verified unless told otherwise."""

    def register(name: str = "Asha", *, verified: bool = True) -> Person:
        http = browser()
        email = f"{name.lower()}-{uuid.uuid4().hex[:12]}@example.com"
        response = http.post(
            "/api/v1/auth/register", json={"name": name, "email": email, "password": PASSWORD}
        )
        assert response.status_code == 201, response.text
        body = response.json()
        if verified:
            db.execute(update(User).where(User.id == body["id"]).values(email_verified_at=utcnow()))
            db.commit()
        return Person(http, body["id"], email, body["organizations"][0]["id"])

    return register


@pytest.fixture
def join(db):
    """Put an existing person in someone else's organization with a role."""

    def add(member: Person, organization_id: str, role: Role) -> Person:
        db.add(
            Membership(organization_id=uuid.UUID(organization_id), user_id=uuid.UUID(member.id), role=role)
        )
        db.commit()
        return member

    return add


@pytest.fixture
def assign(db):
    def add(member: Person, project: dict) -> None:
        db.add(
            ProjectMember(
                project_id=uuid.UUID(project["id"]),
                organization_id=uuid.UUID(project["organization_id"]),
                user_id=uuid.UUID(member.id),
            )
        )
        db.commit()

    return add


@pytest.fixture
def project():
    def create(owner: Person, name: str = "Patna campus", type: str = "building_design") -> dict:
        response = owner.http.post(
            f"/api/v1/organizations/{owner.organization_id}/projects", json={"name": name, "type": type}
        )
        assert response.status_code == 201, response.text
        return response.json()

    return create


def inbox(email: str) -> list[str]:
    """Bodies of the messages Mailpit received for this address, newest first."""
    found = httpx.get(f"{MAILPIT}/search", params={"query": f'to:"{email}"'}).json()["messages"]
    return [httpx.get(f"{MAILPIT}/message/{m['ID']}").json()["Text"] for m in found]


def mailed_token(email: str, page: str) -> str:
    for body in inbox(email):
        if match := re.search(rf"{re.escape(settings.web_origin)}/{page}#token=([\w-]+)", body):
            return match.group(1)
    raise AssertionError(f"no {page} link was mailed to {email}")
