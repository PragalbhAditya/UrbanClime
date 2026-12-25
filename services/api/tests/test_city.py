"""City heat: whether a study finds the temperatures, people and changes that were put into made-up images,
and whether everything it used can be traced."""

import csv
import json
import re
from types import SimpleNamespace

import httpx2 as httpx
import numpy as np
import pytest
import rasterio
from PIL import Image
from rasterio.warp import transform as project

from app import statistics
from tests.sky import BOX, KINDS, NORTH, SECRET, UTM, WEST, Sky, at, save
from worker.engines import city, landsat

TOWN, OLD, PARK, FIELD, RIVER = (0.42, 0.6), (0.08, 0.63), (0.8, 0.6), (0.75, 0.15), (0.5, 0.95)
SUBURB = (0.25, 0.15)
# GDAL remembers files for as long as a program runs. A study is a program of its own; these tests are not.
landsat.READING["CPL_VSIL_CURL_NON_CACHED"] = "/vsicurl/http://127.0.0.1"

RELATIVE, SURFACE = "relative_temperature_c", "surface_temperature_c"
RECENT = [("2024-04-06", 0), ("2024-04-22", 3), ("2024-05-08", 5), ("2026-04-12", 1), ("2026-04-28", 2)]
EARLIER = [("2014-04-11", -2), ("2014-05-13", 1), ("2016-04-16", -1), ("2016-05-02", 0), ("2016-05-18", 2)]


@pytest.fixture(scope="module")
def town(tmp_path_factory):
    sky = Sky(tmp_path_factory.mktemp("sky"))
    sky.map()
    for day, warmth in RECENT + EARLIER:
        sky.take(day, warmth, platform=8 if day < "2024" else 9)
    yield sky
    sky.server.shutdown()


@pytest.fixture
def sky(town):
    """The same town, for a test that changes something."""
    scenes = list(town.scenes)
    town.asked.clear()
    yield town
    town.scenes[:] = scenes
    town.down.clear()


def study(sky, folder, **changes):
    given, out = folder / "in", folder / "out"
    given.mkdir(parents=True, exist_ok=True)
    out.mkdir(exist_ok=True)
    asked = {
        "name": "Made-up town", "box": BOX, "months": [4, 5], "years": [2024, 2026],
        "earlier_years": [2014, 2016], "cell_m": 480, **changes,
    }  # fmt: skip
    data = {"format": 1, "parameters": asked, "time_zone": "Asia/Kolkata", "sources": sky.sources}
    (given / "input.json").write_text(json.dumps(data))
    assert city.validate(given) == []
    shares = []
    result = city.run(given, out, shares.append)
    assert shares == sorted(shares)
    return result, out


def refused(sky, folder, **changes):
    _, out = study(sky, folder, **changes)
    return " ".join(json.loads((out / "problems.json").read_text()))


def by_id(out):
    features = json.loads((out / "cells.geojson").read_text())["features"]
    return {f["properties"]["id"]: f["properties"] for f in features}


@pytest.fixture(scope="module")
def done(town, tmp_path_factory):
    return study(town, tmp_path_factory.mktemp("done"))


@pytest.fixture(scope="module")
def cells(done):
    """The cells, and a way to find the one at a place given as shares of the box."""
    collection = json.loads((done[1] / "cells.geojson").read_text())

    def find(place):
        lon, lat = at(*place)
        for feature in collection["features"]:
            ring = feature["geometry"]["coordinates"][0]
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            if min(xs) <= lon <= max(xs) and min(ys) <= lat <= max(ys):
                return feature["properties"]
        raise AssertionError(f"no cell at {place}")

    find.all = [f["properties"] for f in collection["features"]]
    return find


def value(path, band, place):
    lon, lat = at(*place)
    x, y = project(4326, UTM, [lon], [lat])
    with rasterio.open(path) as file:
        assert file.crs.to_epsg() == UTM
        number = file.descriptions.index(band) + 1
        return next(file.sample([(x[0], y[0])], indexes=number))[0]


# What it finds


