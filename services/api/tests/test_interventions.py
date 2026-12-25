"""Whether a tree, a roof or a shade really cooled a place, told apart from the weather."""

import io
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from sqlalchemy import insert, select, update

from app import statistics, storage, verification
from app.models import AuditLog, Device, JobStatus, Role, SimulationJob, SimulationOutput, sensor_readings
from app.rate_limit import limit
from app.routes import interventions
from app.routes import weather as weather_routes
from tests.test_design import SCENE, new_design, put
from tests.test_monitoring import register
from tests.test_simulations import ENERGY
from tests.test_site import save
from tests.test_weather import power_answer

ZONE = ZoneInfo("Asia/Kolkata")
BEFORE, WORKS, DONE = date(2026, 3, 1), date(2026, 4, 1), date(2026, 4, 3)
LAST = date(2026, 5, 3)  # 31 days before, 3 of work, 30 after

# The method


def test_the_width_of_an_interval_matches_the_tables():
    for freedom, expected in ((1, 12.706), (5, 2.571), (10, 2.228), (30, 2.042), (1000, 1.962)):
        assert statistics.quantile(freedom) == pytest.approx(expected, abs=0.001)


def follow(rng, n, carried):
    """Days that take after the day before."""
    noise = rng.standard_normal(n + 60)
    days = np.zeros(n + 60)
    for t in range(1, n + 60):
        days[t] = carried * days[t - 1] + noise[t]
    return days[60:]


@pytest.mark.parametrize("carried", [0, 0.5, 0.8])
def test_when_nothing_changed_a_change_is_seen_in_about_one_study_of_twenty(carried):
    rng = np.random.default_rng(3)
    studies = [verification.shift(follow(rng, 40, carried), follow(rng, 40, carried)) for _ in range(600)]
    alarms = np.mean([s.clear for s in studies])
    assert 0.01 < alarms < 0.09  # an ordinary t-test: 0.05, 0.26 and 0.56


def test_the_interval_holds_the_truth_and_shrinks_with_more_days():
    rng = np.random.default_rng(5)
    studies = [verification.shift(follow(rng, 40, 0.5), follow(rng, 40, 0.5) - 2) for _ in range(400)]
    assert 0.91 < np.mean([s.low <= -2 <= s.high for s in studies]) < 0.99
    short, long = (verification.shift(follow(rng, n, 0.5), follow(rng, n, 0.5)) for n in (20, 300))
    assert long.high - long.low < (short.high - short.low) / 2


def test_missing_days_are_left_out_and_not_joined():
    days = np.array([1, 2, np.nan, 4, 5, np.nan, np.nan, 3, 2, 1, 2, 3, 4, 5, 4, 3, 2, 1.0])
    found = verification.shift(days, days + 1)
    assert found.change == pytest.approx(1)
    kept = days[np.isfinite(days)]
    assert found.error > verification.shift(kept, kept + 1).error * 0.5  # an estimate, not a crash


def test_days_beside_a_gap_are_not_taken_for_neighbours():
    """How much a day takes after the one before is learned only where both were measured."""
    days = follow(np.random.default_rng(11), 3000, 0.8)
    days[::3] = np.nan
    _, _, worth = verification._mean(days)
    assert worth == pytest.approx(2000 * 0.2 / 1.8, rel=0.25)


def test_a_few_days_give_a_wider_interval_than_many():
    days = np.random.default_rng(2).standard_normal(12)
    few = verification.shift(days[:6], days[6:])
    assert (few.high - few.change) / few.error >= statistics.quantile(10)  # 2.23, where many days give 1.96


def test_the_average_the_hottest_and_the_coolest_hour_of_a_day():
    midnight = datetime(2026, 5, 1, tzinfo=ZONE)
    hours = {midnight + timedelta(hours=n): float(n) for n in range(24)}
    found = verification.by_day([hours], "Asia/Kolkata", date(2026, 5, 1), 1)
    assert {name: days[0, 0] for name, days in found.items()} == {"mean": 11.5, "hottest": 23, "coolest": 0}


def test_days_that_never_differ_give_no_certainty():
    assert verification.shift(np.zeros(20), np.ones(20)) is None  # a stuck or made-up sensor


