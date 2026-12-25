"""Comparing designs: only what was calculated under the same conditions, and nothing filled in."""

import copy
import uuid
from datetime import timedelta

import pytest
from shapely.geometry import box

from app import library
from app.comparison import MEASURES, Limits, Price, amounts, beaten_by, check, cost, covers
from app.models import JobStatus, Role, SimulationJob, utcnow
from app.routes import weather as weather_routes
from app.scene import Scene
from tests.test_design import SCENE, designs, new_design, put
from tests.test_simulations import SOLAR, studio, work, year  # noqa: F401 -- fixtures
from tests.test_simulations import url as simulations
from tests.test_site import PLOT, save
from tests.test_weather import power_answer

NAMES = {c.id: c.name for c in library.CONSTRUCTIONS}
BRICK, ROOF, FLOOR = (str(library.DEFAULTS[k]) for k in ("wall", "roof", "floor"))
GLASS, DOOR = str(library.DEFAULTS["window"]), str(library.DEFAULTS["door"])
GROUND = {m.name: str(m.id) for m in library.MATERIALS if m.category == "ground"}
KEYS = {m.key: m for m in MEASURES}


def scene(change=None, **fields):
    data = copy.deepcopy(SCENE) | fields
    if change:
        change(data)
    return Scene.model_validate(data)


def area(kind, x, y, width, depth, material="Grass", name=""):
    points = [[x, y], [x + width, y], [x + width, y + depth], [x, y + depth]]
    id = f"{kind}-{uuid.uuid4().hex[:8]}"
    return {"id": id, "name": name, "shape": "area", "kind": kind, "points": points,
            "material_id": GROUND[material]}  # fmt: skip


def tree(x, y, crown=4, height=6):
    return {"id": f"tree-{uuid.uuid4().hex[:8]}", "name": "", "shape": "tree", "kind": "tree",
            "position": [x, y], "height_m": height, "crown_m": crown, "crown_base_m": 2,
            "light_through": 0.03}  # fmt: skip


def found(of, key):
    return next((i.amount for i in of.items if i.key == key), 0)


# Amounts, against the example house worked out by hand


def test_the_example_house_is_counted_correctly():
    plot = box(-50, -50, 50, 50)
    of = amounts(scene(objects=[area("lawn", -40, -40, 20, 10), tree(-30, -30)]), plot, NAMES)
    assert (of.floor_m2, of.footprint_m2, of.plot_m2) == (32, 32, 10_000)
    assert (of.coverage_percent, of.floor_area_ratio) == (0.32, 0.003)
    assert (of.green_m2, of.green_percent, of.trees) == (200, 2, 1)
    # 26 m of outside wall and 3 m between the rooms, 3 m high, without the window and the door.
    assert found(of, BRICK) == pytest.approx(29 * 3 - 2.4 - 1.89)
    assert found(of, GLASS) == pytest.approx(2.4) and found(of, DOOR) == pytest.approx(1.89)
    assert found(of, FLOOR) == 32 and found(of, ROOF) == 32
    assert found(of, "overhang") == pytest.approx(0.6 * 2)
    assert found(of, "lawn") == 200 and found(of, "tree") == 1
    assert next(i for i in of.items if i.key == BRICK).name == "Brick wall, 230 mm, plastered"
    assert (of.smallest_room.name, of.smallest_room.value) == ("Bedroom", 12)
    assert (of.narrowest_room.name, of.narrowest_room.value) == ("Bedroom", pytest.approx(3))
    assert (of.narrowest_door.name, of.narrowest_door.value) == ("Living room", 0.9)


def upstairs(data, rooms=slice(None)):
    """A second storey with some of the same rooms."""
    storeys = data["buildings"][0]["storeys"]
    upper = copy.deepcopy(storeys[0]) | {"id": "storey-01", "name": "First floor", "level": 1}
    upper["rooms"] = upper["rooms"][rooms]
    for room in upper["rooms"]:
        room["id"] += "-up"
        for wall in room["walls"]:
            wall["id"] += "-up"
            for opening in wall["openings"]:
                opening["id"] += "-up"
    storeys.append(upper)