def test_temperatures_are_the_ones_in_the_images(done):
    """The passes were 0 to 5 °C warmer than the town's own temperatures, and 2 °C in the middle."""
    raster = done[1] / "layers_30m.tif"
    for place, kind in ((OLD, "old quarter"), (PARK, "park"), (FIELD, "field")):
        assert value(raster, SURFACE, place) == pytest.approx(KINDS[kind][0] + 2, abs=1)
    difference = value(raster, RELATIVE, OLD) - value(raster, RELATIVE, PARK)
    assert difference == pytest.approx(45 - 37, abs=1.2)


def test_a_cell_is_the_mean_of_its_land(cells):
    assert cells(OLD)[RELATIVE] - cells(PARK)[RELATIVE] == pytest.approx(8, abs=0.15)
    assert cells(OLD)[SURFACE] == pytest.approx(47, abs=0.15)


def test_zero_is_the_typical_land_not_the_river(done):
    with rasterio.open(done[1] / "layers_30m.tif") as file:
        relative = file.read(file.descriptions.index(RELATIVE) + 1)
        water = file.read(file.descriptions.index("water_share") + 1) > 0.5
    assert water.any()
    assert np.nanmedian(relative[~water]) == pytest.approx(0, abs=0.01)
    assert done[0]["summary"]["typical_land_c"] == pytest.approx(42, abs=1.2)


def test_vegetation_and_building_indices(done, cells):
    raster = done[1] / "layers_30m.tif"
    for place, kind in ((OLD, "old quarter"), (PARK, "park"), (FIELD, "field")):
        assert value(raster, "ndvi", place) == pytest.approx(KINDS[kind][1], abs=0.01)
        assert value(raster, "ndbi", place) == pytest.approx(KINDS[kind][2], abs=0.01)
    assert cells(PARK)["ndvi"] == pytest.approx(0.7, abs=0.01)


def test_land_cover_is_given_in_shares(cells):
    assert cells(OLD)["built"] == 100 and cells(OLD)["trees"] == 0
    assert cells(PARK)["trees"] == 100
    assert cells(FIELD)["crops"] == 100
    for cell in cells.all:
        assert sum(cell[k] for k in ("trees", "grass", "crops", "built", "bare", "water")) == pytest.approx(
            100, abs=0.4
        )


def test_everyone_is_counted_once(sky, done, cells):
    """The people in all cells are the people on the map inside the study's outline."""
    dataset = json.loads((done[1] / "dataset.json").read_text())
    west, south, east, north = dataset["grid"]["bounds_m"]
    with rasterio.open(sky.folder / "people" / "people.tif") as file:
        people = np.nan_to_num(file.read(1))
        rows, columns = np.nonzero(people)
        lon, lat = file.xy(rows, columns)
    x, y = (np.array(v) for v in project(4326, UTM, lon, lat))
    inside = (x >= west) & (x < east) & (y >= south) & (y < north)
    expected = people[rows, columns][inside].sum()
    assert sum(c["people"] for c in cells.all) == pytest.approx(expected, rel=0.001)
    assert done[0]["summary"]["people"] == pytest.approx(expected, rel=0.001)
    assert cells(OLD)["people"] > cells(TOWN)["people"] > 0 == cells(FIELD)["people"]


def test_priority_counts_conditions_among_places_where_people_live(cells):
    first = cells(OLD)
    assert (first["hottest"], first["most_people"], first["least_green"]) == (True, True, True)
    assert first["priority"] == 3
    # Fields are hot too, but nobody lives there.
    assert cells(FIELD)["priority"] is None
    assert cells(PARK)["priority"] == 0


def test_a_handful_of_places_has_no_hottest_quarter():
    def marked(places):
        heat = np.arange(places, dtype=float)
        ones = np.full(places, 1000.0)
        cells = {RELATIVE: heat, "people": ones, "people_per_km2": ones, "ndvi": -heat}
        return city._priorities(cells)

    assert not marked(7)["hottest"].any() and np.isnan(marked(7)["priority"]).all()
    assert marked(8)["hottest"].sum() == 2