# Through the API


@pytest.fixture
def study(person, project, db):
    owner = person()
    home = project(owner)

    class Study:
        http, project_id, owner_ = owner.http, home["id"], owner
        base = f"/api/v1/projects/{home['id']}/interventions"

        def station(self, name, change=0.0, *, until=LAST, skip=(), noise=0.3, drift=0.0, peak=0.0, seed=0,
                    **more):  # fmt: skip
            """Hourly readings: weather that warms by 6 °C over the study, and a change after the works, of
            all hours or of the hottest five."""
            device = register(owner, home, name=name, interval_s=3600, **more)
            rng = np.random.default_rng(seed or len(name))
            rows, days = [], (until - BEFORE).days + 1
            for n in range(days):
                day = BEFORE + timedelta(days=n)
                own = rng.normal(0, noise) + drift * n
                for hour in range(24):
                    if (n, hour) in skip or n in skip:
                        continue
                    at = datetime(day.year, day.month, day.day, hour, 30, tzinfo=ZONE)
                    value = 25 + 6 * n / 63 + 5 * np.sin((hour - 9) / 24 * 2 * np.pi) + own
                    value += peak if day > DONE and 13 <= hour <= 17 else 0
                    value += change if day > DONE else -20 if WORKS <= day <= DONE else 0
                    rows.append(
                        {
                            "device_id": uuid.UUID(device["id"]), "variable": "air_temperature",
                            "observed_at": at.astimezone(UTC), "value": float(value), "correction": 0,
                        }
                    )  # fmt: skip
            db.execute(insert(sensor_readings), rows)
            db.commit()
            return device["id"]

        def body(self, treated, control=(), **changes):
            return {
                "name": "Neem trees in the yard", "kind": "tree_planting",
                "latitude": 25.6171, "longitude": 85.1432, "before_from": str(BEFORE),
                "works_from": str(WORKS), "works_to": str(DONE), "after_to": str(LAST),
                "variable": "air_temperature", "measure": "mean",
                "treated": list(treated), "control": list(control), **changes,
            }  # fmt: skip

        def save(self, *stations, **changes):
            response = self.http.post(self.base, json=self.body(*stations, **changes))
            assert response.status_code == 201, response.text
            return response.json()["id"]

        def result(self, *stations, **changes):
            response = self.http.get(f"{self.base}/{self.save(*stations, **changes)}/result")
            assert response.status_code == 200, response.text
            return response.json()

    return Study()


def test_the_change_is_measured_against_the_control_and_not_against_the_weather(study):
    found = study.result([study.station("Yard", -1.5)], [study.station("Street")])
    assert found["verdict"] == "clear"
    assert found["before"] == {"first": "2026-03-01", "last": "2026-03-31", "days": 31}
    assert found["after"] == {"first": "2026-04-04", "last": "2026-05-03", "days": 30}
    mean = found["measures"][0]
    assert mean["measure"] == "mean"
    assert mean["change"] == pytest.approx(-1.5, abs=0.25)
    assert mean["low"] < -1.5 < mean["high"] < 0
    assert mean["treated_after"] > mean["treated_before"]  # the weather hid it
    assert mean["control_after"] - mean["control_before"] == pytest.approx(3.1, abs=0.5)
    assert [m["measure"] for m in found["measures"]] == ["mean", "hottest", "coolest"]
    assert len(found["days"]) == 64
    works = [d for d in found["days"] if str(WORKS) <= d["date"] <= str(DONE)]
    assert len(works) == 3 and all(d["treated"] < 15 for d in works)  # shown, but in neither period
    (air,) = found["environment"]
    assert air["variable"] == "air_temperature" and air["after"] - air["before"] == pytest.approx(
        3.1, abs=0.5
    )
    assert any("warmer" in w for w in found["warnings"])


def test_no_change_is_called_unclear_and_says_what_could_have_been_missed(study):
    found = study.result([study.station("Yard", seed=4)], [study.station("Street", seed=9)])
    assert found["verdict"] == "unclear"
    main = found["measures"][0]
    assert main["low"] < 0 < main["high"]


