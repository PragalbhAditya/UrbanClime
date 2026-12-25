"""What a report says and draws, from input written by hand. The way there is in test_reports.py."""

import csv
import io
import itertools
import json
import math
import re
import subprocess
import sys
import time
import zipfile
from datetime import date

import numpy as np
import pytest
from pypdf import PdfReader
from shapely.geometry import Polygon, box

from app import library
from app.comparison import MEASURES
from app.scene import Scene
from worker.engines import drawing, report, report_words
from worker.engines.shade import floors

BRICK, CONCRETE = "Brick wall, 230 mm, plastered", "Concrete roof, 150 mm"
MAKE = {c.name: c for c in library.CONSTRUCTIONS}
WINDOW = str(library.DEFAULTS["window"])
numbers = itertools.count()


def new_id(kind):
    return f"{kind}-{next(numbers):06}"


def window(offset=1.0, width=2.0, height=1.5, sill=0.9, **more):
    return {
        "id": new_id("open"),
        "kind": "window",
        "offset_m": offset,
        "width_m": width,
        "height_m": height,
        "sill_m": sill,
        "construction_id": WINDOW,
        "frame": "wood",
        **more,
    }


def room(name, x=0.0, y=0.0, width=5.0, depth=4.0, **openings):
    """Openings by wall, going round from the south: S, E, N, W."""
    corners = [(x, y), (x + width, y), (x + width, y + depth), (x, y + depth)]
    return {
        "id": new_id("room"),
        "name": name,
        "use": "living",
        "walls": [
            {
                "id": new_id("wall"),
                "start": corner,
                "construction_id": str(MAKE[BRICK].id),
                "openings": openings.get(side, []),
            }
            for side, corner in zip("SENW", corners, strict=True)
        ],
        "floor_construction_id": str(library.DEFAULTS["floor"]),
        "roof_construction_id": str(MAKE[CONCRETE].id),
    }


def scene(*storeys, turned=0.0, objects=(), at=(0, 0)):
    building = {
        "id": "building-1",
        "name": "House",
        "position": list(at),
        "rotation_deg": turned,
        "base_m": 0.5,
        "storeys": [
            {"id": new_id("storey"), "name": f"Floor {n}", "level": n, "height_m": 3, "rooms": rooms}
            for n, rooms in enumerate(storeys)
        ],
    }
    return {
        "origin": {"latitude": 25.6, "longitude": 85.15},
        "buildings": [building] if storeys else [],
        "objects": list(objects),
    }


AMOUNTS = {
    "items": [{"key": "tree", "name": "Tree", "unit": "each", "amount": 2.0}],
    "floor_m2": 20.0,
    "footprint_m2": 20.0,
    "plot_m2": None,
    "coverage_percent": None,
    "floor_area_ratio": None,
    "green_m2": 0.0,
    "green_percent": None,
    "trees": 2,
}