def test_only_what_the_sky_reaches_is_roof():
    of = amounts(scene(lambda d: upstairs(d, slice(1))), None, NAMES)  # only the living room has one above
    assert found(of, ROOF) == pytest.approx(12 + 20) and found(of, FLOOR) == 52
    assert (of.floor_m2, of.footprint_m2) == (52, 32)
    assert (of.plot_m2, of.coverage_percent, of.floor_area_ratio, of.green_percent) == (None,) * 4


def test_a_basement_takes_no_ground():
    def bury(data):
        upstairs(data)
        for storey, level in zip(data["buildings"][0]["storeys"], (-1, 0), strict=True):
            storey["level"] = level
        rooms = data["buildings"][0]["storeys"][1]["rooms"]
        del rooms[1]
        rooms[0]["walls"][1]["openings"] = []

    assert amounts(scene(bury), None, NAMES).footprint_m2 == 20


def test_ground_under_a_building_or_off_the_plot_is_not_green():
    lawn = area("lawn", 0, 0, 40, 40)  # the house stands on it
    garden = area("garden", 30, 0, 10, 40)  # lies on the lawn
    of = amounts(scene(objects=[lawn, garden]), box(0, 0, 20, 100), NAMES)
    house_on_plot = 32  # all of it: x from 8 to 19, y from 20 to 28
    assert of.green_m2 == pytest.approx(20 * 40 - house_on_plot, abs=0.1)


def test_a_wall_between_two_rooms_is_shared_by_both_constructions():
    insulated = next(c for c in library.CONSTRUCTIONS if c.name == "Insulated brick wall")

    def change(data):
        for wall in data["buildings"][0]["storeys"][0]["rooms"][1]["walls"]:
            wall["construction_id"] = str(insulated.id)

    of = amounts(scene(change), None, NAMES)
    half = (9 - 1.89) / 2
    assert found(of, BRICK) == pytest.approx(15 * 3 - 2.4 + half, abs=0.01)
    assert found(of, str(insulated.id)) == pytest.approx(11 * 3 + half, abs=0.01)


# Money: only from prices someone gave


def test_a_cost_is_given_only_when_everything_has_a_price():
    of = amounts(scene(), None, NAMES)
    none = cost(of, {})
    assert none.build is None and none.upkeep is None and len(none.missing) == 6
    prices = {key: Price(build=100) for key in (BRICK, ROOF, FLOOR, GLASS, "overhang")}
    partly = cost(of, prices)
    assert partly.build is None and partly.missing == ["Timber door, 35 mm"]
    prices[DOOR] = Price(build=1000)
    prices[ROOF] = Price(build=100, upkeep=5)
    whole = cost(of, prices)
    walls = 29 * 3 - 2.4 - 1.89
    assert whole.build == pytest.approx(100 * (walls + 32 + 32 + 2.4 + 1.2) + 1000 * 1.89)
    assert whole.missing == [] and whole.upkeep == 5 * 32


def test_limits_are_checked_and_what_cannot_be_checked_is_said():
    of = amounts(scene(objects=[area("lawn", -40, -40, 20, 10)]), box(-50, -50, 50, 50), NAMES)
    limits = Limits(budget=1000, coverage_percent=0.3, floor_area_ratio=1, green_percent=2, room_m2=9.5,
                    room_width_m=3.5, door_width_m=0.9)  # fmt: skip
    kept = {c.key: c for c in check(of, cost(of, {}), limits)}
    assert {k: c.kept for k, c in kept.items()} == {
        "budget": None, "coverage_percent": False, "floor_area_ratio": True, "green_percent": True,
        "room_m2": True, "room_width_m": False, "door_width_m": True,
    }  # fmt: skip
    assert (kept["room_width_m"].value, kept["room_width_m"].where) == (pytest.approx(3), "Bedroom")
    assert check(of, cost(of, {}), Limits()) == []
    empty = amounts(scene(buildings=[]), None, NAMES)
    assert {c.kept for c in check(empty, cost(empty, {}), limits)} == {None, True}  # nothing costs nothing


