"""Daylight. Radiance itself is well tested, so these check our half: the geometry, sky, glass and units we
give it, against answers worked out separately."""

import copy
import json
import math
from pathlib import Path

import numpy as np
import pytest

from app import library, weather
from tests.test_weather import power_answer
from worker.engines import daylight, radiance

SCENE = json.loads((Path(__file__).parent / "data/house.json").read_text())["scene"]
WALL = str(library.DEFAULTS["wall"])
THICK = 0.26  # plaster, brick, plaster


def box(width=4.0, depth=5.0, height=3.0, window=(1.0, 2.0, 0.9, 1.2), frame="none", **opening):
    """One room with its window in the south wall: offset, width, sill, height."""
    corners = [[0, 0], [width, 0], [width, depth], [0, depth]]
    walls = [{"id": f"wall-{n:04}", "start": c, "construction_id": WALL, "openings": []}
             for n, c in enumerate(corners)]  # fmt: skip
    offset, wide, sill, high = window
    walls[0]["openings"] = [{
        "id": "window-001", "kind": "window", "offset_m": offset, "width_m": wide, "sill_m": sill,
        "height_m": high, "construction_id": str(library.DEFAULTS["window"]), "frame": frame, **opening,
    }]  # fmt: skip
    room = {"id": "room-0001", "name": "Study", "walls": walls,
            "floor_construction_id": str(library.DEFAULTS["floor"]),
            "roof_construction_id": str(library.DEFAULTS["roof"])}  # fmt: skip
    storey = {"id": "storey-01", "name": "Ground floor", "level": 0, "height_m": height, "rooms": [room]}
    return {"id": "build-001", "name": "Test", "position": [0, 0], "storeys": [storey]}


def given(tmp_path, buildings, objects=(), weather_text=None, **parameters):
    folder = tmp_path / "in"
    folder.mkdir(exist_ok=True)
    (tmp_path / "out").mkdir(exist_ok=True)
    constructions = {str(c.id): c.model_dump(mode="json") for c in library.CONSTRUCTIONS}
    asked = {
        "mode": "moment", "room_ids": [b["storeys"][0]["rooms"][0]["id"] for b in buildings], "cell_m": 0.5,
        "plane_m": 0.8, "quality": "quick", "date": "2026-03-20", "time": "12:00", "sky": "overcast",
        "occupied_from": 8, "occupied_to": 18, "without_shading": False, "glare": False,
        "reflectance": {"ceiling": 0.7, "wall": 0.5, "floor": 0.2, "ground": 0.2, "outside": 0.3},
        **parameters,
    }  # fmt: skip
    scene = {**copy.deepcopy(SCENE), "buildings": list(buildings), "objects": list(objects)}
    (folder / "input.json").write_text(json.dumps({
        "scene": scene, "constructions": constructions, "materials": {}, "plot": None, "neighbours": [],
        "time_zone": "Asia/Kolkata", "weather": {"name": "Test year"}, "parameters": asked,
    }))  # fmt: skip
    if weather_text:
        (folder / "weather.epw").write_text(weather_text)
    return folder


def calculate(tmp_path, *args, **kwargs):
    folder = given(tmp_path, *args, **kwargs)
    assert daylight.validate(folder) == []
    result = daylight.run(folder, tmp_path / "out", lambda share: None)
    grids = json.loads((tmp_path / "out/surfaces.json").read_text())
    return result, grids


BLACK = {"ceiling": 0, "wall": 0, "floor": 0, "ground": 0, "outside": 0}


def through_glass(cosine: np.ndarray, normal_transmittance: float) -> np.ndarray:
    """Light through a single pane at an angle, by Fresnel's equations with index 1.52."""
    index = 1.52
    r0 = ((index - 1) / (index + 1)) ** 2
    # Find the glass's own absorption from its transmittance straight on.
    a = r0**2 * normal_transmittance
    t0 = (-((1 - r0) ** 2) + math.sqrt((1 - r0) ** 4 + 4 * a * normal_transmittance)) / (2 * a)
    inside = np.sqrt(1 - (1 - cosine**2) / index**2)
    t = t0 ** (1 / inside)
    s = ((cosine - index * inside) / (cosine + index * inside)) ** 2
    p = ((index * cosine - inside) / (index * cosine + inside)) ** 2
    return sum((1 - r) ** 2 * t / (1 - (r * t) ** 2) for r in (s, p)) / 2


