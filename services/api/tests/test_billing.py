"""Plans, their limits, and the record of what was billed and paid."""

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, update

from app import billing
from app.models import (
    AuditLog,
    Engine,
    Invitation,
    JobStatus,
    Organization,
    Plan,
    Project,
    Role,
    SimulationJob,
    Subscription,
    User,
    utcnow,
)
from tests.conftest import inbox, mailed_token

PLAN = {
    "name": "Studio",
    "description": "For a small practice.",
    "price": "4999.00",
    "currency": "INR",
    "interval": "month",
    "max_members": 3,
    "max_projects": 2,
    "max_runs_a_month": 5,
    "max_storage_mb": 1,
}
INVOICE = {
    "kind": "invoice", "number": "UC-2026-001", "amount": "4999.00", "currency": "INR",
    "issued_on": "2026-12-01", "due_on": "2026-12-15", "note": "December",
}  # fmt: skip
ADMIN = "/api/v1/admin"


@pytest.fixture
def platform(person, db):
    """Someone who runs the platform."""
    boss = person("Meera")
    db.execute(update(User).where(User.id == boss.id).values(is_platform_admin=True))
    db.commit()
    return boss


def plan(platform, **changes) -> dict:
    made = platform.http.post(f"{ADMIN}/plans", json={**PLAN, **changes})
    assert made.status_code == 201, made.text
    return made.json()


def subscribe(platform, customer, chosen: dict, ends_on: str | None = None):
    body = {"plan_id": chosen["id"], "ends_on": ends_on}
    done = platform.http.put(f"{ADMIN}/organizations/{customer.organization_id}/subscription", json=body)
    assert done.status_code == 200, done.text
    return done.json()


def url(customer, rest: str = "") -> str:
    return f"/api/v1/organizations/{customer.organization_id}{rest}"


def seen(customer) -> dict:
    answer = customer.http.get(url(customer, "/subscription"))
    assert answer.status_code == 200, answer.text
    return answer.json()


def new_project(customer, name="House"):
    return customer.http.post(url(customer, "/projects"), json={"name": name, "type": "building_design"})


def upload(customer, project: dict, size: int):
    # A PDF is known by its first bytes
    file = ("plan.pdf", b"%PDF-1.7\n" + b"0" * (size - 9), "application/pdf")
    return customer.http.post(f"/api/v1/projects/{project['id']}/files", files={"file": file})


# Plans


def test_without_plans_nothing_is_limited(person, project):
    asha = person()
    project(asha)
    now = seen(asha)
    assert now["plan"] is None and now["offered"] == [] and now["ends_on"] is None
    assert now["usage"] == {"members": 1, "projects": 1, "runs_this_month": 0, "storage_bytes": 0}


def test_only_platform_administrators_manage_plans(person, platform):
    asha, made = person(), plan(platform)
    organization = f"{ADMIN}/organizations/{asha.organization_id}"
    for method, path, body in (
        ("GET", f"{ADMIN}/plans", None),
        ("GET", f"{ADMIN}/organizations", None),
        ("POST", f"{ADMIN}/plans", PLAN),
        ("PATCH", f"{ADMIN}/plans/{made['id']}", {"name": "Free for me"}),
        ("GET", organization, None),
        ("PUT", f"{organization}/subscription", {"plan_id": made["id"]}),
        ("POST", f"{organization}/billing-records", INVOICE),
        ("POST", f"{organization}/billing-records/{uuid.uuid4()}/void", {"reason": "x"}),
    ):
        assert asha.http.request(method, path, json=body).status_code == 403, (method, path)


@pytest.mark.parametrize(
    "wrong",
    [
        {"price": "-1"},
        {"price": "1.234"},
        {"price": "NaN"},
        {"currency": "rupees"},
        {"currency": "inr"},
        {"interval": "decade"},
        {"max_members": 0},
        {"max_projects": -1},
        {"name": "  "},
    ],
)
def test_a_plan_has_to_make_sense(platform, wrong):
    assert platform.http.post(f"{ADMIN}/plans", json={**PLAN, **wrong}).status_code == 422