def written(
    folder, *scenes, names=("Option A", "Option B", "Option C", "D", "E", "F"), measures=None, **changes
):
    """The input of a report on these designs. `measures` are values by key, one for each design."""
    count = len(scenes)
    known = {
        "studies": [
            {"study": s, "runs": [{"state": "none", "differs": []}] * count}
            for s in ("energy", "daylight", "outdoor", "solar")
        ],
        "measures": [
            {
                "key": m.key,
                "label": m.label,
                "unit": m.unit.replace("money", "INR"),
                "better": m.better,
                "values": list((measures or {}).get(m.key, [None] * count)),
            }
            for m in MEASURES
        ],
        "goals": ["electricity_kwh_m2", "hot_hours"],
        "settings": {"currency": "INR", "electricity_price": None, "prices": {}, "limits": {}},
        "designs": [
            {
                "name": names[n],
                "amounts": AMOUNTS,
                "cost": {"build": None, "missing": [], "upkeep": None},
                "limits": [],
                "beaten_by": None,
            }
            for n in range(count)
        ],
    }
    data = {
        "format": 1,
        "report": {
            "title": "A house",
            "prepared_for": "",
            "introduction": "",
            "made_at": "2026-12-25T20:00:00+00:00",
            "parts": ["site", "architecture", "climate", "comparison"][: 4 if count > 1 else 3],
            "made_by": "Asha",
            "organization": "Asha's workspace",
        },
        "project": {"name": "Patna", "type": "building_design", "description": ""},
        "time_zone": "Asia/Kolkata",
        "site": None,
        "designs": [
            {
                "id": str(n),
                "name": names[n],
                "revision": n + 1,
                "saved_at": "2026-12-24T19:00:00+00:00",
                "saved_by": "Asha",
                "scene": s,
            }
            for n, s in enumerate(scenes)
        ],
        "constructions": {str(c.id): c.model_dump(mode="json") for c in library.CONSTRUCTIONS},
        "materials": {str(m.id): m.model_dump(mode="json") for m in library.MATERIALS},
        "comparison": known,
        "runs": [],
        "files": {},
        "weather_years": [],
        **{k: v for k, v in changes.items() if k not in ("comparison", "report")},
    }
    data["comparison"] = {**known, **changes.get("comparison", {})}
    data["report"] |= changes.get("report", {})
    folder.mkdir(exist_ok=True)
    (folder / "input.json").write_text(json.dumps(data, default=str))
    return folder


def load(tmp_path, *scenes, **changes):
    return report.Given.load(written(tmp_path / "in", *scenes, **changes))


def make(tmp_path, *scenes, **changes):
    folder, out = written(tmp_path / "in", *scenes, **changes), tmp_path / "out"
    out.mkdir(exist_ok=True)
    assert report.validate(folder) == []
    result = report.run(folder, out, lambda share: None)
    pages = PdfReader(io.BytesIO((out / "report.pdf").read_bytes())).pages
    return result, " ".join(" ".join(p.extract_text() for p in pages).split()), out


HOUSE = scene([room("Living room", S=[window()])])


# What it says


def test_numbers_are_written_for_people():
    shown = [report.number(v) for v in (0, 0.123, 5.0, 5.04, 99.96, 1234.5, -3.2, None)]
    assert shown == ["0", "0.12", "5", "5.0", "100.0", "1,234", "−3.2", "–"]
    assert [report.amount(v, u) for v, u in ((12.5, "%"), (3, ""), (40.31, "°C"))] == [
        "12.5%",
        "3",
        "40.3 °C",
    ]
    assert report.day(date(2026, 2, 1)) == "1 February 2026"
    assert report.listed(["a"]) == "a" and report.listed(["a", "b", "c"]) == "a, b and c"
    assert [report.facing(d) for d in (0, 22, 23, 180, 359)] == [
        "north",
        "north",
        "north-east",
        "south",
        "north",
    ]


def test_the_findings_name_the_better_design(tmp_path):
    given = load(
        tmp_path,
        HOUSE,
        HOUSE,
        measures={
            "electricity_kwh_m2": [50, 40],
            "hot_hours": [100, 300],
            "enough_daylight": [60, 70],
            "build_cost": [1000, 1005],
        },
    )
    said = report.findings(given)
    assert said[0].startswith(
        "Option B needs the least electricity for its size: 40 kWh/m² a year, against 50"
    )
    assert said[1] == (
        "Rooms are too hot for the shortest time in Option A: 100 h a year, against 300 h a year in Option B."
    )
    assert said[2].startswith("Option B has enough daylight on the most floor: 70%, against 60%")
    # Half a percent isn't a difference.
    assert said[3].startswith("The designs cost practically the same to build")
    assert len(said) == 4  # nothing about what wasn't calculated