def sky_through_window(point, window, normal_transmittance, frame=0.0):
    """The share of outdoor light under the CIE overcast sky that reaches a level point straight from the sky,
    by adding up small pieces of the window. The wall's thickness hides part of the sky, and so does a frame
    of this width in the middle of the wall."""
    offset, wide, sill, high = window
    n = 600
    x = offset + (np.arange(n) + 0.5) * wide / n
    z = sill + (np.arange(n) + 0.5) * high / n
    x, z = np.meshgrid(x, z)
    away = np.stack([x - point[0], np.full_like(x, -point[1]), z - point[2]])
    far = np.linalg.norm(away, axis=0)
    to = away / far
    solid_angle = (wide / n) * (high / n) * -to[1] / far**2
    seen = np.ones_like(x, bool)
    # The ray must pass inside the opening at both faces of the wall, and inside the frame between them.
    for y, edge in ((THICK / 2, 0), (0, frame), (-THICK / 2, 0)):
        along = (y - point[1]) / to[1]
        at_x, at_z = point[0] + along * to[0], point[2] + along * to[2]
        seen &= (at_x > offset + edge) & (at_x < offset + wide - edge)
        seen &= (at_z > sill + edge) & (at_z < sill + high - edge)
    up = to[2]
    bright = np.where(up > 0, (1 + 2 * up) / 3, 0)  # relative to straight up
    lit = (bright * np.maximum(up, 0) * solid_angle * through_glass(-to[1], normal_transmittance))[seen].sum()
    return lit / (math.pi * 7 / 9)


@pytest.mark.parametrize("frame,width", [("none", 0), ("wood", 0.06)])
def test_direct_skylight_through_a_window_matches_a_separate_integration(tmp_path, frame, width):
    window = (0.6, 1.4, 0.9, 1.2)
    house = box(window=window, frame=frame)
    result, file = calculate(tmp_path, [house], reflectance=BLACK, quality="fine")
    grid = file["surfaces"][0]
    outdoors = result["summary"]["frames"][0]["outdoor_lux"]
    values = np.array(grid["values"][0], float).reshape(grid["nv"], grid["nu"])
    pane = 0.881  # the library's single clear glazing
    pairs = []
    for j in range(grid["nv"]):
        for i in range(grid["nu"]):
            at = np.array(grid["origin"]) + [(i + 0.5) * grid["cell_u"], (j + 0.5) * grid["cell_v"], 0]
            expected = sky_through_window(at, window, pane, width)
            if expected > 0.004:
                assert values[j, i] / outdoors == pytest.approx(expected, rel=0.08, abs=0.001), (i, j)
                pairs.append((values[j, i] / outdoors, expected))
    found, wanted = np.mean(pairs, axis=0)
    assert len(pairs) > 25 and found == pytest.approx(wanted, rel=0.01)


def test_the_overcast_sky_has_the_strength_radiance_says(tmp_path):
    """The outdoor value comes from the sky itself, so it must equal the sky's own formula."""
    result, _ = calculate(tmp_path, [box()], cell_m=1)
    frame = result["summary"]["frames"][0]
    room = frame["rooms"][0]
    assert frame["outdoor_lux"] > 5000
    assert 0.5 < room["daylight_factor_mean"] < 8
    assert room["mean_lux"] == pytest.approx(
        room["daylight_factor_mean"] / 100 * frame["outdoor_lux"], rel=0.01
    )


