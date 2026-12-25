"""Suggestions: rules that read the design, say why, and make an alternative to simulate. They never give a
number for the benefit, because only a simulation can."""

import copy
import json
import re

import pytest
from shapely.geometry import Point, box

from app import library
from app.advice import Case, suggest
from app.comparison import amounts, covers
from app.models import Role
from app.scene import Scene, footprint, problems
from tests.test_comparison import ENERGY, NAMES, area, ask, finish, scene, tree, upstairs
from tests.test_design import comb, designs, put
from tests.test_simulations import studio, work, year  # noqa: F401 -- fixtures

LIBRARY = {c.id: c for c in library.CONSTRUCTIONS}
MATERIALS = {m.id: m for m in library.MATERIALS}
PLOT = box(-50, -50, 50, 50)


def advise(of: Scene, plot=PLOT, **results):
    case = Case(
        scene=of,
        plot=plot,
        constructions=LIBRARY,
        materials=MATERIALS,
        surfaces=library.SURFACES,
        results=results,
    )
    return {s.key: s for s in suggest(case)}


def rooms(of):
    return [r for b in of.buildings for s in b.storeys for r in s.rooms]


def windows(of):
    return {o.id: o for r in rooms(of) for w in r.walls for o in w.openings if o.kind == "window"}


def named(name):
    return next(c for c in library.CONSTRUCTIONS if c.name == name)


def turned(degrees, **window):
    """The example house with its only window facing another way. As drawn it faces 150°, south-south-east."""

    def change(data):
        data["buildings"][0]["rotation_deg"] = degrees
        data["buildings"][0]["storeys"][0]["rooms"][0]["walls"][0]["openings"][0].update(window)

    return scene(change)


def test_every_suggestion_says_why_what_it_costs_and_where():
    of = scene(objects=[area("garden", -40, -40, 20, 20), area("parking", 20, 20, 10, 10, "Asphalt")])
    found = advise(of)
    assert {"insulate_roof", "white_roof", "better_glass", "plant_trees", "shade_parking"} <= found.keys()
    known = (
        {t.id for t in of.objects}
        | {b.id for b in of.buildings}
        | {r.id for r in rooms(of)}
        | set(windows(of))
    )
    for one in found.values():
        assert one.title and one.why and one.expect and one.trade_off and one.evidence, one.key
        assert one.objects and set(one.objects) <= known, one.key
        # What it brings is told in words. A number would look like a result.
        assert not re.search(r"\d", one.expect), one.expect


def test_what_a_suggestion_makes_can_be_built_and_changes_nothing_else():
    of = scene(objects=[area("garden", -40, -40, 20, 20), area("parking", 20, 20, 10, 10, "Asphalt")])
    before = of.model_dump()
    for one in advise(of).values():
        if one.scene is None:
            continue
        assert problems(one.scene) == [] and one.scene.model_dump() != before, one.key
    assert of.model_dump() == before


def test_a_roof_that_lets_heat_through_is_insulated():
    of = scene(upstairs)
    one = advise(of)["insulate_roof"]
    better = named("Insulated concrete roof")
    lower, upper = one.scene.buildings[0].storeys
    assert {r.roof_construction_id for r in upper.rooms} == {better.id}
    assert better.id not in {r.roof_construction_id for r in lower.rooms}  # it has rooms above it
    assert set(one.objects) == {"living-1-up", "bedroom-1-up"}
    old = named("Concrete roof, 150 mm")
    assert f"{old.u_value:.2f}" in one.evidence[0] and f"{better.u_value:.2f}" in one.evidence[0]
    assert "insulate_roof" not in advise(one.scene)


def test_a_dark_roof_is_painted_white():
    of = scene()
    one = advise(of)["white_roof"]
    assert {r.roof_construction_id for r in rooms(one.scene)} == {named("Concrete roof, white coated").id}
    assert "70 %" in one.evidence[0] and "37 %" in one.evidence[0]
    assert "white_roof" not in advise(one.scene)
    both = advise(advise(of)["insulate_roof"].scene)["white_roof"].scene  # one after the other
    assert {r.roof_construction_id for r in rooms(both)} == {
        named("Insulated concrete roof, white coated").id
    }
    white = named("Concrete roof, white coated")
    assert white.u_value == pytest.approx(named("Concrete roof, 150 mm").u_value)  # paint doesn't insulate