def test_a_change_no_larger_than_places_drift_by_themselves_is_not_called_clear(study):
    """Between airports where nothing was built, the difference moves by up to 0.7 °C all the same."""
    found = study.result(
        [study.station("Yard", -0.5, noise=0.05, seed=1)], [study.station("Street", noise=0.05, seed=2)]
    )
    assert found["measures"][0]["high"] < 0  # it does stand out from day to day
    assert found["verdict"] == "small"
    assert found["measures"][0]["drift"] == 0.7


def test_the_verdict_is_about_what_was_chosen_beforehand(study):
    """Shade takes 3 °C off the afternoons and does nothing else."""
    pair = [study.station("Yard", peak=-3, noise=0.1, seed=1)], [study.station("Street", noise=0.1, seed=2)]
    afternoons = study.result(*pair, measure="hottest")
    assert afternoons["verdict"] == "clear" and afternoons["measures"][0]["measure"] == "hottest"
    assert afternoons["measures"][0]["change"] == pytest.approx(-1.5, abs=0.2)  # 12:30 is the hottest now
    assert study.result(*pair, measure="mean", cost=500)["verdict"] == "small"


def test_today_does_not_count_before_it_is_over(study, monkeypatch):
    pair = [study.station("Yard")], [study.station("Street")]
    monkeypatch.setattr(interventions, "utcnow", lambda: datetime(2026, 5, 3, 23, 50, tzinfo=ZONE))
    assert study.result(*pair, after_to=None)["after"]["last"] == "2026-05-02"


def test_a_drift_that_was_never_looked_up_is_admitted(study, db):
    pair = [study.station("Yard", -1.5)], [study.station("Street")]
    db.execute(update(sensor_readings).values(variable="surface_temperature"))
    db.commit()
    found = study.result(*pair, variable="surface_temperature")
    assert found["verdict"] == "clear" and found["measures"][0]["drift"] is None
    assert any("surface temperature" in w and "drift" in w for w in found["warnings"])


def test_without_a_control_the_change_is_never_called_an_effect(study):
    found = study.result([study.station("Yard", -1.5)])
    assert found["verdict"] == "no_control"
    main = found["measures"][0]
    assert main["change"] == pytest.approx(1.6, abs=0.5)  # it even looks warmer
    assert main["low"] is None and main["high"] is None and main["control_before"] is None
    assert found["placebo"] is None


def test_too_few_days_give_no_answer(study):
    pair = (
        [study.station("Yard", -1.5, until=date(2026, 4, 13))],
        [study.station("Street", until=date(2026, 4, 13))],
    )
    found = study.result(*pair)
    assert found["verdict"] == "too_few_days"
    assert found["after"]["days"] == 10
    assert found["measures"][0]["low"] is None


def test_places_that_already_drifted_apart_prove_nothing(study):
    found = study.result(
        [study.station("Yard", -0.5, drift=-0.06, noise=0.2)], [study.station("Street", noise=0.2)]
    )
    assert found["verdict"] == "already_moving"
    assert found["placebo"]["change"] == pytest.approx(-0.95, abs=0.3)
    assert found["placebo"]["high"] < 0


def test_only_hours_that_every_station_measured_count(study):
    """Without the same hours, a station that sleeps at night would look hot."""
    nights = {(n, h) for n in range(64) for h in (2, 3)}
    afternoon = {(5, h) for h in (13, 14, 15)}  # three hours: the day isn't whole
    found = study.result(
        [study.station("Yard", noise=0, skip=nights | {9})],
        [study.station("Street", noise=0.01, skip=afternoon)],
    )
    main = found["measures"][0]
    assert main["treated_before"] == pytest.approx(main["control_before"], abs=0.05)
    assert found["before"]["days"] == 29


def test_a_day_is_a_day_where_the_station_is(study):
    """Local midnight is 18:30 UTC. In UTC, the last day of the works would leak into the time after."""
    found = study.result([study.station("Yard", noise=0.1)], [study.station("Street", noise=0.1)])
    assert min(d["treated"] for d in found["days"] if d["date"] > str(DONE)) > 24


