import copy
import json
import math
import re
import uuid
from pathlib import Path

import pytest
from pyproj import Geod

from app import library
from app.models import Role
from app.scene import Scene, facing_deg, footprint, outline, problems, stretches, to_site
from tests.test_site import PLOT, save

HOUSE = json.loads((Path(__file__).parent / "data/house.json").read_text())
SCENE, EXPECTED = HOUSE["scene"], HOUSE["expected"]


def scene(change=None):
    data = copy.deepcopy(SCENE)
    if change:
        change(data["buildings"][0]["storeys"][0]["rooms"])
    return data


def designs(project):
    return f"/api/v1/projects/{project['id']}/designs"


def new_design(person, project, name="Option A", **body):
    response = person.http.post(designs(project), json={"name": name, **body})
    assert response.status_code == 201, response.text
    return response.json()


def put(person, project, design, data, base=1, **body):
    url = f"{designs(project)}/{design['id']}"
    return person.http.put(url, json={"scene": data, "base_revision": base, **body})


@pytest.fixture
def studio(person, project):
    """Someone with a project, a plot and an empty design."""
    asha = person()
    campus = project(asha)
    save(asha, campus)
    return asha, campus, new_design(asha, campus)


# Geometry, against values worked out by hand


def test_the_example_house_is_measured_correctly():
    house = Scene.model_validate(SCENE)
    assert problems(house) == []
    building = house.buildings[0]
    storey = building.storeys[0]
    for room in storey.rooms:
        assert outline(room).area == pytest.approx(EXPECTED["area_m2"][room.id])
        assert outline(room).area * storey.height_m == pytest.approx(EXPECTED["volume_m3"][room.id])
    walls = {wall.id: (wall.start, room.walls[(i + 1) % len(room.walls)].start)
             for room in storey.rooms for i, wall in enumerate(room.walls)}  # fmt: skip
    for wall_id, bearing in EXPECTED["facing_deg"].items():
        assert facing_deg(building, *walls[wall_id]) == pytest.approx(bearing, abs=1e-6)
    beyond = stretches(storey)
    for wall_id, parts in EXPECTED["beyond"].items():
        assert [[s.start_m, s.end_m, s.wall_id] for s in beyond[wall_id]] == [
            [pytest.approx(a), pytest.approx(b), other] for a, b, other in parts
        ]
    assert to_site(building, (5, 0)) == pytest.approx(EXPECTED["site_position_of_5_0"], abs=1e-6)


def move(room, wall, x, y):
    return lambda rooms: rooms[room]["walls"][wall].update(start=[x, y])


def bow_tie(rooms):
    walls = rooms[0]["walls"]
    walls[2]["start"], walls[3]["start"] = walls[3]["start"], walls[2]["start"]


def opening(wall=0, room=0, **changes):
    def change(rooms):
        rooms[room]["walls"][wall]["openings"][0].update(changes)

    return change


def second_window(offset):
    def change(rooms):
        first = rooms[0]["walls"][0]["openings"][0]
        rooms[0]["walls"][0]["openings"].append({**first, "id": "window-2", "offset_m": offset})

    return change


def door_from_the_other_side(rooms):
    door = rooms[0]["walls"][1]["openings"][0]
    rooms[1]["walls"][3]["openings"].append({**door, "id": "door-0002", "offset_m": 1.0})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (move(1, 0, 4, 0), "Living room and Bedroom overlap on Ground floor"),
        (bow_tie, "cross each other"),
        (move(0, 1, 0.05, 0), "at least 0.1 m long"),
        (lambda rooms: rooms[0]["walls"].reverse(), "anticlockwise"),
        (opening(offset_m=3.5), "wider than the space left"),
        (opening(height_m=2.2), "taller than the storey"),
        (opening(wall=1, offset_m=2.5), "spans the end of a shared wall"),
        (second_window(2.5), "two openings overlap"),
        (door_from_the_other_side, "two openings overlap"),
        (lambda rooms: rooms[1].update(id="living-1"), "same ID"),
    ],
)
def test_impossible_buildings_are_refused_with_the_right_reason(studio, change, reason):
    asha, campus, design = studio
    response = put(asha, campus, design, scene(change))
    assert response.status_code == 422, response.text
    assert reason in response.json()["detail"]


