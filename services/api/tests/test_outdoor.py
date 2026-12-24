"""Heat outdoors: what SOLWEIG is given, whether its answers make physical sense, and how they compare with
exact shadows and with measurements in Gothenburg."""

import csv
import json
import math
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from app import library
from worker.engines import envimet, outdoor
from worker.engines.shade import arriving, obstacles
from worker.engines.solar import direction, sun_positions

from .test_energy import LATITUDE, LONGITUDE, MADE, building, room, weather

FIELD = Path(__file__).parent / "data" / "gothenburg"
PLOT = [[[-20, -20], [20, -20], [20, 20], [-20, 20], [-20, -20]]]
JUNE = "2025-06-10"
SURFACES = {name: str(outdoor.GROUND[name].id) for name in outdoor.GROUND}


def summer(**changes):
    """Every day like a clear 10 June: 28 °C at dawn and 40 °C in the afternoon."""
    middles = pd.date_range("2025-06-09T19:30Z", periods=24, freq="h")
    height = np.sin(np.radians(sun_positions(middles, LATITUDE, LONGITUDE).altitude.to_numpy())).clip(0)

    def sun(n):
        return float(height[n % 24])

    asked = {
        "air": lambda n: 34 - 6 * math.cos((n % 24 - 3) / 24 * 2 * math.pi),
        "direct": lambda n: 750 * sun(n) ** 0.5,
        "diffuse": lambda n: 120 * sun(n),
        "total": lambda n: 750 * sun(n) ** 1.5 + 120 * sun(n),
        "humidity": 40,
        **changes,
    }
    return weather(**asked)


def area(kind, points, material, id="area-0001"):
    return {"id": id, "name": kind, "shape": "area", "kind": kind, "points": points, "material_id": material}


def tree(x, y, height=8.0, crown=6.0, base=3.0, through=0.1, id="tree-0001"):
    return {
        "id": id, "name": "Tree", "shape": "tree", "kind": "tree", "position": [x, y], "height_m": height,
        "crown_m": crown, "crown_base_m": base, "light_through": through,
    }  # fmt: skip


def block(x, y, length, width, height, clearance=0.0, kind="structure", id="block-0001"):
    return {
        "id": id, "name": kind, "shape": "block", "kind": kind, "position": [x, y], "rotation_deg": 0,
        "length_m": length, "width_m": width, "height_m": height, "clearance_m": clearance,
        "material_id": str(library.SURFACES["structure"]),
    }  # fmt: skip


def wall(points, width=0.23, height=2.0, id="strip-0001"):
    return {
        "id": id, "name": "Wall", "shape": "strip", "kind": "boundary_wall", "points": points,
        "width_m": width, "height_m": height, "material_id": str(library.SURFACES["boundary_wall"]),
    }  # fmt: skip


def oblong(length, width):
    x, y = length / 2, width / 2
    return [[[-x, -y], [x, -y], [x, y], [-x, y], [-x, -y]]]


def cube(size=10.0, height=6.0, storeys=1, **fields):
    h = size / 2
    corners = [(-h, -h), (h, -h), (h, h), (-h, h)]
    return building(*([room(f"R{n}", corners)] for n in range(storeys)), base=0, height=height, **fields)


def given(
    tmp_path, *objects, buildings=(), climate=None, neighbours=(), plot=PLOT, zone="Asia/Kolkata", **asked
):
    folder = tmp_path / "in"
    folder.mkdir(exist_ok=True)
    (tmp_path / "out").mkdir(exist_ok=True)
    known = {str(c.id): c.model_dump(mode="json") for c in library.CONSTRUCTIONS} | MADE
    data = {
        "scene": {
            "origin": {"latitude": LATITUDE, "longitude": LONGITUDE},
            "buildings": list(buildings), "objects": list(objects),
        },
        "constructions": known,
        "materials": {str(m.id): m.model_dump(mode="json") for m in library.MATERIALS},
        "plot": plot, "neighbours": list(neighbours), "time_zone": zone, "weather": {"name": "Test year"},
        "parameters": {
            "date": JUNE, "cell_m": 1.0, "ground_margin_m": 0, "other_ground": "soil", **asked,
        },
    }  # fmt: skip
    (folder / "input.json").write_text(json.dumps(data, default=str))
    (folder / "weather.epw").write_text(climate or summer())
    return folder


