"""EnergyPlus: the design as its input, and the program itself.

Every room is one thermal zone, so everything here is an average over a room. Surfaces lie on the centre lines
of walls. Where two rooms touch, each has a surface there and the two refer to each other.

EnergyPlus lists the corners of a surface anticlockwise as seen from outside the room, from its upper left.
"""

import calendar
import json
import math
import os
import re
import subprocess
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import shapely
from shapely.geometry import Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from app import library
from app.scene import (
    Building,
    Opening,
    Room,
    RoomUse,
    Scene,
    Storey,
    Wall,
    edges,
    outline,
    stretches,
    to_site,
)
from app.weather import HOURS, Weather, read_epw
from worker.engines.exposure import OPEN, STEPS, Face, Light
from worker.engines.shade import (
    FRAME_M,
    PLINTH_M,
    SKIN,
    ceiling_height,
    floors,
    interiors,
    neighbours,
    obstacles,
)

# The second number is for what we tell EnergyPlus: raise it when the same design would give another result.
# 1.1: the soil starts the year as warm as the room and the weather would have made it.
VERSION = "26.2.0 (our model 1.1)"
HOME = Path(os.environ.get("ENGINE_ENERGYPLUS", "/opt/energyplus"))

SUNLIGHT = "sunlight.csv"
FAR_M = 5000
GAP_M = 0.01  # left around an opening that would fill its whole wall

# How much a frame resists heat between its faces, m²K/W
METAL = 1 / 56.4  # the frame in EnergyPlus's dataset Window5DataFile
FRAMES = {
    "aluminium": METAL,
    "steel": METAL,
    "wood": FRAME_M / 0.144,  # timber as in our library, as deep as the frame is wide
    # From a U-value of 2.2 often quoted from ISO 10077-1, which we have not been able to check.
    "upvc": 1 / 2.2 - library.R_INSIDE - library.R_OUTSIDE,
}
# The values in EnergyPlus's manual. They have to be given: left out, the program itself uses others.
SOIL = {"soil_conductivity": 1.73, "soil_density": 1842, "soil_specific_heat": 419}
BLIND_SUN_W_M2 = 200  # blinds close when more sun than this reaches the window
# "Medium reflect - low trans shade" in EnergyPlus's dataset WindowShadeMaterials
BLIND = {
    "solar_transmittance": 0.1, "solar_reflectance": 0.5, "visible_transmittance": 0.1,
    "visible_reflectance": 0.5, "infrared_hemispherical_emissivity": 0.9, "infrared_transmittance": 0,
    "thickness": 0.005, "conductivity": 0.1, "shade_to_glass_distance": 0.05, "top_opening_multiplier": 0.5,
    "bottom_opening_multiplier": 0.5, "left_side_opening_multiplier": 0.5,
    "right_side_opening_multiplier": 0.5, "airflow_permeability": 0,
}  # fmt: skip
# Heat one person gives off, W: the ASHRAE table in EnergyPlus's Input Output Reference
SLEEPING, SEATED, TYPING, STANDING, WALKING, COOKING = 72, 108, 117, 126, 180, 190
PEOPLE_W = {
    RoomUse.BEDROOM: SLEEPING, RoomUse.STUDY: TYPING, RoomUse.OFFICE: TYPING, RoomUse.KITCHEN: COOKING,
    RoomUse.BATHROOM: STANDING, RoomUse.LABORATORY: STANDING, RoomUse.UTILITY: STANDING,
    RoomUse.CORRIDOR: WALKING, RoomUse.STAIRS: WALKING, RoomUse.LIFT: STANDING,
}  # fmt: skip
LIGHTS = {
    "radiant": 0.27,
    "visible": 0.23,
}  # mounted on the ceiling, from the same reference; the rest warms the air
SUPPLY_C = {"heating": 50, "cooling": 13}
NEVER_C = -60, 90  # settings for a machine that only cools or only heats
WARM_C = 24  # nobody opens a window in a room that is cooler than this

OUTPUTS = {
    "operative_temperature": "Zone Operative Temperature",
    "zone_air_temperature": "Zone Mean Air Temperature",
    "zone_radiant_temperature": "Zone Mean Radiant Temperature",
    "relative_humidity": "Zone Air Relative Humidity",
    "cooling_load": "Zone Ideal Loads Supply Air Total Cooling Energy",
    "heating_load": "Zone Ideal Loads Supply Air Total Heating Energy",
    "solar_gain": "Enclosure Windows Total Transmitted Solar Radiation Energy",
    "people_gain": "Zone People Total Heating Energy",
    "lighting": "Zone Lights Electricity Energy",
    "equipment": "Zone Electric Equipment Electricity Energy",
}
OUTDOORS = "Site Outdoor Air Drybulb Temperature"

Point = tuple[float, float, float]


class EnergyPlusFailed(Exception):
    pass


@dataclass
class Zone:
    building: Building
    storey: Storey
    low: float
    room: Room
    area_m2: float  # of the clear floor
    volume_m3: float


