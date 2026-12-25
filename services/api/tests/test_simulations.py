import hashlib
import io
import json
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from rq import Queue
from rq.job import Job
from sqlalchemy import delete

from app import storage
from app.models import (
    Design,
    DesignRevision,
    JobStatus,
    Organization,
    Project,
    Role,
    SimulationJob,
    User,
    WeatherDataset,
)
from app.routes import weather as weather_routes
from app.scene import RoomUse
from tests.test_design import SCENE, new_design, put
from tests.test_site import save
from tests.test_weather import power_answer
from worker import __main__ as main
from worker import run as worker

SOLAR = {"engine": "solar", "dates": ["2026-06-21"], "step_minutes": 30, "cell_m": 5}


@pytest.fixture
def studio(person, project):
    """Someone with a project, a plot and a saved house."""
    asha = person()
    campus = project(asha)
    save(asha, campus)
    design = new_design(asha, campus)
    data = {**SCENE, "origin": design["scene"]["origin"]}
    assert put(asha, campus, design, data).status_code == 200
    return asha, campus, design


def url(project, job=None, rest=""):
    return f"/api/v1/projects/{project['id']}/simulations" + (f"/{job['id']}{rest}" if job else "")


def start(person, project, design, status=201, **changes):
    response = person.http.post(
        url(project), json={"design_id": design["id"], "settings": {**SOLAR, **changes}}
    )
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def work(db, monkeypatch):
    """Run a queued job here and now, as the worker container would."""

    @contextmanager
    def session():
        yield db
        db.commit()

    monkeypatch.setattr(worker, "SessionLocal", session)
    monkeypatch.setattr(worker, "POLL_S", 0.05)

    def run(job):
        worker.run(job["id"])
        db.expire_all()
        return db.get(SimulationJob, job["id"])

    return run


def test_a_simulation_runs_from_request_to_results(studio, work):
    asha, campus, design = studio
    job = start(asha, campus, design)
    assert (job["status"], job["design_revision"], job["engine"]) == ("queued", 2, "solar")

    assert work(job).status == JobStatus.COMPLETED
    done = asha.http.get(url(campus, job)).json()
    assert done["status"] == "completed" and done["progress"] == 1
    assert "pvlib" in done["engine_version"]
    assert done["validation"] == "benchmarked"
    assert done["started_at"] < done["finished_at"]
    assert done["summary"]["frames"][0]["ground_mean_h"] > 5
    assert any("clear" in a for a in done["assumptions"])
    assert {o["name"] for o in done["outputs"]} == {"input.json", "surfaces.json", "direct_sun_hours.csv"}

    grid = asha.http.get(url(campus, job, "/outputs/surfaces.json"))
    assert grid.headers["content-type"] == "application/json"
    assert grid.json()["variable"] == "direct_sun_hours"
    table = asha.http.get(url(campus, job, "/outputs/direct_sun_hours.csv"))
    assert "attachment" in table.headers["content-disposition"]
    assert table.text.startswith("surface,kind,x_m")


def test_the_input_is_frozen_when_the_job_is_made(studio, work, db):
    asha, campus, design = studio
    job = start(asha, campus, design)
    changed = {**SCENE, "origin": design["scene"]["origin"], "buildings": []}
    assert put(asha, campus, design, changed, base=2).status_code == 200
    work(job)
    given = asha.http.get(url(campus, job, "/outputs/input.json"))
    assert len(given.json()["scene"]["buildings"]) == 1
    assert hashlib.sha256(given.content).hexdigest() == db.get(SimulationJob, job["id"]).input_sha256
    used = given.json()["constructions"].values()
    assert used and all(
        layer["material_id"] in given.json()["materials"] for c in used for layer in c["layers"]
    )