def site_of(tmp_path, *objects, **kwargs):
    return outdoor.describe(outdoor.Study.load(given(tmp_path, *objects, **kwargs)))


def calculate(tmp_path, *objects, **kwargs):
    folder = given(tmp_path, *objects, **kwargs)
    assert outdoor.validate(folder) == []
    result = outdoor.run(folder, tmp_path / "out", lambda share: None)
    files = {
        m["variable"]: json.loads((tmp_path / "out" / m["file"]).read_text())
        for m in result["summary"]["maps"]
    }
    maps = {}
    for name, file in files.items():
        (ground,) = file["surfaces"]
        maps[name] = np.array(ground["values"], float).reshape(-1, ground["nv"], ground["nu"])
    return result, files, maps


def at(files, maps, name, x, y):
    """Every hour's value at a place on the site."""
    ground = files[name]["surfaces"][0]
    i = int((x - ground["origin"][0]) / ground["cell_u"])
    j = int((y - ground["origin"][1]) / ground["cell_v"])
    return maps[name][:, j, i]


NOON, NIGHT = 12, 2


# What SOLWEIG is given


def test_heights_come_from_the_design(tmp_path):
    site = site_of(tmp_path, tree(12, 12), block(-12, 12, 4, 4, 3.5), buildings=[cube(storeys=2)])
    cell = lambda grid, x, y: grid[int(y - site.grid.south), int(x - site.grid.west)]  # noqa: E731
    assert cell(site.solid, 0.5, 0.5) == 12 and cell(site.solid, 8.5, 0.5) == 0
    assert cell(site.solid, -11.5, 12.5) == 3.5
    # The crown is an ellipsoid from 3 m to 8 m, 6 m across; the cell's middle is 0.71 m from its axis.
    half = 2.5 * math.sqrt(1 - (math.hypot(0.5, 0.5) / 3) ** 2)
    assert cell(site.top, 12.5, 12.5) == pytest.approx(5.5 + half)
    assert cell(site.bottom, 12.5, 12.5) == pytest.approx(5.5 - half)
    assert cell(site.top, 16.5, 12.5) == 0


def test_the_ground_has_the_materials_of_the_design(tmp_path):
    own = {
        **library.MATERIALS[0].model_dump(mode="json"),
        "solar_absorptance": 0.35,
        "thermal_emittance": 0.8,
    }
    lawn = area("lawn", [[-20, 0], [0, 0], [0, 20], [-20, 20]], SURFACES["Grass"])
    drive = area("parking", [[0, 0], [20, 0], [20, 20], [0, 20]], SURFACES["Asphalt"], "area-0002")
    folder = given(
        tmp_path, lawn, drive, area("pool", [[5, -9], [9, -9], [9, -5], [5, -5]], own["id"], "area-0003")
    )
    data = json.loads((folder / "input.json").read_text())
    data["materials"][own["id"]] = own
    (folder / "input.json").write_text(json.dumps(data))
    site = outdoor.describe(outdoor.Study.load(folder))
    j, i = int(-site.grid.south), int(-site.grid.west)
    found = {
        name: tuple(round(float(g[j + y, i + x]), 2) for g in (site.kind, site.albedo, site.emissivity))
        for name, x, y in [("lawn", -5, 5), ("parking", 5, 5), ("pool", 6, -7), ("rest", -5, -5)]
    }  # fmt: skip
    assert found == {
        "lawn": (outdoor.GRASS, 0.16, 0.94), "parking": (outdoor.ASPHALT, 0.18, 0.95),
        "pool": (outdoor.WATER, 0.65, 0.8), "rest": (outdoor.SOIL, 0.25, 0.94),
    }  # fmt: skip