def test_the_floor_measured_is_the_floor_between_the_walls(tmp_path):
    _, file = calculate(tmp_path, [box()], cell_m=1)
    grid = file["surfaces"][0]
    assert (file["variable"], file["unit"]) == ("daylight_illuminance", "lx")
    assert (grid["kind"], grid["object_id"]) == ("workplane", "room-0001")
    assert grid["nu"] * grid["cell_u"] == pytest.approx(4 - THICK)
    assert grid["nv"] * grid["cell_v"] == pytest.approx(5 - THICK)
    assert grid["origin"] == pytest.approx([THICK / 2, THICK / 2, 0.8], abs=1e-3)


def test_sunlight_falls_where_the_geometry_says(tmp_path):
    """At noon on the equinox in Patna the sun is close to due south, about 64° up."""
    window = (1.0, 2.0, 0.9, 1.2)
    _, file = calculate(tmp_path, [box(window=window)], sky="clear", cell_m=0.1, time="11:57",
                        plane_m=0.1, reflectance=BLACK)  # fmt: skip
    grid = file["surfaces"][0]
    values = np.array(grid["values"][0], float).reshape(grid["nv"], grid["nu"])
    lit = values > 20_000
    y = grid["origin"][1] + (np.arange(grid["nv"]) + 0.5) * grid["cell_v"]
    x = grid["origin"][0] + (np.arange(grid["nu"]) + 0.5) * grid["cell_u"]
    latitude = SCENE["origin"]["latitude"]
    slope = math.tan(math.radians(90 - latitude))  # height for each metre inwards, sun on the equator
    # The highest light clears the head at the wall's outer face, the lowest the sill at its inner.
    top = (0.9 + 1.2 - 0.1) / slope - THICK / 2
    bottom = (0.9 - 0.1) / slope + THICK / 2
    rows = y[lit.any(1)]
    assert rows.min() == pytest.approx(bottom, abs=0.12)
    assert rows.max() == pytest.approx(top, abs=0.12)
    columns = x[lit.any(0)]
    assert columns.min() == pytest.approx(1, abs=0.12) and columns.max() == pytest.approx(3, abs=0.12)


def mean(tmp_path, buildings, name="mean_lux", **kwargs):
    return calculate(tmp_path, buildings, **kwargs)[0]["summary"]["frames"][0]["rooms"][0][name]


def test_overhangs_trees_and_neighbours_all_take_light_away(tmp_path):
    plain = mean(tmp_path, [box()])
    assert mean(tmp_path, [box(overhang_m=1.0)]) < 0.85 * plain
    tree = {"shape": "tree", "kind": "tree", "id": "tree-0001", "name": "", "position": [2, -4],
            "height_m": 8, "crown_m": 6, "crown_base_m": 1, "light_through": 0.1}  # fmt: skip
    assert mean(tmp_path, [box()], objects=[tree]) < 0.85 * plain
    block = {"shape": "block", "kind": "structure", "id": "block-001", "name": "", "position": [2, -8],
             "length_m": 20, "width_m": 4, "height_m": 12,
             "material_id": str(library.SURFACES["structure"])}  # fmt: skip
    assert mean(tmp_path, [box()], objects=[block]) < 0.8 * plain


def test_the_gain_from_shading_is_reported_when_asked(tmp_path):
    result, file = calculate(tmp_path, [box(overhang_m=1.0)], without_shading=True)
    with_it, without = result["summary"]["frames"]
    assert (with_it["label"], without["label"]) == ("As designed", "Without overhangs and fins")
    assert with_it["rooms"][0]["mean_lux"] < without["rooms"][0]["mean_lux"]
    assert file["frames"] == ["As designed", "Without overhangs and fins"]


def test_a_room_without_a_window_is_dark_and_one_behind_glass_is_not(tmp_path):
    house = copy.deepcopy(SCENE["buildings"][0])
    rooms = house["storeys"][0]["rooms"]
    result, _ = calculate(tmp_path, [house], room_ids=[r["id"] for r in rooms], cell_m=1)
    for room, found in zip(rooms, result["summary"]["frames"][0]["rooms"], strict=True):
        windows = [o for w in room["walls"] for o in w["openings"] if o["kind"] == "window"]
        assert (found["mean_lux"] > 20) == bool(windows), room["name"]


