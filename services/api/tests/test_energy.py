"""Heat in rooms. EnergyPlus itself is well tested, so these check our half: the rooms, walls, glass, people
and clocks we give it, against heat balances worked out by hand and the results of ASHRAE Standard 140."""

import csv
import json
import math
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app import library
from worker.engines import energy, energyplus, exposure, shade
from worker.engines.solar import direction, sun_positions

LATITUDE, LONGITUDE = 25.6, 85.15
AIR = 1.2041 * 1006  # J/(m³K), for air at 20 °C and sea level
FILMS = library.R_INSIDE + library.R_OUTSIDE
MATERIALS = {m.name: m for m in library.MATERIALS}
MADE: dict[str, dict] = {}
BESTEST = Path(__file__).parent / "data/bestest/725650TYCST.epw"


def made(name, *layers, **fields):
    """A construction for a test, from (material, thickness) pairs."""
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, name))
    MADE[key] = {
        "id": key,
        "name": name,
        "kind": "opaque",
        "u_value": 1,
        "color": "#000000",
        "source": "",
        "layers": [{"material_id": str(MATERIALS[m].id), "thickness_m": t} for m, t in layers],
        **fields,
    }
    return key


FOAM = made("30 cm of foam", ("Expanded polystyrene", 0.3))
THIN = made("2 cm of foam", ("Expanded polystyrene", 0.02))
PLY = made("Plywood", ("Plywood", 0.02))
# A room warmed through its air alone has no warmer surface to radiate to its walls. Only the air warms them,
# by 1.31 x (difference)^(1/3) W/(m²K), which is about 1.5 here. That makes the films 0.7, not the usual 0.17.
U_FOAM = 1 / (0.3 / 0.035 + 1 / 1.5 + library.R_OUTSIDE)


def window(offset, width, sill, height, kind="window", what="window", **fields):
    return {
        "id": f"open-{uuid.uuid4().hex[:8]}",
        "kind": kind,
        "offset_m": offset,
        "width_m": width,
        "sill_m": sill,
        "height_m": height,
        "construction_id": str(library.DEFAULTS[what]),
        **fields,
    }


def room(name, corners, openings=None, wall=FOAM, floor=FOAM, roof=FOAM, **fields):
    """`openings` are listed by the number of their wall."""
    walls = [
        {
            "id": f"wall-{name:0>4}-{n}",
            "start": list(c),
            "construction_id": wall,
            "openings": (openings or {}).get(n, []),
        }
        for n, c in enumerate(corners)
    ]
    return {
        "id": f"room-{name:0>4}",
        "name": name,
        "walls": walls,
        "floor_construction_id": floor,
        "roof_construction_id": roof,
        "air_changes_per_hour": 0,
        **fields,
    }


def rectangle(x, y, width, depth):
    return [(x, y), (x + width, y), (x + width, y + depth), (x, y + depth)]


def building(*storeys, base=3.0, turned=0.0, height=3.0, lowest=0, at=(0, 0), key="0001"):
    """Three metres up unless told otherwise, so that every side meets the air."""
    made_of = [
        {
            "id": f"storey-{key}-{n}",
            "name": f"Floor {n}",
            "level": lowest + n,
            "height_m": height,
            "rooms": list(rooms),
        }
        for n, rooms in enumerate(storeys)
    ]
    return {
        "id": f"building-{key}",
        "name": "House",
        "position": list(at),
        "rotation_deg": turned,
        "base_m": base,
        "storeys": made_of,
    }


def weather(
    air=10.0,
    direct=0.0,
    diffuse=0.0,
    humidity=50,
    sky=None,
    zone=5,
    latitude=LATITUDE,
    longitude=LONGITUDE,
    total=0,
):
    """A year of made-up weather. Each value is a number, or a function of the hour. The sky is as warm as the
    air unless told otherwise."""

    def at(value, n):
        return value(n) if callable(value) else value

    lines = [
        f"LOCATION,Test,-,-,Test,-,{latitude},{longitude},{zone},50",
        *["X"] * 6,
        "DATA PERIODS,1,1,Data,Wednesday,1/1,12/31",
    ]
    for n in range(8760):
        when, t = datetime(2025, 1, 1) + timedelta(hours=n), at(air, n)
        warm = 5.670374e-8 * (t + 273.15) ** 4 if sky is None else sky
        dew = t - (100 - at(humidity, n)) / 5
        lines.append(
            ",".join(
                map(
                    str,
                    (
                        2025,
                        when.month,
                        when.day,
                        when.hour + 1,
                        0,
                        "?",
                        t,
                        round(dew, 2),
                        at(humidity, n),
                        101325,
                        9999,
                        9999,
                        round(warm, 2),
                        at(total, n),
                        at(direct, n),
                        at(diffuse, n),
                        999999,
                        999999,
                        999999,
                        9999,
                        90,
                        3.0,
                        5,
                        5,
                        9999,
                        99999,
                        9,
                        999999999,
                        999,
                        0.999,
                        999,
                        99,
                        999,
                        0,
                        1,
                    ),
                )
            )
        )
    return "\n".join(lines) + "\n"


HOURS = {use: h.model_dump() for use, h in library.HOURS.items()}
ALWAYS = {"people": [0, 24], "lights": [0, 24], "every_day": True}


def given(tmp_path, *buildings, climate=None, objects=(), neighbours=(), **asked):
    folder = tmp_path / "in"
    folder.mkdir(exist_ok=True)
    (tmp_path / "out").mkdir(exist_ok=True)
    known = {str(c.id): c.model_dump(mode="json") for c in library.CONSTRUCTIONS} | MADE
    scene = {
        "origin": {"latitude": LATITUDE, "longitude": LONGITUDE},
        "buildings": list(buildings),
        "objects": list(objects),
    }
    asked = {
        "hours": {use: ALWAYS for use in HOURS},
        "closed": "never",
        "hvac_hours": "in_use",
        "cooling_cop": 3.0,
        "heating_cop": 1.0,
        "windows_ach": None,
        "too_hot_c": 30,
        "terrain": "suburbs",
        "ground_reflectance": 0,
        **asked,
    }
    (folder / "input.json").write_text(
        json.dumps(
            {
                "scene": scene,
                "constructions": known,
                "plot": None,
                "neighbours": list(neighbours),
                "materials": {str(m.id): m.model_dump(mode="json") for m in library.MATERIALS},
                "time_zone": "Asia/Kolkata",
                "weather": {"name": "Test year"},
                "parameters": asked,
            },
            default=str,
        )
    )
    (folder / "weather.epw").write_text(climate or weather())
    return folder


def calculate(tmp_path, *args, **kwargs):
    """The result, and every hourly value as {variable: {room: 8,760 numbers}}."""
    folder = given(tmp_path, *args, **kwargs)
    assert energy.validate(folder) == []
    result = energy.run(folder, tmp_path / "out", lambda share: None)
    hourly = {}
    for m in result["summary"]["maps"]:
        file = json.loads((tmp_path / "out" / m["file"]).read_text())
        hourly[m["variable"]] = {r["name"]: np.array(r["values"], float) for r in file["rooms"]}
    return result, hourly


def settled(values):
    """The average of the last week, long after the start of the year has been forgotten."""
    return float(values[-168:].mean())


def model_of(tmp_path, *args, **kwargs):
    study = energy.Study.load(given(tmp_path, *args, **kwargs))
    return energyplus.describe(study.data, study.scene, study.thickness, study.weather)[0]


# What comes out


