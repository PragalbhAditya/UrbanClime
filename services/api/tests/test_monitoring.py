import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta, timezone

import numpy as np
import pytest
from sqlalchemy import text, update

from app import monitoring, storage, weather
from app.models import Device, JobStatus, Role, SimulationJob, SimulationOutput, WeatherDataset
from app.routes import devices as routes
from app.routes import weather as weather_routes
from tests.test_design import SCENE, new_design, put
from tests.test_simulations import ENERGY
from tests.test_site import save
from tests.test_weather import power_answer

NOW = datetime.now(UTC).replace(microsecond=0)
PLACE = {"latitude": 25.6171, "longitude": 85.1432}


def register(owner, project, **changes):
    body = {
        "name": "Courtyard",
        "placement": "outdoors",
        **PLACE,
        "height_m": 1.5,
        "hardware": "ESP32, SHT31",
    }
    response = owner.http.post(
        f"/api/v1/projects/{project['id']}/devices",
        json={**body, "interval_s": 300, "shielded": True, **changes},
    )
    assert response.status_code == 201, response.text
    return response.json()


def send(browser, key, *readings, headers=None, **more):
    """A station isn't a browser: it sends no cookie and no Origin."""
    station = browser()
    station.headers.pop("Origin")
    return station.post(
        "/api/v1/readings",
        json={"readings": [{"at": at.isoformat(), "values": values} for at, values in readings], **more},
        headers=headers or {"Authorization": f"Bearer {key}"},
    )


@pytest.fixture
def station(person, project, browser):
    owner = person()
    home = project(owner)
    device = register(owner, home)

    class Station:
        id, key = device["id"], device["key"]
        http, base = owner.http, f"/api/v1/projects/{home['id']}/devices/{device['id']}"
        project_id, person = home["id"], owner

        def send(self, *readings, **more):
            return send(browser, self.key, *readings, **more)

        def series(self, variable="air_temperature", **asked):
            asked = {k: v.isoformat() for k, v in asked.items()}
            response = self.http.get(f"{self.base}/readings", params={"variable": variable, **asked})
            assert response.status_code == 200, response.text
            return response.json()

        def now(self):
            (found,) = self.http.get(self.base.rsplit("/", 1)[0]).json()["items"]
            return found

    return Station()


# Registering


def test_a_key_is_shown_once_and_only_its_hash_is_kept(station, db):
    assert len(station.key) > 40
    listed = station.now()
    assert "key" not in listed and listed["state"] == "waiting" and listed["latest"] == []
    assert listed["zone"] == "Asia/Kolkata"
    kept = db.scalar(text("SELECT key_hash FROM devices"))
    assert station.key not in kept and len(kept) == 64


def test_only_people_who_may_edit_can_register_and_nobody_else_sees_them(person, project, join, assign):
    owner, viewer, stranger = person(), person("Vik"), person("Sam")
    home = project(owner)
    join(viewer, owner.organization_id, Role.VIEWER)
    assign(viewer, home)
    device = register(owner, home)
    url = f"/api/v1/projects/{home['id']}/devices"
    body = {"name": "x", "placement": "indoors", **PLACE, "height_m": 1, "interval_s": 60}
    assert viewer.http.get(url).status_code == 200
    assert viewer.http.post(url, json=body).status_code == 403
    assert viewer.http.post(f"{url}/{device['id']}/key").status_code == 403
    assert viewer.http.put(f"{url}/{device['id']}/calibration", json={}).status_code in (403, 422)
    for path in ("", f"/{device['id']}/readings?variable=air_temperature", f"/{device['id']}/readings.csv"):
        assert stranger.http.get(url + path).status_code == 404
    # A station is only found through its own project.
    other = project(owner, "Other")
    assert (
        owner.http.get(f"/api/v1/projects/{other['id']}/devices/{device['id']}/readings.csv").status_code
        == 404
    )


# Sending


def test_readings_arrive_with_their_time_and_survive_being_sent_twice(station):
    first, second = NOW - timedelta(minutes=10), NOW - timedelta(minutes=5)
    values = {"air_temperature": 31.25, "relative_humidity": 58.0}
    answer = station.send((first, values), (second, {**values, "air_temperature": 31.5}))
    assert (answer.status_code, answer.json()) == (200, {"stored": 4, "refused": []})
    again = station.send((second, values))
    assert again.json() == {"stored": 0, "refused": []}  # the first value stays
    now = station.now()
    assert now["state"] == "online"
    latest = {row["variable"]: (row["value"], row["unit"]) for row in now["latest"]}
    assert latest == {"air_temperature": (31.5, "°C"), "relative_humidity": (58.0, "%")}
    assert datetime.fromisoformat(now["latest"][0]["at"]) == second