def test_there_is_one_plan_for_everybody_who_has_none(person, platform):
    asha = person()
    first = plan(platform, name="Free", price="0", is_default=True)
    assert seen(asha)["plan"]["name"] == "Free"
    second = plan(platform, name="Trial", price="0", is_default=True)
    assert seen(asha)["plan"]["id"] == second["id"]
    listed = platform.http.get(f"{ADMIN}/plans").json()["items"]
    assert {p["name"]: p["is_default"] for p in listed} == {"Free": False, "Trial": True}
    assert first["max_members"] == 3 and first["max_storage_mb"] == 1
    again = platform.http.patch(f"{ADMIN}/plans/{first['id']}", json={"is_default": True})
    assert again.status_code == 200 and seen(asha)["plan"]["name"] == "Free"


def test_a_plan_name_is_used_once(platform):
    plan(platform)
    other = plan(platform, name="Large")
    for again in (
        platform.http.post(f"{ADMIN}/plans", json=PLAN),
        platform.http.patch(f"{ADMIN}/plans/{other['id']}", json={"name": "Studio"}),
    ):
        assert again.status_code == 409 and again.json()["detail"] == "There is already a plan called Studio."


def test_a_retired_plan_is_no_longer_offered_but_keeps_its_customers(person, platform):
    asha = person()
    old, new = plan(platform, name="Old"), plan(platform, name="New")
    subscribe(platform, asha, old)
    changed = platform.http.patch(f"{ADMIN}/plans/{old['id']}", json={"retired": True})
    assert changed.status_code == 200 and changed.json()["retired"]
    now = seen(asha)
    assert now["plan"]["name"] == "Old" and [p["name"] for p in now["offered"]] == ["New"]
    other = person("Ravi")
    path = f"{ADMIN}/organizations/{other.organization_id}/subscription"
    assert platform.http.put(path, json={"plan_id": old["id"]}).status_code == 409
    subscribe(platform, asha, old, ends_on=(utcnow().date() + timedelta(days=9)).isoformat())  # still theirs
    # The plan for everybody can't be retired, or new customers would have no limits at all
    platform.http.patch(f"{ADMIN}/plans/{new['id']}", json={"is_default": True})
    refused = platform.http.patch(f"{ADMIN}/plans/{new['id']}", json={"retired": True})
    assert refused.status_code == 409 and "Choose another for them first" in refused.json()["detail"]


# Limits


def test_projects_are_limited(person, platform):
    asha = person()
    subscribe(platform, asha, plan(platform))
    first, _ = new_project(asha, "One").json(), new_project(asha, "Two")
    refused = new_project(asha, "Three")
    assert refused.status_code == 402
    assert refused.json()["detail"] == (
        "Your plan, Studio, includes 2 active projects, and 2 in use. "
        "Archive one, or have an owner ask for another plan on the Subscription page."
    )
    assert asha.http.post(f"/api/v1/projects/{first['id']}/archive").status_code == 200
    assert new_project(asha, "Three").status_code == 201
    assert asha.http.post(f"/api/v1/projects/{first['id']}/restore").status_code == 402


def test_people_are_limited_when_invited_and_when_they_accept(person, platform, join, db):
    asha, ravi = person(), person("Ravi")
    subscribe(platform, asha, plan(platform, max_members=2))

    def invite(email: str):
        return asha.http.post(url(asha, "/invitations"), json={"email": email, "role": "viewer"})

    assert invite(ravi.email).status_code == 201
    assert invite(ravi.email).status_code == 201, "sending it again takes no second place"
    refused = invite("someone@example.com")
    assert refused.status_code == 402 and "includes 2 people" in refused.json()["detail"]
    late = db.scalar(select(Invitation).where(Invitation.email == ravi.email))
    late.expires_at, until = utcnow() - timedelta(minutes=1), late.expires_at
    db.commit()
    assert invite("someone@example.com").status_code == 201, "an invitation that ran out holds no place"
    db.execute(delete(Invitation).where(Invitation.email == "someone@example.com"))
    late.expires_at = until
    db.commit()
    token = mailed_token(ravi.email, "accept-invitation")
    join(person("Zoya"), asha.organization_id, Role.VIEWER)  # the last place is taken meanwhile
    accepted = ravi.http.post("/api/v1/invitations/accept", json={"token": token})
    assert accepted.status_code == 402