@dataclass
class Model:
    data: dict
    thickness: dict[str, float]
    before_c: float  # the outdoor air, on average, in the month before the year starts
    objects: dict[str, dict[str, dict]] = field(default_factory=lambda: defaultdict(dict))
    warnings: list[str] = field(default_factory=list)
    faces: list[Face] = field(default_factory=list)
    rows: dict[int, float] = field(default_factory=lambda: defaultdict(float))

    def add(self, kind: str, name: str, **fields) -> str:
        self.objects[kind][name] = fields
        return name

    def number(self, kind: str, letter: str, **fields) -> str:
        return self.add(kind, f"{letter}{len(self.objects[kind])}", **fields)

    def _once(self, kind: str, name: str, **fields) -> str:
        return name if name in self.objects[kind] else self.add(kind, name, **fields)

    def layer(self, layer: dict) -> str:
        made = self.data["materials"][layer["material_id"]]
        thickness = layer["thickness_m"]
        name = f"{made['id']} {thickness * 1000:g} mm"
        looks = {
            "roughness": "MediumRough", "thermal_absorptance": made["thermal_emittance"],
            "solar_absorptance": made["solar_absorptance"], "visible_absorptance": made["solar_absorptance"],
        }  # fmt: skip
        resistance = made["thermal_resistance"] or thickness / made["conductivity"]
        # EnergyPlus can't follow heat step by step through a thin sheet of metal, which hardly slows any.
        if made["thermal_resistance"] or resistance < 0.001:
            return self._once("Material:NoMass", name, thermal_resistance=max(resistance, 0.001), **looks)
        return self._once(
            "Material", name, thickness=thickness, conductivity=made["conductivity"], density=made["density"],
            specific_heat=max(made["specific_heat"], 100), **looks,
        )  # fmt: skip

    def construction(self, key, *, reverse: bool = False, soil_m: float = 0) -> str:
        made = self.data["constructions"][str(key)]
        if made["kind"] == "glazing":
            glass = self._once(
                "WindowMaterial:SimpleGlazingSystem", f"{key} glass", u_factor=made["u_value"],
                solar_heat_gain_coefficient=made["shgc"], visible_transmittance=made["visible_transmittance"],
            )  # fmt: skip
            return self._once("Construction", str(key), outside_layer=glass)
        layers = [self.layer(layer) for layer in made["layers"]]
        name = str(key)
        if reverse:
            layers, name = layers[::-1], f"{key} reversed"
        if soil_m:
            # The resistance of soil beside a wall, from ASHRAE 90.1-2010 table C6.10.1 as EnergyPlus fits it
            resistance = 0.0607 + 0.3479 * soil_m
            soil = self._once(
                "Material:NoMass", f"Soil {soil_m:.2f} m", roughness="Rough", thermal_resistance=resistance
            )
            layers, name = [soil, *layers], f"{key} below {soil_m:.2f} m"
        places = ("outside_layer", *(f"layer_{n}" for n in range(2, 12)))
        return self._once("Construction", name, **dict(zip(places, layers, strict=False)))

    def surface(
        self, zone: int, kind: str, made: str, corners: Iterable[Point], beyond: str, other=""
    ) -> str:
        air = beyond == "Outdoors"
        fields = {"outside_boundary_condition_object": other} if other else {}
        return self.number(
            "BuildingSurface:Detailed", "S", surface_type=kind, construction_name=made,
            zone_name=f"ZONE{zone}",
            outside_boundary_condition=beyond, sun_exposure="SunExposed" if air else "NoSun",
            wind_exposure="WindExposed" if air else "NoWind", vertices=_vertices(corners), **fields,
        )  # fmt: skip

    def pair(
        self, zones: tuple[int, int], kinds: tuple[str, str], made, corners: list[Point]
    ) -> tuple[str, str]:
        """The two faces of something between two rooms. `corners` and `made` are as seen from the first."""
        count = len(self.objects["BuildingSurface:Detailed"])
        names = f"S{count}", f"S{count + 1}"
        self.surface(zones[0], kinds[0], self.construction(made), corners, "Surface", names[1])
        self.surface(
            zones[1], kinds[1], self.construction(made, reverse=True), corners[::-1], "Surface", names[0]
        )
        return names


def _vertices(corners: Iterable[Point]) -> list[dict]:
    return [
        {f"vertex_{a}_coordinate": round(float(n), 6) for a, n in zip("xyz", p, strict=True)} for p in corners
    ]


def zones(scene: Scene, thickness: dict[str, float]) -> list[Zone]:
    found = []
    for building in scene.buildings:
        for storey, low in floors(building):
            inside = interiors(storey, thickness)
            for room in storey.rooms:
                # A room that its own walls fill is as large as its outline.
                area = inside[room.id].area or outline(room).area
                tall = ceiling_height(building, storey, room, thickness)
                found.append(Zone(building, storey, low, room, area, area * tall))
    return found


def pieces(shape: BaseGeometry) -> Iterator[Polygon]:
    """The same area as shapes without holes or inward corners, listed anticlockwise."""
    for part in shapely.get_parts(shape):
        if not isinstance(part, Polygon) or part.area < 0.01:
            continue
        if _simple(part):
            yield orient(shapely.remove_repeated_points(part, 0.001))
            continue
        parts = list(shapely.get_parts(shapely.constrained_delaunay_triangles(part)))
        joined = True
        while joined:
            joined = False
            for i, one in enumerate(parts):
                for j in range(i + 1, len(parts)):
                    both = unary_union([one, parts[j]])
                    if one.intersection(parts[j]).length > 0.01 and _simple(both):
                        parts[i], joined = both, True
                        del parts[j]
                        break
                if joined:
                    break
        yield from (orient(p) for p in parts)