def test_openings_that_only_touch_are_fine():
    assert problems(Scene.model_validate(scene(second_window(3.0)))) == []


def test_storeys_must_follow_one_another():
    data = scene()
    storeys = data["buildings"][0]["storeys"]
    storeys.append({"id": "storey-02", "name": "Second", "level": 2, "height_m": 3, "rooms": []})
    assert "without gaps" in problems(Scene.model_validate(data))[0].message


@pytest.mark.parametrize(
    "bad",
    [
        {"origin": {"longitude": 85, "latitude": 25}, "schema_version": 2},
        {"origin": {"longitude": 85, "latitude": 95}},
        {"origin": {"longitude": 85, "latitude": 25}, "meshes": []},
    ],
)
def test_scenes_that_dont_follow_the_format_are_refused(studio, bad):
    asha, campus, design = studio
    assert put(asha, campus, design, bad).status_code == 422


def test_a_large_building_is_checked_quickly():
    import time

    data = scene()
    template = data["buildings"][0]["storeys"][0]
    rooms = []
    for i in range(400):
        room = copy.deepcopy(template["rooms"][1])
        room["id"] = f"room-{i:06}"
        x, y = i % 20 * 4, i // 20 * 3
        corners = [(x, y), (x + 4, y), (x + 4, y + 3), (x, y + 3)]
        for j, (wall, corner) in enumerate(zip(room["walls"], corners, strict=True)):
            wall.update(id=f"wall-{i:06}-{j}", start=corner)
        rooms.append(room)
    template["rooms"] = rooms
    parsed = Scene.model_validate(data)
    started = time.perf_counter()
    assert problems(parsed) == []
    assert time.perf_counter() - started < 3
    inner = stretches(parsed.buildings[0].storeys[0])["wall-000021-0"]
    assert [s.room_id for s in inner] == ["room-000001"]


# Saving and opening


def test_a_building_with_several_rooms_is_the_same_after_saving_and_reopening(studio):
    """The Phase 3 acceptance criterion."""
    asha, campus, design = studio
    assert design["revision"] == 1 and design["scene"]["buildings"] == []
    saved = put(asha, campus, design, SCENE, note="Two rooms")
    assert saved.status_code == 200, saved.text
    reopened = asha.http.get(f"{designs(campus)}/{design['id']}").json()
    assert reopened["scene"] == SCENE
    assert (reopened["revision"], reopened["note"], reopened["saved_by"]) == (2, "Two rooms", "Asha")


def test_every_version_is_kept_and_nobody_overwrites_someone_elses(studio):
    asha, campus, design = studio
    put(asha, campus, design, SCENE)
    later = put(asha, campus, design, scene(lambda rooms: rooms.pop()), base=2)
    assert later.status_code == 200, later.text
    assert put(asha, campus, design, SCENE, base=2).status_code == 409
    url = f"{designs(campus)}/{design['id']}/revisions"
    assert [r["revision"] for r in asha.http.get(url).json()["items"]] == [3, 2, 1]
    assert asha.http.get(f"{url}/2").json()["scene"] == SCENE
    assert asha.http.get(f"{url}/9").status_code == 404


def test_a_design_can_be_copied_to_try_an_alternative(studio):
    asha, campus, design = studio
    put(asha, campus, design, SCENE)
    copied = new_design(asha, campus, "Option B", copy_of=design["id"])
    assert copied["scene"] == SCENE and copied["revision"] == 1
    put(asha, campus, copied, scene(lambda rooms: rooms.pop()))
    assert asha.http.get(f"{designs(campus)}/{design['id']}").json()["scene"] == SCENE
    names = [d["name"] for d in asha.http.get(designs(campus)).json()["items"]]
    assert names == ["Option B", "Option A"]


def test_a_design_needs_a_plot(person, project):
    asha = person()
    response = asha.http.post(designs(project(asha)), json={"name": "Too early"})
    assert response.status_code == 409 and "plot" in response.json()["detail"]


def test_archived_designs_open_but_cant_change(studio):
    asha, campus, design = studio
    url = f"{designs(campus)}/{design['id']}"
    assert asha.http.patch(url, json={"archived": True}).json()["archived_at"]
    assert asha.http.get(url).status_code == 200
    assert put(asha, campus, design, SCENE).status_code == 409
    assert (
        asha.http.patch(url, json={"archived": False, "name": "Main option"}).json()["name"] == "Main option"
    )
    assert put(asha, campus, design, SCENE).status_code == 200