def test_what_surrounds_the_plot_is_included(tmp_path):
    def near(kind, geometry, **fields):
        return {"kind": kind, "geometry": geometry, "height_m": None, "width_m": None, "name": None, **fields}

    def square(x, y, size):
        ring = [[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]
        return {"type": "Polygon", "coordinates": [ring]}

    street = {"type": "LineString", "coordinates": [[-90, -30], [90, -30]]}
    path = {"type": "LineString", "coordinates": [[-90, 90.5], [90, 90.5]]}
    site = site_of(
        tmp_path,
        neighbours=[
            near("building", square(30, 0, 10), height_m=9),
            near("building", square(50, 0, 10)),
            near("building", square(300, 0, 10), height_m=9),
            near("water", square(-60, 0, 10)),
            near("vegetation", square(-90, 0, 40)),
            near("road", street, width_m=6),
            near("footpath", path),
        ],
    )
    j, i = int(-site.grid.south), int(-site.grid.west)
    assert (site.solid[j + 5, i + 35], site.solid[j + 5, i + 55]) == (9, 0)
    assert site.kind[j + 5, i - 55] == outdoor.WATER and site.kind[j + 20, i - 70] == outdoor.GRASS
    assert site.kind[j - 30, i] == outdoor.ASPHALT and site.kind[j + 90, i] == outdoor.SOIL
    assert (site.kind[:j, i] == outdoor.ASPHALT).sum() == 6
    assert any("no recorded height" in w for w in site.warnings)
    assert any("without a recorded width" in w for w in site.warnings)


def test_the_ground_shown_can_reach_beyond_the_plot(tmp_path):
    site = site_of(tmp_path, ground_margin_m=10)
    assert (site.shown.sum(), site.plot.sum()) == (60 * 60, 40 * 40)


def test_a_thin_wall_makes_an_unbroken_line(tmp_path):
    site = site_of(tmp_path, wall([[-15, -13], [14, 11]]))
    high = site.solid == 2
    rows, columns = np.nonzero(high)
    assert set(range(columns.min(), columns.max() + 1)) == set(columns) and len(columns) >= 29
    # Going from cell to cell sideways or up and down only, the whole wall can be walked.
    todo, seen = [(rows[0], columns[0])], set()
    cells = set(zip(rows.tolist(), columns.tolist(), strict=True))
    while todo:
        cell = todo.pop()
        if cell in seen or cell not in cells:
            continue
        seen.add(cell)
        todo += [(cell[0] + a, cell[1] + b) for a, b in ((0, 1), (1, 0), (0, -1), (-1, 0))]
    assert seen == cells


def test_things_too_small_for_the_grid_are_named_not_hidden(tmp_path):
    low = wall([[-9, -9], [9, -9]], width=2, height=0.6)
    site = site_of(tmp_path, block(0, 0, 0.3, 0.3, 5), block(5, 5, 3, 3, 0.5, id="block-0002"), low)
    assert not site.solid.any() and (site.kind == outdoor.SOIL).all()
    assert any(w.startswith("3 things are smaller than a cell or lower than 1 m") for w in site.warnings)


def test_a_roof_on_posts_and_a_storey_that_juts_out_leave_the_ground_open(tmp_path):
    upper = room("Upper", [(-5, -5), (9, -5), (9, 5), (-5, 5)])
    lower = room("Lower", [(-5, -5), (5, -5), (5, 5), (-5, 5)])
    site = site_of(
        tmp_path, block(-13, 0, 6, 6, 3, 2.8, "canopy"), buildings=[building([lower], [upper], base=0)]
    )
    j, i = int(-site.grid.south), int(-site.grid.west)
    assert (site.solid[j, i], site.top[j, i]) == (6, 0)
    assert [float(g[j, i + 7]) for g in (site.solid, site.bottom, site.top)] == [0, 3, 6]
    assert [round(float(g[j, i - 13]), 2) for g in (site.solid, site.bottom, site.top)] == [0, 2.8, 3]
    assert site.shown[j, i + 7] and site.shown[j, i - 13] and not site.shown[j, i]
    assert site.light_through == 0 and any("Canopies" in w for w in site.warnings)


def test_one_share_of_light_for_all_crowns_is_their_average_and_is_said(tmp_path):
    site = site_of(
        tmp_path, tree(-10, 0, crown=4, through=0.1), tree(10, 0, crown=8, through=0.3, id="tree-0002")
    )
    assert site.light_through == pytest.approx((16 * 0.1 + 64 * 0.3) / 80)
    assert any("26%" in w for w in site.warnings)
    assert not site_of(tmp_path, tree(-10, 0), tree(10, 0, id="tree-0002")).warnings


def test_the_hours_are_those_of_the_day_asked_for(tmp_path):
    counted = summer(air=lambda n: n / 1000 + 20)
    study = outdoor.Study.load(given(tmp_path, climate=counted, date="2025-03-02"))
    hours = outdoor.climate(study)
    first = (31 + 28 + 1) * 24
    assert [h["air_c"] for h in hours] == pytest.approx([20 + (first + n) / 1000 for n in range(24)])
    # The file's clock is UTC+5 and its rows end on the hour.
    assert (hours[0]["ends"], hours[-1]["ends"]) == ("2025-03-02T01:00:00", "2025-03-03T00:00:00")
    leap = outdoor.Study.load(given(tmp_path, climate=counted, date="2024-02-29"))
    assert outdoor.climate(leap)[0]["ends"] == "2025-02-28T01:00:00"


def test_without_a_date_it_takes_the_hottest_day(tmp_path):
    # One very hot hour on another day doesn't make it the hottest day.
    heat = summer(air=lambda n: 48 if n == 24 * 100 + 14 else 45 if 24 * 140 <= n < 24 * 141 else 30)
    study = outdoor.Study.load(given(tmp_path, climate=heat, date=None))
    assert outdoor.climate(study)[0]["ends"].startswith("2025-05-21")


def test_wind_is_kept_within_what_utci_is_made_for(tmp_path):
    text = summer().replace(",3.0,", ",0.0,")
    assert {h["wind_m_s"] for h in outdoor.climate(outdoor.Study.load(given(tmp_path, climate=text)))} == {
        0.5
    }


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"plot": None}, "Draw the plot first"),
        ({"cell_m": 0.1}, "too fine"),
        # 44,100 cells to show, and 528,000 to calculate with only 32,000 of them shown
        ({"plot": oblong(210, 210)}, "too fine"),
        ({"plot": oblong(400, 20), "cell_m": 0.5}, "too fine"),
        ({"buildings": [cube(size=50)]}, "no open ground"),
        ({"climate": summer(total=0)}, "no sunlight on the ground"),
    ],
)
def test_impossible_studies_are_refused_with_a_reason(tmp_path, changes, problem):
    (found,) = outdoor.validate(given(tmp_path, **changes))
    assert problem in found