def test_a_cell_that_is_mostly_blank_has_no_mean():
    values = np.array([[1.0, 3, 5, np.nan], [np.nan, np.nan, 7, np.nan]])
    found = city.mean_where(values, np.ones((2, 4), bool), 2, 0.5)
    assert found.tolist() == [[2, 6]]
    values[0, 1] = np.nan
    assert np.isnan(city.mean_where(values, np.ones((2, 4), bool), 2, 0.5)[0, 0])


def test_water_has_no_land_temperature(cells):
    river = cells(RIVER)
    assert river["water"] == 100
    assert river[SURFACE] is None and river[RELATIVE] is None and river["priority"] is None


def test_temperature_by_land_cover(done):
    found = {row["cover"]: row for row in done[0]["summary"]["by_cover"]}
    assert found["trees"][RELATIVE] < found["crops"][RELATIVE] < found["built"][RELATIVE]
    assert "water" not in found


def test_only_pixels_of_one_kind_count_in_the_table_by_cover():
    """Trees at -5 °C, pixels that are part trees at 0 °C, and a river that has fallen dry."""
    trees, mixed, water = np.full((3, 3), 10), np.full((3, 3), 50), np.full((3, 3), 80)
    mixed[0] = 10
    cover = np.vstack([np.tile(kind, (1, 60)) for kind in (trees, mixed, water)])
    pattern = np.repeat([[-5.0], [0.0], [6.0]], 60, axis=1)
    found = city._by_cover(pattern, cover)
    assert [(row["cover"], row[RELATIVE]) for row in found] == [("trees", -5)]


def test_people_by_how_hot_their_surroundings_are(done):
    summary = done[0]["summary"]
    assert sum(row["people"] for row in summary["exposure"]) == pytest.approx(summary["people"], rel=0.001)
    assert summary["exposure"][-1]["people"] > 0


# Weather and clouds


def test_weather_that_warms_everything_cancels_out(sky, tmp_path, cells):
    """The same town in a period with other weather on every pass has the same pattern."""
    for scene in list(sky.scenes):
        if scene["properties"]["datetime"] > "2020":
            sky.scenes.remove(scene)
    for day, warmth in (("2024-04-07", 9), ("2024-04-23", -6), ("2024-05-09", 12), ("2026-04-13", 0)):
        sky.take(day, warmth)
    result, out = study(sky, tmp_path, earlier_years=None)
    again = by_id(out)
    old = cells(OLD)
    assert again[old["id"]][RELATIVE] == pytest.approx(old[RELATIVE], abs=0.2)


def test_clouds_do_not_cool_what_is_under_them(sky, tmp_path, cells):
    """One pass has a cloud over the hot town, which also takes the town out of that pass's typical land."""
    sky.take("2024-04-14", 1, clouds=[(0.0, 0.40, 0.5, 0.80)], platform=8)
    _, out = study(sky, tmp_path)
    again = by_id(out)
    old = cells(OLD)
    assert again[old["id"]][RELATIVE] == pytest.approx(old[RELATIVE], abs=0.2)
    assert again[old["id"]]["looks"] == 5
    assert again[cells(PARK)["id"]]["looks"] == 6


def test_a_pass_that_is_mostly_cloud_is_set_aside_and_named(sky, tmp_path):
    scene = sky.take("2024-04-14", 0, clouds=[(0, 0, 0.7, 1)], platform=8)
    _, out = study(sky, tmp_path)
    recent = json.loads((out / "dataset.json").read_text())["periods"][0]
    assert scene["id"] not in [s["id"] for p in recent["passes"] for s in p["scenes"]]
    aside = next(p for p in recent["set_aside"] if p["scenes"] == [scene["id"]])
    assert "clear" in aside["reason"]


