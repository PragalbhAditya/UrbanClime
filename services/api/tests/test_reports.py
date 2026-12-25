"""Reports: everything in them comes from the project, and the same input always gives the same file."""

import hashlib
import io
import json
import zipfile

import httpx2 as httpx
import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app import storage
from app.models import AuditLog, JobStatus, Plan, Role, SimulationJob
from tests.test_comparison import ENERGY, ask, finish, two  # noqa: F401 -- fixtures
from tests.test_design import put
from tests.test_simulations import SOLAR, studio, work, year  # noqa: F401 -- fixtures
from tests.test_simulations import url as simulations

BODY = {"title": "Two houses compared", "parts": ["site", "architecture", "climate"]}


def url(project, report=None, rest=""):
    return f"/api/v1/projects/{project['id']}/reports" + (f"/{report['id']}{rest}" if report else "")


def make(person, project, *designs, status=201, **changes):
    body = {**BODY, "design_ids": [d["id"] for d in designs], **changes}
    response = person.http.post(url(project), json=body)
    assert response.status_code == status, response.text
    return response.json()


def given(db, report):
    job = db.get(SimulationJob, report["id"])
    return json.loads(storage.get(job.input_key).read())


def download(person, project, report, name):
    found = person.http.get(url(project, report, f"/download/{name}"), follow_redirects=False)
    assert found.status_code == 307, found.text
    return httpx.get(found.headers["location"])


def words(content):
    return " ".join(" ".join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages).split())


def test_reports_need_no_place_in_the_plan(two, db):  # noqa: F811
    asha, campus, first, _ = two
    none = Plan(name="None", price=0, currency="INR", interval="month", max_runs_a_month=0, is_default=True)
    db.add(none)
    db.commit()
    asked = {"design_id": first["id"], "settings": SOLAR}
    assert asha.http.post(simulations(campus), json=asked).status_code == 402
    report = make(asha, campus, first)
    assert asha.http.post(url(campus, report, "/cancel")).status_code == 200
    assert asha.http.post(url(campus, report, "/retry")).status_code == 201


def test_a_customer_can_export_a_professional_report(two, work, db, year):  # noqa: F811
    """The acceptance criterion of Phase 12, with real engines for the sun and the heat."""
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    for design in (first, second):
        assert work(ask(asha, campus, design, SOLAR)).status == JobStatus.COMPLETED
    assert work(ask(asha, campus, first, settings)).status == JobStatus.COMPLETED
    report = make(asha, campus, first, second, parts=[*BODY["parts"], "comparison"], prepared_for="Ravi & Co")
    assert (report["title"], report["status"], report["engine"]) == (
        "Two houses compared",
        "queued",
        "report",
    )

    done = work(report)
    assert done.status == JobStatus.COMPLETED, done.error
    shown = asha.http.get(url(campus, report)).json()
    assert {o["name"] for o in shown["outputs"]} == {"input.json", "report.pdf", "data.zip"}
    pdf = download(asha, campus, report, "report.pdf")
    assert "filename*=UTF-8''Two%20houses%20compared.pdf" in pdf.headers["content-disposition"]
    assert pdf.content[:5] == b"%PDF-"
    text = words(pdf.content)
    for expected in (
        *("Two houses compared", "Ravi & Co", "Patna campus", "Option A", "Option B", "Living room"),
        *("UrbanClime solar geometry", "EnergyPlus 26.2.0", "Limits", "Heat in rooms was not calculated"),
    ):
        assert expected in text, expected
    assert PdfReader(io.BytesIO(pdf.content)).metadata.title == "Two houses compared"
    data = zipfile.ZipFile(io.BytesIO(download(asha, campus, report, "data.zip").content))
    assert {"README.txt", "rooms.csv", "runs.csv"} <= set(data.namelist())


def test_the_same_input_gives_exactly_the_same_files(studio, work):  # noqa: F811
    asha, campus, design = studio
    first = make(asha, campus, design)
    assert work(first).status == JobStatus.COMPLETED
    again = asha.http.post(url(campus, first, "/retry"))
    assert again.status_code == 201, again.text
    assert work(again.json()).status == JobStatus.COMPLETED
    one, other = (
        {o["name"]: o["sha256"] for o in asha.http.get(url(campus, r)).json()["outputs"]}
        for r in (first, again.json())
    )
    assert one == other and len(one) == 3


