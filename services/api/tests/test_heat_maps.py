"""Asking for a city heat study: what may be asked, who may ask, and what is kept with it."""

import json
import uuid
from datetime import date

import pytest

from app.config import settings
from app.models import JobStatus, Role, SimulationJob
from tests.sky import BOX, SECRET, Sky
from tests.test_city import EARLIER, RECENT
from tests.test_simulations import studio, work  # noqa: F401 -- fixtures

ASKED = {
    "name": "Patna",
    "box": BOX,
    "months": [4, 5],
    "years": [2024, 2026],
    "earlier_years": [2014, 2016],
    "cell_m": 480,
}


def url(project, study=None, rest=""):
    return f"/api/v1/projects/{project['id']}/heat-maps" + (f"/{study['id']}{rest}" if study else "")


def ask(person, project, status=201, **changes):
    response = person.http.post(url(project), json={**ASKED, **changes})
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def town(tmp_path, monkeypatch):
    sky = Sky(tmp_path)
    sky.map()
    for day, warmth in RECENT + EARLIER:
        sky.take(day, warmth)
    monkeypatch.setattr(settings, "landsat_catalogue_url", sky.sources["catalogue"])
    monkeypatch.setattr(settings, "landsat_token_url", sky.sources["token"])
    monkeypatch.setattr(settings, "landsat_files_url", sky.sources["files"])
    monkeypatch.setattr(settings, "land_cover_url", sky.sources["land_cover"])
    monkeypatch.setattr(settings, "population_url", sky.sources["population"])
    yield sky
    sky.server.shutdown()


def test_a_study_runs_from_request_to_a_traceable_dataset(person, project, work, town, db):  # noqa: F811
    asha = person()
    city = project(asha, "Patna heat", "urban_heat_study")
    study = ask(asha, city)
    assert (study["status"], study["name"]) == ("queued", "Patna")

    job = work(study)
    assert job.status == JobStatus.COMPLETED, job.error
    done = asha.http.get(url(city, study)).json()
    assert done["validation"] == "unvalidated" and "GDAL" in done["engine_version"]
    assert done["summary"]["passes"] == 5 and done["summary"]["history"]["warmer"] > 0
    assert {o["name"] for o in done["outputs"]} >= {
        "input.json",
        "dataset.json",
        "cells.geojson",
        "README.txt",
    }

    dataset = asha.http.get(url(city, study, "/outputs/dataset.json")).json()
    assert dataset["time_zone"] == "Asia/Kolkata"
    assert len(dataset["periods"][0]["passes"]) == 5
    given = asha.http.get(url(city, study, "/outputs/input.json")).json()
    assert given["parameters"] == ASKED
    assert given["sources"]["catalogue"] == settings.landsat_catalogue_url
    for output in done["outputs"]:
        assert SECRET.encode() not in asha.http.get(url(city, study, f"/outputs/{output['name']}")).content

    picture = asha.http.get(url(city, study, "/outputs/view_picture.jpg"))
    assert picture.headers["content-type"] == "image/jpeg"
    layer = asha.http.get(url(city, study, "/outputs/view_ndvi.png"))
    assert layer.headers["content-type"] == "image/png"
    assert "content-disposition" not in layer.headers
    table = asha.http.get(url(city, study, "/outputs/cells.geojson"))
    assert table.headers["content-type"] == "application/geo+json"


def test_a_source_that_is_down_fails_the_study_with_its_name(person, project, work, town, monkeypatch):  # noqa: F811
    asha = person()
    study = ask(asha, city := project(asha))
    town.down.add("catalogue")
    assert work(study).status == JobStatus.FAILED
    failed = asha.http.get(url(city, study)).json()
    assert "Landsat catalogue" in failed["error"]
    assert [o["name"] for o in failed["outputs"]] == ["input.json"]


THIS_YEAR = date.today().year


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"box": [85.0, 25.5, 85.01, 25.6]}, "2 km"),
        ({"box": [85.0, 25.5, 85.6, 25.6]}, "40 km"),
        ({"box": [85.0, 25.0, 85.2, 25.5]}, "40 km"),
        ({"box": [85.2, 25.5, 85.0, 25.6]}, "east"),
        ({"box": [10.0, 69.0, 10.3, 69.2]}, "60"),
        ({"box": [179.9, 10.0, 180.2, 10.2]}, None),
        ({"box": [85.0, 25.5, 85.2]}, None),
        ({"months": [0, 5]}, None),
        ({"months": [4]}, None),
        ({"years": [2012, 2014], "earlier_years": None}, "2013"),
        ({"years": [2026, 2024]}, "first year"),
        ({"years": [2019, 2026], "earlier_years": None}, "5 years"),
        ({"years": [2026, THIS_YEAR + 1]}, "future"),
        ({"earlier_years": [2022, 2024]}, "before"),
        ({"cell_m": 100}, None),
        ({"name": "  "}, None),
        ({"name": "x" * 81}, None),
        ({"files": "http://elsewhere"}, None),
    ],
)
def test_requests_that_make_no_sense_are_refused(person, project, changes, reason):
    asha = person()
    said = ask(asha, project(asha), 422, **changes)
    assert reason is None or reason in str(said["detail"])