def test_several_stations_are_averaged_and_all_must_have_measured(study):
    treated = [study.station("Yard", -1, seed=1), study.station("Garden", -3, seed=2, skip={2, 3, 40})]
    found = study.result(treated, [study.station("Street", seed=3)])
    assert found["measures"][0]["change"] == pytest.approx(-2, abs=0.3)
    assert (found["before"]["days"], found["after"]["days"]) == (29, 29)
    assert {s["name"]: s["days"] for s in found["stations"]} == {"Yard": 64, "Garden": 61, "Street": 64}


def test_what_could_look_like_a_change_is_pointed_out(study, db):
    yard, street = study.station("Yard", -1.5), study.station("Street", latitude=25.70)
    later = datetime(2026, 4, 10, tzinfo=UTC)
    newer = sensor_readings.c.device_id == uuid.UUID(yard), sensor_readings.c.observed_at > later
    db.execute(update(sensor_readings).where(*newer).values(correction=-0.5))
    moved = {
        "name": "Street",
        "placement": "outdoors",
        "latitude": 25.70,
        "longitude": 85.1432,
        "height_m": 2,
    }
    put_back = study.http.put(f"/api/v1/projects/{study.project_id}/devices/{street}", json=moved)
    assert put_back.status_code == 200
    db.execute(update(AuditLog).where(AuditLog.action == "device.changed").values(created_at=later))
    db.commit()
    warnings = " ".join(study.result([yard], [street])["warnings"])
    assert "Yard: its correction changed" in warnings
    assert "Street: its details were changed" in warnings
    assert "9.2 km" in warnings


def test_a_sensor_in_the_sun_is_pointed_out(study):
    found = study.result([study.station("Yard", shielded=False)], [study.station("Street")])
    assert [w for w in found["warnings"] if "no shield" in w] == [
        "Yard has no shield, so sun or shade on the sensor looks like warmer or cooler air."
    ]


def test_only_degrees_have_a_price_for_each_degree(study, db):
    pair = [study.station("Yard", -3)], [study.station("Street")]
    db.execute(update(sensor_readings).values(variable="relative_humidity"))
    db.commit()
    found = study.result(*pair, variable="relative_humidity", cost=100)
    assert found["verdict"] == "clear" and found["finance"]["cost_per_degree"] is None


def test_a_prediction_is_shown_beside_the_measurement_and_never_instead_of_it(study):
    prediction = {"source": "entered", "change": -4, "basis": "A study of similar trees"}
    found = study.result(
        [study.station("Yard", seed=4)], [study.station("Street", seed=9)], prediction=prediction
    )
    assert found["predicted"] == {"change": -4, "source": "A study of similar trees"}
    assert found["verdict"] == "unclear"  # a simulated improvement is not a real one


def test_money_comes_from_the_users_own_numbers(study):
    pair = [study.station("Yard", -2)], [study.station("Street")]
    drier = [study.station("Porch", -0.5, noise=0.05, seed=1)], [study.station("Road", noise=0.05, seed=2)]
    small = study.result(*drier, cost=100)
    assert small["verdict"] == "small" and small["finance"]["cost_per_degree"] is None
    found = study.result(*pair, cost=100_000, yearly_saving=30_000, yearly_upkeep=5_000)["finance"]
    assert found["currency"] == "INR" and found["payback_years"] == 4
    assert found["cost_per_degree"] == pytest.approx(50_000, rel=0.2)
    never = study.result(*pair, cost=100_000, yearly_saving=5_000, yearly_upkeep=5_000)["finance"]
    assert never["payback_years"] is None
    unproven = study.result([pair[1][0]], [pair[0][0]], cost=100, after_to="2026-04-05")["finance"]
    assert unproven["cost_per_degree"] is None and unproven["payback_years"] is None
    assert study.result(*pair)["finance"] is None