def test_later_changes_do_not_reach_a_report(studio, work, db):  # noqa: F811
    asha, campus, design = studio
    report = make(asha, campus, design)
    data = asha.http.get(f"/api/v1/projects/{campus['id']}/designs/{design['id']}").json()["scene"]
    data["buildings"][0]["storeys"][0]["rooms"][0]["name"] = "Ballroom"
    assert put(asha, campus, design, data, base=2).status_code == 200
    assert work(report).status == JobStatus.COMPLETED
    text = words(download(asha, campus, report, "report.pdf").content)
    assert "Living room" in text and "Ballroom" not in text


def test_only_finished_results_of_the_design_as_it_is_now_are_used(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    old = finish(db, ask(asha, campus, first, settings))
    data = {**first["scene"]}
    assert put(asha, campus, first, data, base=2).status_code == 200
    kept = finish(db, ask(asha, campus, second, settings))
    ask(asha, campus, first, settings)  # still waiting
    runs = given(db, make(asha, campus, first, second))["runs"]
    assert [(r["design"], r["study"], r["id"]) for r in runs] == [(1, "energy", str(kept.id))]
    assert str(old.id) not in json.dumps(runs)
    (run,) = runs
    assert run["summary"] == ENERGY and run["input_sha256"] == kept.input_sha256
    assert run["compared"] is True and run["engine_name"] == "An engine"


def test_what_a_report_reads_is_checked_again(studio, work, db):  # noqa: F811
    """The files of its simulations are fetched by checksum, so nobody can swap them."""
    asha, campus, design = studio
    sun = work(ask(asha, campus, design, SOLAR))
    report = make(asha, campus, design)
    files = given(db, report)["files"]
    (name,) = files
    stored = next(o for o in sun.outputs if o.name == "surfaces.json")
    assert files[name] == {"key": stored.storage_key, "sha256": stored.sha256}
    swapped = b'{"surfaces": []}'
    storage.put(stored.storage_key, io.BytesIO(swapped), len(swapped), "application/json")
    failed = work(report)
    assert failed.status == JobStatus.FAILED and "checksum" in failed.error
    assert hashlib.sha256(swapped).hexdigest() != stored.sha256


def test_who_may_make_and_read_reports(studio, person, project, join, assign, work):  # noqa: F811
    asha, campus, design = studio
    viewer, analyst = (join(person(n), asha.organization_id, r) for n, r in
                       (("Ravi", Role.VIEWER), ("Mina", Role.ANALYST)))  # fmt: skip
    stranger = person("Zoya")
    report = make(asha, campus, design)
    assert work(report).status == JobStatus.COMPLETED
    for someone in (viewer, stranger):
        assert someone.http.get(url(campus)).status_code == 404
        assert someone.http.get(url(campus, report, "/download/report.pdf")).status_code == 404
    assign(viewer, campus)
    assign(analyst, campus)
    assert [r["id"] for r in viewer.http.get(url(campus)).json()["items"]] == [report["id"]]
    assert download(viewer, campus, report, "report.pdf").status_code == 200
    make(viewer, campus, design, status=403)
    assert viewer.http.post(url(campus, report, "/retry")).status_code == 403
    make(analyst, campus, design)
    # A report is found in its own project only.
    other = project(asha, "Another")
    assert asha.http.get(url(other, report)).status_code == 404


def test_what_cannot_be_reported_on(two, project, db):  # noqa: F811
    asha, campus, first, second = two
    make(asha, campus, first, first, status=422)
    make(asha, campus, status=422)
    make(asha, campus, first, title=" ", status=422)
    make(asha, campus, first, title="A\nB", status=422)
    make(asha, campus, first, parts=[], status=422)
    make(asha, campus, first, parts=["site", "site"], status=422)
    make(asha, campus, first, parts=["horoscope"], status=422)
    alone = make(asha, campus, first, parts=["comparison"], status=422)
    assert alone["detail"] == "Choose at least two designs to compare."
    other = project(asha, "Another")
    make(asha, other, first, status=404)
    assert asha.http.post(f"/api/v1/projects/{campus['id']}/archive").status_code == 200
    make(asha, campus, first, status=409)


def test_reports_and_simulations_do_not_mix(studio, db):  # noqa: F811
    asha, campus, design = studio
    sun = ask(asha, campus, design, SOLAR)
    report = make(asha, campus, design)
    assert [j["id"] for j in asha.http.get(simulations(campus)).json()["items"]] == [sun["id"]]
    assert asha.http.get(simulations(campus, report)).status_code == 404
    assert asha.http.get(url(campus, sun)).status_code == 404
    assert asha.http.get(f"/api/v1/projects/{campus['id']}/heat-maps/{report['id']}").status_code == 404
    listed = asha.http.get(url(campus)).json()
    assert (listed["total"], listed["working"]) == (1, False)
    finish(db, report, {})
    board = asha.http.get(f"/api/v1/organizations/{asha.organization_id}/dashboard").json()
    assert board["simulations_completed"] == 0
    (recent,) = board["recent_reports"]
    assert (recent["title"], recent["project_name"]) == ("Two houses compared", "Patna campus")
    assert recent["id"] == report["id"] and recent["project_id"] == campus["id"]


def test_the_dashboard_lists_only_finished_reports_you_can_see(studio, person, join, assign, db):  # noqa: F811
    asha, campus, design = studio
    ravi = join(person("Ravi"), asha.organization_id, Role.VIEWER)
    board = f"/api/v1/organizations/{asha.organization_id}/dashboard"
    reports = [make(asha, campus, design, title=f"Report {n}") for n in range(7)]
    assert asha.http.get(board).json()["recent_reports"] == []
    for report in reports[:6]:
        finish(db, report, {})
    assert [r["title"] for r in asha.http.get(board).json()["recent_reports"]] == [
        f"Report {n}" for n in (5, 4, 3, 2, 1)
    ]
    assert ravi.http.get(board).json()["recent_reports"] == []
    assign(ravi, campus)
    assert len(ravi.http.get(board).json()["recent_reports"]) == 5


def test_a_report_can_be_cancelled(studio, db):  # noqa: F811
    asha, campus, design = studio
    report = make(asha, campus, design)
    assert asha.http.post(url(campus, report, "/cancel")).json()["status"] == "cancelled"
    assert asha.http.get(url(campus, report, "/download/report.pdf")).status_code == 404


def test_the_input_says_where_everything_came_from(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    finish(db, ask(asha, campus, first, {"engine": "energy", "weather_id": year["id"]}))
    tree = {"kind": "tree", "geometry": {"type": "Point", "coordinates": [85.1435, 25.6175]}}
    added = asha.http.post(f"/api/v1/projects/{campus['id']}/site/features", json=tree)
    assert added.status_code == 201, added.text
    report = make(asha, campus, first, second, introduction="For the board.\nPlease read page 2.")
    found = given(db, report)
    assert found["report"]["organization"] == "Asha's workspace" and found["report"]["made_by"] == "Asha"
    assert found["project"]["name"] == "Patna campus"
    assert [(d["name"], d["revision"]) for d in found["designs"]] == [("Option A", 2), ("Option B", 1)]
    assert found["time_zone"] == "Asia/Kolkata"
    (feature,) = found["site"]["features"]
    assert (feature["origin"], feature["source"]) == ("user", "Added by Asha")
    assert abs(feature["shape"]["coordinates"][0]) < 1  # in metres from the design's origin
    assert found["site"]["measurements"]["area_m2"] == pytest.approx(11_100, rel=0.02)
    (weather,) = found["weather_years"]
    assert weather["id"] == year["id"] and weather["licence"].startswith("The data was obtained from")
    assert found["runs"][0]["weather_id"] == year["id"]
    used = {c["name"] for c in found["constructions"].values()}
    assert "Brick wall, 230 mm, plastered" in used and "Burnt clay brick" in {
        m["name"] for m in found["materials"].values()
    }
    assert found["comparison"]["designs"][1]["name"] == "Option B"
    kinds = {row.action for row in db.scalars(select(AuditLog))}
    assert "report.started" in kinds