def test_a_result_that_went_wrong_can_be_run_again_from_the_same_input(studio, work, db):
    asha, campus, design = studio
    job = start(asha, campus, design)
    assert asha.http.post(url(campus, job, "/retry")).status_code == 409  # it is still waiting
    first = work(job)
    again = asha.http.post(url(campus, job, "/retry"))
    assert again.status_code == 201
    second = db.get(SimulationJob, again.json()["id"])
    assert (second.retry_of, second.input_sha256) == (first.id, first.input_sha256)
    assert work(again.json()).summary == first.summary


def test_a_waiting_job_can_be_cancelled_and_never_runs(studio, work):
    asha, campus, design = studio
    job = start(asha, campus, design)
    assert asha.http.post(url(campus, job, "/cancel")).json()["status"] == "cancelled"
    assert work(job).status == JobStatus.CANCELLED
    assert asha.http.post(url(campus, job, "/cancel")).status_code == 409


def sleeper(monkeypatch, code):
    """Replace the engine with a small program."""
    monkeypatch.setattr(
        worker, "command", lambda engine, given, out: [worker.sys.executable, "-c", code, out]
    )


def test_a_running_job_stops_when_cancelled(studio, work, db, monkeypatch):
    asha, campus, design = studio
    job = start(asha, campus, design)
    sleeper(monkeypatch, "import time; time.sleep(30)")
    cancelled = []

    def cancel_soon(seconds):
        if not cancelled:
            cancelled.append(asha.http.post(url(campus, job, "/cancel")).status_code)

    monkeypatch.setattr(worker.time, "sleep", cancel_soon)
    began = time.monotonic()
    assert work(job).status == JobStatus.CANCELLED
    assert cancelled == [200]
    assert time.monotonic() - began < 10  # it didn't wait for the engine to finish


def test_an_input_file_that_was_changed_is_not_used(studio, work):
    asha, campus, design = studio
    job = start(asha, campus, design)
    given = json.loads(storage.get(f"simulations/{job['id']}/input.json").read())
    changed = json.dumps({**given, "neighbours": []}, indent=1).encode()
    storage.put(f"simulations/{job['id']}/input.json", io.BytesIO(changed), len(changed), "application/json")
    failed = work(job)
    assert failed.status == JobStatus.FAILED
    assert "checksum" in failed.error


@pytest.mark.parametrize(
    "code,reason",
    [
        ("import time; time.sleep(30)", "longer than"),
        ("raise SystemExit('secret /srv/path')", "stopped with an error"),
        ("import sys, pathlib; pathlib.Path(sys.argv[1], 'result.json').write_text('{}')", "incomplete"),
        ("import engine_that_is_missing", "engine_that_is_missing"),
    ],
)
def test_an_engine_that_fails_is_reported_and_never_replaced(studio, work, monkeypatch, code, reason):
    asha, campus, design = studio
    job = start(asha, campus, design)
    monkeypatch.setattr(worker, "TIME_LIMIT_S", {"solar": 0.5})
    sleeper(monkeypatch, code)
    failed = work(job)
    assert failed.status == JobStatus.FAILED
    assert reason in failed.error
    assert "/srv" not in failed.error
    assert failed.summary == {}


def test_an_engine_that_is_stopped_leaves_no_files_behind(studio, work, monkeypatch, tmp_path):
    """It is killed at once, so it can't clean up after itself."""
    asha, campus, design = studio
    job = start(asha, campus, design)
    monkeypatch.setattr(worker, "TIME_LIMIT_S", {"solar": 1.5})
    note = tmp_path / "note"
    make = f"import pathlib, tempfile, time; pathlib.Path({str(note)!r}).write_text(tempfile.mkdtemp())"
    sleeper(monkeypatch, f"{make}; time.sleep(30)")
    assert "longer than" in work(job).error
    assert note.read_text() and not Path(note.read_text()).exists()


def test_the_engine_never_sees_passwords_or_keys(monkeypatch):
    monkeypatch.setenv("S3_SECRET_KEY", "hidden")
    monkeypatch.setenv("DATABASE_URL", "hidden")
    assert "hidden" not in worker.surroundings_for_engine().values()