def test_two_images_of_one_pass_are_joined(sky, tmp_path, cells):
    """The satellite's images are cut into rows. Here each covers half of the box."""
    sky.scenes[:] = [s for s in sky.scenes if s["properties"]["datetime"] < "2020"]
    for day, warmth in RECENT:
        sky.take(day, warmth, row=42, rows=slice(0, 125))
        sky.take(day, warmth, row=43, rows=slice(110, 240))
    _, out = study(sky, tmp_path)
    recent = json.loads((out / "dataset.json").read_text())["periods"][0]
    assert [len(p["scenes"]) for p in recent["passes"]] == [2] * 5
    again = by_id(out)
    for place in (OLD, FIELD):
        cell = cells(place)
        assert again[cell["id"]][RELATIVE] == pytest.approx(cell[RELATIVE], abs=0.1)


def test_only_the_track_that_sees_the_whole_area_is_used(sky, tmp_path):
    for day in ("2024-04-13", "2024-04-29", "2026-04-19", "2014-04-18", "2014-05-04", "2016-04-23"):
        sky.take(day, 20, path=140, rows=slice(0, 150), listed=0.1)
    _, out = study(sky, tmp_path)
    dataset = json.loads((out / "dataset.json").read_text())
    assert dataset["satellite_path"] == 141
    assert {p["path"] for period in dataset["periods"] for p in period["passes"]} == {141}


def test_a_part_no_track_shows_is_said_and_left_blank(sky, tmp_path, cells):
    sky.scenes[:] = []
    for day in ("2024-04-13", "2024-04-29", "2026-04-19"):
        sky.take(day, rows=slice(0, 150))
    result, out = study(sky, tmp_path, earlier_years=None)
    assert any("left blank" in w for w in result["warnings"])
    assert by_id(out)[cells(FIELD)["id"]][SURFACE] is None
    assert by_id(out)[cells(OLD)["id"]][SURFACE] == pytest.approx(45, abs=0.2)


def test_numbers_that_mean_nothing_are_not_temperatures(sky, tmp_path, cells):
    """Where the emissivity map has gaps, a clear pixel has a 0 in place of a temperature."""
    scene = sky.take("2024-04-14", 1, platform=8)
    band = sky.folder / "landsat" / scene["assets"]["lwir11"]["href"].split("/landsat/")[1]
    with rasterio.open(band, "r+") as file:
        pixels = file.read(1)
        pixels[:, :120] = 0
        file.write(pixels, 1)
    _, out = study(sky, tmp_path)
    assert by_id(out)[cells(OLD)["id"]]["looks"] == 5
    assert by_id(out)[cells(PARK)["id"]]["looks"] == 6


def test_a_place_seen_only_once_is_left_blank(sky, tmp_path, cells):
    sky.scenes[:] = []
    over_the_town = [(-1, 0.40, 0.5, 0.82)]
    for day, clouds in (("2024-04-06", []), ("2024-04-22", over_the_town), ("2026-04-12", over_the_town)):
        sky.take(day, clouds=clouds)
    _, out = study(sky, tmp_path, earlier_years=None)
    again = by_id(out)
    assert again[cells(OLD)["id"]][SURFACE] is None
    assert again[cells(PARK)["id"]][SURFACE] is not None


def test_images_on_an_other_grid_are_refused_not_shifted(sky, tmp_path):
    scene = sky.take("2024-04-14", platform=8)
    band = sky.folder / "landsat" / scene["assets"]["lwir11"]["href"].split("/landsat/")[1]
    with rasterio.open(band) as file:
        pixels = file.read(1)
    save(band, pixels, rasterio.transform.from_origin(WEST + 10, NORTH, 30, 30), UTM)
    assert "same grid" in refused(sky, tmp_path)


def test_one_clear_year_does_not_stand_for_the_others():
    seen = [("2024", 1), ("2024", 2), ("2024", 3), ("2025", 9), ("2026", 5), ("2026", 6)]
    order = landsat.in_turn(seen, lambda s: int(s[0]), lambda s: s[1])
    assert order == [("2024", 1), ("2025", 9), ("2026", 5), ("2024", 2), ("2026", 6), ("2024", 3)]