def test_a_station_needs_its_own_key(station, browser):
    reading = (NOW, {"air_temperature": 30.0})
    assert send(browser, "wrong", reading).status_code == 401
    assert send(browser, "", reading, headers={"X-Nothing": "1"}).status_code == 401
    # Being signed in as a person doesn't let anyone send readings.
    body = {"readings": [{"at": NOW.isoformat(), "values": {"air_temperature": 30}}]}
    assert station.http.post("/api/v1/readings", json=body).status_code == 401
    # Only this one address does without the Origin check.
    other = browser()
    other.headers.pop("Origin")
    assert other.post("/api/v1/auth/login", json={}).status_code == 403


def test_a_new_key_replaces_the_old_one_and_a_retired_station_is_shut_out(station):
    reading = (NOW, {"air_temperature": 30.0})
    old = station.key
    station.key = station.http.post(f"{station.base}/key").json()["key"]
    assert station.key != old and station.send(reading).status_code == 200
    station.key, new = old, station.key
    assert station.send(reading).status_code == 401
    station.key = new
    assert station.http.post(f"{station.base}/retire").status_code == 200
    assert station.send(reading).status_code == 401
    assert station.now()["state"] == "retired"
    assert station.series()["points"]  # what it measured stays
    station.key = station.http.post(f"{station.base}/key").json()["key"]  # puts it back to work
    assert station.send(reading).status_code == 200


def test_only_the_station_address_works_without_an_origin(station, browser):
    station.http.headers.pop("Origin")
    assert station.http.post(f"{station.base}/key").status_code == 403


def test_a_station_can_only_send_so_much(station, monkeypatch):
    limits = []
    monkeypatch.setattr(routes, "limit", lambda key, times, seconds: limits.append((key, times, seconds)))
    station.send((NOW, {"air_temperature": 30.0}))
    assert limits == [(f"readings:{station.id}", 600, 3600)]


def test_a_project_has_room_for_so_many_stations(station, monkeypatch):
    monkeypatch.setattr(routes, "MAX_DEVICES", 1)
    body = {"name": "x", "placement": "indoors", **PLACE, "height_m": 1}
    assert station.http.post(station.base.rsplit("/", 1)[0], json=body).status_code == 409


def test_readings_with_a_wrong_clock_are_refused_one_by_one(station):
    good = NOW - timedelta(minutes=1)
    answer = station.send(
        (datetime(2000, 1, 1, tzinfo=UTC), {"air_temperature": 30.0}),
        (NOW + timedelta(hours=1), {"air_temperature": 30.0}),
        (good, {"air_temperature": 30.0}),
    ).json()
    assert answer["stored"] == 1
    assert ["old" in answer["refused"][0]["reason"], "future" in answer["refused"][1]["reason"]] == [
        True,
        True,
    ]


@pytest.mark.parametrize(
    "body",
    [
        '{"readings": [{"at": "%s", "values": {"air_temperature": NaN}}]}',
        '{"readings": [{"at": "%s", "values": {"mood": 3}}]}',
        '{"readings": [{"at": "%s", "values": {}}]}',
        '{"readings": []}',
        '{"readings": [{"at": "2026-12-25T10:00:00", "values": {"air_temperature": 3}}]}',
    ],
)
def test_nonsense_is_refused_whole(station, browser, body):
    station_http = browser()
    station_http.headers.pop("Origin")
    headers = {"Authorization": f"Bearer {station.key}", "Content-Type": "application/json"}
    content = body.replace("%s", NOW.isoformat())
    assert station_http.post("/api/v1/readings", content=content, headers=headers).status_code == 422


def test_a_station_cannot_send_a_huge_request(station, browser):
    many = [(NOW - timedelta(seconds=n), {"air_temperature": 30.0}) for n in range(501)]
    assert station.send(*many).status_code == 422
    http = browser()
    http.headers.pop("Origin")
    assert http.post("/api/v1/readings", content=b" " * 300_000).status_code == 413


def test_a_station_need_not_repeat_its_version(station):
    station.send((NOW, {"air_temperature": 30.0}), status={"firmware": "1.0.0"})
    station.send((NOW, {"air_temperature": 30.0}), status={"signal_dbm": -60})
    assert station.now()["firmware"] == "1.0.0"