def test_a_roof_of_ones_own_is_left_to_its_owner():
    own = named("Concrete roof, 150 mm").model_copy(
        update={"id": library.built_in_id("own"), "built_in": False}
    )
    of = scene()
    for room in rooms(of):
        room.roof_construction_id = own.id
    case = Case(scene=of, plot=PLOT, constructions=LIBRARY | {own.id: own}, materials=MATERIALS,
                surfaces=library.SURFACES, results={})  # fmt: skip
    one = next(s for s in suggest(case) if s.key == "white_roof")
    assert one.scene is None  # we don't know what it would become


@pytest.mark.parametrize(
    ("degrees", "overhang", "fin"),
    [(0, 0.6, 0), (90, 0.6, 0.6), (-90, 0.6, 0.6), (180, None, None)],
)
def test_windows_are_shaded_by_where_they_face(degrees, overhang, fin):
    """South: the sun is high, so a roof over the window does it. East and west: it is low, so fins too. North
    gets hardly any."""
    found = advise(turned(degrees, overhang_m=0))
    if overhang is None:
        assert "shade_windows" not in found
        return
    changed = windows(found["shade_windows"].scene)["window-1"]
    assert (changed.overhang_m, changed.fin_m) == (overhang, fin)
    assert "shade_windows" not in advise(found["shade_windows"].scene)


def test_south_of_the_equator_the_sun_is_in_the_north():
    def there(degrees):
        of = turned(degrees, overhang_m=0)
        of.origin.latitude = -25
        return "shade_windows" in advise(of)

    assert there(180) and not there(0)


def test_shade_that_is_there_already_counts():
    assert "shade_windows" not in advise(turned(0))  # it has an overhang of 0.6 m
    assert "shade_windows" not in advise(turned(90, overhang_m=0, blind="exterior"))
    assert "shade_windows" in advise(turned(90))  # an overhang alone doesn't stop a low sun


def test_a_window_on_a_balcony_door_or_between_rooms_is_not_shaded():
    def inside(data):
        door = data["buildings"][0]["storeys"][0]["rooms"][0]["walls"][1]["openings"][0]
        door.update(kind="window", construction_id=str(library.DEFAULTS["window"]))
        del data["buildings"][0]["storeys"][0]["rooms"][0]["walls"][0]["openings"][0]

    of = scene(inside)
    assert "shade_windows" not in advise(of) and "better_glass" not in advise(of)


def test_glass_that_lets_much_heat_in_is_replaced():
    of = scene()
    one = advise(of)["better_glass"]
    assert windows(one.scene)["window-1"].construction_id == named("Double glazing, low-e with air").id
    assert "0.82" in one.evidence[0] and "0.57" in one.evidence[0]
    assert "better_glass" not in advise(one.scene)


def test_a_building_with_its_glass_to_the_east_and_west_is_turned():
    of = turned(90)
    one = advise(of)["turn_building"]
    building, before = one.scene.buildings[0], of.buildings[0]
    assert (building.rotation_deg - before.rotation_deg) % 360 == 90
    was, now = covers(before), covers(building)
    assert now.centroid.distance(was.centroid) < 0.01 and now.area == pytest.approx(was.area)
    assert "turn_building" not in advise(one.scene) and "turn_building" not in advise(turned(0))


def test_a_building_is_not_turned_off_the_plot_or_into_something():
    of = turned(90)
    x0, y0, x1, y1 = covers(of.buildings[0]).bounds
    assert (x1 - x0, y1 - y0) == (pytest.approx(4), pytest.approx(9))
    assert "turn_building" not in advise(of, plot=box(x0 - 1, y0 - 1, x1 + 1, y1 + 1))
    beside = {**tree(0, 0), "position": [(x0 + x1) / 2 + 3.5, (y0 + y1) / 2]}
    blocked = Scene.model_validate(of.model_dump() | {"objects": [beside]})
    assert "turn_building" not in advise(blocked)
    assert "turn_building" in advise(of, plot=None)