@pytest.mark.parametrize(
    ("heat", "power", "expected"),
    [
        (
            [1000, 800],
            [500, 450],
            "takes 200 kWh (20%) less heat out of Option B in a year, and saves 50 kWh of",
        ),
        (
            [800, 1000],
            [450, 500],
            "takes 200 kWh (25%) more heat out of Option B in a year, and costs 50 kWh of",
        ),
        (
            [1000, 800],
            [500, 550],
            "less heat out of Option B in a year, but in all it needs 50 kWh more electricity",
        ),
        ([1000, 800], [500, 501], "takes 200 kWh (20%) less heat out of Option B in a year."),
        ([1000, 1005], [500, 450], None),
        ([1000, None], [500, None], None),
        ([0, 100], [500, 600], None),  # no share of nothing
    ],
)
def test_how_much_cooling_is_saved(tmp_path, heat, power, expected):
    given = load(tmp_path, HOUSE, HOUSE, measures={"cooling_kwh": heat, "electricity_kwh": power})
    said = [s for s in report.findings(given) if s.startswith("Compared with Option A, cooling")]
    assert len(said) == (expected is not None)
    assert expected is None or expected in said[0]


def test_better_worse_and_the_same(tmp_path):
    given = load(
        tmp_path,
        HOUSE,
        HOUSE,
        measures={
            "hottest": [43.1, 40.3],
            "enough_daylight": [93.5, 87.8],
            "hot_hours": [200, 100],
            "strong_heat_h": [20.6, 20.7],
            "trees": [1, 4],
        },
    )
    keys = {m["key"]: m for m in given["comparison"]["measures"]}
    sides = report.weigh(given, 1)
    better, worse = " ".join(sides["better"]), " ".join(sides["worse"])
    # Percentages of a temperature or of a percentage would mean nothing.
    if "hottest" in keys:
        assert "40.3 °C instead of 43.1 °C (2.8 °C lower)" in better
    assert "100 h a year instead of 200 h a year (50% less)" in better
    assert "87.8% instead of 93.5% (5.7 percentage points less)" in worse
    assert sides["same"] == [keys["strong_heat_h"]["label"]]
    assert "Trees" not in better + worse  # more trees isn't better or worse in itself


@pytest.mark.parametrize(
    ("beaten", "expected"),
    [
        ([[], ["0"]], "Option A is at least as good as every other design on each"),
        ([[], []], "no design is best on everything"),
        ([None, None], "can't be ranked yet"),
        (
            [[], [], ["0"]],
            "Option A and Option B each do better on something. For each of the others, one of these is at "
            "least as good on every goal and better on some.",
        ),
    ],
)
def test_which_design_is_best(tmp_path, beaten, expected):
    given = load(tmp_path, *[HOUSE] * len(beaten))
    for design, by in zip(given["comparison"]["designs"], beaten, strict=True):
        design["beaten_by"] = by
    assert expected in report.verdict(given)
    assert report.verdict(load(tmp_path, HOUSE)) == ""


def test_what_is_missing_is_said(tmp_path):
    states = {
        "energy": ["older_version", "used"],
        "daylight": ["running", "none"],
        "outdoor": ["none", "none"],
        "solar": ["used", "other_conditions"],
    }
    studies = [
        {"study": k, "runs": [{"state": s, "differs": ["weather"]} for s in v]} for k, v in states.items()
    ]
    _, text, _ = make(tmp_path, HOUSE, HOUSE, comparison={"studies": studies})
    for expected in (
        "The project has no plot yet",
        "Heat in rooms was calculated for an older version of Option A, so it is left out.",
        "Daylight through a year for Option A had not finished when this report was made.",
        "Daylight through a year was not calculated for Option B.",
        "Heat outdoors was not calculated for Option A and Option B.",
        "Sun and shadows for Option B was calculated under other conditions than the rest, so it is shown",
        "Sun and shadows: Option B is not compared, because of its weather.",
        "No study was finished for these designs, so this report says nothing about how they perform.",
    ):
        assert expected in text, expected


