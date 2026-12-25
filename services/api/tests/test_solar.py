"""The solar engine, against published and hand-worked answers."""

import copy
import json
import math
import tracemalloc
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon, box

from app import library
from worker.engines import solar
from worker.engines.shade import Cells, Crown, Prism, arriving, obstacles, surfaces

SCENE = json.loads((Path(__file__).parent / "data/house.json").read_text())["scene"]
SOUTH_45 = (0, -math.cos(math.radians(45)), math.sin(math.radians(45)))  # sun due south, 45° up
BLOCK = {
    "shape": "block", "kind": "structure", "id": "block-000", "name": "Shed", "position": [0, 0],
    "rotation_deg": 0, "length_m": 10, "width_m": 10, "height_m": 6, "clearance_m": 0,
    "material_id": str(library.SURFACES["structure"]),
}  # fmt: skip
TREE = {
    "shape": "tree", "kind": "tree", "id": "tree-0000", "name": "Neem", "position": [0, 0],
    "height_m": 10, "crown_m": 6, "crown_base_m": 4, "light_through": 0.2,
}  # fmt: skip


def scene(*objects, buildings=()):
    return {**copy.deepcopy(SCENE), "buildings": list(buildings), "objects": list(objects)}


def light(points, objects, sun=SOUTH_45):
    return arriving(np.array(points, float), sun, *obstacles(solar.Scene.model_validate(scene(*objects)), {}))


def test_sun_position_matches_the_published_example():
    """Reda and Andreas, Solar Position Algorithm, NREL/TP-560-34302, table A5.1."""
    when = pd.DatetimeIndex(["2003-10-17 12:30:30"]).tz_localize("Etc/GMT+7")
    sun = solar.sun_positions(
        when, 39.742476, -105.1786, elevation_m=1830.14, pressure_pa=82000, celsius=11, delta_t=67
    )
    assert 90 - sun.altitude.iloc[0] == pytest.approx(50.11162, abs=2e-4)
    assert sun.azimuth.iloc[0] == pytest.approx(194.34024, abs=2e-4)


def test_a_block_shades_as_far_as_its_height_at_45_degrees():
    edge = 5 + 6  # the north face, plus the height
    lit = light(
        [[0, edge - 0.05, 0], [0, edge + 0.05, 0], [0, -5.05, 0], [4.95, 8, 0], [5.05, 8, 0]], [BLOCK]
    )
    assert lit.tolist() == [0, 1, 1, 0, 1]


def test_moving_a_block_moves_its_shadow_with_it():
    ground = [[x + 0.25, y + 0.25, 0] for x in range(-20, 20) for y in range(-20, 20)]
    moved = {**BLOCK, "position": [3, -4]}
    here = light(ground, [BLOCK])
    there = light([[x + 3, y - 4, z] for x, y, z in ground], [moved])
    assert 0 < here.sum() < len(ground)
    assert here.tolist() == there.tolist()


def test_a_tree_lets_its_share_of_sunlight_through():
    # The crown's middle is 7 m up, so at 45° its shadow is centred 7 m north. The crown is a 3 m sphere,
    # so along the sun's path its shadow reaches 3 / sin(45°) from that centre.
    reach = 3 / math.sin(math.radians(45))
    points = [[0, 7, 0], [0, 7 + reach - 0.05, 0], [0, 7 + reach + 0.05, 0], [2.95, 7, 0], [3.05, 7, 0]]
    assert light(points, [TREE]).tolist() == pytest.approx([0.2, 0.2, 1, 0.2, 1])


def test_light_passes_under_a_canopy():
    canopy = {**BLOCK, "length_m": 4, "width_m": 4, "height_m": 2.8, "clearance_m": 2.6}
    # Its shadow runs from 2 m south of the middle plus 2.6, to 2 m north of it plus 2.8.
    points = [[0, 0.55, 0], [0, 0.65, 0], [0, 4.75, 0], [0, 4.85, 0]]
    assert light(points, [canopy]).tolist() == [1, 0, 0, 1]