def _simple(shape: BaseGeometry) -> bool:
    return isinstance(shape, Polygon) and shape.convex_hull.area - shape.area < 1e-6 * max(shape.area, 1)


def _upright(p: tuple, q: tuple, low: float, high: float) -> list[Point]:
    """A rectangle on the line from p to q, seen from its right-hand side."""
    (px, py), (qx, qy) = p, q
    return [(px, py, high), (px, py, low), (qx, qy, low), (qx, qy, high)]


def _level(building: Building, shape: Polygon, z: float) -> list[Point]:
    """Seen from above."""
    return [(*to_site(building, (x, y)), z) for x, y in shape.exterior.coords[:-1]]


def _surfaces(model: Model, found: list[Zone]) -> None:
    numbers = {zone.room.id: n for n, zone in enumerate(found)}
    for number, zone in enumerate(found):
        _walls(model, numbers, number, zone)
    for building in {id(zone.building): zone.building for zone in found}.values():
        levels = floors(building)
        for index, (storey, low) in enumerate(levels):
            below = levels[index - 1][0].rooms if index else []
            above = levels[index + 1][0].rooms if index + 1 < len(levels) else []
            covered = unary_union([outline(room) for room in above])
            carried = unary_union([outline(room) for room in below])
            footing = unary_union([outline(room) for room in storey.rooms]).difference(carried)
            for room in storey.rooms:
                mine, shape = numbers[room.id], outline(room)
                for under in below:
                    for piece in pieces(shape.intersection(outline(under))):
                        corners = _level(building, piece, low)[::-1]
                        pair = (mine, numbers[under.id])
                        model.pair(pair, ("Floor", "Ceiling"), room.floor_construction_id, corners)
                for piece in pieces(shape.difference(carried)):
                    _lowest(model, building, room, mine, piece, low, footing)
                top = low + storey.height_m
                for piece in pieces(shape.difference(covered)):
                    made = model.construction(room.roof_construction_id)
                    # Moved aside by its height, so that no roof's sheets hang over a lower roof: see _apart
                    corners = [(x + 100 * top, y, z) for x, y, z in _level(building, piece, top)]
                    model.surface(mine, "Roof", made, corners, "Outdoors")
                    model.faces.append(_roof_face(building, piece, top, corners))


def _lowest(model: Model, building, room: Room, mine: int, piece: Polygon, low: float, footing) -> None:
    """A floor with no room below: on the ground, or in the air."""
    made = model.construction(room.floor_construction_id)
    corners = _level(building, piece, low)[::-1]
    if low > PLINTH_M:
        model.surface(mine, "Floor", made, corners, "Outdoors")
        return
    # Each floor needs its own patch of ground. Below a basement the open air is too far away to matter.
    rim = piece.boundary.intersection(footing.boundary.buffer(0.02)).length if low > -PLINTH_M / 3 else 0
    # The soil starts as if the room had been this warm for months. Left to itself, EnergyPlus takes the
    # machine's settings for that, and NEVER_C is no room's temperature.
    heat, cool = room.hvac.heating_setpoint_c, room.hvac.cooling_setpoint_c
    start = max(model.before_c if cool is None else min(model.before_c, cool), -99 if heat is None else heat)
    ground = model.number(
        "Foundation:Kiva", "G", wall_height_above_grade=max(low, 0),
        initial_indoor_air_temperature=round(start, 2),
    )  # fmt: skip
    name = model.surface(mine, "Floor", made, corners, "Foundation", ground)
    model.add(
        "SurfaceProperty:ExposedFoundationPerimeter", name, surface_name=name,
        exposed_perimeter_calculation_method="TotalExposedPerimeter",
        total_exposed_perimeter=round(min(rim, piece.length), 3),
    )  # fmt: skip


def buried(zone: Zone, openings: list[Opening]) -> bool:
    """A wall whose middle is below ground, unless it has a window or a door to the outside."""
    return zone.low + zone.storey.height_m / 2 < 0 and not openings