# What comes back


def test_shade_and_materials_change_what_people_feel(tmp_path):
    lawn = area("lawn", [[-20, 0], [0, 0], [0, 20], [-20, 20]], SURFACES["Grass"])
    drive = area("parking", [[0, 0], [20, 0], [20, 20], [0, 20]], SURFACES["Asphalt"], "area-0002")
    mild = summer(air=lambda n: 26 - 4 * math.cos((n % 24 - 3) / 24 * 2 * math.pi))
    result, files, maps = calculate(tmp_path, lawn, drive, tree(-10, -10, through=0.05), climate=mild)
    under = {name: at(files, maps, name, -10.5, -10.5) for name in maps}
    grass, asphalt = ({n: at(files, maps, n, x, 10.5) for n in maps} for x in (-10.5, 10.5))
    assert under["shade"][NOON] == pytest.approx(95, abs=1) and grass["shade"][NOON] == 0
    assert grass["mean_radiant_temperature"][NOON] - under["mean_radiant_temperature"][NOON] > 10
    assert grass["utci"][NOON] - under["utci"][NOON] > 2
    assert under["global_radiation"][NOON] < 0.4 * grass["global_radiation"][NOON]
    # Asphalt gets hotter than grass by day.
    assert asphalt["mean_radiant_temperature"][NOON + 1] - grass["mean_radiant_temperature"][NOON + 1] > 1
    # At night people lose warmth to a clear sky, and a crown holds some of it back.
    air = result["summary"]["hours"][NIGHT]["air_c"]
    assert grass["mean_radiant_temperature"][NIGHT] < under["mean_radiant_temperature"][NIGHT]
    assert abs(grass["mean_radiant_temperature"][NIGHT] - air) < 15
    assert under["strong_heat_stress"][0] < asphalt["strong_heat_stress"][0]