def test_degrees_are_narrower_far_from_the_equator(person, project):
    """0.55 degrees are 61 km across in Quito and 35 km in Glasgow."""
    asha = person()
    home = project(asha)
    ask(asha, home, box=[-4.6, 55.7, -4.05, 55.9])
    assert "40 km" in str(ask(asha, home, 422, box=[-78.8, -0.3, -78.25, -0.1]))


@pytest.mark.parametrize(
    ("role", "assigned", "see", "run"),
    [
        (Role.PROJECT_MANAGER, False, 200, 201),
        (Role.ANALYST, True, 200, 201),
        (Role.VIEWER, True, 200, 403),
        (Role.VIEWER, False, 404, 404),
        (Role.DESIGNER, False, 404, 404),
        (None, False, 404, 404),
    ],
)
def test_studies_follow_project_permissions(person, project, join, assign, role, assigned, see, run):
    asha, ravi = person(), person("Ravi")
    city = project(asha)
    study = ask(asha, city)
    if role:
        join(ravi, asha.organization_id, role)
    if assigned:
        assign(ravi, city)
    assert ravi.http.get(url(city)).status_code == see
    assert ravi.http.get(url(city, study)).status_code == see
    assert ravi.http.get(url(city, study, "/outputs/input.json")).status_code == see
    assert ravi.http.post(url(city), json=ASKED).status_code == run
    stopped = ravi.http.post(url(city, study, "/cancel")).status_code
    assert stopped == (200 if run == 201 else run)
    assert ravi.http.post(url(city, study, "/retry")).status_code in ({201} if run == 201 else {run})


def test_an_archived_project_takes_no_new_studies(person, project):
    asha = person()
    city = project(asha)
    assert asha.http.post(f"/api/v1/projects/{city['id']}/archive").status_code == 200
    ask(asha, city, 409)


def test_studies_and_simulations_are_kept_apart(studio, db):  # noqa: F811
    """A study of a city has no design, so it must never turn up among a design's simulations."""
    asha, campus, _ = studio
    study = ask(asha, campus)
    simulations = f"/api/v1/projects/{campus['id']}/simulations"
    assert asha.http.get(simulations).json()["total"] == 0
    for rest in ("", "/outputs/input.json"):
        assert asha.http.get(f"{simulations}/{study['id']}{rest}").status_code == 404
    for action in ("cancel", "retry"):
        assert asha.http.post(f"{simulations}/{study['id']}/{action}").status_code == 404
    assert asha.http.get(url(campus)).json()["total"] == 1
    job = db.get(SimulationJob, uuid.UUID(study["id"]))
    assert job.design_revision_id is None and job.conditions_sha256 is None


def test_a_study_can_be_cancelled_and_repeated_with_the_same_input(person, project, db):
    asha = person()
    city = project(asha)
    study = ask(asha, city)
    assert asha.http.post(url(city, study, "/retry")).status_code == 409
    assert asha.http.post(url(city, study, "/cancel")).json()["status"] == "cancelled"
    assert asha.http.post(url(city, study, "/cancel")).status_code == 409
    again = asha.http.post(url(city, study, "/retry")).json()
    assert again["retry_of"] == study["id"] and again["settings"] == study["settings"]
    old, new = (db.get(SimulationJob, uuid.UUID(s["id"])) for s in (study, again))
    assert (old.input_key, old.input_sha256) == (new.input_key, new.input_sha256)


def test_studies_count_towards_the_same_queue(person, project, monkeypatch):
    from app.routes import simulations

    monkeypatch.setattr(simulations, "MAX_ACTIVE", 1)
    asha = person()
    city = project(asha)
    ask(asha, city)
    ask(asha, city, 429)


def test_open_data_services_are_spared(person, project, monkeypatch):
    from app.routes import heat_maps, simulations

    monkeypatch.setattr(simulations, "MAX_ACTIVE", 100)
    monkeypatch.setattr(heat_maps, "MOST_AN_HOUR", 2)
    asha = person()
    city = project(asha)
    ask(asha, city)
    ask(asha, city)
    ask(asha, city, 429)


def test_place_search_gives_the_size_of_a_place(person, monkeypatch):
    from app import external

    answer = {
        "features": [
            {"geometry": {"coordinates": [85.13, 25.61]},
             "properties": {"name": "Patna", "extent": [84.9, 25.8, 85.4, 25.4]}},
            {"geometry": {"coordinates": [85.13, 25.61]}, "properties": {"name": "A shop"}},
            {"geometry": {"coordinates": [85.13, 25.61]},
             "properties": {"name": "Odd", "extent": ["x", 1, 2, 3]}},
        ]
    }  # fmt: skip
    monkeypatch.setattr(external, "_fetch", lambda *a, **k: json.dumps(answer).encode())
    places = person().http.get("/api/v1/geo/search", params={"q": "patna"}).json()["items"]
    assert [p["box"] for p in places] == [[84.9, 25.4, 85.4, 25.8], None, None]