@pytest.mark.parametrize(
    ("role", "assigned", "read", "write"),
    [
        (Role.PROJECT_MANAGER, False, 200, 200),
        (Role.DESIGNER, True, 200, 200),
        (Role.DESIGNER, False, 404, 404),
        (Role.ANALYST, True, 200, 403),
        (Role.VIEWER, True, 200, 403),
    ],
)
def test_designs_follow_project_permissions(studio, person, join, assign, role, assigned, read, write):
    asha, campus, design = studio
    ravi = join(person("Ravi"), asha.organization_id, role)
    if assigned:
        assign(ravi, campus)
    url = f"{designs(campus)}/{design['id']}"
    for path in ("", "/revisions", "/revisions/1", "/surroundings"):
        assert ravi.http.get(url + path).status_code == read
    assert ravi.http.get(designs(campus)).status_code == read
    assert put(ravi, campus, design, SCENE).status_code == write
    assert ravi.http.patch(url, json={"name": "Mine"}).status_code == write
    created = ravi.http.post(designs(campus), json={"name": "New"}).status_code
    assert created == (201 if write == 200 else write)


def test_designs_cant_be_reached_through_another_project(studio, person, project):
    asha, campus, design = studio
    mallory = person("Mallory")
    theirs = project(mallory)
    save(mallory, theirs)
    for path in ("", "/revisions", "/revisions/1", "/surroundings"):
        assert mallory.http.get(f"{designs(theirs)}/{design['id']}{path}").status_code == 404
    assert put(mallory, theirs, design, SCENE).status_code == 404
    copied = mallory.http.post(designs(theirs), json={"name": "Copy", "copy_of": design["id"]})
    assert copied.status_code == 404


def test_archived_projects_cant_change_designs(studio):
    asha, campus, design = studio
    asha.http.post(f"/api/v1/projects/{campus['id']}/archive")
    assert put(asha, campus, design, SCENE).status_code == 409
    assert asha.http.post(designs(campus), json={"name": "New"}).status_code == 409


# The ground it stands on


def test_the_plot_arrives_in_metres_around_the_design(studio):
    asha, campus, design = studio
    asha.http.post(
        f"/api/v1/projects/{campus['id']}/site/features",
        json={"kind": "tree", "name": "Neem", "geometry": {"type": "Point", "coordinates": [85.145, 25.619]},
              "height_m": 9},
    )  # fmt: skip
    around = asha.http.get(f"{designs(campus)}/{design['id']}/surroundings").json()
    earth, origin = Geod(ellps="WGS84"), design["scene"]["origin"]
    for (lon, lat), (x, y) in zip(PLOT["coordinates"][0], around["plot"]["coordinates"][0], strict=True):
        bearing, _, distance = earth.inv(origin["longitude"], origin["latitude"], lon, lat)
        assert math.hypot(x, y) == pytest.approx(distance, abs=0.001)
        assert math.degrees(math.atan2(x, y)) % 360 == pytest.approx(bearing % 360, abs=0.001)
    tree = around["features"][0]
    assert (tree["name"], tree["height_m"]) == ("Neem", 9)
    assert tree["geometry"]["coordinates"] == pytest.approx([150.6, 166.2], abs=0.5)


# Materials


def test_the_library_matches_its_published_sources(person):
    asha = person()
    answer = asha.http.get(f"/api/v1/organizations/{asha.organization_id}/library").json()
    materials = {m["name"]: m for m in answer["materials"]}
    aac = materials["AAC block"]
    assert (aac["density"], aac["conductivity"], aac["specific_heat"]) == (642, 0.184, 1240)
    assert "Bureau of Energy Efficiency" in aac["source"]
    assert all(m["source"] for m in answer["materials"]) and all(c["source"] for c in answer["constructions"])
    walls = {c["name"]: c for c in answer["constructions"]}
    by_hand = 1 / (0.13 + 0.015 / 0.721 + 0.23 / 0.98 + 0.015 / 0.721 + 0.04)
    assert walls["Brick wall, 230 mm, plastered"]["u_value"] == pytest.approx(by_hand)
    known = {c["id"] for c in answer["constructions"]}
    assert set(answer["defaults"].values()) <= known