def test_trees_keep_their_leaves_in_winter(tmp_path):
    _, _, maps = calculate(tmp_path, tree(0, 0, through=0.05), date="2025-01-10")
    assert np.nanmax(maps["shade"][NOON]) == pytest.approx(95, abs=1)


def test_open_ground_gets_the_sunlight_of_the_weather_file(tmp_path):
    result, files, maps = calculate(tmp_path)
    given_w = [h["global_w_m2"] for h in outdoor.climate(outdoor.Study.load(tmp_path / "in"))]
    centre = at(files, maps, "global_radiation", 0.5, 0.5)
    assert max(given_w) > 700
    assert centre[8:16] == pytest.approx(given_w[8:16], rel=0.03)


def test_the_ground_is_as_bright_as_its_material(tmp_path):
    """Brighter ground reflects more sunlight onto people."""

    def noon(absorbs):
        folder = given(tmp_path, area("paving", PLOT[0][:-1], SURFACES["Paving stone"]))
        data = json.loads((folder / "input.json").read_text())
        data["materials"][SURFACES["Paving stone"]]["solar_absorptance"] = absorbs
        (folder / "input.json").write_text(json.dumps(data))
        result = outdoor.run(folder, tmp_path / "out", lambda share: None)
        return result["summary"]["hours"][NOON]["mean_radiant_temperature_mean_c"]

    assert noon(0.4) - noon(0.8) > 3


@pytest.mark.parametrize("cell", [0.5, 1.0])
def test_shadows_match_exact_geometry(tmp_path, cell):
    """Against our own shadows, which need no grid. Cells at the edge of a shadow may differ."""
    things = [tree(12, -10, through=0.0), block(-12, -8, 6, 4, 3, 2.8, "canopy"), wall([[-18, 12], [-4, 12]])]
    buildings = [cube(size=8, height=5, at=(2, 4), turned=20)]
    _, files, maps = calculate(tmp_path, *things, buildings=buildings, cell_m=cell)
    study = outdoor.Study.load(tmp_path / "in")
    prisms, crowns = obstacles(study.scene, study.thickness)
    ground = files["shade"]["surfaces"][0]
    i, j = np.meshgrid(np.arange(ground["nu"]) + 0.5, np.arange(ground["nv"]) + 0.5)
    points = np.column_stack(
        [ground["origin"][0] + i.ravel() * cell, ground["origin"][1] + j.ravel() * cell, 0 * i.ravel()]
    )
    rows, _ = outdoor.hours_of(study)
    middles = np.array(study.weather.middles())[rows]
    compared = 0
    for hour, when in enumerate(middles):
        sun = sun_positions(pd.DatetimeIndex([when]), LATITUDE, LONGITUDE).iloc[0]
        if sun.altitude < 15:
            continue
        towards = np.array(direction(sun.azimuth, sun.altitude))
        exact = 1 - arriving(points, towards, prisms, crowns).reshape(ground["nv"], ground["nu"])
        shown = maps["shade"][hour] / 100
        open_ground = ~np.isnan(shown)
        wrong = abs(shown - exact)[open_ground] > 0.5
        assert wrong.mean() < 0.05 * cell / 0.5, (hour, sun.altitude, wrong.mean())
        assert shown[open_ground].mean() == pytest.approx(exact[open_ground].mean(), abs=0.03 * cell / 0.5)
        compared += 1
    assert compared >= 9