def test_a_thermal_zone_returns_hourly_outputs(tmp_path):
    """The acceptance criterion of Phase 7."""
    house = building(
        [
            room(
                "Study",
                rectangle(0, 0, 4, 5),
                {0: [window(1, 2, 0.9, 1.2)]},
                wall=THIN,
                use="study",
                people=1,
                lighting_w_m2=5,
                equipment_w_m2=5,
                air_changes_per_hour=0.5,
                hvac={"heating_setpoint_c": 20, "cooling_setpoint_c": 26},
            )
        ]
    )
    daily = weather(
        air=lambda n: 25 + 15 * math.sin(2 * math.pi * (n % 24 - 9) / 24),
        direct=lambda n: 500 * (8 <= n % 24 < 16),
    )
    result, hourly = calculate(tmp_path, house, climate=daily)
    assert set(hourly) == {
        "operative_temperature",
        "zone_air_temperature",
        "zone_radiant_temperature",
        "relative_humidity",
        "cooling_load",
        "heating_load",
        "solar_gain",
        "internal_gain",
    }
    for variable, rooms in hourly.items():
        assert rooms["Study"].shape == (8760,), variable
        assert np.isfinite(rooms["Study"]).all(), variable
        assert rooms["Study"].std() > 0 or variable == "internal_gain", variable
    assert result["engine"] == "EnergyPlus"
    assert result["engine_version"] == "26.2.0 (our model 1.1)"
    file = json.loads((tmp_path / "out/operative_temperature.json").read_text())
    assert file["unit"] == "°C"
    assert file["period"] == "hour"
    # The file's clock is UTC+5 and the site's is UTC+5:30, so its first hour starts at half past midnight.
    assert file["start"] == "2025-01-01T00:30:00+05:30"
    assert file["outdoors"][:2] == pytest.approx([25 + 15 * math.sin(2 * math.pi * -9 / 24)] * 2, abs=4)


def test_every_hour_of_every_room_is_in_the_table(tmp_path):
    house = building([room("=SUM(A1)", rectangle(0, 0, 4, 5)) | {"id": "room-0001"}])
    house["storeys"][0]["rooms"][0]["walls"] = [
        w | {"id": f"wall-000{n}"} for n, w in enumerate(house["storeys"][0]["rooms"][0]["walls"])
    ]
    calculate(tmp_path, house)
    rows = list(csv.reader((tmp_path / "out/hourly.csv").open()))
    assert len(rows) == 8761
    assert rows[0][0] == "starts_at"
    assert rows[1][0] == "2025-01-01T00:30+05:30"
    assert any(cell.startswith("'=SUM(A1)") for cell in rows[0])
    assert not any(cell.startswith("=") for cell in rows[0])


def test_the_model_names_no_customer(tmp_path):
    house = building([room("Secret", rectangle(0, 0, 4, 5))])
    assert "Secret" not in json.dumps(model_of(tmp_path, house))
    assert "House" not in json.dumps(model_of(tmp_path, house))


# Heat balances worked out by hand


def test_heating_matches_the_heat_lost_through_walls_and_air(tmp_path):
    warm = room("Warm", rectangle(0, 0, 4, 5), air_changes_per_hour=1, hvac={"heating_setpoint_c": 20})
    result, hourly = calculate(tmp_path, building([warm]), climate=weather(air=0))
    surfaces = 2 * 4 * 5 + 2 * (4 + 5) * 3
    volume = (4 - 0.3) * (5 - 0.3) * (3 - 0.3)
    cold_air = 101325 / (287.05 * 273.15) * 1006  # the air that comes in is counted as outdoor air
    expected = 20 * (U_FOAM * surfaces + cold_air * volume / 3600)
    assert settled(hourly["heating_load"]["Warm"]) == pytest.approx(expected, rel=0.01)
    assert settled(hourly["zone_air_temperature"]["Warm"]) == pytest.approx(20, abs=0.05)
    assert hourly["cooling_load"]["Warm"].max() == 0
    about = result["summary"]["rooms"][0]
    assert about["heating_kwh"] == pytest.approx(expected * 8.76, rel=0.02)
    assert about["volume_m3"] == pytest.approx(volume, abs=0.05)


def test_people_lights_and_equipment_warm_a_room(tmp_path):
    """Without heating, a room warms until it loses what is given off inside it."""
    busy = room("Busy", rectangle(0, 0, 4, 5), use="office", people=1, lighting_w_m2=3, equipment_w_m2=2)
    _, hourly = calculate(tmp_path, building([busy]), climate=weather(air=10))
    inside = settled(hourly["zone_air_temperature"]["Busy"])
    electric = 5 * 3.7 * 4.7
    loses = U_FOAM * (2 * 4 * 5 + 2 * (4 + 5) * 3)
    # An office worker gives off 117 W.
    assert settled(hourly["internal_gain"]["Busy"]) == pytest.approx(electric + 117, abs=1)
    assert electric + 55 < loses * (inside - 10) < electric + 85  # the rest is water in their breath


@pytest.mark.parametrize("above", [False, True])
def test_heat_passes_between_rooms(tmp_path, above):
    """A room beside or above a heated one settles between its warmth and the cold outside."""
    heated = {"hvac": {"heating_setpoint_c": 20}}
    if above:
        cold = room("Cold", rectangle(0, 0, 4, 5), floor=PLY)
        house = building([room("Warm", rectangle(0, 0, 4, 5), **heated)], [cold])
        shared, outside = 20, 20 + 2 * 9 * 3
    else:
        warm = room("Warm", rectangle(0, 0, 4, 5), **heated)
        warm["walls"][1]["construction_id"] = PLY
        house = building([warm, room("Cold", rectangle(4, 0, 4, 5), wall=FOAM)])
        shared, outside = 15, 2 * 20 + (4 + 4 + 5) * 3
    _, hourly = calculate(tmp_path, house, climate=weather(air=0))
    cold = settled(hourly["zone_air_temperature"]["Cold"])
    # From the balance itself, how well does the shared surface pass heat? Its films depend on the direction.
    passes = U_FOAM * outside * cold / (shared * (20 - cold))
    films = 1 / passes - 0.02 / 0.174
    assert 0.2 < films < 0.5


def test_a_shared_wall_uses_the_layers_in_the_right_order(tmp_path):
    lopsided = made("Foam then brick", ("Expanded polystyrene", 0.05), ("Burnt clay brick", 0.2))
    one = room("One", rectangle(0, 0, 4, 5))
    one["walls"][1]["construction_id"] = lopsided
    model = model_of(tmp_path, building([one, room("Two", rectangle(4, 0, 4, 5))]))
    walls = model["BuildingSurface:Detailed"]
    pair = [(name, s) for name, s in walls.items() if s["outside_boundary_condition"] == "Surface"]
    assert len(pair) == 2
    layers = [list(model["Construction"][s["construction_name"]].values()) for _, s in pair]
    assert layers[0] == layers[1][::-1]
    # As its owner listed it, from outside to inside, the inner face of room One is brick.
    mine = next(s for _, s in pair if s["zone_name"] == "ZONE0")
    inner = list(model["Construction"][mine["construction_name"]].values())[-1]
    assert model["Material"][inner]["conductivity"] == pytest.approx(0.98)


# Every surface in its place