def test_glare_is_higher_facing_a_bright_window(tmp_path):
    small = mean(tmp_path, [box(window=(1.5, 0.5, 1.2, 0.5))], "glare_probability", glare=True)
    large = mean(tmp_path, [box(window=(0.3, 3.4, 0.3, 2.3))], "glare_probability", glare=True)
    assert 0 < small < large < 1


def test_a_night_and_a_missing_room_are_refused(tmp_path):
    folder = given(tmp_path, [box()], time="23:00", sky="clear")
    assert "sun is down" in daylight.validate(folder)[0]
    folder = given(tmp_path, [box()], room_ids=["room-9999"])
    assert "room" in daylight.validate(folder)[0]
    folder = given(tmp_path, [box()], cell_m=0.001)
    assert "larger cell" in daylight.validate(folder)[0]


def test_yearly_measures_follow_their_definitions():
    # Three points and four hours. Light in lux, and the part of it that comes straight from the sun.
    light = np.array([[50, 200, 400, 5000], [350, 350, 350, 350], [0, 0, 299, 301]])
    sun = np.array([[0, 0, 0, 1500], [0, 0, 0, 0], [0, 0, 0, 1000]])
    found = daylight.measures(light, sun)
    assert found["daylight_autonomy"].tolist() == [50, 100, 25]  # share of hours with at least 300 lx
    assert found["useful_daylight"].tolist() == [25, 100, 25]  # from 300 to 3,000 lx
    assert found["sunlight_hours"].tolist() == [1, 0, 0]  # more than 1,000 lx straight from the sun


def test_an_hour_of_the_year_matches_a_calculation_of_that_hour_alone(tmp_path):
    """Two different Radiance methods: patches of sky added up for every hour, and one sky drawn exactly."""
    text = weather.from_power(
        power_answer(hours=8808, ALLSKY_SFC_SW_DNI=lambda n: 500, ALLSKY_SFC_SW_DIFF=lambda n: 150), 2025, 5
    )
    folder = given(tmp_path, [box()], weather_text=text, mode="year", quality="standard", cell_m=1)
    model = daylight.Study.load(folder)
    points = model.grids[0].points()
    hours = [172 * 24 + 7, 354 * 24 + 6, 80 * 24 + 9]  # different sun positions
    light, _ = daylight.whole_year(model, points, tmp_path, hours, lambda share: None)
    for column, hour in enumerate(hours):
        alone = daylight.one_hour(model, points, tmp_path, hour)
        assert light[:, column].mean() == pytest.approx(alone.mean(), rel=0.12)


def test_a_year_gives_maps_of_every_measure(tmp_path):
    text = weather.from_power(power_answer(hours=8808), 2025, 5)
    result, file = calculate(tmp_path, [box()], weather_text=text, mode="year", cell_m=1)
    assert (file["variable"], file["unit"]) == ("daylight_autonomy", "%")
    names = [m["variable"] for m in result["summary"]["maps"]]
    assert names == ["daylight_autonomy", "useful_daylight", "sunlight_hours"]
    for m in result["summary"]["maps"]:
        assert json.loads((tmp_path / "out" / m["file"]).read_text())["variable"] == m["variable"]
    room = result["summary"]["frames"][0]["rooms"][0]
    assert 0 <= room["ase_percent"] <= 100 and 0 <= room["sda_percent"] <= 100
    assert result["summary"]["occupied_hours"] == 3650
    assert any("blinds" in a.lower() for a in result["assumptions"])


def test_walls_with_openings_are_closed_solids():
    """Every cubic centimetre of wall is there: volumes from the slices equal the hand calculation."""
    from app.scene import Scene

    model = Scene.model_validate({**SCENE, "buildings": [box()], "objects": []})
    storey = model.buildings[0].storeys[0]
    parts = radiance.masonry(storey, {WALL: THICK}, 3.0)
    volume = sum(shape.area * (high - low) for shape, low, high in parts)
    outer, inner = (4 + THICK) * (5 + THICK), (4 - THICK) * (5 - THICK)
    assert volume == pytest.approx((outer - inner) * 3 - 2.0 * 1.2 * THICK, rel=1e-6)