def test_the_files_say_what_they_hold(tmp_path):
    result, files, maps = calculate(tmp_path, buildings=[cube()])
    assert result["engine"] == "SOLWEIG" and result["engine_version"] == "0.1.0b106"
    assert {n: (f["unit"], f["period"], len(f["frames"])) for n, f in files.items()} == {
        "utci": ("°C", "hour", 24), "mean_radiant_temperature": ("°C", "hour", 24),
        "shade": ("%", "hour", 24),
        "global_radiation": ("W/m²", "hour", 24), "strong_heat_stress": ("h", "day", 1),
    }  # fmt: skip
    # The file's clock is UTC+5, the clock on the wall UTC+5:30.
    assert (files["utci"]["frames"][0], files["utci"]["frames"][-1]) == (
        "2025-06-10T00:30",
        "2025-06-10T23:30",
    )
    assert files["strong_heat_stress"]["frames"] == ["2025-06-10"]
    assert np.isnan(at(files, maps, "utci", 0.5, 0.5)).all()  # indoors
    assert np.isnan(maps["shade"][NIGHT]).all() and not np.isnan(maps["utci"][NIGHT]).all()
    summary = result["summary"]
    assert (
        summary["cover"]["built"] == pytest.approx(100 * 10.4**2 / 1600, abs=1.5)
        and summary["cover"]["soil"] > 90
    )
    hours = list(csv.DictReader((tmp_path / "out" / "hourly.csv").open()))
    assert len(hours) == 24 and float(hours[NOON]["utci_mean_c"]) == summary["hours"][NOON]["utci_mean_c"]
    assert summary["hottest"]["utci_mean_c"] == max(h["utci_mean_c"] for h in summary["hours"])
    places = list(csv.DictReader((tmp_path / "out" / "places.csv").open()))
    assert len(places) == summary["points"] == int((~np.isnan(maps["utci"][0])).sum())
    assert set(result["outputs"]) == {p.name for p in (tmp_path / "out").iterdir()}
    stressed = (maps["utci"] >= 32).sum(axis=0)[~np.isnan(maps["utci"][0])]
    assert stressed.tolist() == maps["strong_heat_stress"][0][~np.isnan(maps["utci"][0])].tolist()


def test_utci_is_left_blank_where_it_is_not_defined(tmp_path):
    result, _, maps = calculate(tmp_path, climate=summer(air=52, humidity=5))
    assert np.isnan(maps["utci"]).all() and not np.isnan(maps["mean_radiant_temperature"]).all()
    assert any("UTCI" in w and "blank" in w for w in result["warnings"])
    assert result["summary"]["hours"][NOON]["utci_mean_c"] is None
    # 48 °C and 60% is more moisture in the air than the formula was made for.
    assert not outdoor.within_utci(np.array([48.0]), np.array([60.0]), np.full((1, 1, 1), 60.0)).any()
    for radiant in (95.0, -15.0):  # more than 70 °C above the air, or 30 °C below it
        assert not outdoor.within_utci(np.array([20.0]), np.array([40.0]), np.full((1, 1, 1), radiant)).any()
    assert outdoor.within_utci(np.array([42.0]), np.array([40.0]), np.full((1, 1, 1), 65.0)).all()


def test_a_failure_says_what_happened(monkeypatch, tmp_path):
    folder = given(tmp_path)
    site, hours = outdoor.describe(outdoor.Study.load(folder)), []
    asked = {"cell_m": 1, "latitude": 25, "longitude": 85, "zone_h": 5, "light_through": 0, "hours": hours}
    grids = {"dsm": site.solid}
    with pytest.raises(outdoor.SolweigFailed, match="canopy"):
        outdoor.solve(grids, asked, lambda share: None)