def test_storage_is_limited(person, platform, project):
    asha = person()
    subscribe(platform, asha, plan(platform))
    house = project(asha)
    assert upload(asha, house, 700_000).status_code == 201
    refused = upload(asha, house, 700_000)
    assert refused.status_code == 402 and "includes 1 MB of files" in refused.json()["detail"]
    assert upload(asha, house, 1024 * 1024 - 700_000).status_code == 201, "up to the last byte"
    assert seen(asha)["usage"]["storage_bytes"] == 1024 * 1024


def jobs(db, project: dict, count: int, status=JobStatus.COMPLETED, engine=Engine.CITY, **changes) -> None:
    """Runs that need no design. The limit counts every kind alike."""
    same = {"settings": {}, "input_key": "x", "input_sha256": "0" * 64, **changes}
    for _ in range(count):
        db.add(SimulationJob(project_id=uuid.UUID(project["id"]), engine=engine, status=status, **same))
    db.commit()


def test_simulations_are_counted_by_the_month(person, platform, project, db):
    asha = person()
    subscribe(platform, asha, plan(platform))
    house = project(asha)
    month = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    jobs(db, house, 4)
    jobs(db, house, 3, created_at=month - timedelta(seconds=1))
    jobs(db, house, 2, status=JobStatus.FAILED)
    jobs(db, house, 2, status=JobStatus.CANCELLED)
    jobs(db, house, 2, engine=Engine.REPORT)
    assert seen(asha)["usage"]["runs_this_month"] == 4, "not last month's, failed ones or reports"
    row = db.get_one(Project, uuid.UUID(house["id"]))
    billing.check(db, row.organization_id, "runs")  # the fifth
    jobs(db, house, 1, status=JobStatus.QUEUED)
    with pytest.raises(Exception, match="includes 5 simulations a month"):
        billing.check(db, row.organization_id, "runs")


def test_every_way_to_start_a_simulation_asks_for_a_place(person, platform, project, db):
    asha = person()
    subscribe(platform, asha, plan(platform, max_runs_a_month=0))
    house = project(asha)
    study = {
        "name": "City", "box": [85.1, 25.5, 85.2, 25.6], "months": [3, 5], "years": [2023, 2025],
        "earlier_years": None, "cell_m": 480,
    }  # fmt: skip
    refused = asha.http.post(f"/api/v1/projects/{house['id']}/heat-maps", json=study)
    assert refused.status_code == 402, refused.text
    assert "includes 0 simulations a month" in refused.json()["detail"]


def test_two_people_cannot_both_take_the_last_place(database):
    """Needs two real connections, so its rows are really saved and then removed."""
    from app.db import SessionLocal

    with SessionLocal(expire_on_commit=False) as db:
        organization = Organization(name="Race")
        only = Plan(**{**PLAN, "name": f"Race {uuid.uuid4().hex}", "max_projects": 1})
        db.add_all([organization, only])
        db.flush()
        db.add(Subscription(organization_id=organization.id, plan_id=only.id))
        db.commit()
    ready = threading.Barrier(2)

    def create() -> bool:
        with SessionLocal() as db:
            ready.wait()
            try:
                billing.check(db, organization.id, "projects")
            except HTTPException:
                return False
            time.sleep(0.2)  # the other one looks now, before this one is saved
            db.add(Project(organization_id=organization.id, name="Race", type="building_design"))
            db.commit()
            return True

    try:
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(lambda _: create(), range(2))) == [False, True]
    finally:
        with SessionLocal() as db:
            for column, id in (
                (Project.organization_id, organization.id),
                (Subscription.organization_id, organization.id),
                (Organization.id, organization.id),
                (Plan.id, only.id),
            ):
                db.execute(delete(column.class_).where(column == id))
            db.commit()


def test_a_smaller_plan_takes_nothing_away(person, platform, project):
    asha = person()
    for name in ("One", "Two", "Three"):
        project(asha, name)
    subscribe(platform, asha, plan(platform, max_projects=1))
    listed = asha.http.get(url(asha, "/projects")).json()
    assert listed["total"] == 3
    renamed = asha.http.patch(f"/api/v1/projects/{listed['items'][0]['id']}", json={"name": "Still mine"})
    assert renamed.status_code == 200
    assert new_project(asha, "Four").status_code == 402