def _walls(model: Model, numbers: dict[str, int], number: int, zone: Zone) -> None:
    building, storey, low, room = zone.building, zone.storey, zone.low, zone.room
    high = low + storey.height_m
    lines = {wall.id: (r, wall, a) for r in storey.rooms for wall, a, _ in edges(r)}
    beyond = stretches(storey)
    for wall, a, b in edges(room):
        along = np.subtract(b, a) / math.dist(a, b)

        def place(at: float, a=a, along=along) -> tuple[float, float]:
            x, y = np.array(a) + along * at
            return to_site(building, (float(x), float(y)))

        for part in beyond[wall.id]:
            if part.end_m - part.start_m < 2 * GAP_M:
                continue
            corners = _upright(place(part.start_m), place(part.end_m), low, high)
            mine = [(o, o.offset_m) for o in wall.openings if _within(part, o.offset_m + o.width_m / 2)]
            if part.room_id is None:
                openings = [o for o, _ in mine]
                if buried(zone, openings):
                    made = model.construction(wall.construction_id, soil_m=min(-low, storey.height_m))
                    model.surface(number, "Wall", made, corners, "Ground")
                    continue
                made = model.construction(wall.construction_id)
                apart = _apart(model, place, part)
                corners = _upright(apart(part.start_m), apart(part.end_m), low, high)
                name = model.surface(number, "Wall", made, corners, "Outdoors")
                holes = [_hole(o, o.offset_m, part, storey) for o in openings]
                whole = (part.start_m, part.end_m, 0, storey.height_m)
                face = model.thickness.get(str(wall.construction_id), 0) / 2
                model.faces.append(_upright_face(place, apart, low, whole, holes, front=face))
                for opening in openings:
                    _outside(model, number, name, zone, wall, opening, part, place, apart)
            elif numbers[part.room_id] > number:
                pair = (number, numbers[part.room_id])
                names = model.pair(pair, ("Wall", "Wall"), wall.construction_id, corners)
                other, theirs, c = lines[part.wall_id or ""]
                if theirs.construction_id != wall.construction_id:
                    model.warnings.append(
                        f"The wall between {room.name} and {other.name} is made of different things on each "
                        f"side. {room.name}'s was used."
                    )
                # The other wall runs the other way. A door may have been drawn from both rooms.
                start = float(np.subtract(c, a) @ along)
                for o in theirs.openings:
                    at = start - o.offset_m - o.width_m
                    twice = any(at < m + mo.width_m and m < at + o.width_m for mo, m in mine)
                    if _within(part, at + o.width_m / 2) and not twice:
                        mine.append((o, at))
                for opening, at in mine:
                    left, right, bottom, top = _hole(opening, at, part, storey)
                    shape = _upright(place(left), place(right), low + bottom, low + top)
                    made = str(opening.construction_id)
                    count = len(model.objects["FenestrationSurface:Detailed"])
                    for n, (base, seen) in enumerate(zip(names, (shape, shape[::-1]), strict=True)):
                        _pane(
                            model, base, model.construction(made, reverse=n == 1 and _solid(model, made)),
                            seen, solid=_solid(model, made),
                            outside_boundary_condition_object=f"O{count + 1 - n}",
                        )  # fmt: skip


def _within(part, at: float) -> bool:
    return part.start_m <= at <= part.end_m


def _solid(model: Model, key) -> bool:
    return model.data["constructions"][str(key)]["kind"] != "glazing"


def _hole(opening: Opening, at: float, part, storey: Storey) -> tuple[float, float, float, float]:
    """Its left, right, bottom and top, kept off the edges of the wall so that some wall is left."""
    return (
        max(at, part.start_m + GAP_M),
        min(at + opening.width_m, part.end_m - GAP_M),
        opening.sill_m,
        min(opening.sill_m + opening.height_m, storey.height_m - GAP_M),
    )


def _frame(model: Model, base: str, opening: Opening, hole, place) -> tuple[float, float]:
    """The frame as two upright strips with its whole area. Returns where that leaves the glass.

    EnergyPlus has an object for frames, but then the warmth that a room's surfaces radiate to the frame goes
    missing from the room's balance. Strips of a solid surface take part in it like any other.
    """
    left, right, bottom, top = hole
    wide, tall = right - left, top - bottom
    glass = max(wide - 2 * FRAME_M, 0) * max(tall - 2 * FRAME_M, 0)
    strip = min((wide * tall - glass) / tall / 2, 0.45 * wide)
    layer = model._once(
        "Material:NoMass",
        f"Frame {opening.frame}",
        roughness="Smooth",
        thermal_resistance=FRAMES[opening.frame],
    )
    made = model._once("Construction", f"Frame {opening.frame}", outside_layer=layer)
    for a, b in ((left, left + strip), (right - strip, right)):
        _pane(model, base, made, _upright(place(a), place(b), bottom, top), solid=True)
    return left + strip, right - strip


def _pane(model: Model, base: str, made: str, corners: list[Point], *, solid: bool, **fields) -> str:
    kind = "Door" if solid else "Window"
    points = {
        f"vertex_{n}_{axis}_coordinate": round(float(value), 6)
        for n, point in enumerate(corners, 1)
        for axis, value in zip("xyz", point, strict=True)
    }
    return model.number(
        "FenestrationSurface:Detailed", "O", surface_type=kind, construction_name=made,
        building_surface_name=base, number_of_vertices=4, **points, **fields,
    )  # fmt: skip


def _outside(
    model: Model, number: int, base: str, zone: Zone, wall: Wall, opening: Opening, part, place, apart
) -> None:
    """A window or door to the outdoors, with its blind."""
    solid = _solid(model, opening.construction_id)
    left, right, bottom, top = hole = _hole(opening, opening.offset_m, part, zone.storey)
    face = model.thickness.get(str(wall.construction_id), 0) / 2
    model.faces.append(_upright_face(place, apart, zone.low, hole, depth=face))
    bottom, top = zone.low + bottom, zone.low + top
    if not solid and opening.frame != "none":
        left, right = _frame(model, base, opening, (left, right, bottom, top), apart)
    made = model.construction(opening.construction_id)
    pane = _pane(model, base, made, _upright(apart(left), apart(right), bottom, top), solid=solid)
    if not solid and opening.blind != "none":
        cloth = model._once("WindowMaterial:Shade", "Blind", **BLIND)
        model.number(
            "WindowShadingControl", "B", zone_name=f"ZONE{number}", shading_device_material_name=cloth,
            shading_type="InteriorShade" if opening.blind == "interior" else "ExteriorShade",
            shading_control_type="OnIfHighSolarOnWindow", setpoint=BLIND_SUN_W_M2,
            fenestration_surfaces=[{"fenestration_surface_name": pane}],
        )  # fmt: skip