@pytest.mark.parametrize(
    ("results", "problem"),
    [("np.zeros((3, 5, 5))", "size of the site"), ("np.full((24, 240, 240), np.nan)", "not numbers")],
)
def test_results_that_cannot_be_right_are_refused(monkeypatch, tmp_path, results, problem):
    (tmp_path / ".venv").symlink_to(outdoor.HOME / ".venv")
    names = ("tmrt", "utci", "shadow", "kdown")
    (tmp_path / "run.py").write_text(
        f"import numpy as np\nnp.savez('results.npz', **dict.fromkeys({names}, {results}))\n"
        "print('version 1')"
    )
    monkeypatch.setattr(outdoor, "HOME", tmp_path)
    with pytest.raises(outdoor.SolweigFailed, match=problem):
        outdoor.run(given(tmp_path), tmp_path / "out", lambda share: None)


def test_hours_are_named_by_the_clock_on_the_wall_in_summer_too(tmp_path):
    study = outdoor.Study.load(given(tmp_path, zone="Europe/Paris"))
    _, first = outdoor.hours_of(study)
    assert outdoor._clock(study, first).total_seconds() == 2 * 3600


def test_the_site_can_go_to_envi_met(tmp_path):
    """Read back as ENVI-met lays it out: the first row is the north, and cells count from the south-west."""
    lawn = area("lawn", [[-20, 0], [0, 0], [0, 20], [-20, 20]], SURFACES["Grass"])
    canopy = block(13, -13, 6, 6, 3, 2.8, "canopy")
    folder = given(tmp_path, lawn, canopy, tree(-15, 15), buildings=[cube(height=6)], zone="A&B")
    study = outdoor.Study.load(folder)
    made = ElementTree.fromstring(envimet.area_file(study, outdoor.describe(study)))  # noqa: S314 -- our own

    def grid(tag):
        found = made.find(f".//{tag}")
        cells = np.array([row.split(",") for row in found.text.strip("\n").split("\n")])
        assert cells.shape == (int(found.get("dataJ")), int(found.get("dataI")))
        return cells[::-1]

    assert [made.findtext(f".//grids-{a}") for a in "IJ"] == ["64", "64"]  # 40 m and twice 6 m on each side
    south_west = -32
    at = lambda cells, x, y: cells[y - south_west, x - south_west]  # noqa: E731
    top, bottom, soil = grid("zTop"), grid("zBottom"), grid("ID_soilprofile")
    assert (at(top, 0, 0), at(bottom, 0, 0)) == ("6", "0")
    assert (at(top, 13, -13), at(bottom, 13, -13)) == ("3", "2.8")
    assert at(top, -15, 15) == "0" and at(grid("buildingNr"), 0, 0) not in (
        "0",
        at(grid("buildingNr"), 13, -13),
    )
    assert (at(grid("ID_plants1D"), -10, 10), at(grid("ID_plants1D"), 10, 10)) == ("0200XX", "")
    assert (at(soil, -10, 10), at(soil, 10, 10)) == ("0200LO", "0200LO")
    assert "8 m high, crown 6 m, at cell 18, 48" in made.findtext(".//modelDescription")
    assert made.findtext(".//locationTimeZone_Name") == "UTC+5"


# Measurements


def field(name):
    return np.asarray(Image.open(FIELD / name), dtype=np.float32)[::-1]