def test_requests_the_engine_cannot_run_fail_with_its_reason(studio, work):
    asha, campus, design = studio
    failed = work(start(asha, campus, design, cell_m=0.25, dates=[f"2026-06-{d:02}" for d in range(1, 13)]))
    assert failed.status == JobStatus.FAILED
    assert "larger cell" in failed.error


@pytest.mark.parametrize(
    "changes",
    [{"dates": []}, {"dates": ["2026-13-01"]}, {"cell_m": 0}, {"step_minutes": 7}, {"engine": "made-up"},
     {"dates": ["2026-06-21", "2026-06-21"]}],
)  # fmt: skip
def test_nonsense_settings_are_refused(studio, changes):
    asha, campus, design = studio
    start(asha, campus, design, status=422, **changes)


@pytest.mark.parametrize(
    "role,assigned,see,run",
    [
        (Role.PROJECT_MANAGER, False, 200, 201),
        (Role.DESIGNER, True, 200, 201),
        (Role.ANALYST, True, 200, 201),
        (Role.VIEWER, True, 200, 403),
        (Role.DESIGNER, False, 404, 404),
        (Role.VIEWER, False, 404, 404),
    ],
)
def test_simulations_follow_project_permissions(studio, person, join, assign, role, assigned, see, run):
    asha, campus, design = studio
    job = start(asha, campus, design)
    ravi = person("Ravi")
    join(ravi, asha.organization_id, role)
    if assigned:
        assign(ravi, campus)
    assert ravi.http.get(url(campus)).status_code == see
    assert ravi.http.get(url(campus, job)).status_code == see
    assert ravi.http.get(url(campus, job, "/outputs/input.json")).status_code == see
    ask = {"design_id": design["id"], "settings": SOLAR}
    assert ravi.http.post(url(campus), json=ask).status_code == run
    assert ravi.http.post(url(campus, job, "/cancel")).status_code == (200 if run == 201 else run)
    assert ravi.http.post(url(campus, job, "/retry")).status_code == run


def test_a_job_cannot_be_reached_through_another_project(studio, project):
    asha, campus, design = studio
    job = start(asha, campus, design)
    other = project(asha, name="Other")
    assert asha.http.get(url(other, job)).status_code == 404
    assert asha.http.get(url(other, job, "/outputs/input.json")).status_code == 404
    assert asha.http.post(url(other, job, "/cancel")).status_code == 404
    ask = {"design_id": design["id"], "settings": SOLAR}
    assert asha.http.post(url(other), json=ask).status_code == 404


def test_one_organization_cannot_fill_the_queue(studio, monkeypatch):
    asha, campus, design = studio
    monkeypatch.setattr("app.routes.simulations.MAX_ACTIVE", 2)
    start(asha, campus, design)
    start(asha, campus, design)
    assert "finish" in start(asha, campus, design, status=429)["detail"]


def test_a_job_that_cannot_be_queued_says_so(studio, monkeypatch, db):
    asha, campus, design = studio

    def broken(*a, **k):
        raise ConnectionError

    monkeypatch.setattr("app.jobs.Queue.enqueue", broken)
    response = asha.http.post(url(campus), json={"design_id": design["id"], "settings": SOLAR})
    assert response.status_code == 503
    [job] = asha.http.get(url(campus)).json()["items"]
    assert job["status"] == "failed"


def test_lists_can_be_narrowed_to_one_design(studio):
    asha, campus, design = studio
    start(asha, campus, design)
    other = new_design(asha, campus, name="Option B")
    of = lambda d: asha.http.get(url(campus), params={"design_id": d["id"]}).json()["total"]  # noqa: E731
    assert (of(design), of(other)) == (1, 0)


def test_results_are_kept_apart_in_storage(studio, work, db):
    asha, campus, design = studio
    job = start(asha, campus, design)
    work(job)
    key = f"simulations/{job['id']}/surfaces.json"
    assert json.loads(storage.get(key).read())["unit"] == "h"