def test_results_older_than_the_surroundings_are_marked(tmp_path):
    studies = [
        {"study": "energy", "again": True, "runs": [{"state": "used"}, {"state": "none"}]},
        {"study": "solar", "again": True, "runs": [{"state": "none"}, {"state": "none"}]},
        {"study": "outdoor", "again": False, "runs": [{"state": "used"}, {"state": "used"}]},
    ]
    _, text, _ = make(tmp_path, HOUSE, HOUSE, comparison={"studies": studies})
    old = (
        "was calculated before the plot or its surroundings last changed, so it doesn't include that change."
    )
    assert f"Heat in rooms {old}" in text
    assert text.count("before the plot or its surroundings last changed") == 1


def test_widths_nobody_recorded_are_declared(tmp_path):
    def feature(kind, width, *points, **more):
        shape = {"type": "LineString", "coordinates": points}
        return {
            "kind": kind,
            "name": None,
            "shape": shape,
            "width_m": width,
            "height_m": None,
            "elevation_m": None,
            "height_source": None,
            "resolution_m": None,
            "source": "OpenStreetMap",
            "origin": "openstreetmap",
            "acquired_at": "2026-12-24T10:00:00+00:00",
            "licence": "ODbL",
            **more,
        }

    plot = {"type": "Polygon", "coordinates": [[(-15, -15), (15, -15), (15, 15), (-15, 15), (-15, -15)]]}
    site = {
        "plot": plot,
        "origin": "drawn",
        "measurements": {"area_m2": 900, "perimeter_m": 120, "center": [85.1, 25.6]},
        "features": [
            feature("road", 9.0, (-60, 20), (60, 20), name="Station Road"),
            feature("footpath", None, (20, -60), (20, 60)),
        ],
    }
    _, text, _ = make(tmp_path, HOUSE, site=site)
    assert "Drawn where no width is recorded: footpaths at 1.5 m." in text
    assert "Surroundings: © OpenStreetMap contributors." in text
    assert "roads at" not in text  # the only road has a width of its own
    site["features"].append(feature("road", None, (-20, -60), (-20, 60)))
    _, text, _ = make(tmp_path, HOUSE, site=site)
    assert "Drawn where no width is recorded: roads at 4 m and footpaths at 1.5 m." in text


def test_the_time_is_that_of_the_project(tmp_path):
    """Half past one at night on the 26th in Patna is still the 25th in Greenwich."""
    _, text, _ = make(tmp_path, HOUSE)
    assert "26 December 2026" in text and "Version 1, saved on 25 December 2026 by Asha." in text
    assert "25 December 2026, by Asha" not in text


# What it draws and lists


def test_rooms_windows_and_doors_are_listed(tmp_path):
    """Turned by 90° anticlockwise, the wall that faced south faces east."""
    house = scene(
        [room("Living room", S=[window(), window(3.2, 1.0, 1.0)], N=[window(overhang_m=0.5)])], turned=90
    )
    given = load(tmp_path, house)
    (one,) = given.designs
    (facts,) = one.facts
    # Walls of 260 mm with plaster stand half on each side of the line, and the roof takes from the height.
    assert (facts["longer_m"], facts["shorter_m"]) == pytest.approx((4.74, 3.74))
    slab = given.thickness[str(MAKE[CONCRETE].id)]
    assert facts["volume_m3"] == pytest.approx(4.74 * 3.74 * (3 - slab))
    assert facts["window_m2"] == pytest.approx(3 + 1 + 3)
    assert sorted(report.facing(w.faces) for w in one.openings) == ["east", "east", "west"]
    _, text, _ = make(tmp_path, house)
    assert "Living room Floor 0 4.74 × 3.74 m 17.7 m²" in text
    assert "overhang 0.5 m west" in text
    assert "East 4.0 m², 57%" in text and "West 3.0 m², 43%" in text


def test_a_window_to_another_room_is_not_to_the_outside(tmp_path):
    house = scene([room("West", E=[window()]), room("East", x=5.0)])
    (one,) = load(tmp_path, house).designs
    assert [w.outside for w in one.openings] == [False]
    assert [r["window_m2"] for r in one.facts] == [0, 0]