def test_a_station_whose_sensor_is_dead_can_still_say_so(station):
    station.send((NOW - timedelta(minutes=20), {"air_temperature": 30.0}))
    answer = station.send(status={"sensor_errors": 3})
    assert (answer.status_code, answer.json()["stored"]) == (200, 0)
    assert station.now()["state"] == "online" and "3 times" in station.now()["problems"][0]


def test_impossible_values_are_kept_but_not_used(station):
    """A broken SHT31 reports -45 °C. That must be visible, and must never reach an average."""
    station.send(
        (NOW - timedelta(minutes=2), {"air_temperature": 30.0}),
        (NOW - timedelta(minutes=1), {"air_temperature": -45.0}),
    )
    found = station.series()
    assert found["left_out"] == 1 and [p["mean"] for p in found["points"]] == [30.0]
    now = station.now()
    assert [r["value"] for r in now["latest"]] == [30.0]
    assert any("1 impossible" in p for p in now["problems"])
    rows = list(csv.DictReader(io.StringIO(station.http.get(f"{station.base}/readings.csv").text)))
    assert [(r["measured"], r["problem"]) for r in rows] == [("30", ""), ("-45", "out_of_range")]


def test_an_archived_project_takes_no_readings(station):
    station.http.post(f"/api/v1/projects/{station.project_id}/archive")
    assert station.send((NOW, {"air_temperature": 30.0})).status_code == 409


# Health


def test_a_station_that_falls_silent_says_so(station, db):
    station.send((NOW, {"air_temperature": 30.0}))
    for minutes, state in ((15, "online"), (17, "silent")):  # three of its 5-minute intervals, and a minute
        db.execute(update(Device).values(last_seen_at=datetime.now(UTC) - timedelta(minutes=minutes)))
        db.commit()
        assert station.now()["state"] == state


def test_health_names_what_is_wrong(station):
    stuck = [
        (NOW - timedelta(minutes=20 * n), {"air_temperature": 30.0, "relative_humidity": 100.0})
        for n in range(18)
    ]
    status = {"battery_v": 3.31, "signal_dbm": -91, "sensor_errors": 4, "firmware": "1.0.0", "uptime_s": 60}
    station.send(*stuck, status=status)
    now = station.now()
    said = " ".join(now["problems"])
    assert "battery" in said and "3.31 V" in said and "-91 dBm" in said and "4 times" in said
    assert "air temperature hasn't changed" in said
    assert "humidity hasn't changed" not in said  # it does stay at 100% in fog
    assert now["firmware"] == "1.0.0"
    changing = [
        (NOW - timedelta(minutes=20 * n, seconds=1), {"air_temperature": 30 + n / 10}) for n in range(18)
    ]
    station.send(*changing, status={"battery_v": 4.1, "signal_dbm": -60, "sensor_errors": 0})
    assert station.now()["problems"] == []


# Calibration


def test_a_correction_applies_from_now_on_and_the_measured_value_is_kept(station):
    assert station.now()["calibrated_on"] is None
    station.send((NOW - timedelta(minutes=30), {"air_temperature": 30.0}))
    calibration = {
        "offsets": {"air_temperature": -0.5},
        "calibrated_on": "2026-12-20",
        "note": "Beside a Testo 635",
    }
    response = station.http.put(f"{station.base}/calibration", json=calibration)
    assert response.status_code == 200 and response.json()["offsets"] == {"air_temperature": -0.5}
    station.send((NOW, {"air_temperature": 30.0, "relative_humidity": 50.0}))
    assert [p["mean"] for p in station.series()["points"]] == [30.0, 29.5]
    assert {r["variable"]: r["value"] for r in station.now()["latest"]} == {
        "air_temperature": 29.5, "relative_humidity": 50.0,
    }  # fmt: skip
    rows = list(csv.DictReader(io.StringIO(station.http.get(f"{station.base}/readings.csv").text)))
    temperature = [r for r in rows if r["variable"] == "air_temperature"]
    assert [(r["measured"], r["correction"], r["value"]) for r in temperature] == [
        ("30", "0", "30"),
        ("30", "-0.5", "29.5"),
    ]


def test_a_calibration_needs_a_date_and_a_reference(station):
    whole = {
        "offsets": {"air_temperature": -0.5},
        "calibrated_on": "2026-12-20",
        "note": "Beside a Testo 635",
    }
    for changes in (
        {"note": ""},
        {"calibrated_on": "2030-01-01"},
        {"offsets": {"mood": 1}},
        {"offsets": {"air_temperature": 40}},
    ):
        response = station.http.put(f"{station.base}/calibration", json={**whole, **changes})
        assert response.status_code == 422, changes