def test_jobs_lost_in_a_crash_are_ended_or_queued_again(studio, db, monkeypatch):
    from app.models import Engine, utcnow
    from app.rate_limit import redis

    asha, campus, design = studio
    stuck, lost, waiting = (db.get(SimulationJob, start(asha, campus, design)["id"]) for _ in range(3))
    stuck.status, stuck.started_at = JobStatus.RUNNING, utcnow() - timedelta(hours=2)
    db.commit()
    Job.fetch(str(lost.id), connection=redis).delete()

    @contextmanager
    def session():
        yield db

    monkeypatch.setattr(main, "SessionLocal", session)
    main.tidy(Engine.SOLAR, redis)
    db.expire_all()
    assert (stuck.status, lost.status) == (JobStatus.FAILED, JobStatus.QUEUED)
    assert Job.exists(str(lost.id), connection=redis)
    queued = Queue("solar", connection=redis).job_ids
    assert sorted(queued.count(str(j.id)) for j in (lost, waiting)) == [1, 1]


def test_people_can_see_whether_an_engine_is_running(studio, monkeypatch):
    asha, campus, _ = studio
    assert asha.http.get(url(campus)).json()["engines"] == {
        "solar": False,
        "daylight": False,
        "energy": False,
        "outdoor": False,
        "city": False,
        "report": False,
    }
    monkeypatch.setattr("app.jobs.Worker.count", lambda **k: 1)
    assert set(asha.http.get(url(campus)).json()["engines"].values()) == {True}


def test_when_a_worker_dies_its_engine_is_stopped_and_the_job_fails(studio, db, monkeypatch):
    asha, campus, design = studio
    job = db.get(SimulationJob, start(asha, campus, design)["id"])
    job.status = JobStatus.RUNNING
    db.commit()

    @contextmanager
    def session():
        yield db

    monkeypatch.setattr(worker, "SessionLocal", session)
    folder = Path(tempfile.mkdtemp(prefix=worker.folder_name(job.id)))
    engine = subprocess.Popen(["sleep", "30"], start_new_session=True)
    (folder / "pid").write_text(str(engine.pid))
    worker.abandoned(str(job.id))
    db.expire_all()
    assert (job.status, engine.wait(5), folder.exists()) == (JobStatus.FAILED, -signal.SIGKILL, False)
    assert "coarser" in job.error


def test_two_requests_at_once_cannot_both_take_the_last_place(database, monkeypatch):
    """Needs two real connections, so its rows are really saved and then removed."""
    from app.db import SessionLocal
    from app.routes import simulations

    monkeypatch.setattr(simulations, "MAX_ACTIVE", 1)
    with SessionLocal(expire_on_commit=False) as db:
        user = User(email=f"race-{uuid.uuid4().hex}@example.com", name="Race", password_hash="unused")
        organization = Organization(name="Race")
        db.add_all([user, organization])
        db.flush()
        project = Project(
            organization_id=organization.id, name="Race", type="building_design", created_by=user.id
        )
        db.add(project)
        db.flush()
        design = Design(project_id=project.id, name="A")
        db.add(design)
        db.flush()
        revision = DesignRevision(design_id=design.id, revision=1, scene={}, created_by=user.id)
        db.add(revision)
        db.commit()
    ready = threading.Barrier(2)

    def ask() -> bool:
        with SessionLocal() as db:
            ready.wait()
            try:
                simulations.check_room(db, project, user.id)
            except HTTPException:
                return False
            time.sleep(0.2)  # the other request looks now, before this one is saved
            db.add(
                SimulationJob(
                    project_id=project.id,
                    design_revision_id=revision.id,
                    engine="solar",
                    settings={},
                    input_key="race",
                    input_sha256="0" * 64,
                )
            )
            db.commit()
            return True

    try:
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(lambda _: ask(), range(2))) == [False, True]
    finally:
        with SessionLocal() as db:
            for table, id in (
                (SimulationJob.project_id, project.id),
                (DesignRevision.id, revision.id),
                (Design.id, design.id),
                (Project.id, project.id),
                (Organization.id, organization.id),
                (User.id, user.id),
            ):
                db.execute(delete(table.class_).where(table == id))
            db.commit()