MATERIAL = {
    "name": "Rammed earth", "category": "masonry", "conductivity": 1.1, "density": 1900,
    "specific_heat": 900, "solar_absorptance": 0.75, "thermal_emittance": 0.9,
    "source": "Laboratory test 14/2026", "color": "#b08050",
}  # fmt: skip


def test_an_organization_can_add_its_own_materials(studio, person, join):
    asha, campus, design = studio
    url = f"/api/v1/organizations/{asha.organization_id}"
    made = asha.http.post(f"{url}/materials", json=MATERIAL)
    assert made.status_code == 201, made.text
    assert asha.http.post(f"{url}/materials", json=MATERIAL).status_code == 409
    body = {"kind": "opaque", "name": "Rammed earth, 400 mm", "color": "#b08050",
            "layers": [{"material_id": made.json()["id"], "thickness_m": 0.4}]}  # fmt: skip
    wall = asha.http.post(f"{url}/constructions", json=body).json()
    assert wall["u_value"] == pytest.approx(1 / (0.17 + 0.4 / 1.1))

    def use(rooms):
        rooms[0]["walls"][0]["construction_id"] = wall["id"]

    assert put(asha, campus, design, scene(use)).status_code == 200
    mallory = person("Mallory")
    assert mallory.http.get(f"{url}/library").status_code == 404
    mine = f"/api/v1/organizations/{mallory.organization_id}"
    assert mallory.http.post(f"{mine}/constructions", json=body).status_code == 422
    viewer = join(person("Vik"), asha.organization_id, Role.VIEWER)
    assert viewer.http.post(f"{url}/materials", json={**MATERIAL, "name": "X1"}).status_code == 403


@pytest.mark.parametrize("change", ["unknown", "glass wall", "brick window"])
def test_constructions_must_exist_and_fit(studio, change):
    asha, campus, design = studio

    def swap(rooms):
        wall = rooms[0]["walls"][0]
        if change == "unknown":
            wall["construction_id"] = str(uuid.uuid4())
        elif change == "glass wall":
            wall["construction_id"] = str(library.DEFAULTS["window"])
        else:
            wall["openings"][0]["construction_id"] = str(library.DEFAULTS["wall"])

    assert put(asha, campus, design, scene(swap)).status_code == 422


def test_a_ground_surface_cant_be_a_wall(person):
    asha = person()
    grass = next(m for m in library.MATERIALS if m.name == "Grass")
    body = {"kind": "opaque", "name": "Grass wall", "color": "#00aa00",
            "layers": [{"material_id": str(grass.id), "thickness_m": 0.1}]}  # fmt: skip
    response = asha.http.post(f"/api/v1/organizations/{asha.organization_id}/constructions", json=body)
    assert response.status_code == 422 and "ground surface" in response.json()["detail"]


def test_a_save_must_start_from_the_version_that_is_there(studio):
    asha, campus, design = studio
    assert put(asha, campus, design, SCENE, base=7).status_code == 409


def crowded(outlines, openings=lambda i, j: [], wall_id="wall-{i:06}-{j}"):
    """A storey full of rooms with these outlines."""
    data = scene()
    storey = data["buildings"][0]["storeys"][0]
    room = storey["rooms"][1]
    storey["height_m"] = 50
    storey["rooms"] = [
        {**room, "id": f"room-{i:06}", "walls": [
            {**room["walls"][0], "id": wall_id.format(i=i, j=j), "start": at, "openings": openings(i, j)}
            for j, at in enumerate(outline)
        ]}
        for i, outline in enumerate(outlines)
    ]  # fmt: skip
    return Scene.model_validate(data)


def polygon(sides, radius=10):
    return [
        (radius * math.cos(2 * math.pi * j / sides), radius * math.sin(2 * math.pi * j / sides))
        for j in range(sides)
    ]