# Sun and sky


def _apart(model: Model, place, part) -> Callable[[float], tuple[float, float]]:
    """Where a stretch of outside wall stands in the model: far out, in a row with all that face its way.

    Every wall has sheets in front of it that hold back its share of the light. If walls stood where they do
    in the design, one wall's sheets would also hold back light on its way to the next. Where a wall stands
    makes no other difference to EnergyPlus.
    """
    (px, py), (qx, qy) = place(0), place(1)
    east, north = qx - px, qy - py
    row = round(math.degrees(math.atan2(north, east)))
    first = model.rows[row] - part.start_m
    model.rows[row] += part.end_m - part.start_m + 1
    return lambda at: (north * FAR_M + east * (first + at), -east * FAR_M + north * (first + at))


def _spread(west: float, east: float, south: float, north: float, count: int) -> np.ndarray:
    """Points spread evenly, no two in line, so that a shadow's edge can't slip between their rows."""
    n = np.arange(count)
    x, y = (n + 0.5) / count, (0.5 + n * 0.6180339887) % 1
    return np.column_stack([west + x * (east - west), south + y * (north - south)])


def _count(area_m2: float) -> int:
    return min(max(round(area_m2), 16), 100)


def _upright_face(place, apart, low: float, whole, holes=(), front=0.0, depth=0.0) -> Face:
    """A wall less its openings, or an opening whose glass lies `depth` behind the front of its wall.

    `whole` and `holes` give left, right, bottom and top, along the wall and above the floor.
    """
    (px, py), (qx, qy) = place(0), place(1)
    along, out = np.array([qx - px, qy - py, 0]), np.array([qy - py, px - qx, 0])
    left, right, bottom, top = whole
    # A window lets the sun in, so where its shadow ends matters more than on a wall.
    count = 32 if depth else _count((right - left) * (top - bottom))
    s, z = _spread(left, right, bottom, top, count).T
    shape = box(left, bottom, right, top).difference(unary_union([box(a, c, b, d) for a, b, c, d in holes]))
    if (on := shapely.contains_xy(shape, s, z)).any():
        s, z = s[on], z[on]
    points = np.array([px, py, low]) + np.outer(s, along) + np.outer(z, [0, 0, 1]) + (front + SKIN) * out

    def in_front(at: float, height: float) -> Point:
        x, y = apart(at)
        return x + out[0] * GAP_M, y + out[1] * GAP_M, low + height

    sheets = [[in_front(at, height) for at, height in p.exterior.coords[:-1]] for p in pieces(shape)]
    room = np.column_stack([left - s, right - s, bottom - z, top - z]) if depth else OPEN
    return Face(sheets, points, out, along, depth, room)


def _roof_face(building: Building, piece: Polygon, top: float, corners: list[Point]) -> Face:
    west, south, east, north = piece.bounds
    spots = _spread(west, east, south, north, _count((east - west) * (north - south)))
    spots = spots[shapely.contains_xy(piece, spots)]
    if not len(spots):
        spots = np.array(piece.representative_point().coords)
    points = np.array([(*to_site(building, (a, b)), top + SKIN) for a, b in spots.tolist()])
    return Face([[(x, y, z + GAP_M) for x, y, z in corners]], points, np.array([0.0, 0, 1]))


def _light(model: Model, scene: Scene, weather: Weather, progress) -> np.ndarray:
    """Sheets in front of all that is shaded. Returns how much sun each sheet lets through, step by step."""
    prisms, crowns = obstacles(scene, model.thickness)
    near, trees, warnings = neighbours(model.data["neighbours"])
    model.warnings += warnings
    light = Light(model.faces, [*prisms, *near], [*crowns, *trees])
    lit = light.year(weather, progress)
    # See exposure.save. EnergyPlus looks at the sky at the end of the day, when only these sheets are shut.
    night = model._once(
        "Schedule:Compact", "Shut before midnight", schedule_type_limits_name="ANY",
        data=[{"field": v} for v in ("Through: 12/31", "For: AllDays", "Until: 23:00", 1, "Until: 24:00", 0)],
    )  # fmt: skip
    shaded = []
    for n, (face, sky) in enumerate(zip(model.faces, light.sky(), strict=True)):
        if sky < 0.999:
            for sheet in face.sheets:
                middle = np.mean(sheet, axis=0)
                _sheet(model, middle + math.sqrt(1 - sky) * (np.array(sheet) - middle), night)
        if lit[:, n].min() < 0.999:
            shaded.append(n)
            sun = model.add(
                "Schedule:File", f"Sun {len(shaded) - 1}", schedule_type_limits_name="ANY",
                file_name=SUNLIGHT, column_number=len(shaded) + 1, rows_to_skip_at_top=1,
                minutes_per_item=60 // STEPS,
            )  # fmt: skip
            for sheet in face.sheets:
                _sheet(model, sheet, sun)
    return lit[:, shaded]