DAYLIGHT = {
    "engine": "daylight", "mode": "moment", "room_ids": ["living-1"], "date": "2026-06-21", "time": "10:00",
    "sky": "overcast", "quality": "quick", "cell_m": 1,
}  # fmt: skip


def ask(person, project, design, **changes):
    return person.http.post(
        url(project), json={"design_id": design["id"], "settings": {**DAYLIGHT, **changes}}
    )


@pytest.fixture
def year(studio, monkeypatch):
    """A year of made-up weather, stored the way NASA's is."""
    asha, campus, _ = studio
    monkeypatch.setattr(weather_routes, "power_year", lambda *_: power_answer(hours=8808))
    made = asha.http.post(
        f"/api/v1/projects/{campus['id']}/weather", json={"source": "nasa_power", "year": 2025}
    )
    return made.json()


def test_daylight_in_a_room_runs_from_request_to_results(studio, work):
    asha, campus, design = studio
    job = ask(asha, campus, design)
    assert job.status_code == 201, job.text
    done = work(job.json())
    assert done.status == JobStatus.COMPLETED, done.error
    (room,) = done.summary["frames"][0]["rooms"]
    assert room["name"] == "Living room" and room["mean_lux"] > 50
    assert done.engine_name == "Radiance"
    names = {o["name"] for o in asha.http.get(url(campus, job.json())).json()["outputs"]}
    assert names == {"input.json", "surfaces.json", "daylight.csv"}


def test_a_year_of_daylight_uses_the_stored_weather(studio, work, year, db):
    asha, campus, design = studio
    job = ask(asha, campus, design, mode="year", weather_id=year["id"])
    assert job.status_code == 201, job.text
    given = asha.http.get(url(campus, job.json(), "/outputs/input.json")).json()
    assert given["weather"]["id"] == year["id"] and len(given["weather"]["sha256"]) == 64
    done = work(job.json())
    assert done.status == JobStatus.COMPLETED, done.error
    assert done.summary["occupied_hours"] == 3650

    again = ask(asha, campus, design, mode="year", weather_id=year["id"]).json()
    row = db.get(WeatherDataset, year["id"])
    storage.put(row.storage_key, io.BytesIO(b"changed"), 7, "text/plain")
    failed = work(again)
    assert failed.status == JobStatus.FAILED and "checksum" in failed.error


def test_daylight_questions_must_be_complete(studio, person, project, year):
    asha, campus, design = studio
    assert ask(asha, campus, design, date=None).status_code == 422
    assert ask(asha, campus, design, time="25:00").status_code == 422
    assert ask(asha, campus, design, mode="year").status_code == 422
    assert ask(asha, campus, design, room_ids=[]).status_code == 422
    assert ask(asha, campus, design, reflectance={"wall": 1.5}).status_code == 422
    assert ask(asha, campus, design, mode="year", weather_id=str(uuid.uuid4())).status_code == 404
    # Weather kept in one project can't be used, or found, from another.
    zoya = person("Zoya")
    theirs = project(zoya)
    save(zoya, theirs)
    other = new_design(zoya, theirs)
    assert ask(zoya, theirs, other, mode="year", weather_id=year["id"]).status_code == 404


ENERGY = {"engine": "energy", "cooling_cop": 3.5}