def test_an_ended_subscription_falls_back_to_the_plan_for_everybody(person, platform):
    asha = person()
    big, today = plan(platform, name="Big", max_projects=None), utcnow().date()
    subscribe(platform, asha, big, ends_on=today.isoformat())
    assert seen(asha)["plan"]["name"] == "Big" and not seen(asha)["ended"], "the last day counts"
    subscribe(platform, asha, big, ends_on=(today - timedelta(days=1)).isoformat())
    now = seen(asha)
    assert now["plan"]["name"] == "Big" and now["ended"], "with no other plan, its limits stay"
    plan(platform, name="Free", price="0", max_projects=1, is_default=True)
    now = seen(asha)
    assert now["plan"]["name"] == "Free" and now["ended"] and now["ended_plan"] == "Big"


# Asking for a plan


def test_an_owner_asks_and_the_platform_decides(person, platform, db):
    asha = person()
    chosen = plan(platform)
    asked = asha.http.post(url(asha, "/subscription/request"), json={"plan_id": chosen["id"]})
    assert asked.status_code == 200 and asked.json()["requested"]["name"] == "Studio"
    assert asked.json()["plan"] is None, "asking changes nothing yet"
    assert any("Studio" in body and "Asha" in body for body in inbox(platform.email))
    row = next(
        o
        for o in platform.http.get(f"{ADMIN}/organizations", params={"requests": True}).json()["items"]
        if o["id"] == asha.organization_id
    )
    assert row["requested"] == "Studio" and row["plan"] is None
    subscribe(platform, asha, chosen)
    now = seen(asha)
    assert now["plan"]["name"] == "Studio" and now["requested"] is None
    assert any("Studio" in body for body in inbox(asha.email))
    logged = db.scalars(select(AuditLog).where(AuditLog.organization_id == uuid.UUID(asha.organization_id)))
    assert {"subscription.requested", "subscription.changed"} <= {e.action for e in logged}


def test_a_request_can_be_withdrawn(person, platform):
    asha = person()
    chosen = plan(platform)
    asha.http.post(url(asha, "/subscription/request"), json={"plan_id": chosen["id"]})
    assert asha.http.delete(url(asha, "/subscription/request")).json()["requested"] is None


def test_requests_have_an_end(person, platform):
    asha, chosen = person(), plan(platform)
    answers = [
        asha.http.post(url(asha, "/subscription/request"), json={"plan_id": chosen["id"]}).status_code
        for _ in range(11)
    ]
    assert answers == [200] * 10 + [429]


def test_only_plans_on_offer_can_be_asked_for(person, platform):
    asha = person()
    retired = plan(platform)
    platform.http.patch(f"{ADMIN}/plans/{retired['id']}", json={"retired": True})
    for id in (retired["id"], str(uuid.uuid4())):
        asked = asha.http.post(url(asha, "/subscription/request"), json={"plan_id": id})
        assert asked.status_code == 404


@pytest.mark.parametrize("role", list(Role))
def test_who_sees_the_subscription(person, platform, join, role):
    asha = person()
    chosen = plan(platform)
    member = join(person("Ravi"), asha.organization_id, role)
    allowed = role in (Role.OWNER, Role.ADMIN)
    path = f"/api/v1/organizations/{asha.organization_id}/subscription"
    assert member.http.get(path).status_code == (200 if allowed else 403)
    asked = member.http.post(f"{path}/request", json={"plan_id": chosen["id"]})
    assert asked.status_code == (200 if allowed else 403)
    assert member.http.delete(f"{path}/request").status_code == (200 if allowed else 403)
    assert person("Stranger").http.get(path).status_code == 404


# Records of money


def money(platform, customer, **changes):
    path = f"{ADMIN}/organizations/{customer.organization_id}/billing-records"
    return platform.http.post(path, json={**INVOICE, **changes})


def test_invoices_and_payments_add_up(person, platform):
    asha = person()
    assert money(platform, asha).status_code == 201
    assert seen(asha)["balance"] == [{"currency": "INR", "due": "4999.00"}]
    paid = {"kind": "payment", "number": "UTR 77", "due_on": None}
    assert money(platform, asha, **paid, amount="2000.10").status_code == 201
    money(platform, asha, number="UC-2", amount="10.00", currency="USD")
    now = seen(asha)
    assert now["balance"] == [{"currency": "INR", "due": "2998.90"}, {"currency": "USD", "due": "10.00"}]
    assert {(r["kind"], r["number"], r["amount"]) for r in now["records"]} == {
        ("invoice", "UC-2026-001", "4999.00"),
        ("payment", "UTR 77", "2000.10"),
        ("invoice", "UC-2", "10.00"),
    }
    assert seen(person("Ravi"))["records"] == []