# Reading back


def test_a_series_is_averaged_and_shows_the_spread(station):
    start = NOW.replace(minute=0, second=0) - timedelta(days=2)
    station.send(*[(start + timedelta(minutes=5 * n), {"air_temperature": 20 + n % 12}) for n in range(36)])
    found = station.series(start=start, end=start + timedelta(days=30))
    assert found["bucket_s"] == 10800 and found["unit"] == "°C" and found["zone"] == "Asia/Kolkata"
    assert sum(p["count"] for p in found["points"]) == 36
    fine = station.series(start=start, end=start + timedelta(hours=3))
    assert fine["bucket_s"] == 300 and len(fine["points"]) == 36  # never finer than it measures
    hours = station.series(start=start, end=start + timedelta(days=14))
    assert hours["bucket_s"] == 3600
    assert max(p["high"] for p in hours["points"]) == 31 and min(p["low"] for p in hours["points"]) == 20
    # The end is left out, so that two ranges side by side don't share a reading.
    assert station.series(start=start, end=start + timedelta(minutes=5))["points"][0]["count"] == 1


def test_days_begin_at_midnight_where_the_station_is(station):
    start = NOW - timedelta(days=60)
    station.send((NOW - timedelta(days=3), {"air_temperature": 20.0}))
    (point,) = station.series(start=start - timedelta(days=700), end=NOW)["points"]
    assert point["at"].endswith("18:30:00Z")  # midnight in India


def test_a_range_must_make_sense(station):
    for start, end in ((NOW, NOW - timedelta(days=1)), (NOW - timedelta(days=2000), NOW)):
        params = {"variable": "air_temperature", "start": start.isoformat(), "end": end.isoformat()}
        assert station.http.get(f"{station.base}/readings", params=params).status_code == 422


def test_a_range_ends_before_its_end(station):
    first = NOW - timedelta(hours=2)
    station.send((first, {"air_temperature": 20.0}), (NOW, {"air_temperature": 40.0}))
    assert [p["mean"] for p in station.series(start=first, end=NOW)["points"]] == [20.0]


def test_the_export_holds_one_station(station):
    other = register(station.person, {"id": station.project_id}, name="Yard")
    station.send((NOW, {"air_temperature": 20.0}))
    rows = station.http.get(f"{station.base.rsplit('/', 1)[0]}/{other['id']}/readings.csv").text
    assert rows.strip().count("\n") == 0


def test_the_export_says_when_in_both_clocks(station):
    at = datetime(NOW.year, NOW.month, NOW.day, 10, tzinfo=UTC) - timedelta(days=1)
    station.send((at, {"air_temperature": 30.0}))
    start = (at - timedelta(hours=1)).isoformat()  # the last 24 hours no longer hold it after 10:00 UTC
    answer = station.http.get(f"{station.base}/readings.csv", params={"start": start})
    assert (
        answer.headers["content-type"].startswith("text/csv")
        and "Courtyard" in answer.headers["content-disposition"]
    )
    (row,) = csv.DictReader(io.StringIO(answer.text))
    assert row["time_utc"] == f"{at:%Y-%m-%d} 10:00:00" and row["time_local"] == f"{at:%Y-%m-%d} 15:30:00"
    assert (row["variable"], row["unit"]) == ("air_temperature", "°C")


# Comparing with models


def test_agreement_is_calculated_the_usual_way():
    measured, modelled = np.array([20.0, 22, 24, 26]), np.array([21.0, 22, 26, 27])
    found = monitoring.agreement(measured, modelled)
    assert found["hours"] == 4 and found["bias"] == 1.0
    assert found["mean_absolute_error"] == 1.0
    assert found["rmse"] == pytest.approx(np.sqrt(6 / 4), abs=0.005)
    assert found["r2"] == pytest.approx(np.corrcoef(measured, modelled)[0, 1] ** 2, abs=0.0005)
    assert monitoring.agreement(measured[:1], modelled[:1])["r2"] is None
    assert monitoring.agreement(np.full(5, 20.0), np.arange(5.0))["r2"] is None


def nasa(start, hours, value):
    values = {f"{start + timedelta(hours=n):%Y%m%d%H}": value(n) for n in range(hours)}
    return {
        "properties": {"parameter": {"T2M": values, "RH2M": values}},
        "header": {"api": {"version": "v2.10.6"}},
    }  # fmt: skip