def test_heat_in_rooms_runs_from_request_to_results(studio, work, year):
    """The acceptance criterion of Phase 7, through the queue."""
    asha, campus, design = studio
    asked = {"design_id": design["id"], "settings": {**ENERGY, "weather_id": year["id"]}}
    job = asha.http.post(url(campus), json=asked)
    assert job.status_code == 201, job.text
    done = work(job.json())
    assert done.status == JobStatus.COMPLETED, done.error
    assert (done.engine_name, done.engine_version) == ("EnergyPlus", "26.2.0 (our model 1.1)")
    rooms = {r["room_id"]: r["name"] for r in done.summary["rooms"]}
    assert rooms["living-1"] == "Living room"
    hourly = asha.http.get(url(campus, job.json(), "/outputs/operative_temperature.json")).json()
    assert [len(r["values"]) for r in hourly["rooms"]] == [8760] * len(rooms) and hourly["unit"] == "°C"
    names = {o["name"] for o in asha.http.get(url(campus, job.json())).json()["outputs"]}
    assert {"input.json", "hourly.csv", "model.epJSON", "messages.txt"} < names


def test_questions_about_heat_start_from_the_library_and_must_make_sense(studio, year):
    asha, campus, design = studio

    def ask(**changes):
        settings = {**ENERGY, "weather_id": year["id"], **changes}
        return asha.http.post(url(campus), json={"design_id": design["id"], "settings": settings})

    standard = asha.http.get(f"/api/v1/organizations/{asha.organization_id}/library").json()["hours"]
    assert set(standard) == set(RoomUse)
    own = {"people": [10, 14], "lights": [0, 0], "every_day": False}
    used = ask(hours={"living": own}).json()["settings"]["hours"]
    assert used == {**standard, "living": own}
    assert ask(weather_id=None).status_code == 422
    assert ask(weather_id=str(uuid.uuid4())).status_code == 404
    assert ask(hours={"living": {**own, "people": [10, 25]}}).status_code == 422
    assert ask(hours={"spaceship": own}).status_code == 422
    assert ask(cooling_cop=0).status_code == 422
    assert ask(windows_ach=-1).status_code == 422
    assert ask(windows_ach=None).status_code == 201


OUTDOOR = {"engine": "outdoor", "cell_m": 2}


def test_heat_outdoors_runs_from_request_to_results(studio, work, year):
    """The acceptance criterion of Phase 8, through the queue."""
    asha, campus, design = studio
    asked = {
        "design_id": design["id"],
        "settings": {**OUTDOOR, "weather_id": year["id"], "date": "2025-05-20"},
    }
    job = asha.http.post(url(campus), json=asked)
    assert job.status_code == 201, job.text
    done = work(job.json())
    assert done.status == JobStatus.COMPLETED, done.error
    assert (done.engine_name, done.engine_version, done.validation) == ("SOLWEIG", "0.1.0b106", "benchmarked")
    felt = asha.http.get(url(campus, job.json(), "/outputs/utci.json")).json()
    assert (felt["variable"], felt["unit"], felt["period"], len(felt["frames"])) == ("utci", "°C", "hour", 24)
    assert felt["frames"][0].startswith("2025-05-20T00")
    (ground,) = felt["surfaces"]
    assert any(v is not None for v in ground["values"][12])
    assert done.summary["hottest"]["utci_mean_c"] > done.summary["hours"][3]["utci_mean_c"]
    names = {o["name"] for o in asha.http.get(url(campus, job.json())).json()["outputs"]}
    assert {"input.json", "hourly.csv", "places.csv", "shade.json", "mean_radiant_temperature.json"} < names


def test_questions_about_heat_outdoors_must_make_sense(studio, year):
    asha, campus, design = studio

    def ask(**changes):
        settings = {**OUTDOOR, "weather_id": year["id"], **changes}
        return asha.http.post(url(campus), json={"design_id": design["id"], "settings": settings})

    made = ask()
    assert made.status_code == 201 and made.json()["settings"]["date"] is None
    assert made.json()["settings"]["other_ground"] == "soil"
    assert ask(weather_id=None).status_code == 422
    assert ask(weather_id=str(uuid.uuid4())).status_code == 404
    assert ask(cell_m=0.1).status_code == 422
    assert ask(ground_margin_m=-1).status_code == 422
    assert ask(other_ground="lava").status_code == 422