def test_shadows_match_an_independent_ray_tracer():
    """Random turned boxes, checked by intersecting each ray with the 12 triangles of every box."""
    rng = np.random.default_rng(7)
    prisms, triangles = [], []
    for _ in range(12):
        size, at, turn = rng.uniform(1, 6, 2), rng.uniform(-12, 12, 2), rng.uniform(0, math.pi)
        low = rng.choice([0, 2.5])
        high = low + rng.uniform(0.3, 9)
        c, s = math.cos(turn), math.sin(turn)
        corner = [
            (at[0] + c * x * size[0] - s * y * size[1], at[1] + s * x * size[0] + c * y * size[1])
            for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        prisms.append(Prism(Polygon(corner), low, high))
        lo, hi = [np.array([*p, low]) for p in corner], [np.array([*p, high]) for p in corner]
        for i in range(4):
            j = (i + 1) % 4
            triangles += [(lo[i], lo[j], hi[j]), (lo[i], hi[j], hi[i])]
        triangles += [
            (lo[0], lo[1], lo[2]),
            (lo[0], lo[2], lo[3]),
            (hi[0], hi[1], hi[2]),
            (hi[0], hi[2], hi[3]),
        ]
    a, b, c = (np.array([t[k] for t in triangles]) for k in range(3))
    points = np.column_stack([rng.uniform(-20, 20, (1500, 2)), rng.uniform(0, 4, 1500)])
    checked = 0
    for azimuth, altitude in ((130, 20), (200, 55), (275, 8), (0.5, 85)):
        sun = solar.direction(azimuth, altitude)
        got = arriving(points, sun, prisms, [])
        d = np.array(sun)
        for point, answer in zip(points, got, strict=True):
            p = np.cross(d, c - a)  # Möller and Trumbore
            det = np.einsum("ij,ij->i", b - a, p)
            t = point - a
            u = np.einsum("ij,ij->i", t, p) / det
            q = np.cross(t, b - a)
            v = q @ d / det
            distance = np.einsum("ij,ij->i", c - a, q) / det
            hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (distance > 0)
            assert answer == (0 if hit.any() else 1)
            checked += 1
    assert checked == 6000


def job(objects=(), buildings=(), **parameters):
    return {
        "scene": scene(*objects, buildings=buildings),
        "constructions": {}, "neighbours": [], "time_zone": "Asia/Kolkata",
        "plot": [[[-20, -20], [20, -20], [20, 20], [-20, 20], [-20, -20]]],
        "parameters": {
            "dates": ["2026-06-21"], "step_minutes": 10, "cell_m": 2, "ground_margin_m": 0, **parameters,
        },
    }  # fmt: skip


def run(tmp_path, data):
    folders = tmp_path / "in", tmp_path / "out"
    for folder in folders:
        folder.mkdir(exist_ok=True)
    (folders[0] / "input.json").write_text(json.dumps(data))
    assert solar.validate(folders[0]) == []
    result = solar.run(folders[0], folders[1], lambda share: None)
    return result, json.loads((folders[1] / "surfaces.json").read_text())


def test_open_ground_gets_the_whole_day(tmp_path):
    result, grid = run(tmp_path, job())
    [ground] = grid["surfaces"]
    values = {v for v in ground["values"][0] if v is not None}
    # Patna, 21 June: sunrise about 04:58 and sunset about 18:43.
    assert len(values) == 1 and values.pop() == pytest.approx(13.7, abs=0.2)
    assert (grid["variable"], grid["unit"]) == ("direct_sun_hours", "h")
    assert result["summary"]["frames"][0]["ground_mean_h"] == pytest.approx(13.7, abs=0.2)


def test_a_wall_facing_north_gets_no_winter_sun(tmp_path):
    house = {**copy.deepcopy(SCENE["buildings"][0]), "rotation_deg": 0, "position": [0, 0]}
    _, grid = run(tmp_path, job(buildings=[house], dates=["2026-12-21"], cell_m=1))
    by_wall = {s["id"]: [v for v in s["values"][0] if v is not None] for s in grid["surfaces"]}
    assert max(by_wall["living-north@0"]) == 0
    assert min(by_wall["living-south@0"]) > 5
    roofs = [s for s in grid["surfaces"] if s["kind"] == "roof"]
    assert roofs and all(v > 9 for s in roofs for v in s["values"][0] if v is not None)


def test_shared_walls_and_covered_floors_are_not_surfaces():
    house = copy.deepcopy(SCENE["buildings"][0])
    upper = copy.deepcopy(house["storeys"][0])
    upper = json.loads(json.dumps(upper).replace('"living-', '"liveup-').replace('"bedroom-', '"bedrup-'))
    house["storeys"].append({**upper, "id": "storey-up", "level": 1})
    found = surfaces(solar.Scene.model_validate(scene(buildings=[house])), {}, None, Cells(1), margin_m=0)
    assert {s.kind for s in found} == {"wall", "roof"}
    roof = [s for s in found if s.kind == "roof"]
    assert {round(float(s.origin[2])) for s in roof} == {6}  # only the top storey has one
    outside = sum(s.cell_u * s.nu for s in found if s.kind == "wall" and s.origin[2] < 1)
    assert outside == pytest.approx(5 + 4 + 5 + 1 + 4 + 3 + 4, abs=0.02)


def test_nearby_buildings_without_a_height_are_reported_not_guessed(tmp_path):
    square = {"type": "Polygon", "coordinates": [[[5, 5], [9, 5], [9, 9], [5, 9], [5, 5]]]}
    data = job()
    data["neighbours"] = [
        {"id": "a", "kind": "building", "geometry": square, "height_m": None},
        {"id": "b", "kind": "building", "geometry": square, "height_m": 9},
    ]
    result, grid = run(tmp_path, data)
    assert any("1 nearby building has no recorded height" in w for w in result["warnings"])
    assert min(v for v in grid["surfaces"][0]["values"][0] if v is not None) < 10


@pytest.mark.parametrize("change,reason", [({"cell_m": 0.05}, "larger"), ({"dates": []}, "date")])
def test_requests_that_cannot_run_are_refused_with_a_reason(tmp_path, change, reason):
    (tmp_path / "input.json").write_text(json.dumps(job(**change)))
    assert any(reason in p for p in solar.validate(tmp_path))


def test_a_crown_never_darkens_more_than_it_should():
    crowns = [Crown(0, 0, 7, 3, 3, 0.2), Crown(0, 0.01, 7, 3, 3, 0.5)]
    below = arriving(np.array([[0.0, 0, 0]]), (0, 0, 1), [], crowns)
    assert below.tolist() == pytest.approx([0.1])  # through both
    assert arriving(
        np.array([[0.0, 0, 12]]), (0, 0, 1), [Prism(box(-1, -1, 1, 1), 0, 5)], crowns
    ).tolist() == [1]


def test_a_long_thin_plot_cannot_fill_the_memory(tmp_path):
    """Its area is small, but the grid around it would have 16 million cells."""
    thin = [[[0, 0], [2000, 0], [2000, 2000], [1999, 2000], [1999, 1], [0, 1], [0, 0]]]
    data = {**job(cell_m=0.5), "plot": thin}
    (tmp_path / "input.json").write_text(json.dumps(data))
    tracemalloc.start()
    [problem] = solar.validate(tmp_path)
    used = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert "larger cell" in problem
    assert used < 50e6


def test_the_browser_and_the_engine_share_reference_sun_positions():
    """apps/web/src/lib/sun.test.ts checks its own formula against the same file."""
    for row in json.loads((Path(__file__).parent / "data/sun.json").read_text()):
        when = pd.DatetimeIndex([row["when"]])
        sun = solar.sun_positions(when, row["latitude"], row["longitude"])
        assert sun.altitude.iloc[0] == pytest.approx(row["altitude"], abs=1e-3)
        assert sun.azimuth.iloc[0] == pytest.approx(row["azimuth"], abs=1e-3)


def straight_house(**changes):
    """The house from house.json at the middle of the site, facing north. Its living room is 5 m by 4 m."""
    return {**copy.deepcopy(SCENE["buildings"][0]), "position": [0, 0], "rotation_deg": 0, **changes}


def beside_house(points, **changes):
    model = solar.Scene.model_validate(scene(buildings=[straight_house(**changes)]))
    return arriving(np.array(points, float), SOUTH_45, *obstacles(model, {})).tolist()


def test_a_window_overhang_shades_the_wall_under_it():
    # It sticks out 0.6 m at 2.1 m up, so at 45° it shades the wall from 1.5 m to 2.1 m, over the window only.
    wall = [[2, -0.01, z] for z in (1.45, 1.55, 2.05, 2.5)]
    assert beside_house([*wall, [0.5, -0.01, 1.55]], base_m=0) == [1, 0, 0, 1, 1]


def test_a_raised_building_casts_a_longer_shadow():
    # The roof is 3 m above the floor, and the floor is 0.45 m above the ground.
    assert beside_house([[1, 4 + 3.40, 0], [1, 4 + 3.50, 0]], base_m=0.45) == [0, 1]
    assert beside_house([[1, 4 + 2.95, 0], [1, 4 + 3.05, 0]], base_m=0) == [0, 1]


def test_no_direct_sun_arrives_from_below_the_horizon():
    assert light([[50, 50, 5]], [], sun=(0, -1, -0.01)).tolist() == [0]


def test_shade_is_told_apart_for_the_garden_and_the_parking():
    def square(kind, x):
        points = [[x, 0], [x + 10, 0], [x + 10, 10], [x, 10]]
        return {"id": f"{kind}-0001", "name": "", "shape": "area", "kind": kind, "points": points,
                "material_id": str(library.SURFACES["lawn"])}  # fmt: skip

    points = np.array([[5, 5, 0], [25, 5, 0], [45, 5, 0], [65, 5, 0]], float)
    of = solar.Scene.model_validate(scene(square("lawn", 0), square("garden", 20), square("parking", 40)))
    places = solar._places(of, points)
    assert places["garden"].tolist() == [True, True, False, False]
    assert places["parking"].tolist() == [False, False, True, False]
    assert solar._places(solar.Scene.model_validate(scene()), points) == {}