def test_a_service_that_stumbles_is_asked_again(monkeypatch):
    waited, tries = [], []
    monkeypatch.setattr(landsat.time, "sleep", waited.append)

    def attempt():
        tries.append(1)
        if len(tries) < 3:
            raise httpx.ConnectError("busy")
        return "found"

    assert landsat.patiently("A map", attempt) == "found"
    assert waited == sorted(waited) and waited[-1] > 0


def test_the_catalogue_is_asked_for_the_best_data_of_the_right_months(sky, tmp_path):
    sky.take("2024-04-10", 30, platform=7)
    sky.take("2024-04-11", 30, tier="T2")
    sky.take("2024-03-31", 30)
    sky.take("2025-07-01", 30)
    _, out = study(sky, tmp_path)
    recent = json.loads((out / "dataset.json").read_text())["periods"][0]
    seen = [p["time_utc"][:10] for p in recent["passes"]] + [p["time_utc"][:10] for p in recent["set_aside"]]
    assert sorted(seen) == [day for day, _ in RECENT]


def test_a_season_can_run_over_new_year():
    assert landsat.season(2024, [12, 2]) == ("2024-12-01T00:00:00Z", "2025-02-28T23:59:59Z")
    assert landsat.season(2023, [2, 2]) == ("2023-02-01T00:00:00Z", "2023-02-28T23:59:59Z")
    assert landsat.season(2024, [1, 12]) == ("2024-01-01T00:00:00Z", "2024-12-31T23:59:59Z")


# History


def test_history_marks_only_the_place_that_changed(cells, done):
    """Fields became a suburb, 2 °C warmer. The earlier passes were also 2 °C cooler everywhere."""
    suburb = cells(SUBURB)
    assert suburb["change_c"] - cells(FIELD)["change_c"] == pytest.approx(2, abs=0.2)
    assert suburb["change_clear"] is True
    assert suburb["ndvi_change"] == pytest.approx(-0.15, abs=0.01)
    marked = [c for c in cells.all if c["change_clear"]]
    assert 0 < len(marked) < len(cells.all) / 2
    for cell in (cells(OLD), cells(PARK), cells(FIELD), cells(RIVER)):
        assert not cell["change_clear"]
    history = done[0]["summary"]["history"]
    assert (history["warmer"], history["cooler"]) == (len(marked), 0)


def test_a_change_must_be_steady_and_large_enough():
    """Three places: 2 °C hotter on every pass, 2 °C on average but wildly up and down, and 0.5 °C."""
    before = np.array([[0.0, -5, 0], [0.1, 0, 0.1], [-0.1, 5, -0.1]]).reshape(3, 1, 3)
    grid = landsat.Grid(UTM, 0, 0, 1, 3, 1)
    flat = np.zeros((1, 3))
    old = SimpleNamespace(cells=before, pattern=flat, ndvi=flat, ndbi=flat, land=np.ones((1, 3), bool))
    new = SimpleNamespace(cells=before[::-1] + np.array([2, 2, 0.5]))
    cells = {"relative_temperature_c": flat, "ndvi": flat, "ndbi": flat}
    found = city._changes(grid, new, old, cells)
    assert found["change_c"][0] == pytest.approx([2, 2, 0.5])
    assert found["change_clear"][0].tolist() == [True, False, False]


def test_without_an_earlier_period_there_is_no_history(sky, tmp_path):
    result, out = study(sky, tmp_path, earlier_years=None)
    assert result["summary"]["history"] is None
    assert "change_c" not in json.loads((out / "cells.geojson").read_text())["features"][0]["properties"]
    assert len(sky.asked) == 3  # one question a year


def test_periods_from_different_parts_of_the_season_come_with_a_warning(sky, tmp_path):
    sky.scenes[:] = [s for s in sky.scenes if s["properties"]["datetime"] > "2020"]
    for day in ("2014-03-02", "2014-03-05", "2016-03-03"):
        sky.take(day)
    result, _ = study(sky, tmp_path, months=[3, 5])
    assert any("time of year" in w or "part of the season" in w for w in result["warnings"])