def small_windows(i, j):
    """A grid of windows on the first wall of each room, none of them overlapping."""
    window = SCENE["buildings"][0]["storeys"][0]["rooms"][0]["walls"][0]["openings"][0]
    size = {"width_m": 0.1, "height_m": 0.1, "overhang_m": 0}
    return [
        {**window, **size, "id": f"hole-{i:04}-{n:03}", "offset_m": 0.11 * (n % 9), "sill_m": 0.11 * (n // 9)}
        for n in range(100 if j == 0 else 0)
    ]


def strip(i):
    """Long, thin and diagonal: its bounding box covers its neighbours, but they never touch."""
    return [(i, 0), (i + 0.5, 0), (i + 1000.5, 1000), (i + 1000, 1000)]


def wedge(i, turn=2 * math.pi / 500):
    return [(0, 0), *((90 * math.cos(turn * (i + k)), 90 * math.sin(turn * (i + k))) for k in (0, 1))]


CROWDS = {
    "many walls": (lambda: crowded([polygon(200)] * 500), "walls"),
    "a pile": (lambda: crowded([polygon(36)] * 500), "overlap"),
    "one id": (lambda: crowded([polygon(40)] * 400, wall_id="the-same-wall"), "same ID"),
    "diagonal strips": (lambda: crowded([strip(i) for i in range(500)]), None),
    "a fan": (lambda: crowded([wedge(i) for i in range(500)]), "meet"),
    "windows on one long wall": (
        lambda: crowded(
            [
                [(0, 0), (0, -1), (200, -1), (200, 0)],
                *([(i, 0), (i + 1, 0), (i + 1, 1), (i, 1)] for i in range(190)),
            ],
            lambda i, j: small_windows(i, j) if i else [],
        ),
        None,
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", CROWDS)
def test_designs_made_to_be_slow_are_answered_quickly(name):
    import time

    make, reason = CROWDS[name]
    parsed = make()
    started = time.perf_counter()
    found = problems(parsed)
    assert time.perf_counter() - started < 5  # under 1 s on a laptop, 2.7 s on a busy GitHub runner
    assert ([] if reason is None else [True]) == [reason in p.message for p in found]


# Things on the site

GROUND = str(library.SURFACES["lawn"])
OBJECTS = {
    "lawn": {
        "shape": "area", "kind": "lawn", "id": "object-lawn", "name": "Front lawn", "material_id": GROUND,
        "points": [[0, 0], [6, 0], [6, 4], [0, 4]],
    },
    "road": {
        "shape": "strip", "kind": "road", "id": "object-road", "name": "Drive", "material_id": GROUND,
        "points": [[0, 0], [10, 0], [10, 10]], "width_m": 2,
    },
    "tree": {
        "shape": "tree", "kind": "tree", "id": "object-tree", "name": "Neem", "position": [3, -4],
        "height_m": 8, "crown_m": 6, "crown_base_m": 2.5, "light_through": 0.1,
    },
    "canopy": {
        "shape": "block", "kind": "canopy", "id": "object-canopy", "name": "Porch", "material_id": GROUND,
        "position": [10, 5], "rotation_deg": 30, "length_m": 5, "width_m": 3, "height_m": 2.8,
        "clearance_m": 2.6,
    },
}  # fmt: skip


def with_objects(*objects):
    return {**SCENE, "objects": list(objects)}


def test_ground_taken_by_site_objects():
    lawn, road, tree, canopy = Scene.model_validate(with_objects(*OBJECTS.values())).objects
    assert footprint(lawn).area == pytest.approx(24)
    # Two 10 x 2 m strips share a 1 x 1 m square at the corner, whose outside is a quarter circle.
    assert footprint(road).area == pytest.approx(40 - 1 + math.pi / 4, rel=2e-3)
    assert footprint(tree).area == pytest.approx(math.pi * 9, rel=2e-3)
    assert footprint(canopy).area == pytest.approx(15)
    turned = math.radians(30)
    assert footprint(canopy).bounds[2] == pytest.approx(10 + 2.5 * math.cos(turned) + 1.5 * math.sin(turned))


def test_a_site_with_objects_is_saved_and_reopened(studio):
    asha, campus, design = studio
    data = with_objects(*OBJECTS.values())
    assert put(asha, campus, design, data).status_code == 200
    kept = asha.http.get(f"{designs(campus)}/{design['id']}").json()["scene"]
    assert [o["id"] for o in kept["objects"]] == [o["id"] for o in data["objects"]]
    assert kept["objects"][2]["light_through"] == 0.1


def test_designs_from_before_site_objects_still_open():
    old = {key: value for key, value in SCENE.items() if key != "objects"}
    assert Scene.model_validate(old).objects == []


@pytest.mark.parametrize(
    "name,changes,reason",
    [
        ("lawn", {"points": [[0, 0], [6, 4], [6, 0], [0, 4]]}, "cross"),
        ("lawn", {"points": [[0, 0], [1, 0], [1, 0.1]]}, "too small"),
        ("road", {"points": [[0, 0], [0, 0], [5, 0]]}, "same place"),
        ("tree", {"crown_base_m": 8}, "crown"),
        ("canopy", {"clearance_m": 2.8}, "underside"),
        ("tree", {"id": "living-south"}, "same ID"),
        ("lawn", {"material_id": "00000000-0000-4000-8000-000000000000"}, "library"),
    ],
)
def test_impossible_site_objects_are_refused(studio, name, changes, reason):
    asha, campus, design = studio
    refused = put(asha, campus, design, with_objects({**OBJECTS[name], **changes}))
    assert refused.status_code == 422
    assert reason in refused.json()["detail"]


def test_every_kind_of_object_has_a_surface_from_the_library():
    known = {m.id for m in library.MATERIALS}
    assert set(library.SURFACES.values()) <= known
    assert {"road", "lawn", "pool", "canopy", "boundary_wall"} <= set(library.SURFACES)


def comb(n, lying, shift=0.02):
    """A lawn of 122 long thin strips. Two laid across each other meet about 60,000 times."""
    points = [[-1, -1]]
    for x in range(122):
        points += [[x, -1], [x, 100], [x + 0.4, 100], [x + 0.4, -1]]
    points = [[x + n * shift, y] for x, y in [*points, [121.4, -2], [-1, -2]]]
    points = [[y, x] for x, y in points] if lying else points
    return {**OBJECTS["lawn"], "id": f"comb-{n:04}", "points": points}


def road(n, points):
    return {**OBJECTS["road"], "id": f"road-{n:04}", "width_m": 0.2, "points": points}


def scribble(n, points=500):
    return road(n, [[50 * math.cos(i * 2.4 + n), 50 * math.sin(i * 2.4 + n)] for i in range(points)])


def winding(n):
    return road(n, [[i, 20 * n + 5 * math.sin(i / 20)] for i in range(500)])


def fallen(n):
    """A canopy as long and thin as a needle, dropped among others."""
    place = {"position": [n % 70 / 3, n // 70 / 3], "rotation_deg": n * 137.5 % 180}
    return {**OBJECTS["canopy"], "id": f"needle-{n:04}", **place, "length_m": 100, "width_m": 0.3}


SITES = {
    "two combs": ([comb(0, False), comb(1, True)], None),
    "forty combs": ([comb(n, bool(n % 2)) for n in range(40)], "too often"),
    "combs almost in one place": ([comb(n, bool(n % 2), 0.0002) for n in range(40)], "too often"),
    "a hundred winding roads": ([winding(n) for n in range(100)], None),
    "a scribbled road": ([scribble(0)], "too often"),
    "roads back and forth": ([road(n, [[0, 0], [50, n]] * 250) for n in range(100)], "too often"),
    "needles": ([fallen(n) for n in range(5000)], "too often"),
    "far too many corners": ([scribble(n) for n in range(5000)], "2500000 corners"),
}


@pytest.mark.parametrize("name", SITES)
def test_sites_made_to_be_slow_are_answered_quickly(name):
    import time

    objects, reason = SITES[name]
    parsed = Scene.model_validate(with_objects(*objects))
    started = time.perf_counter()
    found = [p.message for p in problems(parsed)]
    assert time.perf_counter() - started < 1
    assert ([] if reason is None else [True]) == [reason in message for message in found]


def test_storeys_that_repeat_one_plan_are_not_tangled():
    data = json.loads((Path(__file__).parent / "data/house.json").read_text())["scene"]
    building = data["buildings"][0]
    ground, building["storeys"] = json.dumps(building["storeys"][0]), []
    for level in range(150):
        text = ground
        for part in set(re.findall(r'"id": "([^"]+)"', ground)):
            text = text.replace(f'"{part}"', f'"{part}-{level}"')
        building["storeys"].append(json.loads(text) | {"level": level})
    assert problems(Scene.model_validate(data)) == []