def tangle():
    """Rooms that test the geometry: an L, a room round a courtyard, storeys that overlap in part."""
    ell = room("Ell", [(0, 0), (6, 0), (6, 3), (3, 3), (3, 7), (0, 7)], {0: [window(1, 2, 0.9, 1.2)]})
    nook = room("Nook", rectangle(3, 3, 3, 4), {1: [window(1, 1, 0, 2.1, "door", "door")]})
    ring = [
        room(f"Ring{n}", c)
        for n, c in enumerate(
            [rectangle(6, 0, 6, 2), rectangle(10, 2, 2, 3), rectangle(6, 5, 6, 2), rectangle(6, 2, 2, 3)]
        )
    ]
    upper = room("Upper", rectangle(-1, 1, 14, 5), {2: [window(3, 4, 1, 1)]})
    return building([ell, nook, *ring], [upper], turned=30, at=(5, -8), base=0.5)


def corners(surface):
    return np.array([[v[f"vertex_{a}_coordinate"] for a in "xyz"] for v in surface["vertices"]])


def vector(points):
    """The area of a flat shape, pointing the way it faces."""
    return (
        sum(np.cross(points[n] - points[0], points[n + 1] - points[0]) for n in range(1, len(points) - 1)) / 2
    )


def test_every_room_is_closed_and_has_the_right_size(tmp_path):
    house = tangle()
    model = model_of(tmp_path, house)
    rooms = [r for s in house["storeys"] for r in s["rooms"]]
    for number, one in enumerate(rooms):
        mine = [
            corners(s)
            for s in model["BuildingSurface:Detailed"].values()
            if s["zone_name"] == f"ZONE{number}"
        ]
        faces = np.array([vector(p) for p in mine])
        # What faces one way must face back the other way, or there is a gap.
        assert np.abs(faces.sum(0)).max() < 1e-3, one["name"]
        x, y = np.array([w["start"] for w in one["walls"]]).T
        area = abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
        floors = faces[(faces[:, 2] < 0) & (np.abs(faces[:, :2]).max(1) < 1e-6)]
        assert -floors[:, 2].sum() == pytest.approx(area, rel=1e-3), one["name"]
        heights = np.concatenate(mine)[:, 2]
        assert heights.max() - heights.min() == pytest.approx(3), one["name"]


def test_no_wall_stands_in_the_light_of_another(tmp_path):
    """The sheets that dim a wall would dim what is behind them too. So every wall is in line or behind."""
    model = model_of(tmp_path, tangle())["BuildingSurface:Detailed"].values()
    walls = [
        corners(s)
        for s in model
        if s["outside_boundary_condition"] == "Outdoors" and s["surface_type"] == "Wall"
    ]
    assert len(walls) > 15
    for one in walls:
        ahead = vector(one) / np.linalg.norm(vector(one))
        for other in walls:
            assert ((other - one[0]) @ ahead).max() < 1e-3
    roofs = [corners(s) for s in model if s["surface_type"] == "Roof"]
    for low in roofs:
        for high in roofs:
            rise = high[0, 2] - low[0, 2]
            if rise > 0:
                assert np.linalg.norm(high[:, None, :2] - low[None, :, :2], axis=2).min() > 50 * rise


def test_shared_surfaces_match_from_both_sides(tmp_path):
    surfaces = model_of(tmp_path, tangle())["BuildingSurface:Detailed"]
    shared = {n: s for n, s in surfaces.items() if s["outside_boundary_condition"] == "Surface"}
    assert len(shared) >= 20
    for name, surface in shared.items():
        other = shared[surface["outside_boundary_condition_object"]]
        assert other["outside_boundary_condition_object"] == name
        assert other["zone_name"] != surface["zone_name"]
        assert np.allclose(vector(corners(surface)), -vector(corners(other)), atol=1e-6)
        assert np.allclose(
            sorted(map(tuple, corners(surface))), sorted(map(tuple, corners(other))), atol=1e-6
        )


def test_pieces_are_simple_shapes(tmp_path):
    """EnergyPlus's shadows go wrong on shapes that turn inwards."""
    for surface in model_of(tmp_path, tangle())["BuildingSurface:Detailed"].values():
        points = corners(surface)
        n = len(points)
        turns = [
            np.cross(points[(i + 1) % n] - points[i], points[(i + 2) % n] - points[(i + 1) % n])
            for i in range(n)
        ]
        facing = vector(points)
        assert all(t @ facing > -1e-4 for t in turns)


def test_what_lies_beyond_each_surface(tmp_path):
    surfaces = model_of(tmp_path, tangle())["BuildingSurface:Detailed"].values()
    area = {}
    for s in surfaces:
        key = (s["surface_type"], s["outside_boundary_condition"])
        area[key] = area.get(key, 0) + np.linalg.norm(vector(corners(s)))
    ground = 6 * 7 + 6 * 7 - 2 * 3
    over = 5 * 12 - 2 * 3  # the upper floor above rooms, less the courtyard
    assert area["Floor", "Foundation"] == pytest.approx(ground)
    assert area["Floor", "Surface"] == pytest.approx(over)
    assert area["Ceiling", "Surface"] == pytest.approx(over)
    assert area["Floor", "Outdoors"] == pytest.approx(14 * 5 - over)
    assert area["Roof", "Outdoors"] == pytest.approx(ground - over + 14 * 5)


def test_a_door_between_rooms_is_in_both_walls(tmp_path):
    """It is recorded on one wall only, whichever room was drawn first."""
    door = {1: [window(1, 0.9, 0, 2.1, "door", "door")]}
    opposite = {3: [window(3.1, 0.9, 0, 2.1, "door", "door")]}  # the same place, counted from the other end
    found = []
    for here, there in ((door, None), (None, opposite)):
        model = model_of(
            tmp_path,
            building([room("One", rectangle(0, 0, 4, 5), here), room("Two", rectangle(4, 0, 4, 5), there)]),
        )
        doors = model["FenestrationSurface:Detailed"]
        assert len(doors) == 2
        assert {d["outside_boundary_condition_object"] for d in doors.values()} == set(doors)
        found.append(sorted(d[f"vertex_{n}_y_coordinate"] for d in doors.values() for n in (1, 3)))
    assert found[0] == pytest.approx([1, 1, 1.9, 1.9])
    assert found[1] == pytest.approx([1, 1, 1.9, 1.9])


def test_a_door_drawn_from_both_rooms_is_one_door(tmp_path):
    door = {1: [window(1, 0.9, 0, 2.1, "door", "door")]}
    opposite = {3: [window(3, 0.9, 0, 2.1, "door", "door")]}  # 10 cm off
    rooms = [room("One", rectangle(0, 0, 4, 5), door), room("Two", rectangle(4, 0, 4, 5), opposite)]
    assert len(model_of(tmp_path, building(rooms))["FenestrationSurface:Detailed"]) == 2


def test_two_sides_of_a_wall_that_disagree_are_reported(tmp_path):
    """Both rooms have a record of the wall between them. The first room's is used."""
    same = [room("One", rectangle(0, 0, 4, 5)), room("Two", rectangle(4, 0, 4, 5))]
    result, _ = calculate(tmp_path, building(same))
    assert result["warnings"] == []
    other = [room("One", rectangle(0, 0, 4, 5)), room("Two", rectangle(4, 0, 4, 5), wall=PLY)]
    result, _ = calculate(tmp_path, building(other))
    assert result["warnings"] == [
        "The wall between One and Two is made of different things on each side. One's was used."
    ]


def test_a_wall_of_glass_still_runs(tmp_path):
    glass = {0: [window(0, 4, 0, 3)]}
    _, hourly = calculate(tmp_path, building([room("Glass", rectangle(0, 0, 4, 5), glass)]))
    assert hourly["operative_temperature"]["Glass"].max() < 60


# Sun