@pytest.fixture
def two_years(study, db, monkeypatch):
    """Two finished studies of heat in rooms: the hall at 30 °C all year, and at 27.5 °C with a cool roof."""
    owner, home = study.owner_, {"id": study.project_id}
    save(owner, home)
    design = new_design(owner, home)
    put(owner, home, design, {**SCENE, "origin": design["scene"]["origin"]})
    monkeypatch.setattr(weather_routes, "power_year", lambda *_: power_answer(hours=8808))
    weather = owner.http.post(
        f"/api/v1/projects/{home['id']}/weather", json={"source": "nasa_power", "year": 2025}
    )
    body = {"design_id": design["id"], "settings": {**ENERGY, "weather_id": weather.json()["id"]}}
    jobs = []
    for degrees in (30.0, 27.5):
        job = owner.http.post(f"/api/v1/projects/{home['id']}/simulations", json=body).json()["id"]
        room = {"id": "hall", "name": "Hall", "values": [degrees] * 8760}
        content = json.dumps({"start": "2025-01-01T00:30:00", "rooms": [room]}).encode()
        key = f"projects/{home['id']}/{uuid.uuid4()}"
        storage.put(key, io.BytesIO(content), len(content), "application/json")
        file = {"name": "zone_air_temperature.json", "storage_key": key, "size_bytes": len(content)}
        db.add(SimulationOutput(job_id=uuid.UUID(job), sha256="0" * 64, **file))
        jobs.append(job)
    db.execute(
        update(SimulationJob).values(
            status=JobStatus.COMPLETED, engine_name="EnergyPlus", conditions_sha256="a" * 64
        )
    )
    db.commit()
    return {"source": "simulations", "before_job_id": jobs[0], "after_job_id": jobs[1], "room_id": "hall"}


def test_a_prediction_can_come_from_two_simulations_of_the_same_room(study, two_years, db):
    inside = {"placement": "indoors"}
    pair = [study.station("Hall", -1, **inside)], [study.station("Next room", **inside)]
    found = study.result(*pair, prediction=two_years)
    assert found["predicted"]["change"] == -2.5
    assert "EnergyPlus" in found["predicted"]["source"] and "Hall" in found["predicted"]["source"]
    assert found["measures"][0]["change"] == pytest.approx(-1, abs=0.3)  # what was measured
    assert found["measures"][0]["drift"] is None  # airports say nothing about rooms

    def refused(**changes):
        response = study.http.post(study.base, json=study.body(*pair, **{"prediction": two_years, **changes}))
        return response.status_code, response.json()["detail"]

    assert refused(prediction={**two_years, "room_id": "attic"})[0] == 404
    assert refused(prediction={**two_years, "before_job_id": str(uuid.uuid4())})[0] == 404
    assert refused(variable="wind_speed")[0] == 409
    other = update(SimulationJob).where(SimulationJob.id == uuid.UUID(two_years["after_job_id"]))
    db.execute(other.values(conditions_sha256="b" * 64))
    db.commit()
    status, why = refused()
    assert status == 409 and "same weather" in why


def test_a_day_in_a_simulated_year_stands_for_the_same_day_of_any_year():
    hours = [float(n // 24) for n in range(8760)]  # the number of the day
    before = {"start": "2025-01-01T00:30:00", "rooms": [{"id": "a", "values": hours}]}
    after = {"start": "2025-01-01T00:30:00", "rooms": [{"id": "a", "values": [v * 2 for v in hours]}]}
    days = [date(2026, 1, 2), date(2026, 1, 4)]  # numbers 1 and 3
    assert verification.predicted(before, after, "a", days, "mean") == 2
    assert verification.predicted(before, after, "a", [], "mean") is None
    assert verification.predicted(before, after, "a", [date(2028, 2, 29)], "mean") is None  # not in the file


# Keeping them


def test_interventions_are_listed_changed_and_deleted(study, db):
    yard, street = study.station("Yard", until=BEFORE), study.station("Street", until=BEFORE)
    made = study.save([yard], [street], cost=5)
    (listed,) = study.http.get(study.base).json()["items"]
    assert listed["id"] == made and listed["treated"] == [yard] and listed["control"] == [street]
    assert listed["kind"] == "tree_planting" and listed["latitude"] == 25.6171 and listed["cost"] == 5
    changed = study.http.put(
        f"{study.base}/{made}", json=study.body([street], [yard], name="Other way round")
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["treated"] == [street] and changed.json()["cost"] is None
    assert study.http.delete(f"{study.base}/{made}").status_code == 204
    assert study.http.get(study.base).json()["items"] == []
    assert db.get(Device, uuid.UUID(yard)) is not None  # the stations and their readings stay
    done = db.scalars(select(AuditLog.action).where(AuditLog.action.startswith("intervention."))).all()
    assert sorted(done) == ["intervention.added", "intervention.changed", "intervention.deleted"]


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"works_from": "2026-02-01"}, "before the works"),
        ({"works_to": "2026-03-30"}, "end before they start"),
        ({"after_to": "2026-04-03"}, "after the works"),
        ({"before_from": "2024-01-01"}, "400 days"),
        ({"works_to": "2028-04-03", "after_to": "2028-05-01"}, "400 days"),
        ({"before_from": "0001-01-01", "works_from": "0001-02-01"}, "greater than or equal"),
        ({"works_to": "9999-12-31", "after_to": None}, "less than or equal"),
        ({"treated": []}, "at least 1"),
        ({"kind": "wishful_thinking"}, "Input should be"),
        ({"prediction": {"source": "entered", "change": -2, "basis": " "}}, "at least 1"),
        ({"cost": -1}, "greater than or equal"),
        ({"surprise": 1}, "Extra"),
    ],
)
def test_impossible_plans_are_refused(study, changes, says):
    response = study.http.post(study.base, json={**study.body([str(uuid.uuid4())]), **changes})
    assert response.status_code == 422 and says in response.text