def _sheet(model: Model, corners, through: str) -> None:
    """It faces inwards, because EnergyPlus lets a sheet shade only what is behind it."""
    model.number(
        "Shading:Building:Detailed", "H", vertices=_vertices(corners[::-1]),
        transmittance_schedule_name=through,
    )  # fmt: skip


# Clocks


def ahead_minutes(time_zone: str, weather: Weather) -> int:
    """How far the clock on the wall is ahead of the weather file's, leaving out daylight saving time."""
    at = datetime(weather.year, 1, 1, tzinfo=ZoneInfo(time_zone))
    standard = (at.utcoffset() or at - at) - (at.dst() or at - at)
    return round(standard.total_seconds() / 60 - 60 * weather.zone_h)


def is_on(hours: tuple[int, int], minute: int) -> bool:
    """Whether a minute of the day lies between two hours, which may run through midnight."""
    first, last = hours[0] * 60, hours[1] * 60
    return first <= minute < last if first < last else first != last and (minute >= first or minute < last)


def closed_days(closed: str) -> list[str]:
    return {"weekend": ["Saturday", "Sunday"], "sunday": ["Sunday"], "never": []}[closed]


def _schedule(model: Model, hours: tuple[int, int], ahead: int, closed: list[str]) -> str:
    """1 while the clock on the wall is between two hours of an open day, otherwise 0."""
    step = 60 // STEPS
    on = [is_on(hours, (minute + ahead) % 1440) for minute in range(0, 1440, step)]
    data: list[str | float] = ["Through: 12/31"]
    if closed:
        data += [f"For: {' '.join(closed)}", "Until: 24:00", 0]
    data.append("For: AllOtherDays" if closed else "For: AllDays")
    for n, value in enumerate(on):
        if n + 1 == len(on) or on[n + 1] != value:
            until = (n + 1) * step
            data += [f"Until: {until // 60:02}:{until % 60:02}", int(value)]
    name = f"From {hours[0]} to {hours[1]}{' except ' + ' '.join(closed) if closed else ''}"
    return model._once(
        "Schedule:Compact", name, schedule_type_limits_name="ANY", data=[{"field": cell} for cell in data]
    )


def _constant(model: Model, value: float) -> str:
    return model._once(
        "Schedule:Constant", f"Always {value:g}", schedule_type_limits_name="ANY", hourly_value=value
    )


def _inside(model: Model, found: list[Zone], ahead: int) -> None:
    """People, lights, equipment, air and machines."""
    asked = model.data["parameters"]
    always = _constant(model, 1)
    for number, zone in enumerate(found):
        room, name = zone.room, f"ZONE{number}"
        model.add("Zone", name, volume=round(zone.volume_m3, 4), floor_area=round(zone.area_m2, 4))
        hours = asked["hours"][room.use]
        closed = [] if hours["every_day"] else closed_days(asked["closed"])
        used = _schedule(model, tuple(hours["people"]), ahead, closed)
        lit = _schedule(model, tuple(hours["lights"]), ahead, closed)
        here = {"zone_or_zonelist_or_space_or_spacelist_name": name}
        if room.people:
            model.add(
                "People", f"{name} people", **here, number_of_people_schedule_name=used,
                number_of_people_calculation_method="People", number_of_people=room.people,
                fraction_radiant=0.3,
                activity_level_schedule_name=_constant(model, PEOPLE_W.get(room.use, SEATED)),
            )  # fmt: skip
        if room.lighting_w_m2:
            model.add(
                "Lights", f"{name} lights", **here, schedule_name=lit,
                fraction_radiant=LIGHTS["radiant"], fraction_visible=LIGHTS["visible"],
                design_level_calculation_method="LightingLevel",
                lighting_level=room.lighting_w_m2 * zone.area_m2,
            )  # fmt: skip
        if room.equipment_w_m2:
            model.add(
                "ElectricEquipment", f"{name} equipment", **here, schedule_name=used, fraction_radiant=0.3,
                design_level_calculation_method="EquipmentLevel",
                design_level=room.equipment_w_m2 * zone.area_m2,
            )  # fmt: skip
        if room.air_changes_per_hour:
            model.add(
                "ZoneInfiltration:DesignFlowRate", f"{name} air", **here, schedule_name=always,
                design_flow_rate_calculation_method="AirChanges/Hour",
                air_changes_per_hour=room.air_changes_per_hour,
            )  # fmt: skip
        if asked["windows_ach"] and can_open(zone):
            model.add(
                "ZoneVentilation:DesignFlowRate", f"{name} windows", **here, schedule_name=used,
                design_flow_rate_calculation_method="AirChanges/Hour",
                air_changes_per_hour=asked["windows_ach"],
                minimum_indoor_temperature=WARM_C, delta_temperature=0,
            )  # fmt: skip
        if room.hvac.heating_setpoint_c is not None or room.hvac.cooling_setpoint_c is not None:
            _machine(model, name, room, used if asked["hvac_hours"] == "in_use" else always)