def test_welch_and_its_p_value():
    # Two-sided 5% points of Student's t, from any table
    for t, freedom in ((12.706, 1), (2.228, 10), (2.042, 30), (1.962, 1000)):
        assert statistics.p_value(np.array([t, -t]), freedom) == pytest.approx([0.05, 0.05], abs=2e-4)
    assert statistics.p_value(0.0, 5) == pytest.approx(1)
    old = np.array([[1.0], [2.0], [3.0], [np.nan]])
    new = np.array([[4.0], [6.0], [8.0], [6.0]])
    change, error, p = statistics.welch(old, new)
    assert change[0] == 4
    assert error[0] == pytest.approx((1 / 3 + (8 / 3) / 4) ** 0.5)
    # scipy.stats.ttest_ind(equal_var=False)
    assert p[0] == pytest.approx(0.010714, abs=1e-5)


def test_false_alarms_are_kept_rare_when_many_cells_are_compared():
    """Benjamini and Hochberg's own example: 15 tests, of which the first four stand at 5%."""
    p = [0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344, 0.0459, 0.3240, 0.4262, 0.5719,
         0.6528, 0.7590, 1.0]  # fmt: skip
    assert statistics.stands_out(np.array([*p, np.nan]), 0.05).tolist() == [True] * 4 + [False] * 12


# Traceability


def test_every_image_and_source_can_be_traced(sky, done):
    dataset = json.loads((done[1] / "dataset.json").read_text())
    used = {s["id"] for period in dataset["periods"] for p in period["passes"] for s in p["scenes"]}
    assert used == {s["id"] for s in sky.scenes}
    one = dataset["periods"][0]["passes"][0]
    assert one["time_utc"].endswith("Z") and one["time_local"].endswith("+05:30")
    assert one["scenes"][0]["files"].startswith(sky.sources["files"])
    assert 0.9 < one["clear_share"] <= 1 and one["uncertainty_k"] == pytest.approx(2.1)
    for source in dataset["sources"]:
        assert source["licence"] and source["credit"] and source["accessed"]
    assert {s["name"] for s in dataset["sources"]} == {
        "Landsat Collection 2 Level-2", "ESA WorldCover 2021", "High Resolution Settlement Layer",
    }  # fmt: skip
    for variable in dataset["variables"]:
        assert all(variable[k] for k in ("name", "meaning", "unit", "resolution", "source"))
    assert dataset["method"]["formulas"] and dataset["limits"]


def test_every_column_and_layer_is_described(done):
    out = done[1]
    dataset = json.loads((out / "dataset.json").read_text())
    described = {v["name"] for v in dataset["variables"]}
    with (out / "cells.csv").open() as file:
        rows = list(csv.DictReader(file))
    assert set(rows[0]) <= described
    with rasterio.open(out / "layers_30m.tif") as file:
        assert set(file.descriptions) <= described
    assert len(rows) == dataset["grid"]["across"] * dataset["grid"]["down"]


def test_the_key_to_the_images_never_leaves_the_engine(done, sky, tmp_path, capfd, monkeypatch):
    monkeypatch.setattr(landsat, "PATIENCE_S", (0,))
    for file in done[1].iterdir():
        assert SECRET.encode() not in file.read_bytes(), file.name
    sky.down.add("landsat")
    said = refused(sky, tmp_path)
    out, err = capfd.readouterr()
    assert SECRET not in said + out + err


def test_the_readme_says_what_the_numbers_are_not(done):
    text = (done[1] / "README.txt").read_text()
    for words in ("not air temperature", "USGS/NASA Landsat Program", "ESA WorldCover", "CIESIN", "10:18"):
        assert words in text, words


def test_results_carry_what_every_result_must(done):
    result, out = done
    assert result["validation"] == "unvalidated"
    assert result["engine"] and "GDAL" in result["engine_version"]
    assert any("air temperature" in a for a in result["assumptions"])
    assert set(result["outputs"]) <= {p.name for p in out.iterdir()}
    assert all(re.fullmatch(r"[\w-]+\.\w+", name) for name in result["outputs"])


# Pictures for the map