def test_a_plan_is_drawn_once(tmp_path):
    """Two storeys alike in the same design, and the same again in the other."""
    storey = [room("Living room", S=[window()])]
    upper = [room("Living room", S=[window()])]
    _, text, _ = make(tmp_path, scene(storey, upper), scene(storey, [room("Hall")]))
    assert "Floor 1 has the same plan as Floor 0 in Option A." in text
    assert "Floor 0 has the same plan as Floor 0 in Option A." in text
    assert len(re.findall("m from floor to floor", text)) == 2


def faces(figure):
    """Every flat side that was drawn: its colour and its corners on the page."""
    found = []
    for part in figure.parts:
        if part.startswith("<path") and "Z" in part:
            points = [tuple(map(float, p.split())) for p in re.search('d="M(.*?)Z', part)[1].split("L")]
            found.append((re.search('fill="(.*?)"', part)[1], points))
    return found


@pytest.mark.parametrize("hole", [False, True])
def test_the_building_shows_the_sides_that_face_the_viewer(tmp_path, hole):
    """Seen from the south-east: the roof, the south side and the east side, down to the ground."""
    rooms = [room("Living room", 0, 0, 10, 10)]
    if hole:  # four rooms around a courtyard
        rooms = [room("S", 0, 0, 10, 3), room("N", 0, 7, 10, 3), room("W", 0, 3, 3, 4), room("E", 7, 3, 3, 4)]
    given = load(tmp_path, scene(rooms))
    seen = drawing.view(given.designs[0].scene, given.colours, given.thickness, 135, 300, 300)
    walls = [points for colour, points in faces(seen) if colour not in (drawing.DAY.roof, "none")]
    half = given.thickness[str(MAKE[BRICK].id)] / 2
    size = 10 + 2 * half
    diagonal = size * math.sqrt(2)
    # Both sides reach the ground at the corner nearest to the viewer, the lowest point of the drawing.
    lowest = max(y for points in walls for _, y in points)
    assert max(y for part in faces(seen) for _, y in part[1]) == pytest.approx(lowest)
    across = [x for points in walls for x, _ in points]
    scale = (max(across) - min(across)) / diagonal
    top = min(y for _, points in faces(seen) for _, y in points)
    tall = diagonal * math.sin(math.radians(35)) + 3.5 * math.cos(math.radians(35))
    assert lowest - top == pytest.approx(tall * scale, rel=0.02)
    area = sum(Polygon(p).area for p in walls)
    outer = 2 * size * math.cos(math.radians(45)) * 3.5 * math.cos(math.radians(35)) * scale**2
    assert area >= outer * 0.98 if hole else area == pytest.approx(outer, rel=0.02)


def test_a_map_has_north_at_the_top_and_leaves_gaps_open():
    grid = {"values": [[0, 5, 10, None]], "nu": 2, "nv": 2}
    from PIL import Image

    picture = Image.open(io.BytesIO(drawing.painted(grid, 0, drawing.SUN_RAMP, [0, 5, 10])))
    wide, high = picture.size
    corner = {
        (x, y): picture.getpixel((int(wide * (0.25 + 0.5 * x)), int(high * (0.25 + 0.5 * y))))
        for x in (0, 1)
        for y in (0, 1)
    }
    assert corner[0, 1] == (*drawing.SUN_RAMP[0], 255)  # the first cell: south-west, at the bottom left
    assert corner[1, 1] == (*drawing.SUN_RAMP[2], 255)
    assert corner[0, 0] == (*drawing.SUN_RAMP[-1], 255)
    assert corner[1, 0][3] == 0