def test_a_mistake_is_marked_and_never_erased(person, platform):
    asha = person()
    wrong = money(platform, asha).json()
    path = f"{ADMIN}/organizations/{asha.organization_id}/billing-records/{wrong['id']}/void"
    assert platform.http.post(path, json={"reason": ""}).status_code == 422
    done = platform.http.post(path, json={"reason": "Wrong customer"})
    assert done.status_code == 200 and done.json()["void_reason"] == "Wrong customer"
    assert platform.http.post(path, json={"reason": "Again"}).status_code == 409
    now = seen(asha)
    assert now["balance"] == [] and now["records"][0]["void_reason"] == "Wrong customer"
    ravi = person("Ravi")
    elsewhere = path.replace(asha.organization_id, ravi.organization_id)
    assert platform.http.post(elsewhere, json={"reason": "x"}).status_code == 404


@pytest.mark.parametrize(
    "wrong",
    [
        {"amount": "0"},
        {"amount": "-5"},
        {"amount": "1.005"},
        {"kind": "gift"},
        {"number": ""},
        {"due_on": "2026-11-01"},
        {"kind": "payment"},  # a payment has no day it is due
    ],
)
def test_a_record_has_to_make_sense(person, platform, wrong):
    assert money(platform, person(), **wrong).status_code == 422


def test_an_invoice_number_is_used_once(person, platform):
    asha, ravi = person(), person("Ravi")
    assert money(platform, asha).status_code == 201
    again = money(platform, ravi)
    assert again.status_code == 409 and "UC-2026-001" in again.json()["detail"]


# The platform's list of customers


def test_the_list_shows_use_but_no_project(person, platform, project):
    asha = person("Asha")
    project(asha, "Secret tower")
    subscribe(platform, asha, plan(platform))
    found = platform.http.get(f"{ADMIN}/organizations", params={"q": "asha"}).json()
    row = next(o for o in found["items"] if o["id"] == asha.organization_id)
    assert (row["projects"], row["members"], row["plan"], row["runs_this_month"]) == (1, 1, "Studio", 0)
    one = platform.http.get(f"{ADMIN}/organizations/{asha.organization_id}")
    assert one.status_code == 200 and one.json()["subscription"]["plan"]["name"] == "Studio"
    assert "Secret tower" not in one.text and "Secret tower" not in str(found)
    assert one.json()["owners"] == [{"name": "Asha", "email": asha.email}]
    assert platform.http.get(f"{ADMIN}/organizations/{uuid.uuid4()}").status_code == 404


def test_the_list_counts_each_customer_alone(person, platform, project, db):
    asha, ravi = person("Asha"), person("Ravi")
    for customer, runs, size in ((asha, 3, 2000), (ravi, 1, 500)):
        house = project(customer)
        jobs(db, house, runs)
        assert upload(customer, house, size).status_code == 201
    rows = {o["id"]: o for o in platform.http.get(f"{ADMIN}/organizations?limit=100").json()["items"]}
    for customer, runs, size in ((asha, 3, 2000), (ravi, 1, 500)):
        now = {"members": 1, "projects": 1, "runs_this_month": runs, "storage_bytes": size}
        row = rows[customer.organization_id]
        assert {k: row[k] for k in now} == now == seen(customer)["usage"]


def test_customers_are_found_by_name_email_or_request(person, platform):
    asha, ravi = person(), person("Ravi")
    asha.http.patch(url(asha), json={"name": f"Studio {asha.id} 100%"})
    ravi.http.post(url(ravi, "/subscription/request"), json={"plan_id": plan(platform)["id"]})

    def found(**params) -> set[str]:
        items = platform.http.get(f"{ADMIN}/organizations", params=params).json()["items"]
        return {o["id"] for o in items}

    assert found(q=asha.id.upper()) == {asha.organization_id}
    assert found(q=ravi.email) == {ravi.organization_id}
    assert found(q=f"{asha.id} 1__%") == set(), "signs with a meaning in SQL are only signs"
    assert found(requests=True) == {ravi.organization_id}
    assert found(q=asha.email, requests=True) == set()