def clear(direct=800):
    """Only direct sun, whenever the middle of the hour has any."""
    middles = pd.date_range("2025-01-01 00:30", periods=8760, freq="h", tz="Etc/GMT-5")
    sun = sun_positions(middles, LATITUDE, LONGITUDE)
    up = sun.altitude.to_numpy() > 3
    return weather(air=20, direct=lambda n: direct * bool(up[n]), sky=400), sun


def sunny_room(**opening):
    return room("Sunny", rectangle(0, 0, 4, 5), {0: [window(1, 2, 0.9, 1.2, **opening)]}, wall=THIN)


def day(month, date):
    start = (datetime(2025, month, date) - datetime(2025, 1, 1)).days * 24
    return slice(start, start + 24)


def test_sunlight_through_a_window(tmp_path):
    """21 December, when the sun is nearly square to a south window at noon."""
    climate, sun = clear()
    _, hourly = calculate(tmp_path, building([sunny_room()]), climate=climate)
    noon = day(12, 21).start + 11  # 11:00 to 12:00 on the file's clock, half an hour later on the wall
    altitude, azimuth = np.radians(sun.altitude.iloc[noon]), np.radians(sun.azimuth.iloc[noon] - 180)
    cosine = math.cos(altitude) * math.cos(azimuth)
    # EnergyPlus reports 0.775 for this glass straight on (its own dataset), a little less at an angle.
    most = 800 * cosine * 2 * 1.2 * 0.775
    assert 0.85 * most < hourly["solar_gain"]["Sunny"][noon] < 1.03 * most


@pytest.mark.parametrize(("turned", "earliest", "latest"), [(90, 6, 10), (-90, 14, 18)])
def test_a_window_sees_the_sun_at_the_right_time(tmp_path, turned, earliest, latest):
    """Turned to face east it has the morning, and to face west the afternoon."""
    climate, _ = clear()
    _, hourly = calculate(tmp_path, building([sunny_room()], turned=turned), climate=climate)
    brightest = int(hourly["solar_gain"]["Sunny"][day(3, 21)].argmax())
    assert earliest <= brightest <= latest


def test_an_overhang_shades_by_its_depth(tmp_path):
    climate, sun = clear()
    _, bare = calculate(tmp_path, building([sunny_room()]), climate=climate)
    _, shaded = calculate(tmp_path, building([sunny_room(overhang_m=0.5)]), climate=climate)
    noon = day(3, 21).start + 11
    altitude, azimuth = np.radians(sun.altitude.iloc[noon]), np.radians(sun.azimuth.iloc[noon] - 180)
    drop = 0.51 * math.tan(altitude) / math.cos(azimuth)
    left = 1 - drop / 1.2  # an overhang as wide as the window lets a little in at the side
    ratio = shaded["solar_gain"]["Sunny"][noon] / bare["solar_gain"]["Sunny"][noon]
    assert left < ratio < left + 0.08


def test_the_depth_of_the_wall_shades_the_glass(tmp_path):
    climate, sun = clear()
    thick = sunny_room() | {}
    thick["walls"] = [w | {"construction_id": FOAM} for w in thick["walls"]]
    _, thin = calculate(tmp_path, building([sunny_room()]), climate=climate)
    _, deep = calculate(tmp_path, building([thick]), climate=climate)
    noon = day(3, 21).start + 11
    altitude, azimuth = np.radians(sun.altitude.iloc[noon]), np.radians(sun.azimuth.iloc[noon] - 180)

    def lit(depth):
        """The share of the glass, 2 by 1.2 m, that the edges of its hole leave in the sun."""
        side, drop = depth * abs(math.tan(azimuth)), depth * math.tan(altitude) / math.cos(azimuth)
        return (1 - side / 2) * (1 - drop / 1.2)

    ratio = deep["solar_gain"]["Sunny"][noon] / thin["solar_gain"]["Sunny"][noon]
    assert ratio == pytest.approx(lit(0.15) / lit(0.01), abs=0.05)


def test_side_fins_shade(tmp_path):
    climate, _ = clear()
    _, bare = calculate(tmp_path, building([sunny_room()]), climate=climate)
    _, fins = calculate(tmp_path, building([sunny_room(fin_m=1)]), climate=climate)
    winter = day(12, 21)
    assert fins["solar_gain"]["Sunny"][winter].sum() < 0.9 * bare["solar_gain"]["Sunny"][winter].sum()


def tree(through, **fields):
    return {
        "id": "tree-0001",
        "name": "",
        "shape": "tree",
        "kind": "tree",
        "position": [2, -8],
        "height_m": 16,
        "crown_m": 12,
        "crown_base_m": 0.5,
        "light_through": through,
    } | fields


def test_things_outside_shade(tmp_path):
    """A tree that lets half the sun through halves it, and a wall in front stops it."""
    climate, _ = clear()
    house = building([sunny_room()], base=0)
    noon = day(12, 21).start + 11
    wall = {
        "id": "strip-001",
        "name": "",
        "shape": "strip",
        "kind": "boundary_wall",
        "points": [[-30, -3], [30, -3]],
        "width_m": 0.2,
        "height_m": 9,
        "material_id": str(MATERIALS["Burnt clay brick"].id),
    }
    nearby = {
        "id": 1,
        "kind": "building",
        "name": None,
        "height_m": 12,
        "detail": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[-30, -9], [30, -9], [30, -6], [-30, -6], [-30, -9]]],
        },
    }
    open_sky = calculate(tmp_path, house, climate=climate)[1]["solar_gain"]["Sunny"][noon]
    half = calculate(tmp_path, house, climate=climate, objects=[tree(0.5)])[1]["solar_gain"]["Sunny"][noon]
    assert half / open_sky == pytest.approx(0.5, abs=0.02)
    behind = calculate(tmp_path, house, climate=climate, objects=[wall])[1]["solar_gain"]["Sunny"][noon]
    assert behind < 0.01 * open_sky
    beside = calculate(tmp_path, house, climate=climate, neighbours=[nearby])[1]["solar_gain"]["Sunny"][noon]
    assert beside < 0.01 * open_sky


def block(y, height, x=(-30, 30), deep=6):
    """A neighbour whose near side is `y` metres north of the origin, so below 0 for one in the south."""
    ring = [[x[0], y - deep], [x[1], y - deep], [x[1], y], [x[0], y], [x[0], y - deep]]
    return {"kind": "building", "height_m": height, "geometry": {"type": "Polygon", "coordinates": [ring]}}