def test_an_outdoor_station_is_compared_with_nasa_for_the_same_hours(station, monkeypatch):
    first = NOW.replace(minute=0, second=0) - timedelta(days=3)
    midnight = first.replace(hour=0)
    station.send(
        *[(first + timedelta(minutes=5 * n), {"air_temperature": 20.0 + n // 12}) for n in range(12 * 4)]
    )
    station.send((first + timedelta(hours=6), {"air_temperature": 50.0}))  # one reading isn't an hour
    asked = {}

    def answer(latitude, longitude, start, end):
        asked.update(latitude=latitude, longitude=longitude, start=start, end=end)
        ahead = int((first - midnight).total_seconds() // 3600)
        # A degree above the station, and not published yet for its last hour
        return nasa(midnight, 72, lambda n: -999.0 if n == ahead + 3 else 21.0 + n - ahead)

    monkeypatch.setattr(routes, "power_hours", answer)
    params = {
        "variable": "air_temperature",
        "start": first.isoformat(),
        "end": (first + timedelta(hours=8)).isoformat(),
    }
    found = station.http.get(f"{station.base}/comparison", params=params)
    assert found.status_code == 200, found.text
    body = found.json()
    assert asked["latitude"] == 25.6 and asked["longitude"] == 85.1  # never the exact place
    assert [(p["measured"], p["modelled"]) for p in body["points"]] == [(20, 21), (21, 22), (22, 23)]
    assert datetime.fromisoformat(body["points"][0]["at"]) == first
    assert body["agreement"]["bias"] == 1.0 and body["agreement"]["hours"] == 3
    assert "NASA POWER" in body["source"]
    assert any("not been calibrated" in n for n in body["notes"]) and any(
        "1 hour" in n for n in body["notes"]
    )


def test_a_comparison_says_what_spoils_it_and_leaves_out_what_is_impossible(
    person, project, browser, monkeypatch
):
    owner = person()
    device = register(owner, home := project(owner), shielded=False)
    first = (NOW - timedelta(days=3)).replace(hour=21, minute=0, second=0)
    values = [20.0, 85.0] * 6  # half of them impossible
    send(
        browser,
        device["key"],
        *[(first + timedelta(minutes=5 * n), {"air_temperature": v}) for n, v in enumerate(values)],
    )
    days = []

    def answer(latitude, longitude, start, end):
        days.append((start, end))
        return nasa(first.replace(hour=0), 48, lambda n: 20.0)

    monkeypatch.setattr(routes, "power_hours", answer)
    url = f"/api/v1/projects/{home['id']}/devices/{device['id']}/comparison"
    india = timezone(timedelta(hours=5.5))  # already the next day there
    asked = {"start": first.astimezone(india).isoformat(), "end": (first + timedelta(hours=1)).isoformat()}
    body = owner.http.get(url, params={"variable": "air_temperature", **asked}).json()
    assert [p["measured"] for p in body["points"]] == [20.0]
    assert any("no shield" in n for n in body["notes"])
    assert days == [(first.date(), first.date())]  # NASA counts days in UTC
    long = {"start": (NOW - timedelta(days=400)).isoformat(), "end": NOW.isoformat()}
    assert owner.http.get(url, params={"variable": "air_temperature", **long}).status_code == 422


def test_an_indoor_station_is_not_compared_with_outdoor_weather(person, project):
    owner = person()
    device = register(owner, home := project(owner), placement="indoors")
    url = f"/api/v1/projects/{home['id']}/devices/{device['id']}/comparison?variable=air_temperature"
    assert owner.http.get(url).status_code == 409


@pytest.fixture
def simulated(station, db, monkeypatch):
    """A finished year of heat in rooms. The bedroom's degrees are the number of the row in its file."""

    def make(origin="modelled"):
        owner, home = station.person, {"id": station.project_id}
        save(owner, home)
        design = new_design(owner, home)
        put(owner, home, design, {**SCENE, "origin": design["scene"]["origin"]})
        monkeypatch.setattr(weather_routes, "power_year", lambda *_: power_answer(hours=8808))
        weather = owner.http.post(
            f"/api/v1/projects/{home['id']}/weather", json={"source": "nasa_power", "year": 2025}
        )
        body = {"design_id": design["id"], "settings": {**ENERGY, "weather_id": weather.json()["id"]}}
        job = owner.http.post(f"/api/v1/projects/{home['id']}/simulations", json=body).json()
        room = {"id": "bedroom-1", "name": "Bedroom", "values": list(range(8760))}
        content = json.dumps({"variable": "zone_air_temperature", "rooms": [room]}).encode()
        key = f"projects/{home['id']}/{uuid.uuid4()}"
        storage.put(key, io.BytesIO(content), len(content), "application/json")
        db.add(SimulationOutput(
            job_id=uuid.UUID(job["id"]), name="zone_air_temperature.json", storage_key=key,
            size_bytes=len(content), sha256="0" * 64,
        ))  # fmt: skip
        db.execute(update(SimulationJob).values(status=JobStatus.COMPLETED, engine_name="EnergyPlus"))
        db.execute(update(WeatherDataset).values(origin=origin))
        db.commit()
        inside = register(owner, home, placement="indoors", name="Bedroom")
        url = f"/api/v1/projects/{home['id']}/devices/{inside['id']}/comparison"
        return inside["id"], url, {"variable": "air_temperature", "job_id": job["id"], "room_id": "bedroom-1"}

    return make


def test_a_room_is_compared_with_its_simulation_hour_for_hour(station, simulated, project, db):
    """The file's rows are hours of real time on a clock at UTC+5, whatever the clock on the wall says."""
    inside, url, params = simulated()
    first = datetime(2025, 6, 10, 9, tzinfo=UTC)
    hour = int((first - datetime(2024, 12, 31, 19, tzinfo=UTC)).total_seconds() // 3600)
    rows = [
        {"device": inside, "at": first + timedelta(minutes=5 * n), "value": hour - 1 + n // 12}
        for n in range(36)
    ]
    db.execute(
        text(
            "INSERT INTO sensor_readings (device_id, variable, observed_at, value) "
            "VALUES (:device, 'air_temperature', :at, :value)"
        ),
        rows,
    )
    db.commit()
    asked = {**params, "start": first.isoformat(), "end": (first + timedelta(hours=3)).isoformat()}
    body = station.http.get(url, params=asked).json()
    assert [(p["measured"], p["modelled"]) for p in body["points"]] == [
        (hour - 1 + n, hour + n) for n in range(3)
    ]
    assert body["agreement"]["bias"] == 1.0 and "EnergyPlus" in body["source"]
    assert station.http.get(url, params={**asked, "room_id": "no-such-room"}).status_code == 404
    assert station.http.get(url, params={**asked, "job_id": str(uuid.uuid4())}).status_code == 404
    assert station.http.get(url, params={**asked, "variable": "wind_speed"}).status_code == 409
    outdoors = station.http.get(f"{station.base}/comparison", params=asked)
    assert outdoors.status_code == 409 and "outdoors" in outdoors.json()["detail"]
    other = project(station.person, "Other")
    guest = register(station.person, other, placement="indoors")
    theirs = f"/api/v1/projects/{other['id']}/devices/{guest['id']}/comparison"
    assert (
        station.http.get(theirs, params=asked).status_code == 404
    )  # a study is only found in its own project
    db.execute(update(SimulationJob).values(status=JobStatus.FAILED))
    db.commit()
    assert station.http.get(url, params=asked).status_code == 409


def test_weather_files_of_typical_years_have_no_real_hours(station, simulated):
    _, url, params = simulated("user_supplied")
    answer = station.http.get(url, params=params)
    assert answer.status_code == 409 and "real year" in answer.json()["detail"]


def test_hours_after_29_february_keep_their_real_time():
    text = weather.from_power(power_answer("2023123100", 8832), 2024, 0)
    starts = weather.read_epw(text).real_hours()
    assert len(starts) == 8760 and len(set(starts)) == 8760
    assert starts[0] == datetime(2024, 1, 1, tzinfo=UTC) and starts[-1] == datetime(
        2024, 12, 31, 23, tzinfo=UTC
    )
    assert starts[59 * 24] == datetime(2024, 3, 1, tzinfo=UTC)


# On the dashboard


def test_the_dashboard_counts_stations(station, db):
    url = f"/api/v1/organizations/{station.person.organization_id}/dashboard"
    assert (station.http.get(url).json()["stations"], station.http.get(url).json()["stations_online"]) == (
        1,
        0,
    )
    station.send((NOW, {"air_temperature": 30.0}))
    body = station.http.get(url).json()
    assert body["stations_online"] == 1
    assert body["recent_activity"][0]["action"] == "device.registered"
    db.execute(update(Device).values(last_seen_at=NOW - timedelta(hours=2)))
    db.commit()
    assert station.http.get(url).json()["stations_online"] == 0
    station.http.post(f"{station.base}/retire")
    assert station.http.get(url).json()["stations"] == 0