def test_a_turned_grid_lands_where_it_belongs():
    turn = math.radians(30)
    grid = {
        "origin": [2, 1, 0],
        "u": [math.cos(turn), math.sin(turn), 0],
        "v": [-math.sin(turn), math.cos(turn), 0],
        "cell_u": 0.5,
        "cell_v": 0.5,
        "nu": 4,
        "nv": 2,
    }
    plan = drawing.Plan((0, 0, 10, 10), 200, 200)
    drawing._paste(plan, grid, b"")
    a, b, c, d, e, f = map(float, re.search(r"matrix\((.*?)\)", plan.parts[-1])[1].split())
    origin, u, v = (np.array(grid[k][:2]) for k in ("origin", "u", "v"))
    for (x, y), corner in {(0, 1): origin, (1, 1): origin + 2 * u, (0, 0): origin + v}.items():
        assert (a * x + c * y + e, b * x + d * y + f) == pytest.approx(plan.at(*corner), abs=0.01)


def test_scales_are_even_and_hold_everything():
    assert drawing.even_stops(42.6, 52.4) == [42.5, 45, 47.5, 50, 52.5]
    assert drawing.even_stops(0, 21) == [0, 6, 12, 18, 24]
    for low, high in ((0, 0.3), (3, 3), (-4, 17), (0, 1234)):
        stops = drawing.even_stops(low, high)
        assert stops[0] <= low and stops[-1] >= high
        assert np.ptp(np.diff(stops)) < 1e-6


def test_the_days_of_the_sun_are_those_of_the_place(tmp_path):
    """Patna on the longest day: up from about 5 to 18:40, and almost straight above at noon."""
    longest, equal, shortest = report.solar_days(load(tmp_path, HOUSE))
    assert (longest["date"], shortest["date"]) == (date(2026, 6, 21), date(2026, 12, 21))
    assert longest["rises"][:2] in ("04", "05") and longest["sets"][:2] == "18"
    assert longest["length_h"] == pytest.approx(13.7, abs=0.15)
    assert equal["length_h"] == pytest.approx(12.1, abs=0.15)
    assert shortest["highest"] == pytest.approx(90 - 25.6 - 23.44, abs=0.2)


def test_a_storey_below_ground_shows_only_what_is_above(tmp_path):
    house = scene([room("Room")])
    house["buildings"][0]["storeys"][0]["level"] = -1
    given = load(tmp_path, house)
    building = given.designs[0].scene.buildings[0]
    assert [low for _, low in floors(building)] == [-2.5]
    _, text, _ = make(tmp_path, house)
    assert "Floor 2.50 m below the ground" in text


# What must never go wrong


def test_the_same_input_gives_the_same_bytes_whenever_it_runs(tmp_path):
    outs = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        _, _, out = make(tmp_path / name, HOUSE, HOUSE)
        outs.append([(out / f).read_bytes() for f in ("report.pdf", "data.zip")])
        time.sleep(1.1)
    assert outs[0] == outs[1]


HOSTILE = [
    '#eval("1+1") $x$ *bold* _i_ @ref <label> \\ // /* `raw`',
    '"); #read("/etc/passwd")',
    "**not bold**",
    "<script>alert(1)</script> & </svg>",
    "पटना का घर",
    "W" * 120,
]


@pytest.mark.parametrize("name", HOSTILE)
def test_names_are_only_ever_text(tmp_path, name):
    house = scene([room(name, S=[window()])])
    house["buildings"][0]["name"] = name
    result, text, _ = make(
        tmp_path, house, HOUSE, names=(name, "Option B"), report={"title": name, "introduction": name}
    )
    assert result["summary"]["pages"] > 5
    if name.isascii() and len(name) < 100:
        assert name.replace(" ", "") in text.replace(" ", "").replace("\u200b", "")
    assert "root:" not in text


def test_long_words_can_break():
    name, checksum = "W" * 30, "0f" * 32
    assert report.breakable({"a": [name, 3], "svg": name}) == {
        "a": ["\u200b".join(["W" * 6] * 5), 3],
        "svg": name,
    }
    assert report.breakable(f"Input {checksum}") == f"Input {checksum}"
    hindi = "\u0915\u094d\u0937\u093f" * 10  # the same four signs, which belong together
    pieces = report.breakable(hindi).split("\u200b")
    assert len(pieces) > 3 and all(p.startswith("\u0915") for p in pieces) and "".join(pieces) == hindi