def test_trees_are_planted_in_the_garden_away_from_walls():
    lawn = area("lawn", 0, 10, 30, 30)  # with the house on it
    of = scene(objects=[lawn, tree(27, 37)])
    one = advise(of)["plant_trees"]
    planted = [o for o in one.scene.objects if o.kind == "tree"][1:]
    assert 3 <= len(planted) <= 12
    grass, house = footprint(of.objects[0]), covers(of.buildings[0])
    middles = [footprint(t).centroid for t in planted]
    assert all(grass.contains(m) and house.distance(m) >= 3 for m in middles)
    every = [*middles, footprint(of.objects[1]).centroid]
    assert min(a.distance(b) for i, a in enumerate(every) for b in every[:i]) >= 5 - 1e-6
    assert len({o.id for o in one.scene.objects}) == len(one.scene.objects)
    shady = scene(objects=[area("lawn", -30, -30, 10, 10), tree(-25, -25, crown=9)])
    assert "plant_trees" not in advise(shady)
    assert "plant_trees" not in advise(scene(objects=[area("lawn", -30, -30, 1.5, 1.5)]))  # no room for one
    assert "plant_trees" not in advise(scene())


def test_parking_in_the_sun_gets_a_roof():
    of = scene(objects=[area("parking", 20, 20, 12, 6, "Asphalt")])
    one = advise(of)["shade_parking"]
    roof = one.scene.objects[-1]
    assert roof.kind == "canopy" and roof.clearance_m == 2.5
    assert footprint(roof).symmetric_difference(footprint(of.objects[0])).area < 0.01
    assert "shade_parking" not in advise(one.scene)
    under_trees = [area("parking", 20, 20, 6, 6, "Asphalt"), tree(23, 23, crown=8)]
    assert "shade_parking" not in advise(scene(objects=under_trees))


DAYLIGHT = {
    "frames": [{"rooms": [{"room_id": "living-1", "name": "Living room", "area_m2": 20, "sda_percent": 20}]}]
}


def test_a_dark_room_gets_wider_windows_only_after_a_study():
    of = scene()
    assert "wider_windows" not in advise(of)  # nobody knows yet whether it is dark
    one = advise(of, daylight=DAYLIGHT)["wider_windows"]
    before, after = windows(of)["window-1"], windows(one.scene)["window-1"]
    assert after.width_m == pytest.approx(before.width_m * 1.5)
    assert after.offset_m + after.width_m / 2 == pytest.approx(before.offset_m + before.width_m / 2)
    assert "20 %" in one.evidence[0]
    bright = copy.deepcopy(DAYLIGHT)
    bright["frames"][0]["rooms"][0]["sda_percent"] = 80
    assert "wider_windows" not in advise(of, daylight=bright)


def test_a_window_grows_no_further_than_its_wall():
    def wide(data):
        window = data["buildings"][0]["storeys"][0]["rooms"][0]["walls"][0]["openings"][0]
        window.update(offset_m=0.2, width_m=4)

    after = windows(advise(scene(wide), daylight=DAYLIGHT)["wider_windows"].scene)["window-1"]
    assert after.offset_m >= 0.1 - 1e-9 and after.offset_m + after.width_m <= 4.9 + 1e-9


def test_what_can_only_be_told_is_not_done():
    found = advise(scene())
    dark = found["no_window"]
    assert dark.objects == ["bedroom-1"] and dark.scene is None
    air = found["cross_ventilation"]
    assert air.objects == ["living-1"] and air.scene is None and "isn't simulated" in " ".join(air.evidence)


def test_results_are_quoted_as_evidence():
    hot = advise(scene(), energy=ENERGY)
    assert any("1,200 h" in e and "Bedroom" in e for e in hot["insulate_roof"].evidence)
    assert not any("Heat study" in e for e in advise(scene())["insulate_roof"].evidence)


def test_an_empty_design_gets_no_advice():
    assert advise(scene(buildings=[])) == {}


# Through the API


def where(project, design, key=""):
    return f"{designs(project)}/{design['id']}/suggestions" + (f"/{key}" if key else "")