@pytest.mark.skipif(not FIELD.exists(), reason="run infrastructure/solweig-field.sh")
def test_mean_radiant_temperature_against_measurements_in_gothenburg():
    """Gustav Adolfs torg, an open square, on three days in 2005 and 2006 (Lindberg and others, 2008)."""
    ground = Image.open(FIELD / "DSM_GA.tif").tag_v2
    west, north, cell = ground[33922][3], ground[33922][4], ground[33550][0]
    x, y = json.loads((FIELD / "poi.geojson").read_text())["geometry"]["coordinates"]
    kind = field("LC_GA.tif").astype(np.uint8)
    row, column = kind.shape[0] - 1 - int((north - y) / cell), int((x - west) / cell)
    albedo = {0: 0.2, 1: 0.18, 2: 0.18, 5: 0.16, 6: 0.25, 7: 0.05}
    emits = {0: 0.95, 1: 0.95, 2: 0.95, 5: 0.94, 6: 0.94, 7: 0.98}
    crowns = np.nan_to_num(field("CDSM_GA.tif"))
    grids = {
        "dsm": field("DSM_GA.tif"), "dem": field("DEM_GA.tif"), "canopy": crowns, "trunks": crowns / 4,
        "land_cover": kind,
        "albedo": np.vectorize(albedo.get, otypes=[np.float32])(kind),
        "emissivity": np.vectorize(emits.get, otypes=[np.float32])(kind),
    }  # fmt: skip
    measured = list(csv.DictReader((FIELD / "measurements_ga.csv").open()))
    pairs = []
    for file in sorted(FIELD.glob("MetFile_*.txt")):
        day, hours = file.stem[-8:], []
        for line in file.read_text().splitlines()[1:]:
            w = [float(n) for n in line.split()]
            begins = datetime(int(w[0]), 1, 1) + timedelta(days=w[1] - 1, hours=w[2])
            hours.append({
                "ends": (begins + timedelta(hours=1)).isoformat(), "air_c": w[11], "humidity": w[10],
                "wind_m_s": 2, "pressure_hpa": 1013, "global_w_m2": w[14], "diffuse_w_m2": w[21],
                "direct_w_m2": w[22],
            })  # fmt: skip
        found, _ = outdoor.solve(
            grids,
            {"cell_m": cell, "latitude": 57.7, "longitude": 12.0, "zone_h": 1, "light_through": 0.03,
             "hours": hours},
            lambda share: None,
        )  # fmt: skip
        by_hour = {
            datetime.fromisoformat(h["ends"]).hour: v
            for h, v in zip(hours, found["tmrt"][:, row, column], strict=True)
        }
        pairs += [
            (by_hour[int(m["hour"])], float(m["Tmrt"])) for m in measured if m["day"] == day and m["Tmrt"]
        ]
    modelled, seen = np.array(pairs).T
    assert len(pairs) == 43
    off = modelled - seen
    # The numbers in docs/scientific-methodology/outdoor-heat.md
    assert np.sqrt((off**2).mean()) == pytest.approx(3.65, abs=0.05)
    assert off.mean() == pytest.approx(1.79, abs=0.05)
    assert np.corrcoef(modelled, seen)[0, 1] ** 2 == pytest.approx(0.969, abs=0.003)


def test_utci_matches_a_published_table():
    """From github.com/FedericoTartarini/validation-data-comfort-models: air, radiant, wind, humidity, UTCI"""
    table = [
        (25, 27, 1, 50, 25.2), (19, 24, 1, 50, 20.0), (19, 14, 1, 50, 16.8), (27, 22, 1, 50, 25.5),
        (27, 22, 10, 50, 20.0), (27, 22, 16, 50, 15.8), (30, 27, 1, 50, 29.6), (9, 9, 1, 50, 8.7),
        (25, 25, 1, 50, 24.6),
    ]  # fmt: skip
    code = (
        "import json, sys, numpy as np; from solweig.postprocess import compute_utci_grid as utci;"
        "print(json.dumps([float(utci(np.full((1, 1), r, np.float32), t, h, w)[0, 0])"
        " for t, r, w, h, _ in json.loads(sys.argv[1])]))"
    )
    python = str(outdoor.HOME / ".venv/bin/python")
    said = subprocess.run([python, "-c", code, json.dumps(table)], capture_output=True, text=True, check=True)
    assert json.loads(said.stdout.splitlines()[-1]) == pytest.approx([row[-1] for row in table], abs=0.1)