def test_names_on_a_plan_stand_in_the_middle_or_give_way_to_a_number(tmp_path):
    rooms = [room("Hall", 0, 0, 6, 4), room("A room with a rather long name", 6, 0, 1.5, 4)]
    (one,) = load(tmp_path, scene(rooms)).designs
    building = one.scene.buildings[0]
    plan = drawing.floor_plan(building, building.storeys[0], one.numbers, one.thickness, 300)
    words = {label["text"]: label for label in plan.labels}
    assert {"1  Hall", "2"} <= set(words) and "2  A room with a rather long name" not in words
    assert (words["1  Hall"]["x"], words["1  Hall"]["y"] + 4) == pytest.approx(plan.at(3, 2), abs=0.1)


def test_a_formula_in_a_name_stays_text_in_the_data(tmp_path):
    house = scene([room("=1+1", S=[window()])])
    _, _, out = make(tmp_path, house)
    data = zipfile.ZipFile(out / "data.zip")
    (row,) = csv.DictReader(io.StringIO(data.read("rooms.csv").decode()))
    assert row["name"] == "'=1+1"
    assert float(row["area_m2"]) == pytest.approx(4.74 * 3.74, abs=0.001)
    assert {"README.txt", "rooms.csv", "openings.csv", "constructions.csv", "materials.csv"} <= set(
        data.namelist()
    )
    assert "runs.csv" not in data.namelist()  # there were none


def test_a_design_without_buildings(tmp_path):
    _, text, _ = make(tmp_path, scene(), scene())
    assert "This design has no buildings yet." in text


def test_a_large_project_fits(tmp_path):
    """Six designs with a hundred rooms each. Long tables stop, and say where the rest is."""

    def tower(n):
        return scene(
            *[
                [room(f"Room {s}-{k}-{n}", x=k * 5.0, S=[window(width=1 + s / 10)]) for k in range(10)]
                for s in range(10)
            ]
        )

    started = time.monotonic()
    result, text, out = make(
        tmp_path, *[tower(n) for n in range(6)], names=tuple(f"Tower {n}" for n in range(6))
    )
    assert time.monotonic() - started < 60
    assert "Only the first 24 different plans are drawn." in text
    rooms = csv.DictReader(io.StringIO(zipfile.ZipFile(out / "data.zip").read("rooms.csv").decode()))
    assert len(list(rooms)) == 600
    assert result["summary"]["pages"] < 120


def test_long_tables_say_where_the_rest_is():
    shown = report.table(["1 A", ">0.5 B"], [["x", "1"]] * (report.MOST_ROWS + 2), "rooms.csv")
    assert len(shown["rows"]) == report.MOST_ROWS and shown["note"] == "2 more rows in rooms.csv."
    assert shown["columns"][1] == {"title": "B", "align": "right", "width": 0.5}
    assert report.table(["1 A"], []) is None


def test_every_study_and_choice_has_its_words():
    assert set(report_words.STUDIES) == {"solar", "daylight", "energy", "outdoor"}
    for words in report_words.STUDIES.values():
        assert words["checks"] and words["limits"] and words["uncertainty"].endswith(".")
    from app.models import PlotOrigin, ProjectType, Validation

    assert set(report_words.PROJECT) == set(ProjectType) and set(report_words.PLOT) == set(PlotOrigin)
    assert set(report_words.VALIDATION) == {v.value for v in Validation}


def test_it_runs_without_what_the_api_needs():
    """The worker gives it no database, no keys and no settings."""
    code = (
        "import worker.engines.report, sys; assert not {'app.config', 'app.db', 'boto3'} & set(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True, env={})


def test_solid_shapes_measure_what_is_clear():
    assert drawing.clear_size(box(0, 0, 3, 5)) == pytest.approx((5, 3))
    assert Scene.model_validate(HOUSE).buildings[0].name == "House"