def test_a_suggestion_becomes_a_design_of_its_own(studio, db, year):  # noqa: F811
    asha, campus, design = studio
    finish(db, ask(asha, campus, design, {"engine": "energy", "weather_id": year["id"]}))
    answer = asha.http.get(where(campus, design)).json()
    one = next(s for s in answer["items"] if s["key"] == "insulate_roof")
    assert one["can_make"] is True and one["cost_change"] is None and "scene" not in one
    assert any("1,200 h" in e for e in one["evidence"])

    made = asha.http.post(where(campus, design, "insulate_roof"))
    assert made.status_code == 201, made.text
    new = made.json()
    assert (new["name"], new["revision"]) == ("Option A, insulated roof", 1)
    assert new["note"].startswith("Suggested")
    assert amounts(Scene.model_validate(new["scene"]), None, NAMES).floor_m2 == 32
    old = asha.http.get(f"{designs(campus)}/{design['id']}").json()
    assert old["revision"] == 2 and old["scene"] != new["scene"]
    names = [d["name"] for d in asha.http.get(designs(campus)).json()["items"]]
    assert sorted(names) == ["Option A", "Option A, insulated roof"]


def test_the_change_in_cost_is_told_when_prices_are_known(studio):  # noqa: F811
    asha, campus, design = studio
    prices = {str(c.id): {"build": 1000} for c in library.CONSTRUCTIONS} | {"overhang": {"build": 1000}}
    prices[str(named("Insulated concrete roof").id)] = {"build": 1500}
    saved = asha.http.put(f"/api/v1/projects/{campus['id']}/comparison/settings", json={"prices": prices})
    assert saved.status_code == 200, saved.text
    items = asha.http.get(where(campus, design)).json()["items"]
    assert next(s for s in items if s["key"] == "insulate_roof")["cost_change"] == pytest.approx(32 * 500)


def test_who_may_make_a_suggested_design(studio, person, join, assign):  # noqa: F811
    asha, campus, design = studio
    assert asha.http.post(where(campus, design, "no_window")).status_code == 409  # it only tells
    assert asha.http.post(where(campus, design, "gold_plating")).status_code == 404
    viewer = join(person(), asha.organization_id, Role.VIEWER)
    assign(viewer, campus)
    assert viewer.http.get(where(campus, design)).status_code == 200
    assert viewer.http.post(where(campus, design, "insulate_roof")).status_code == 403
    assert person().http.get(where(campus, design)).status_code == 404


def test_old_results_are_not_evidence(studio, db, year):  # noqa: F811
    asha, campus, design = studio
    finish(db, ask(asha, campus, design, {"engine": "energy", "weather_id": year["id"]}))
    same = design["scene"] | {"buildings": scene().model_dump(mode="json")["buildings"]}
    assert put(asha, campus, design, same, base=2).status_code == 200
    one = next(s for s in asha.http.get(where(campus, design)).json()["items"] if s["key"] == "insulate_roof")
    assert not any("1,200 h" in e for e in one["evidence"])


def test_a_tangled_garden_is_never_reshaped(monkeypatch):
    # Growing or shrinking an outline like this one takes seconds.
    from shapely.geometry.base import BaseGeometry

    grown, buffer = [], BaseGeometry.buffer
    monkeypatch.setattr(BaseGeometry, "buffer", lambda s, *a, **k: grown.append(s) or buffer(s, *a, **k))

    def tangle(data):
        data["objects"] = [comb(0, False), comb(1, True)]

    advise(scene(tangle))
    assert not [s for s in grown if len(s.wkb) > 10_000]


def test_a_design_is_copied_only_for_a_building_that_fits_when_turned(monkeypatch):
    from app import advice

    def street(data):
        first = data["buildings"][0]
        for n in range(1, 20):
            text = json.dumps(first)
            for part in {w["id"] for s in first["storeys"] for r in s["rooms"] for w in r["walls"]}:
                text = text.replace(f'"{part}"', f'"{part}-{n}"')
            for s in first["storeys"]:
                text = text.replace(f'"{s["id"]}"', f'"{s["id"]}-{n}"')
                for r in s["rooms"]:
                    text = text.replace(f'"{r["id"]}"', f'"{r["id"]}-{n}"')
                    for w in r["walls"]:
                        for o in w["openings"]:
                            text = text.replace(f'"{o["id"]}"', f'"{o["id"]}-{n}"')
            another = json.loads(text) | {"id": f"{first['id']}-{n}"}
            another["position"] = [first["position"][0] + 100 * n, first["position"][1]]
            data["buildings"].append(another)
        for building in data["buildings"]:
            building["rotation_deg"] = 90

    crowded, copies, copy = scene(street), [], Scene.model_copy
    monkeypatch.setattr(Scene, "model_copy", lambda s, **k: copies.append(1) or copy(s, **k))
    tiny = box(-1, -1, 1, 1)  # so none of them fits
    case = Case(crowded, tiny, LIBRARY, MATERIALS, library.SURFACES, {})
    assert advice.turn_building(case) is None
    assert not copies