def test_stations_must_be_the_projects_own_and_comparable(study, person, project):
    yard = study.station("Yard", until=BEFORE)
    hall = study.station("Hall", until=BEFORE, placement="indoors")
    other = person("Ben")
    foreign = register(other, project(other))["id"]

    def refused(treated, control):
        response = study.http.post(study.base, json=study.body(treated, control))
        return response.status_code, response.json()["detail"]

    assert refused([foreign], []) == (404, "Station not found.")
    status, why = refused([yard], [yard])
    assert status == 422 and "both sides" in str(why)
    status, why = refused([yard], [hall])
    assert status == 422 and "indoors" in why


def test_an_intervention_is_only_found_in_its_own_project(study, project):
    made = study.save([study.station("Yard", until=BEFORE)])
    other = f"/api/v1/projects/{project(study.owner_)['id']}/interventions/{made}"
    assert study.http.get(f"{other}/result").status_code == 404
    assert study.http.delete(other).status_code == 404


def test_results_and_interventions_have_a_limit(study, monkeypatch):
    yard = study.station("Yard", until=BEFORE)
    made = study.save([yard])
    who = study.http.get("/api/v1/auth/me").json()["id"]
    for _ in range(120):
        limit(f"verify:{who}", 120, 3600)
    assert study.http.get(f"{study.base}/{made}/result").status_code == 429
    monkeypatch.setattr(interventions, "MOST", 1)
    assert study.http.post(study.base, json=study.body([yard])).status_code == 409


def test_only_people_who_may_edit_can_add_and_others_see_nothing(study, person, join, assign):
    made = study.save([study.station("Yard", until=BEFORE)])
    viewer, stranger = person("Vi"), person("Sam")
    join(viewer, study.owner_.organization_id, Role.VIEWER)
    assign(viewer, {"id": study.project_id, "organization_id": study.owner_.organization_id})
    body = study.body([str(uuid.uuid4())])
    assert viewer.http.get(f"{study.base}/{made}/result").status_code == 200
    assert viewer.http.post(study.base, json=body).status_code == 403
    assert viewer.http.put(f"{study.base}/{made}", json=body).status_code == 403
    assert viewer.http.delete(f"{study.base}/{made}").status_code == 403
    for method, path in (("get", ""), ("post", ""), ("get", f"/{made}/result"), ("delete", f"/{made}")):
        more = {"json": body} if method == "post" else {}
        assert getattr(stranger.http, method)(study.base + path, **more).status_code == 404
    study.http.post(f"/api/v1/projects/{study.project_id}/archive")
    assert study.http.delete(f"{study.base}/{made}").status_code == 409
    assert json.dumps(study.http.get(study.base).json())  # still readable