def can_open(zone: Zone) -> bool:
    """Whether a room is aired by its windows: it has a way out, and no cooling that would be let out."""
    if zone.room.hvac.cooling_setpoint_c is not None:
        return False
    beyond = stretches(zone.storey)
    return any(
        part.room_id is None and _within(part, o.offset_m + o.width_m / 2)
        for wall in zone.room.walls for o in wall.openings for part in beyond[wall.id]
    )  # fmt: skip


def _machine(model: Model, zone: str, room: Room, running: str) -> None:
    """Heating and cooling that always manage: this finds what a room needs, not what one machine can do."""
    off = _constant(model, 0)
    heat, cool = room.hvac.heating_setpoint_c, room.hvac.cooling_setpoint_c
    model.add(
        "ZoneHVAC:IdealLoadsAirSystem", f"{zone} machine", zone_supply_air_node_name=f"{zone} supply",
        maximum_heating_supply_air_temperature=SUPPLY_C["heating"],
        minimum_cooling_supply_air_temperature=SUPPLY_C["cooling"],
        heating_availability_schedule_name=off if heat is None else running,
        cooling_availability_schedule_name=off if cool is None else running,
        # Air leaves no wetter than air at that temperature can be. Nothing else dries or dampens it.
        dehumidification_control_type="None", humidification_control_type="None",
    )  # fmt: skip
    model.add("ZoneHVAC:EquipmentList", f"{zone} machines", equipment=[{
        "zone_equipment_object_type": "ZoneHVAC:IdealLoadsAirSystem",
        "zone_equipment_name": f"{zone} machine",
        "zone_equipment_cooling_sequence": 1, "zone_equipment_heating_or_no_load_sequence": 1,
    }])  # fmt: skip
    model.add(
        "ZoneHVAC:EquipmentConnections", f"{zone} connections", zone_name=zone,
        zone_conditioning_equipment_list_name=f"{zone} machines",
        zone_air_inlet_node_or_nodelist_name=f"{zone} supply",
        zone_air_node_name=f"{zone} air node", zone_return_air_node_or_nodelist_name=f"{zone} return",
    )  # fmt: skip
    model.add(
        "ThermostatSetpoint:DualSetpoint", f"{zone} settings",
        heating_setpoint_temperature_schedule_name=_constant(model, NEVER_C[0] if heat is None else heat),
        cooling_setpoint_temperature_schedule_name=_constant(model, NEVER_C[1] if cool is None else cool),
    )  # fmt: skip
    model.add(
        "ZoneControl:Thermostat", f"{zone} thermostat", zone_or_zonelist_name=zone,
        control_type_schedule_name=_constant(model, 4),
        control_1_object_type="ThermostatSetpoint:DualSetpoint",
        control_1_name=f"{zone} settings",
    )  # fmt: skip


def _soil(weather: Weather) -> list[float]:
    """Soil beside walls by month. EnergyPlus's rule is the air's monthly average, three months late."""
    monthly = _monthly(weather)
    return [round(monthly[month - 3], 2) for month in range(12)]


def _monthly(weather: Weather) -> list[float]:
    first = np.cumsum([0, *(calendar.monthrange(2025, month)[1] * 24 for month in range(1, 13))])
    return [float(weather["dry_bulb_c"][a:b].mean()) for a, b in pairwise(first)]


def describe(
    data: dict,
    scene: Scene,
    thickness: dict[str, float],
    weather: Weather,
    progress: Callable[[float], None] = lambda share: None,
) -> tuple[dict[str, dict[str, dict]], np.ndarray, list[str]]:
    """The design as EnergyPlus's input, the sunlight to go with it, and what the reader should know."""
    model = Model(data, thickness, _monthly(weather)[-1])
    asked = data["parameters"]
    model.add("Version", "Version 1", version_identifier="26.2")
    model.add(
        "SimulationControl", "Control", do_zone_sizing_calculation="No", do_system_sizing_calculation="No",
        do_plant_sizing_calculation="No", run_simulation_for_sizing_periods="No",
        run_simulation_for_weather_file_run_periods="Yes",
    )  # fmt: skip
    model.add("Building", "Design", terrain=asked["terrain"].capitalize(), solar_distribution="FullExterior")
    model.add(
        "ShadowCalculation", "Shadows", shading_calculation_method="PolygonClipping",
        shading_calculation_update_frequency=1, disable_self_shading_within_shading_zone_groups="Yes",
        disable_self_shading_from_shading_zone_groups_to_other_zones="Yes",
    )  # fmt: skip
    model.add("Output:Diagnostics", "One side", diagnostics=[{"key": "DoNotMirrorDetachedShading"}])
    model.add("Timestep", "Steps", number_of_timesteps_per_hour=STEPS)
    model.add(
        "GlobalGeometryRules", "Rules", starting_vertex_position="UpperLeftCorner",
        vertex_entry_direction="Counterclockwise", coordinate_system="World",
    )  # fmt: skip
    model.add("ScheduleTypeLimits", "ANY")
    model.add(
        "RunPeriod", "Year", begin_month=1, begin_day_of_month=1, begin_year=weather.middles()[4000].year,
        end_month=12, end_day_of_month=31, end_year=weather.middles()[4000].year,
        use_weather_file_holidays_and_special_days="No", use_weather_file_daylight_saving_period="No",
    )  # fmt: skip
    months = [name.lower() for name in calendar.month_name[1:]]
    soil = {f"{month}_ground_temperature": t for month, t in zip(months, _soil(weather), strict=True)}
    model.add("Site:GroundTemperature:BuildingSurface", "SOIL", **soil)
    bright = {f"{month}_ground_reflectance": asked["ground_reflectance"] for month in months}
    model.add("Site:GroundReflectance", "GROUND", **bright)
    # Told to choose for itself, EnergyPlus guesses at ground water from the height above the sea.
    model.add(
        "Foundation:Kiva:Settings",
        "Soil",
        **SOIL,
        deep_ground_boundary_condition="ZeroFlux",
        deep_ground_depth=40,
    )
    found = zones(scene, thickness)
    _surfaces(model, found)
    lit = _light(model, scene, weather, progress)
    _inside(model, found, ahead_minutes(data["time_zone"], weather))
    for n, variable in enumerate((*OUTPUTS.values(), OUTDOORS)):
        model.add("Output:Variable", f"Output {n}", variable_name=variable, reporting_frequency="Hourly")
    files = (
        "eso mtr tabular sqlite json audit space_sizing zone_sizing system_sizing dxf bnd rdd mdd mtd shd dfs"
    )
    model.add(
        "OutputControl:Files", "Files", output_csv="Yes", **{f"output_{name}": "No" for name in files.split()}
    )
    return dict(model.objects), lit, model.warnings