CITY = [
    block(y, h, x=(x, x + 12), deep=12)
    for y, h in [(-12, 6), (-40, 9), (-70, 30), (-100, 12), (-130, 25)]
    for x in range(-90, 90, 18)
]
WOOD = [
    tree(0.3, id=f"tree-{n:04}", position=[-40 + 9 * (n % 10), -10 - 9 * (n // 10)], height_m=9)
    for n in range(100)
]


@pytest.mark.parametrize("around", [{"neighbours": CITY}, {"objects": WOOD[:10]}, {"objects": WOOD}])
def test_a_crowded_site_shades_as_it_should(tmp_path, around):
    """Left to work out shadows itself, EnergyPlus gives up on these and halves the sun by mistake."""
    climate, _ = clear()
    house = building([sunny_room()], base=0)
    open_sky = calculate(tmp_path, house, climate=climate)[1]["solar_gain"]["Sunny"]
    result, hourly = calculate(tmp_path, house, climate=climate, **around)
    assert result["warnings"] == []
    # The share of sunlight that reaches a hundred points of the glass, from the engine for sun and shade
    along, up = np.meshgrid(np.linspace(1.1, 2.9, 10), np.linspace(1, 2, 10))
    glass = np.column_stack([along.ravel(), np.full(100, -0.01), up.ravel()])
    study = energy.Study.load(tmp_path / "in")
    prisms, crowns = shade.on_site(study.scene)
    prisms += shade.neighbours(study.data["neighbours"])[0]
    off = []
    for date in (day(12, 21), day(3, 21), day(10, 10)):
        quarters = pd.Timestamp("2025-01-01", tz="Etc/GMT-5") + pd.to_timedelta(
            (np.arange(date.start * 4, date.stop * 4) + 0.5) / 4, unit="h"
        )
        sun = sun_positions(quarters, LATITUDE, LONGITUDE)
        lit = [
            shade.arriving(glass, direction(azimuth, altitude), prisms, crowns).mean()
            for altitude, azimuth in sun[["altitude", "azimuth"]].to_numpy()
        ]
        exact = np.array(lit).reshape(24, 4).mean(1)
        seen = open_sky[date] > 100  # hours with enough sun to tell
        assert seen.sum() > 5
        off += list(hourly["solar_gain"]["Sunny"][date][seen] / open_sky[date][seen] - exact[seen])
    assert np.abs(off).max() < 0.2 and np.abs(off).mean() < 0.04


@pytest.mark.parametrize("ours", [True, False])
def test_the_sky_seen_past_a_long_wall(tmp_path, ours):
    """Past a very long wall that rises to an angle b, an upright window sees 1 - sin(b) of its open sky.

    When the wall is part of the design, the window's building shades it in turn. That must not count twice.
    """
    dull = weather(air=20, direct=0, diffuse=lambda n: 200 * (8 <= n % 24 < 16), sky=400)
    window_at = {0: [window(199, 2, 0.9, 1.2)]}
    house = building([room("Long", rectangle(-200, 0, 400, 5), window_at, wall=THIN)], base=0, height=9)
    opposite = building([room("Wall", rectangle(-200, 0, 400, 5), wall=THIN)], base=0, height=9, at=(0, -15), key="0002")  # fmt: skip  # noqa: E501
    _, alone = calculate(tmp_path, house, climate=dull)
    if ours:
        _, faced = calculate(tmp_path, house, opposite, climate=dull)
    else:
        _, faced = calculate(tmp_path, house, climate=dull, neighbours=[block(-10, 9, x=(-200, 200))])
    seen = faced["solar_gain"]["Long"].sum() / alone["solar_gain"]["Long"].sum()
    assert seen == pytest.approx(1 - math.sin(math.atan2(9 - 1.5, 10)), abs=0.04)


def test_sunlight_is_written_the_way_energyplus_reads_it(tmp_path):
    """It skips a sheet that is clear when an hour ends, and sees the sky through it at the day's end."""
    lit = np.ones((8760 * 4, 2), np.float32)
    lit[40:44, 0] = 0.2, 0.25, 0.5, 1  # shaded for part of 10:00 to 11:00
    lit[92:96, 1] = 0.3  # and until midnight
    exposure.save(lit, tmp_path / "sunlight.csv")
    head, *rows = (tmp_path / "sunlight.csv").read_text().splitlines()
    assert head == "Step,Sun 0,Sun 1" and len(rows) == 8760 * 4
    read = np.array([row.split(",") for row in rows], float)
    assert read[:, 0].tolist() == list(range(1, 8760 * 4 + 1))
    assert read[40:44, 1].tolist() == [0.2, 0.25, 0.5, 0.999]
    assert (read[::96, 1:] == 0).all() and (read[1:40, 1:] == 1).all()
    assert (read[92:96, 1:] == 1).all()


def test_buildings_shade_one_another(tmp_path):
    climate, _ = clear()
    tall = building([room("Tall", rectangle(-20, 0, 40, 4))], height=20, base=0, at=(0, -9), key="0002")
    house = building([sunny_room()], base=0)
    noon = day(12, 21).start + 11
    alone = calculate(tmp_path, house, climate=climate)[1]["solar_gain"]["Sunny"][noon]
    behind = calculate(tmp_path, house, tall, climate=climate)[1]["solar_gain"]["Sunny"][noon]
    assert behind < 0.01 * alone


def test_blinds_keep_heat_out_best_from_outside(tmp_path):
    climate, _ = clear()
    winter = day(12, 21)
    warmth = {}
    for blind in ("none", "interior", "exterior"):
        _, hourly = calculate(tmp_path, building([sunny_room(blind=blind)]), climate=climate)
        warmth[blind] = hourly["zone_air_temperature"]["Sunny"][winter].max()
    assert warmth["none"] > warmth["interior"] + 1 > warmth["exterior"] + 2


def test_frames_take_their_place_from_the_glass(tmp_path):
    climate, _ = clear()
    noon = day(12, 21).start + 11
    _, bare = calculate(tmp_path, building([sunny_room()]), climate=climate)
    _, framed = calculate(tmp_path, building([sunny_room(frame="wood")]), climate=climate)
    glass = (2 - 0.12) * (1.2 - 0.12) / (2 * 1.2)
    assert framed["solar_gain"]["Sunny"][noon] / bare["solar_gain"]["Sunny"][noon] == pytest.approx(
        glass, abs=0.01
    )


def test_metal_frames_lose_more_heat_than_wood(tmp_path):
    lost = {}
    for frame in ("wood", "upvc", "aluminium", "steel"):
        warm = room(
            "Warm",
            rectangle(0, 0, 4, 5),
            {0: [window(1, 2, 0.9, 1.2, frame=frame)]},
            hvac={"heating_setpoint_c": 20},
        )
        _, hourly = calculate(tmp_path, building([warm]), climate=weather(air=0))
        lost[frame] = settled(hourly["heating_load"]["Warm"])
    assert lost["wood"] < lost["upvc"] < lost["aluminium"] == lost["steel"]
    # Wood 6 cm deep against bare metal. The room's films are weaker than those that U-values are rated with.
    frame = 2 * 1.2 - (2 - 0.12) * (1.2 - 0.12)
    rated = 20 * frame * (1 / (1 / 56.4 + FILMS) - 1 / (0.06 / 0.144 + FILMS))
    assert 0.35 * rated < lost["aluminium"] - lost["wood"] < rated


def test_bright_ground_throws_sunlight_in(tmp_path):
    climate, sun = clear()
    noon = day(6, 21).start + 11
    gains = [
        calculate(tmp_path, building([sunny_room()]), climate=climate, ground_reflectance=r)[1]["solar_gain"][
            "Sunny"
        ][noon]
        for r in (0, 0.2, 0.4)
    ]
    falls = 800 * math.sin(math.radians(sun.altitude.iloc[noon]))
    # Half of what a window sees is ground. Light from all directions passes this glass a tenth less well.
    assert gains[1] - gains[0] == pytest.approx(falls * 0.2 / 2 * 2.4 * 0.775 * 0.9, rel=0.07)
    assert gains[2] - gains[1] == pytest.approx(gains[1] - gains[0], abs=2)


# The ground


def test_a_floor_on_the_ground_agrees_with_iso_13370(tmp_path):
    """The standard's formula for a slab, with the same soil: 10 by 10 m of concrete in the cold."""
    slab = made("Slab", ("Reinforced concrete", 0.15))
    warm = {"hvac": {"heating_setpoint_c": 20}}
    _, on_soil = calculate(
        tmp_path,
        building([room("Warm", rectangle(0, 0, 10, 10), floor=slab, **warm)], base=0),
        climate=weather(air=0),
    )
    others = U_FOAM * (100 + 40 * 3) * 20
    found = (settled(on_soil["heating_load"]["Warm"]) - others) / (100 * 20)
    soil, size = 1.73, 100 / (0.5 * 40)
    thick = 0.3 + soil * (0.17 + 0.15 / 1.58 + 0.04)
    expected = 2 * soil / (math.pi * size + thick) * math.log(math.pi * size / thick + 1)
    assert found == pytest.approx(expected, rel=0.2)


@pytest.mark.parametrize("air", [8, 16])
@pytest.mark.parametrize("machine", [None, {"cooling_setpoint_c": 26}, {"heating_setpoint_c": 5}])
def test_the_year_starts_with_soil_as_warm_as_it_would_be(tmp_path, machine, air):
    """The air is always the same and nothing warms or cools the room, so the first day is like the last. A
    machine that never has to run changes nothing. (The model of the ground dips by 1.5 °C of its own.)"""
    slab = made("Slab", ("Reinforced concrete", 0.15))
    here = room("Room", rectangle(0, 0, 6, 6), floor=slab, **({"hvac": machine} if machine else {}))
    _, hourly = calculate(tmp_path, building([here], base=0), climate=weather(air=air))
    values = hourly["operative_temperature"]["Room"]
    assert values == pytest.approx(settled(values), abs=2)


def test_the_year_starts_with_soil_a_heated_room_has_warmed(tmp_path):
    slab = made("Slab", ("Reinforced concrete", 0.15))
    warm = room("Warm", rectangle(0, 0, 6, 6), floor=slab, hvac={"heating_setpoint_c": 24})
    _, hourly = calculate(tmp_path, building([warm], base=0), climate=weather(air=16))
    needed = hourly["heating_load"]["Warm"]
    assert needed[:24].mean() == pytest.approx(settled(needed), rel=0.25)


def test_a_room_in_the_middle_loses_less_to_the_soil(tmp_path):
    """Heat leaves a floor mostly at the edges of the building."""
    model = model_of(
        tmp_path,
        building(
            [
                room("Left", rectangle(0, 0, 4, 4)),
                room("Middle", rectangle(4, 0, 4, 4)),
                room("Right", rectangle(8, 0, 4, 4)),
            ],
            base=0,
        ),
    )
    edges = [
        e["total_exposed_perimeter"] for e in model["SurfaceProperty:ExposedFoundationPerimeter"].values()
    ]
    assert sorted(edges) == pytest.approx([8, 12, 12], abs=0.1)


def test_a_basement_is_steadier_than_the_floor_above(tmp_path):
    concrete = made("Basement wall", ("Reinforced concrete", 0.25))
    slab = made("Slab", ("Reinforced concrete", 0.15))
    swing = weather(
        air=lambda n: 25 + 10 * math.sin(2 * math.pi * n / 8760) + 8 * math.sin(2 * math.pi * n / 24)
    )
    house = building(
        [room("Below", rectangle(0, 0, 6, 6), wall=concrete, floor=slab)],
        [room("Above", rectangle(0, 0, 6, 6), wall=concrete, floor=slab)],
        base=0,
        lowest=-1,
    )
    result, hourly = calculate(tmp_path, house, climate=swing)
    below, above = (hourly["zone_air_temperature"][n] for n in ("Below", "Above"))
    assert np.ptp(below[:24]) < 0.5 * np.ptp(above[:24])
    assert any("below ground" in a for a in result["assumptions"])
    model = model_of(tmp_path, house, climate=swing)
    under = [
        s for s in model["BuildingSurface:Detailed"].values() if s["outside_boundary_condition"] == "Ground"
    ]
    assert len(under) == 4
    # Soil adds 0.0607 + 0.3479 for each metre down, and follows the air three months late.
    soil = model["Construction"][under[0]["construction_name"]]["outside_layer"]
    assert model["Material:NoMass"][soil]["thermal_resistance"] == pytest.approx(0.0607 + 0.3479 * 3)
    monthly = model["Site:GroundTemperature:BuildingSurface"]["SOIL"]
    air = [25 + 10 * math.sin(2 * math.pi * (m + 0.5) / 12) for m in range(12)]
    assert monthly["june_ground_temperature"] == pytest.approx(air[2], abs=0.5)
    assert monthly["january_ground_temperature"] == pytest.approx(air[9], abs=0.5)


# People, clocks and machines


def test_people_come_and_go_by_the_clock_on_the_wall(tmp_path):
    """A bedroom in use from 21:00 to 07:00 in India, where the weather file is half an hour behind."""
    hours = HOURS | {"bedroom": {"people": [21, 7], "lights": [21, 23], "every_day": True}}
    bedroom = room("Bedroom", rectangle(0, 0, 4, 5), use="bedroom", equipment_w_m2=10)
    result, hourly = calculate(tmp_path, building([bedroom]), hours=hours)
    gain = hourly["internal_gain"]["Bedroom"][day(6, 10)] / (10 * 3.7 * 4.7)
    expected = np.zeros(24)
    expected[:6], expected[6], expected[20], expected[21:] = 1, 0.5, 0.5, 1
    assert gain == pytest.approx(expected, abs=0.01)
    assert result["summary"]["rooms"][0]["hours_in_use"] == 3650


def test_lights_have_their_own_hours(tmp_path):
    hours = HOURS | {"bedroom": {"people": [21, 7], "lights": [21, 23], "every_day": True}}
    bedroom = room("Bedroom", rectangle(0, 0, 4, 5), use="bedroom", lighting_w_m2=10)
    result, _ = calculate(tmp_path, building([bedroom]), hours=hours)
    assert result["summary"]["rooms"][0]["lighting_kwh"] == pytest.approx(
        2 * 365 * 0.01 * 3.7 * 4.7, rel=0.01
    )


@pytest.mark.parametrize(("closed", "days"), [("weekend", 261), ("sunday", 313), ("never", 365)])
def test_offices_close(tmp_path, closed, days):
    hours = HOURS | {"office": {"people": [9, 18], "lights": [9, 18], "every_day": False}}
    office = room("Office", rectangle(0, 0, 4, 5), use="office", equipment_w_m2=10)
    result, hourly = calculate(tmp_path, building([office]), hours=hours, closed=closed)
    gain = hourly["internal_gain"]["Office"].reshape(365, 24).max(axis=1)
    assert (gain > 0).sum() == days
    assert gain[4] == (0 if closed != "never" else gain[0])  # 5 January 2025 was a Sunday
    assert result["summary"]["rooms"][0]["hours_in_use"] == 9 * days
    assert result["summary"]["rooms"][0]["equipment_kwh"] == pytest.approx(
        9 * days * 0.01 * 3.7 * 4.7, rel=0.01
    )


def test_cooling_keeps_the_room_at_its_setting_only_while_in_use(tmp_path):
    hours = HOURS | {"office": {"people": [9, 18], "lights": [9, 18], "every_day": True}}
    office = room(
        "Office", rectangle(0, 0, 4, 5), use="office", air_changes_per_hour=1, hvac={"cooling_setpoint_c": 26}
    )
    result, hourly = calculate(
        tmp_path, building([office]), hours=hours, climate=weather(air=38), cooling_cop=4
    )
    air = hourly["zone_air_temperature"]["Office"].reshape(365, 24)[100:]
    cooling = hourly["cooling_load"]["Office"].reshape(365, 24)[100:]
    assert air[:, 9:17] == pytest.approx(26, abs=0.1)
    assert air[:, 5].min() > 27
    assert cooling[:, 9:17].min() > 0
    assert cooling[:, :8].max() == cooling[:, 19:].max() == 0
    about = result["summary"]["rooms"][0]
    assert about["cooling_kwh"] == pytest.approx(hourly["cooling_load"]["Office"].sum() / 1000, rel=0.01)
    assert about["hvac_electricity_kwh"] == pytest.approx(about["cooling_kwh"] / 4, rel=0.01)
    assert about["peak_cooling_w"] == pytest.approx(hourly["cooling_load"]["Office"].max(), rel=0.01)
    _, always = calculate(
        tmp_path, building([office]), hours=hours, climate=weather(air=38), hvac_hours="always"
    )
    assert always["zone_air_temperature"]["Office"][-168:] == pytest.approx(26, abs=0.1)


def test_damp_air_takes_more_cooling(tmp_path):
    """Cooling also has to condense water out of the air that leaks in."""
    cool = room("Cool", rectangle(0, 0, 4, 5), air_changes_per_hour=2, hvac={"cooling_setpoint_c": 26})
    dry = calculate(tmp_path, building([cool]), climate=weather(air=34, humidity=15))[1]["cooling_load"][
        "Cool"
    ]
    damp = calculate(tmp_path, building([cool]), climate=weather(air=34, humidity=85))[1]["cooling_load"][
        "Cool"
    ]
    leaks = 1.13 * 2 * 3.7 * 4.7 * 2.7 / 3600  # kg of outdoor air a second
    # The machine blows enough air at 13 °C, holding 9.3 g/kg of water, to keep the room at 26 °C ...
    blown = settled(dry) / (1006 * (26 - 13))
    # ... and the room's air ends up between that and the outdoor air, which holds 29 g/kg.
    inside = (leaks * 0.0287 + blown * 0.0093) / (leaks + blown)
    assert settled(damp) - settled(dry) == pytest.approx(blown * (inside - 0.0093) * 2.5e6, rel=0.05)


def test_open_windows_let_cooler_air_in(tmp_path):
    climate = weather(air=lambda n: 30 + 8 * math.sin(2 * math.pi * (n % 24 - 9) / 24))
    office = {"use": "office", "equipment_w_m2": 20}
    glazed = {0: [window(1, 2, 0.9, 1.2)]}
    rooms = [
        room("Aired", rectangle(0, 0, 4, 5), glazed, **office),
        room("Shut", rectangle(10, 0, 4, 5), **office),
    ]
    _, closed = calculate(tmp_path, building(rooms), climate=climate)
    result, aired = calculate(tmp_path, building(rooms), climate=climate, windows_ach=10)
    air = "zone_air_temperature"
    assert aired[air]["Aired"].mean() < closed[air]["Aired"].mean() - 3
    assert aired[air]["Shut"].mean() == pytest.approx(
        closed[air]["Shut"].mean(), abs=0.05
    )  # it has no window
    assert any("10 air changes" in a for a in result["assumptions"])
    # Nobody opens a window to let hotter air in, and a cooled room keeps its windows shut.
    heat = weather(air=lambda n: 25 if n % 24 < 12 else 45)
    cool = [
        room("Free", rectangle(0, 0, 4, 5), glazed),
        room("Cooled", rectangle(10, 0, 4, 5), glazed, hvac={"cooling_setpoint_c": 40}),
    ]
    _, hot = calculate(tmp_path, building(cool), climate=heat, windows_ach=10)
    _, shut = calculate(tmp_path, building(cool), climate=heat)
    assert hot[air]["Free"][-12:].max() < shut[air]["Free"][-12:].max()
    assert hot[air]["Free"][-24:-12].min() < shut[air]["Free"][-24:-12].min()
    assert hot[air]["Cooled"] == pytest.approx(shut[air]["Cooled"], abs=0.11)
    # Nor to cool a room that isn't warm.
    mild = weather(air=lambda n: 22 if n % 24 < 12 else 12)
    _, opened = calculate(tmp_path, building(cool), climate=mild, windows_ach=10)
    _, kept = calculate(tmp_path, building(cool), climate=mild)
    assert kept[air]["Free"][-6:].min() > 13  # warmer than outside, so opening would cool it
    assert opened[air]["Free"] == pytest.approx(kept[air]["Free"], abs=0.11)


def test_hours_that_are_too_hot(tmp_path):
    climate = weather(air=lambda n: 40 if n < 2160 else 31 if n < 4380 else 10)
    hours = HOURS | {"office": {"people": [9, 18], "lights": [9, 18], "every_day": True}}
    office = room("Room", rectangle(0, 0, 4, 5), use="office", wall=THIN)
    result, hourly = calculate(tmp_path, building([office]), climate=climate, hours=hours, too_hot_c=32)
    about = result["summary"]["rooms"][0]
    assert about["hot_hours"] == int((hourly["operative_temperature"]["Room"] > 32).sum())
    assert 2100 < about["hot_hours"] < 2250
    assert about["hot_hours_in_use"] == pytest.approx(about["hot_hours"] * 9 / 24, abs=9)  # from 9 to 18
    assert about["hours_in_use"] == 9 * 365
    assert about["hottest_c"] == pytest.approx(40, abs=0.5)
    monthly = result["summary"]["months"]
    assert len(monthly) == 12


def test_months_add_up_to_the_year(tmp_path):
    cool = {
        "hvac": {"cooling_setpoint_c": 26, "heating_setpoint_c": 20},
        "lighting_w_m2": 4,
        "equipment_w_m2": 3,
    }
    swing = weather(air=lambda n: 25 + 15 * math.sin(2 * math.pi * n / 8760))
    rooms = [
        room("One", rectangle(0, 0, 4, 5), wall=THIN, **cool),
        room("Two", rectangle(4, 0, 4, 5), wall=THIN, **cool),
    ]
    result, _ = calculate(tmp_path, building(rooms), climate=swing)
    for what in ("cooling_kwh", "heating_kwh", "lighting_kwh", "equipment_kwh", "hvac_electricity_kwh"):
        year = sum(r[what] for r in result["summary"]["rooms"])
        assert year > 0
        assert sum(m[what] for m in result["summary"]["months"]) == pytest.approx(year, abs=1), what
    assert result["summary"]["electricity_kwh_m2"] == pytest.approx(
        sum(
            r[k]
            for r in result["summary"]["rooms"]
            for k in ("hvac_electricity_kwh", "lighting_kwh", "equipment_kwh")
        )
        / sum(r["area_m2"] for r in result["summary"]["rooms"]),
        rel=0.01,
    )


def test_it_runs_without_what_the_other_engines_need():
    """Each engine has its own image, with only its own programs."""
    without = "import sys; sys.modules |= {'pyradiance': None}"
    code = f"{without}; import worker.engines.energy"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# What can't be done


def test_unusable_designs_are_refused(tmp_path):
    assert energy.validate(given(tmp_path)) == ["This design has no rooms yet."]
    muddled = room(
        "Muddled", rectangle(0, 0, 4, 5), hvac={"heating_setpoint_c": 26, "cooling_setpoint_c": 26}
    )
    assert energy.validate(given(tmp_path, building([muddled]))) == [
        "Muddled: heating must start at a lower temperature than cooling."
    ]
    many = [room(f"R{n}", rectangle(4 * n, 0, 4, 5)) for n in range(energy.MOST_ROOMS + 1)]
    assert "The limit is 100" in energy.validate(given(tmp_path, building(many)))[0]


def test_what_energyplus_says_when_it_fails_reaches_our_log(tmp_path):
    study = energy.Study.load(given(tmp_path, building([room("Room", rectangle(0, 0, 4, 5))])))
    model, lit, _ = energyplus.describe(study.data, study.scene, study.thickness, study.weather)
    model["BuildingSurface:Detailed"]["S0"]["construction_name"] = "NOWHERE"
    (tmp_path / "work").mkdir()
    exposure.save(lit, tmp_path / "work" / energyplus.SUNLIGHT)
    with pytest.raises(energyplus.EnergyPlusFailed, match="NOWHERE"):
        energyplus.run(
            model, (tmp_path / "in/weather.epw").read_text(), tmp_path / "work", lambda share: None
        )


def test_unusual_layers_still_run(tmp_path):
    """A sheet too thin to calculate, a very thick wall, and a construction of ten layers."""
    sheet = made("Steel", ("Steel sheet", 0.0005))
    thick = made("Fort", ("Stone", 1.2))
    many = made("Many", *[("Cement plaster", 0.02), ("Expanded polystyrene", 0.02)] * 5)
    for wall in (sheet, thick, many):
        house = building(
            [room("Below", rectangle(0, 0, 4, 5), wall=wall)],
            [room("Above", rectangle(0, 0, 4, 5), wall=wall)],
            base=0,
            lowest=-1,
        )
        _, hourly = calculate(tmp_path, house, climate=weather(air=lambda n: 20 + 5 * math.sin(n / 24)))
        assert (
            10
            < hourly["zone_air_temperature"]["Above"].min()
            < hourly["zone_air_temperature"]["Above"].max()
            < 30
        )


# ASHRAE Standard 140, against the results of the six programs published with its 2020 edition


def standard_140(tmp_path, openings, heavy=False, floating=False):
    materials = {
        "wall": [
            ("Plasterboard", 0.16, 950, 840, 0.012),
            ("Quilt", 0.04, 12, 840, 0.066),
            ("Siding", 0.14, 530, 900, 0.009),
        ],
        "roof": [
            ("Plasterboard", 0.16, 950, 840, 0.010),
            ("Quilt", 0.04, 12, 840, 0.1118),
            ("Deck", 0.14, 530, 900, 0.019),
        ],
        "floor": [("Timber", 0.14, 650, 1200, 0.025), ("Insulation", 0.04, 12, 840, 1.003)],
    }
    if heavy:
        materials["wall"] = [
            ("Block", 0.51, 1400, 1000, 0.1),
            ("Foam", 0.04, 10, 1400, 0.0615),
            ("Siding", 0.14, 530, 900, 0.009),
        ]
        materials["floor"] = [("Slab", 1.13, 1400, 1000, 0.08), ("Insulation", 0.04, 12, 840, 1.007)]
    own, made_of = {}, {}
    for part, layers in materials.items():
        ids = []
        for name, conductivity, density, heat, thickness in reversed(
            layers
        ):  # the standard lists them from inside
            key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{part}/{name}/{heavy}"))
            own[key] = {
                "id": key,
                "name": name,
                "category": "",
                "conductivity": conductivity,
                "density": density,
                "specific_heat": heat,
                "thermal_resistance": None,
                "solar_absorptance": 0.6,
                "thermal_emittance": 0.9,
                "source": "",
                "color": "",
            }
            ids.append({"material_id": key, "thickness_m": thickness})
        made_of[part] = str(uuid.uuid5(uuid.NAMESPACE_URL, f"140/{part}/{heavy}"))
        MADE[made_of[part]] = {
            "id": made_of[part],
            "name": part,
            "kind": "opaque",
            "layers": ids,
            "u_value": 1,
        }
    glass = str(uuid.uuid5(uuid.NAMESPACE_URL, "140/glass"))
    # The standard's two panes, as EnergyPlus itself sums them up
    MADE[glass] = {
        "id": glass,
        "name": "glass",
        "kind": "glazing",
        "layers": [],
        "u_value": 2.74,
        "shgc": 0.757,
        "visible_transmittance": 0.815,
    }
    for placed in openings.values():
        for opening in placed:
            opening["construction_id"] = glass
    hvac = {} if floating else {"heating_setpoint_c": 20, "cooling_setpoint_c": 27}
    # 200 W given off inside. The app measures rooms inside their walls, the standard doesn't.
    clear_floor = np.prod(
        [side - sum(layer["thickness_m"] for layer in MADE[made_of["wall"]]["layers"]) for side in (8, 6)]
    )
    hut = room(
        "Hut",
        rectangle(0, 0, 8, 6),
        openings,
        wall=made_of["wall"],
        floor=made_of["floor"],
        roof=made_of["roof"],
        equipment_w_m2=200 / clear_floor,
        air_changes_per_hour=0.5,
        hvac=hvac,
    )
    folder = given(
        tmp_path,
        building([hut], height=2.7, base=2),
        climate=BESTEST.read_text(),
        terrain="country",
        ground_reflectance=0.2,
    )
    data = json.loads((folder / "input.json").read_text())
    data["materials"] |= own
    data["time_zone"] = "Etc/GMT+7"
    (folder / "input.json").write_text(json.dumps(data))
    assert energy.validate(folder) == []
    result = energy.run(folder, tmp_path / "out", lambda share: None)
    file = json.loads((tmp_path / "out/zone_air_temperature.json").read_text())
    return result["summary"]["rooms"][0], np.array(file["rooms"][0]["values"], float)


def south():
    return {0: [window(0.5, 3, 0.2, 2), window(4.5, 3, 0.2, 2)]}


def east_and_west():
    return {1: [window(1.5, 3, 0.2, 2)], 3: [window(1.5, 3, 0.2, 2)]}


needs_weather = pytest.mark.skipif(
    not BESTEST.exists(), reason="run infrastructure/bestest.sh for its weather file"
)


@needs_weather
@pytest.mark.parametrize(
    ("case", "openings", "heavy", "heating", "cooling"),
    [
        ("600", south, False, (3.993, 4.504), (5.432, 6.162)),
        ("620", east_and_west, False, (4.094, 4.719), (3.841, 4.404)),
        ("900", south, True, (1.379, 1.814), (2.267, 2.714)),
        ("920", east_and_west, True, (2.956, 3.607), (2.549, 3.128)),
    ],
)
def test_a_year_of_heating_and_cooling_agrees_with_other_programs(
    tmp_path, case, openings, heavy, heating, cooling
):
    about, _ = standard_140(tmp_path, openings(), heavy)
    found = about["heating_kwh"] / 1000, about["cooling_kwh"] / 1000
    print(f"Case {case}: heating {found[0]:.3f} MWh of {heating}, cooling {found[1]:.3f} MWh of {cooling}")
    assert heating[0] <= found[0] <= heating[1]
    assert cooling[0] <= found[1] <= cooling[1]


@needs_weather
@pytest.mark.parametrize(
    ("case", "heavy", "highest", "lowest", "mean"),
    [
        ("600FF", False, (62.4, 68.4), (-13.8, -9.9), (24.3, 26.1)),
        ("900FF", True, (43.3, 46.0), (0.6, 2.2), (24.5, 25.7)),
    ],
)
def test_a_room_left_to_itself_agrees_with_other_programs(tmp_path, case, heavy, highest, lowest, mean):
    _, air = standard_140(tmp_path, south(), heavy, floating=True)
    print(f"Case {case}: highest {air.max():.1f}, lowest {air.min():.1f}, mean {air.mean():.1f}")
    assert highest[0] <= air.max() <= highest[1]
    assert lowest[0] <= air.min() <= lowest[1]
    assert mean[0] <= air.mean() <= mean[1]


def test_the_engine_is_here():
    """Without it every test above would fail for a reason that has nothing to do with the code."""
    assert (energyplus.HOME / "energyplus").exists(), f"run infrastructure/energyplus.sh {energyplus.HOME}"
    assert os.access(energyplus.HOME / "energyplus", os.X_OK)