def test_a_picture_for_the_map_holds_the_same_values(done):
    out = done[1]
    view = json.loads((out / "dataset.json").read_text())["view"]
    west, south, east, north = view["bounds"]
    layer = next(x for x in view["layers"] if x["variable"] == SURFACE)
    picture = np.asarray(Image.open(out / layer["file"]).convert("RGB")).astype(int)
    assert picture.shape[:2] == (view["height"], view["width"])

    def up(lat):
        return np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))

    for place in (OLD, PARK, FIELD):
        lon, lat = at(*place)
        column = int((lon - west) / (east - west) * view["width"])
        row = int((up(north) - up(lat)) / (up(north) - up(south)) * view["height"])
        red, green, there = picture[row, column]
        assert there == 1
        shown = (red * 256 + green - 32768) / layer["scale"]
        around = value(out / "layers_30m.tif", SURFACE, place)
        assert shown == pytest.approx(around, abs=2.5)  # the next pixel at most: noise only
    assert Image.open(out / view["picture"]).size == (view["width"], view["height"])


# When something is missing


def test_too_few_clear_passes_is_said_not_covered_up(sky, tmp_path):
    said = refused(sky, tmp_path, years=[2024, 2024], months=[4, 4])
    assert "2 clear passes" in said and "more years or months" in said


@pytest.mark.parametrize(
    ("service", "name"),
    [("catalogue", "Landsat"), ("token", "Landsat"), ("landsat", "Landsat"), ("cover", "WorldCover"),
     ("people", "population")],
)  # fmt: skip
def test_a_source_that_does_not_answer_is_named(sky, tmp_path, monkeypatch, service, name):
    monkeypatch.setattr(landsat, "PATIENCE_S", (0, 0))
    sky.down.add(service)
    assert name in refused(sky, tmp_path)


def test_images_are_only_read_from_the_address_that_was_set(sky, tmp_path):
    for scene in sky.scenes:
        scene["assets"]["qa_pixel"]["href"] = "http://127.0.0.1:1/elsewhere.TIF"
    try:
        assert "other address" in refused(sky, tmp_path)
    finally:
        for scene in sky.scenes:
            folder = scene["assets"]["red"]["href"].rsplit("/", 1)[0]
            scene["assets"]["qa_pixel"]["href"] = f"{folder}/qa_pixel.TIF"


def test_a_place_without_population_data_gets_no_priorities(sky, tmp_path):
    people = sky.folder / "people" / "people.tif"
    kept = people.read_bytes()
    try:
        with rasterio.open(people, "r+") as file:
            file.write(np.full(file.shape, np.nan), 1)
        result, out = study(sky, tmp_path)
    finally:
        people.write_bytes(kept)
    assert any("population" in w for w in result["warnings"])
    assert result["summary"]["people"] == 0 and result["summary"]["priority_cells"] == 0
    cells = json.loads((out / "cells.geojson").read_text())["features"]
    assert all(c["properties"]["priority"] is None for c in cells)


def test_open_sea_without_a_land_cover_tile_is_left_blank(sky, tmp_path):
    tile = next((sky.folder / "cover").iterdir())
    kept = tile.rename(tile.with_suffix(".away"))
    try:
        result, _ = study(sky, tmp_path)
    finally:
        kept.rename(tile)
    assert any("land cover" in w for w in result["warnings"])


def test_typical_land_is_found_with_gaps():
    """Three passes of the same ground, each 5 °C apart, with different halves hidden."""
    truth = np.tile(np.array([-4.0, 0.0, 0.0, 4.0]), (5, 1))
    stack = np.stack([truth + 30, truth + 35, truth + 40])
    stack[1, :, 2:] = np.nan
    stack[2, :, :2] = np.nan
    pattern, warmth = landsat.level(stack, np.ones(truth.shape, bool))
    assert pattern == pytest.approx(truth, abs=0.01)
    assert warmth == pytest.approx([30, 35, 40], abs=0.01)


def test_columns_are_named_like_a_street_map():
    assert [city.place(0, 0), city.place(11, 25), city.place(0, 26), city.place(4, 53)] == [
        "A1", "Z12", "AA1", "BB5",
    ]  # fmt: skip