# Which designs are beaten


def test_a_design_is_beaten_only_by_one_that_is_nowhere_worse():
    goals = [KEYS["hot_hours"], KEYS["enough_daylight"]]  # less is better, more is better
    values = [(100, 50), (90, 50), (80, 40), (120, 49)]
    assert beaten_by(values, goals, [True] * 4) == [[1], [], [], [0, 1]]


def test_differences_too_small_to_mean_anything_do_not_count():
    goals = [KEYS["hot_hours"], KEYS["enough_daylight"]]
    assert beaten_by([(1000, 50), (995, 50.2)], goals, [True, True]) == [[], []]
    assert beaten_by([(1000, 50), (900, 49.8)], goals, [True, True]) == [[1], []]
    assert beaten_by([(0, 50), (0, 60)], goals, [True, True]) == [[1], []]


def test_a_design_outside_the_limits_beats_nobody_and_a_missing_result_is_not_judged():
    goals = [KEYS["hot_hours"]]
    assert beaten_by([(100,), (50,), (None,)], goals, [True, False, True]) == [[], [], None]
    assert beaten_by([(100,), (50,)], [], [True, True]) == [None, None]


# Through the API


ROOMS = [
    {"room_id": "living-1", "name": "Living room", "area_m2": 20, "hot_hours_in_use": 400,
     "hours_in_use": 1825, "hottest_c": 36, "cooling_kwh": 2000, "heating_kwh": 10},
    {"room_id": "bedroom-1", "name": "Bedroom", "area_m2": 12, "hours_in_use": 3650, "hot_hours_in_use": 1200,
     "hottest_c": 38, "cooling_kwh": 0, "heating_kwh": 0},
]  # fmt: skip
ENERGY = {"rooms": ROOMS, "electricity_kwh": 900.0, "electricity_kwh_m2": 28.1}


@pytest.fixture
def two(studio):  # noqa: F811
    """Two alternatives: the house, and a copy of it."""
    asha, campus, first = studio
    return asha, campus, first, new_design(asha, campus, "Option B", copy_of=first["id"])


def compare(person, project, *compared, status=200, **params):
    query = {"design": [d["id"] for d in compared], **params}
    response = person.http.get(f"/api/v1/projects/{project['id']}/comparison", params=query)
    assert response.status_code == status, response.text
    return response.json()