def test_suggestions_and_comparisons_cant_be_asked_for_without_end(studio):  # noqa: F811
    asha, campus, design = studio
    from app.rate_limit import redis

    compared = f"/api/v1/projects/{campus['id']}/comparison?design={design['id']}"
    for name, address in (("suggest", where(campus, design)), ("compare-designs", compared)):
        assert asha.http.get(address).status_code == 200
        redis.set(f"limit:{name}:{asha.id}", 10_000, ex=60)
        assert asha.http.get(address).status_code == 429
    assert asha.http.post(where(campus, design, "insulate_roof")).status_code == 429


def test_new_trees_keep_off_the_plot_line_where_a_lawn_only_touches_it():
    # The overlap of this lawn and this plot is a polygon and, elsewhere, a mere line.
    def lawn(data):
        corners = [[-40, 20], [40, 20], [40, 60], [20, 60], [20, 40], [-40, 40]]
        data["objects"] = [area("lawn", 0, 0, 1, 1) | {"points": corners}]

    plot = box(-60, 0, 60, 60).difference(box(-60, 20, 0, 60)).difference(box(-1, 40, 60, 60))
    plot = plot.union(box(-60, 40, 0, 60))
    made = advise(scene(lawn), plot=plot)["plant_trees"].scene
    places = [Point(o.position) for o in made.objects if o.kind == "tree"]
    ground = footprint(made.objects[0]).intersection(plot)
    assert ground.geom_type == "GeometryCollection"
    assert places
    assert all(plot.covers(p) and p.distance(plot.boundary) >= 1 for p in places)


def test_names_read_like_a_sentence():
    from app.advice import _names

    assert _names(["Hall"]) == "Hall"
    assert _names(["Hall", "Study", "Hall"]) == "Hall and Study"
    assert _names(["Hall", "Study", "Bedroom"]) == "Hall, Study and Bedroom"
    assert _names(["Hall", "Study", "Bedroom", "Kitchen", "Office"]) == "Hall, Study, Bedroom and 2 more"


def test_trees_keep_off_what_already_stands_in_the_garden():
    lawn, path = area("lawn", -40, -40, 20, 20), area("paving", -40, -32, 20, 4)
    made = advise(scene(objects=[lawn, path]))["plant_trees"].scene
    planted = [Point(o.position) for o in made.objects if o.kind == "tree"]
    paving = footprint(made.objects[1])
    assert planted and all(p.distance(paving) >= 1 for p in planted)


def test_a_full_design_gets_nothing_more():
    # A saved design with more would never open again.
    seat = {"name": "", "shape": "block", "kind": "seating", "rotation_deg": 0, "length_m": 1, "width_m": 0.5,
            "height_m": 0.4, "clearance_m": 0, "material_id": str(library.SURFACES["seating"])}  # fmt: skip
    seats = [
        {**seat, "id": f"seat-{n:05}", "position": [100 + 2 * (n % 70), 2 * (n // 70)]} for n in range(4999)
    ]
    full = advise(scene(objects=[area("lawn", -40, -40, 20, 20), *seats]))
    assert "plant_trees" not in full and "insulate_roof" in full
    assert "plant_trees" in advise(scene(objects=[area("lawn", -40, -40, 20, 20), *seats[:-20]]))


def test_one_moment_of_daylight_says_nothing_about_a_year(studio, db):  # noqa: F811
    asha, campus, design = studio
    settings = {"engine": "daylight", "mode": "moment", "date": "2026-06-21", "time": "12:00",
                "room_ids": ["living-1"], "sky": "clear"}  # fmt: skip
    room = {"room_id": "living-1", "name": "Living room", "area_m2": 20, "mean_lux": 300}
    finish(db, ask(asha, campus, design, settings), {"frames": [{"rooms": [room]}]})
    items = asha.http.get(where(campus, design)).json()["items"]
    assert items and "wider_windows" not in [s["key"] for s in items]