def plain(weather: Weather, text: str) -> str:
    """The weather file with a plain header and without 29 February, so every file reads the same way."""
    rows = [line for line in text.splitlines() if line.strip()][8:]
    rows = [row for row in rows if [cell.strip().lstrip("0") for cell in row.split(",")[1:3]] != ["2", "29"]]
    weekday = calendar.day_name[datetime(weather.middles()[4000].year, 1, 1).weekday()]
    head = [
        f"LOCATION,Site,-,-,-,-,{weather.latitude},{weather.longitude},{weather.zone_h},{weather.elevation_m}",
        "DESIGN CONDITIONS,0", "TYPICAL/EXTREME PERIODS,0", "GROUND TEMPERATURES,0",
        "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0", "COMMENTS 1,", "COMMENTS 2,",
        f"DATA PERIODS,1,1,Data,{weekday},1/1,12/31",
    ]  # fmt: skip
    return "\n".join([*head, *rows]) + "\n"


def messages(folder: Path) -> str:
    file = folder / "eplusout.err"
    return file.read_text(errors="replace") if file.exists() else ""


def run(
    model: dict[str, dict[str, dict]], weather_text: str, folder: Path, progress: Callable[[float], None]
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Every output as (hours, rooms), and the air outdoors by the hour. Energy is given as power, in W."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "in.epJSON").write_text(json.dumps(model))
    (folder / "in.epw").write_text(plain(read_epw(weather_text), weather_text))
    command = [str(HOME / "energyplus"), "-w", "in.epw", "in.epJSON"]
    with subprocess.Popen(  # noqa: S603 -- our own command; nothing in it comes from customers
        command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
    ) as running:
        said = []
        for line in running.stdout or ():
            said.append(line)
            if at := re.match(r"Continuing Simulation at (\d\d)/(\d\d)", line):
                progress((int(at[1]) - 1 + int(at[2]) / 31) / 12)
    if running.returncode != 0 or not (folder / "eplusout.csv").exists():
        trouble = re.findall(r"\*\* (?:Severe|Fatal|   ~~~) .*", messages(folder)) or said
        raise EnergyPlusFailed("\n".join(trouble)[:4000])
    return read(folder / "eplusout.csv", len(model["Zone"]))


def read(file: Path, rooms: int) -> tuple[dict[str, np.ndarray], np.ndarray]:
    with file.open() as lines:
        titles = next(lines).strip().split(",")
    table = np.loadtxt(file, delimiter=",", skiprows=1, usecols=range(1, len(titles)), ndmin=2)
    if len(table) != HOURS or not np.isfinite(table).all():
        raise EnergyPlusFailed(f"The results have {len(table)} hours, or values that are not numbers.")
    # A room without people, a window or a machine has no column for them.
    found = {name: np.zeros((HOURS, rooms)) for name in OUTPUTS}
    names = {title: name for name, title in OUTPUTS.items()}
    outdoors = None
    for column, title in enumerate(titles[1:]):
        # Like "ZONE3 MACHINE:Zone Ideal Loads Supply Air Total Cooling Energy [J](Hourly)"
        what = re.match(r"([^:]*):(.*) \[(.*)\]", title)
        if what is None:
            raise EnergyPlusFailed(f"There is a result we can't read: {title[:200]}")
        values = table[:, column] / (3600 if what[3] == "J" else 1)
        if what[2] == OUTDOORS:
            outdoors = values
        else:
            found[names[what[2]]][:, int(what[1].split()[0].removeprefix("ZONE"))] = values
    if outdoors is None:
        raise EnergyPlusFailed("The results have no outdoor temperature.")
    return found, outdoors