def ask(person, project, design, settings):
    body = {"design_id": design["id"], "settings": settings}
    response = person.http.post(simulations(project), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def finish(db, job, summary=ENERGY, version="1", **fields):
    row = db.get(SimulationJob, job["id"])
    row.status, row.summary, row.finished_at = JobStatus.COMPLETED, summary, utcnow()
    row.engine_name, row.engine_version = "An engine", version
    row.created_at = utcnow()  # a test is one transaction, in which the database's clock stands still
    for name, value in fields.items():
        setattr(row, name, value)
    db.commit()
    return row


def study(answer, name):
    return next(s for s in answer["studies"] if s["study"] == name)


def value(answer, key):
    return next(m["values"] for m in answer["measures"] if m["key"] == key)


def test_two_designs_simulated_separately_can_be_compared(two, work):  # noqa: F811
    """The acceptance criterion of Phase 10, with a real engine."""
    asha, campus, first, second = two
    data = second["scene"]
    data["objects"] = [area("parking", -10, 0, 5, 5, "Asphalt"), tree(-7.5, 2.5, crown=8)]
    assert put(asha, campus, second, data).status_code == 200
    first_scene = asha.http.get(f"{designs(campus)}/{first['id']}").json()["scene"]
    first_scene["objects"] = [data["objects"][0]]  # the same parking without the tree
    assert put(asha, campus, first, first_scene, base=2).status_code == 200

    settings = {**SOLAR, "cell_m": 1}
    for design in (first, second):
        assert work(ask(asha, campus, design, settings)).status == JobStatus.COMPLETED
    answer = compare(asha, campus, first, second)
    assert [d["name"] for d in answer["designs"]] == ["Option A", "Option B"]
    sun = study(answer, "solar")
    assert [r["state"] for r in sun["runs"]] == ["used", "used"]
    assert sun["runs"][0]["job_id"] != sun["runs"][1]["job_id"]
    assert sun["engine_version"] and sun["settings"]["cell_m"] == 1
    bare, shaded = value(answer, "parking_shade")
    assert shaded > bare + 20
    assert value(answer, "garden_shade") == [None, None]  # neither has a garden
    assert value(answer, "cooling_kwh") == [None, None]  # nobody has run that study
    assert value(answer, "trees") == [0, 1]


def test_results_are_summed_and_averaged_over_the_rooms_people_use(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    finish(db, ask(asha, campus, first, settings))
    stairs = {**ROOMS[1], "room_id": "stairs-1", "hot_hours_in_use": 9999, "hottest_c": 60, "cooling_kwh": 7}
    finish(db, ask(asha, campus, second, settings), {**ENERGY, "rooms": [*ROOMS, stairs]})
    answer = compare(asha, campus, first, second)
    assert value(answer, "cooling_kwh") == [2000, 2007]
    assert value(answer, "hot_hours") == [pytest.approx((20 * 400 + 12 * 1200) / 32, abs=0.1)] * 2
    assert value(answer, "hottest_c") == [38, 38]
    assert value(answer, "electricity_kwh_m2") == [28.1, 28.1]
    assert value(answer, "running_cost") == [None, None]


def test_different_conditions_are_never_compared(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    finish(db, ask(asha, campus, first, settings))
    finish(db, ask(asha, campus, second, {**settings, "cooling_cop": 4, "too_hot_c": 28}))
    runs = study(compare(asha, campus, first, second), "energy")["runs"]
    assert [r["state"] for r in runs] == ["other_conditions", "used"]  # the newest one counts
    assert runs[0]["differs"] == ["efficiency of cooling", "what counts as too hot"]
    answer = compare(asha, campus, first, second)
    assert value(answer, "cooling_kwh")[0] is None and value(answer, "cooling_kwh")[1] is not None

    finish(db, ask(asha, campus, second, settings))
    answer = compare(asha, campus, first, second)
    assert [r["state"] for r in study(answer, "energy")["runs"]] == ["used", "used"]
    assert None not in value(answer, "cooling_kwh")


def test_another_version_of_the_engine_is_another_condition(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    finish(db, ask(asha, campus, first, settings), version="1")
    finish(db, ask(asha, campus, second, settings), version="2")
    runs = study(compare(asha, campus, first, second), "energy")["runs"]
    assert runs[0]["state"] == "other_conditions" and runs[0]["differs"] == [
        "version of the simulation program"
    ]


def test_a_result_for_an_older_version_of_a_design_does_not_count(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    for design in (first, second):
        finish(db, ask(asha, campus, design, settings))
    assert put(asha, campus, first, first["scene"], base=2).status_code == 200
    answer = compare(asha, campus, first, second)
    run = study(answer, "energy")["runs"][0]
    assert (run["state"], run["revision"], answer["designs"][0]["revision"]) == ("older_version", 2, 3)
    assert value(answer, "cooling_kwh")[0] is None

    waiting = ask(asha, campus, first, settings)
    assert study(compare(asha, campus, first, second), "energy")["runs"][0]["state"] == "running"
    finish(db, waiting, status=JobStatus.FAILED)
    assert study(compare(asha, campus, first, second), "energy")["runs"][0]["state"] == "older_version"


def test_results_from_before_conditions_were_recorded_are_left_out(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    for design in (first, second):
        finish(db, ask(asha, campus, design, settings), conditions_sha256=None)
    answer = study(compare(asha, campus, first, second), "energy")
    assert {r["state"] for r in answer["runs"]} == {"other_conditions"} and answer["like"] is None
    assert answer["runs"][0]["differs"] == ["run before conditions were recorded"]


def test_changed_surroundings_ask_for_everything_again(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    finish(db, ask(asha, campus, first, settings))
    assert study(compare(asha, campus, first, second), "energy")["again"] is False
    wider = copy.deepcopy(PLOT)
    wider["coordinates"][0][1][0] = wider["coordinates"][0][2][0] = 85.1441
    assert save(asha, campus, wider, base=1).status_code == 200
    answer = study(compare(asha, campus, first, second), "energy")
    assert answer["again"] is True and answer["runs"][0]["state"] == "used"

    finish(db, ask(asha, campus, second, settings))
    runs = study(compare(asha, campus, first, second), "energy")["runs"]
    assert runs[0]["differs"] == ["the plot or its surroundings"]


def test_a_neighbour_counts_only_when_surroundings_are_included(studio, db):  # noqa: F811
    asha, campus, design = studio

    def conditions(**changes):
        job = ask(asha, campus, design, {**SOLAR, **changes})
        return db.get(SimulationJob, job["id"]).conditions_sha256

    with_them, alone = conditions(), conditions(include_surroundings=False)
    assert with_them != alone and conditions() == with_them
    shape = {"type": "Polygon", "coordinates": [
        [[85.1441, 25.6171], [85.1442, 25.6171], [85.1442, 25.6172], [85.1441, 25.6171]]]}  # fmt: skip
    body = {"kind": "building", "name": "New tower", "geometry": shape, "height_m": 30}
    added = asha.http.post(f"/api/v1/projects/{campus['id']}/site/features", json=body)
    assert added.status_code == 201, added.text
    assert conditions() != with_them and conditions(include_surroundings=False) == alone


def test_the_same_study_is_run_for_the_others(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    like = finish(
        db, ask(asha, campus, first, {"engine": "energy", "weather_id": year["id"], "cooling_cop": 4})
    )
    runs = f"/api/v1/projects/{campus['id']}/comparison/runs"
    made = asha.http.post(runs, json={"like": str(like.id), "design_ids": [second["id"]]})
    assert made.status_code == 201, made.text
    (job,) = made.json()
    assert job["design_id"] == second["id"] and job["settings"] == like.settings
    finish(db, job)
    answer = compare(asha, campus, first, second)
    assert [r["state"] for r in study(answer, "energy")["runs"]] == ["used", "used"]
    for body, status in (
        ({"like": str(uuid.uuid4()), "design_ids": [second["id"]]}, 404),
        ({"like": str(like.id), "design_ids": [str(uuid.uuid4())]}, 404),
        ({"like": str(like.id), "design_ids": []}, 422),
        ({"like": str(like.id), "design_ids": [second["id"]] * 2}, 422),
    ):
        assert asha.http.post(runs, json=body).status_code == status, body


def test_daylight_is_studied_in_the_rooms_each_design_has(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "daylight", "mode": "year", "weather_id": year["id"], "room_ids": ["living-1"]}
    rooms = [{"room_id": "living-1", "name": "Living room", "area_m2": 20, "sda_percent": 40,
              "ase_percent": 5, "useful_mean": 60}]  # fmt: skip
    like = finish(db, ask(asha, campus, first, settings), {"frames": [{"rooms": rooms}]})
    data = second["scene"]
    for room in data["buildings"][0]["storeys"][0]["rooms"]:
        room["id"] = f"other-{room['id']}"
    data["buildings"][0]["storeys"][0]["rooms"][1]["use"] = "stairs"
    assert put(asha, campus, second, data).status_code == 200
    runs = f"/api/v1/projects/{campus['id']}/comparison/runs"
    ids = [first["id"], second["id"]]
    same, other = asha.http.post(runs, json={"like": str(like.id), "design_ids": ids}).json()
    assert same["settings"]["room_ids"] == ["living-1"]
    assert other["settings"]["room_ids"] == [
        "other-living-1"
    ]  # none of those rooms, so all that are lived in
    bigger = [{**rooms[0], "area_m2": 30, "sda_percent": 80}, {**rooms[0], "area_m2": 10}]
    finish(db, other, {"frames": [{"rooms": bigger}]})
    answer = compare(asha, campus, first, second)
    assert [r["state"] for r in study(answer, "daylight")["runs"]] == ["used", "used"]
    assert value(answer, "enough_daylight") == [40, 70]


def test_a_moment_of_daylight_is_not_a_year(two, db):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "daylight", "mode": "moment", "date": "2026-06-21", "time": "12:00",
                "room_ids": ["living-1"]}  # fmt: skip
    finish(db, ask(asha, campus, first, settings), {"frames": [{"rooms": []}]})
    assert study(compare(asha, campus, first, second), "daylight")["runs"][0]["state"] == "none"


def outdoor_summary(shaded=(None, 20, 40)):
    hours = [{"shaded_percent": s, "utci_mean_c": 30} for s in shaded]
    return {"hours": hours, "hottest": {"utci_mean_c": 44.4}, "strong_heat_stress_mean_h": 9.5}


def test_heat_outdoors_is_compared_too(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "outdoor", "weather_id": year["id"]}
    finish(db, ask(asha, campus, first, settings), outdoor_summary())
    answer = compare(asha, campus, first, second)
    assert value(answer, "strong_heat_h") == [9.5, None] and value(answer, "felt_c") == [44.4, None]
    assert value(answer, "shade") == [30, None]  # while the sun is up


def test_prices_and_limits_belong_to_the_project(two, person, join, assign, db, year):  # noqa: F811
    asha, campus, first, second = two
    where = f"/api/v1/projects/{campus['id']}/comparison/settings"
    prices = {key: {"build": 1000} for key in (BRICK, ROOF, FLOOR, GLASS, DOOR, "overhang")}
    body = {"currency": "INR", "electricity_price": 8, "prices": prices, "limits": {"room_m2": 13}}
    saved = asha.http.put(where, json=body)
    assert saved.status_code == 200, saved.text
    finish(db, ask(asha, campus, first, {"engine": "energy", "weather_id": year["id"]}))
    answer = compare(asha, campus, first, second)
    assert answer["settings"]["electricity_price"] == 8
    assert value(answer, "running_cost") == [7200, None]
    assert value(answer, "build_cost")[0] == pytest.approx(1000 * (82.71 + 32 + 32 + 2.4 + 1.89 + 1.2))
    assert answer["designs"][0]["limits"][0]["kept"] is False
    for bad in ({"currency": "rupees"}, {"electricity_price": -1}, {"prices": {"tree": {"build": -5}}},
                {"limits": {"height": 3}}, {"limits": {"green_percent": 101}}):  # fmt: skip
        assert asha.http.put(where, json=body | bad).status_code == 422, bad

    viewer = join(person(), asha.organization_id, Role.VIEWER)
    assign(viewer, campus)
    assert compare(viewer, campus, first, second)["designs"]
    assert viewer.http.put(where, json=body).status_code == 403


def test_goals_decide_which_designs_are_beaten(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    finish(db, ask(asha, campus, first, settings))
    cooler = [{**r, "hot_hours_in_use": 10} for r in ROOMS]
    finish(db, ask(asha, campus, second, settings), {**ENERGY, "rooms": cooler, "electricity_kwh_m2": 40})
    answer = compare(asha, campus, first, second)
    assert answer["goals"] == ["electricity_kwh_m2", "hot_hours"]  # those with a result for every design
    assert [d["beaten_by"] for d in answer["designs"]] == [[], []]
    answer = compare(asha, campus, first, second, goal=["hot_hours"])
    assert [d["beaten_by"] for d in answer["designs"]] == [[second["id"]], []]
    answer = compare(asha, campus, first, second, goal=["enough_daylight"])
    assert [d["beaten_by"] for d in answer["designs"]] == [None, None]
    compare(asha, campus, first, second, goal=["roof_sun_h"], status=422)  # neither more nor less is better
    compare(asha, campus, first, second, goal=["beauty"], status=422)


def test_only_designs_one_may_see_are_compared(two, person, project):
    asha, campus, first, second = two
    stranger = person()
    compare(stranger, campus, first, second, status=404)
    theirs = project(stranger)
    save(stranger, theirs)
    foreign = new_design(stranger, theirs)
    compare(asha, campus, first, foreign, status=404)
    compare(asha, campus, first, first, status=422)
    compare(asha, campus, status=422)
    compare(asha, campus, *({"id": str(uuid.uuid4())} for _ in range(7)), status=422)


def test_the_newest_of_several_equal_runs_is_shown(two, db, year):  # noqa: F811
    asha, campus, first, second = two
    settings = {"engine": "energy", "weather_id": year["id"]}
    old = finish(db, ask(asha, campus, first, settings), {**ENERGY, "electricity_kwh": 1})
    old.created_at -= timedelta(hours=1)
    db.commit()
    new = finish(db, ask(asha, campus, first, settings), {**ENERGY, "electricity_kwh": 2})
    answer = compare(asha, campus, first, second)
    assert study(answer, "energy")["runs"][0]["job_id"] == str(new.id)
    assert value(answer, "electricity_kwh") == [2, None]


def test_a_repeated_run_keeps_its_conditions(studio, work, db):  # noqa: F811
    asha, campus, design = studio
    job = ask(asha, campus, design, SOLAR)
    first = work(job).conditions_sha256
    again = asha.http.post(simulations(campus, job, "/retry")).json()
    assert first and db.get(SimulationJob, again["id"]).conditions_sha256 == first


def test_a_building_outside_the_plot_takes_none_of_it():
    whole = covers(scene().buildings[0])
    west, south, east, north = whole.bounds
    half = box(west - 50, south - 50, whole.centroid.x, north + 50)
    of = amounts(scene(), half, NAMES)
    inside = whole.intersection(half).area
    assert 0 < inside < whole.area
    assert of.coverage_percent == pytest.approx(100 * inside / half.area, abs=0.01)
    assert of.outside_m2 == pytest.approx(whole.area - inside, abs=0.01)
    assert amounts(scene(), box(west - 9, south - 9, east + 9, north + 9), NAMES).outside_m2 == 0
    assert amounts(scene(), None, NAMES).outside_m2 is None


def test_a_window_has_a_fin_on_both_sides():
    def fins(data):
        data["buildings"][0]["storeys"][0]["rooms"][0]["walls"][0]["openings"][0]["fin_m"] = 0.5

    assert found(amounts(scene(fins), None, NAMES), "fin") == pytest.approx(2 * 0.5 * 1.2)


def test_other_weather_is_another_condition(two, db, year, monkeypatch):  # noqa: F811
    asha, campus, first, second = two
    warmer = power_answer(hours=8808, T2M=lambda n: 5 + n / 1000)
    monkeypatch.setattr(weather_routes, "power_year", lambda *_: warmer)
    body = {"source": "nasa_power", "year": 2025}
    other = asha.http.post(f"/api/v1/projects/{campus['id']}/weather", json=body).json()
    assert other["id"] != year["id"]
    finish(db, ask(asha, campus, first, {"engine": "energy", "weather_id": other["id"]}))
    finish(db, ask(asha, campus, second, {"engine": "energy", "weather_id": year["id"]}))
    runs = study(compare(asha, campus, first, second), "energy")["runs"]
    assert [r["state"] for r in runs] == ["other_conditions", "used"]
    assert runs[0]["differs"] == ["weather"]


def test_who_may_run_studies_for_the_others(two, db, person, project, join, assign):  # noqa: F811
    asha, campus, first, second = two
    like = finish(db, ask(asha, campus, first, SOLAR))
    runs = f"/api/v1/projects/{campus['id']}/comparison/runs"
    body = {"like": str(like.id), "design_ids": [second["id"]]}
    viewer = join(person(), asha.organization_id, Role.VIEWER)
    assign(viewer, campus)
    assert viewer.http.post(runs, json=body).status_code == 403
    assert person().http.post(runs, json=body).status_code == 404

    # Someone else can't read a study's settings by asking for the same one in a project of their own.
    ravi = person()
    his = project(ravi)
    save(ravi, his)
    design = new_design(ravi, his)
    theirs = {"like": str(like.id), "design_ids": [design["id"]]}
    refused = ravi.http.post(f"/api/v1/projects/{his['id']}/comparison/runs", json=theirs)
    assert refused.status_code == 404
