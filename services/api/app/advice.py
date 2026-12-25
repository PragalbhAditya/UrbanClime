"""Suggestions for a design: rules anyone can read, applied to its real geometry and results.

A suggestion says in words what it should bring, never a number: only a simulation of the changed design can
tell that. The thresholds are our own judgement.
"""

import math
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from shapely import STRtree, contains_xy, dwithin, get_coordinates, get_parts, points, prepare
from shapely.geometry import MultiPoint
from shapely.ops import unary_union

from app import library
from app.comparison import GREEN, LIVED_IN, covers, exposed_roofs
from app.library import Construction, Material
from app.scene import (
    Block,
    Building,
    Opening,
    Room,
    Scene,
    Stretch,
    Tree,
    Wall,
    edges,
    facing_deg,
    footprint,
    problems,
    stretches,
)

LEAKY_ROOF = 1.0  # W/(m²K)
DARK = 0.6  # share of sunlight absorbed
HOT_GLASS = 0.6  # share of the sun's heat let in
SHADE_M = 0.3  # an overhang or fin this deep counts
NEW_SHADE_M = 0.6
ENOUGH_DAYLIGHT = 55  # % of the floor: "nominally accepted" in IES LM-83
TREE = {"height_m": 6, "crown_m": 4, "crown_base_m": 2, "light_through": 0.03}  # as the studio plants them
APART_M, FROM_WALL_M, MOST_TREES = 5, 3, 12

_ID = {c.name: c.id for c in library.CONSTRUCTIONS}
WHITE = {
    _ID["Concrete roof, 150 mm"]: _ID["Concrete roof, white coated"],
    _ID["Insulated concrete roof"]: _ID["Insulated concrete roof, white coated"],
}
INSULATED = {_ID["Concrete roof, white coated"]: _ID["Insulated concrete roof, white coated"]}
LOW_E = _ID["Double glazing, low-e with air"]
COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]


@dataclass
class Case:
    scene: Scene
    plot: Any | None  # in the design's metres
    constructions: dict[uuid.UUID, Construction]
    materials: dict[uuid.UUID, Material]
    surfaces: dict[str, uuid.UUID]  # what each kind of thing on the site starts with
    results: dict[str, dict[str, Any]]  # summaries of finished studies of this very version


@dataclass
class Suggestion:
    key: str
    short: str  # for the name of the design it makes
    title: str
    why: str
    expect: str
    trade_off: str
    confidence: Literal["well_known", "depends"]
    evidence: list[str]
    objects: list[str]
    scene: Scene | None = field(default=None, repr=False)  # with the change made. None: only advice


@dataclass
class Glass:
    building: Building
    room: Room
    wall: Wall
    opening: Opening
    facing: float
    outside: Stretch

    @property
    def area(self) -> float:
        return self.opening.width_m * self.opening.height_m


def suggest(case: Case) -> list[Suggestion]:
    made = (rule(case) for rule in RULES)
    # A change that would leave the design impossible to build isn't offered.
    return [s for s in made if s and not (s.scene and problems(s.scene))]


# What the rules look at


def _windows(scene: Scene) -> Iterator[Glass]:
    """Every window to the outdoors in a room people spend time in."""
    for building in scene.buildings:
        for storey in building.storeys:
            beyond = stretches(storey)
            for room in storey.rooms:
                if room.use not in LIVED_IN:
                    continue
                for wall, a, b in edges(room):
                    for hole in wall.openings:
                        middle = hole.offset_m + hole.width_m / 2
                        at = next((s for s in beyond[wall.id] if s.start_m <= middle <= s.end_m), None)
                        if hole.kind == "window" and at and at.room_id is None:
                            yield Glass(building, room, wall, hole, facing_deg(building, a, b), at)


def _lived_in(scene: Scene) -> list[tuple[Building, Room]]:
    every = ((b, r) for b in scene.buildings for s in b.storeys for r in s.rooms)
    return [(b, r) for b, r in every if r.use in LIVED_IN]


def _from_sun_side(facing: float, latitude: float) -> float:
    """Degrees between where something faces and where the sun stands at noon."""
    noon = 180 if latitude >= 0 else 0
    return abs((facing - noon + 180) % 360 - 180)


def _heat(case: Case, rooms: list[str]) -> list[str]:
    """What the heat study of this version found in these rooms."""
    found = [r for r in case.results.get("energy", {}).get("rooms", []) if r["room_id"] in rooms]
    worst = max(found, key=lambda r: r["hot_hours_in_use"], default=None)
    if worst is None or not worst["hot_hours_in_use"]:
        return []
    hours = f"{worst['hot_hours_in_use']:,}"
    return [f"Heat study: {worst['name']} is too hot for {hours} h a year of the time it is used."]


def _names(rooms: list[str]) -> str:
    unique = list(dict.fromkeys(rooms))
    if len(unique) > 3:
        unique[3:] = [f"{len(unique) - 3} more"]
    *others, last = unique
    return f"{', '.join(others)} and {last}" if others else last


# The rules


def shade_windows(case: Case) -> Suggestion | None:
    new, latitude = case.scene.model_copy(deep=True), case.scene.origin.latitude
    bare = []
    for glass in _windows(new):
        off, window = _from_sun_side(glass.facing, latitude), glass.opening
        needs_fins = off > 45
        roofed, finned = window.overhang_m >= SHADE_M, window.fin_m >= SHADE_M
        if off > 135 or window.blind == "exterior" or (roofed and (finned or not needs_fins)):
            continue
        window.overhang_m = max(window.overhang_m, NEW_SHADE_M)
        if needs_fins:
            window.fin_m = max(window.fin_m, NEW_SHADE_M)
        bare.append(glass)
    if not bare:
        return None
    sides = sorted({COMPASS[round(g.facing / 45) % 8] for g in bare})
    return Suggestion(
        key="shade_windows",
        short="shaded windows",
        title="Shade the windows that get the sun",
        why="Sunlight that is stopped outside the glass never becomes heat in the room.",
        expect="Less heat from the sun, so cooler rooms or less cooling.",
        trade_off="Less daylight and less winter sun. The overhangs have to be built.",
        confidence="well_known",
        evidence=[
            f"{len(bare)} window{'s' if len(bare) > 1 else ''}, {sum(g.area for g in bare):.1f} m² of glass, "
            f"face {_names(sides)} without enough shade: {_names([g.room.name for g in bare])}.",
            *_heat(case, [g.room.id for g in bare]),
        ],
        objects=[g.opening.id for g in bare],
        scene=new,
    )


def insulate_roof(case: Case) -> Suggestion | None:
    new = case.scene.model_copy(deep=True)
    changed, area, old, better = [], 0.0, set(), set()
    for room, bare in exposed_roofs(new):
        roof = case.constructions[room.roof_construction_id]
        if room.use not in LIVED_IN or roof.u_value <= LEAKY_ROOF:
            continue
        room.roof_construction_id = INSULATED.get(roof.id, _ID["Insulated concrete roof"])
        better.add(case.constructions[room.roof_construction_id].u_value)
        old.add(roof.u_value)
        changed.append(room)
        area += bare
    if not changed:
        return None
    return Suggestion(
        key="insulate_roof",
        short="insulated roof",
        title="Insulate the roof",
        why="In summer a flat roof gets more sun than any wall, and a bare slab passes that heat on.",
        expect="Cooler rooms under the roof by day and in the evening, and less cooling.",
        trade_off="Costs more, and makes the roof about ten centimetres thicker. On clear nights the rooms "
        "lose less heat too.",
        confidence="well_known",
        evidence=[
            f"{area:.0f} m² of roof over {_names([r.name for r in changed])} lets through "
            f"{max(old):.2f} W/(m²K). With insulation it would be {max(better):.2f}.",
            *_heat(case, [r.id for r in changed]),
        ],
        objects=[r.id for r in changed],
        scene=new,
    )


def white_roof(case: Case) -> Suggestion | None:
    new = case.scene.model_copy(deep=True)
    dark, absorbs, possible = [], 0.0, False
    for room, _ in exposed_roofs(new):
        roof = case.constructions[room.roof_construction_id]
        outer = case.materials[roof.layers[0].material_id].solar_absorptance if roof.layers else 0
        if room.use not in LIVED_IN or outer < DARK:
            continue
        dark.append(room)
        absorbs = max(absorbs, outer)
        if roof.id in WHITE:
            room.roof_construction_id, possible = WHITE[roof.id], True
    if not dark:
        return None
    white = next(m for m in library.MATERIALS if m.name == "Cement plaster, white coated")
    return Suggestion(
        key="white_roof",
        short="white roof",
        title="Paint the roof white",
        why="A white roof sends most sunlight back instead of taking it in.",
        expect="A cooler roof, so cooler rooms below it. It helps most where there is little insulation.",
        trade_off="Needs cleaning and a new coat every few years. Rooms get a little cooler in winter too.",
        confidence="well_known",
        evidence=[
            f"The roof over {_names([r.name for r in dark])} takes in {100 * absorbs:.0f} % of the sunlight. "
            f"A white coating takes in {100 * white.solar_absorptance:.0f} % after three years outdoors.",
            *_heat(case, [r.id for r in dark]),
        ],
        objects=[r.id for r in dark],
        scene=new if possible else None,
    )


def better_glass(case: Case) -> Suggestion | None:
    new = case.scene.model_copy(deep=True)
    clear = [
        g for g in _windows(new) if (case.constructions[g.opening.construction_id].shgc or 0) >= HOT_GLASS
    ]
    if not clear:
        return None
    lets_in = max(case.constructions[g.opening.construction_id].shgc or 0 for g in clear)
    for glass in clear:
        glass.opening.construction_id = LOW_E
    low = case.constructions[LOW_E].shgc
    return Suggestion(
        key="better_glass",
        short="better glass",
        title="Use glass that keeps heat out",
        why="Clear single glass lets in most of the sun's heat, and heat from the air as well.",
        expect="Less heat through the windows, with nearly as much light.",
        trade_off="Double glazing costs more, and its frames are heavier. Shade outside the window "
        "stops more heat, so try that first.",
        confidence="well_known",
        evidence=[
            f"{sum(g.area for g in clear):.1f} m² of glass in {_names([g.room.name for g in clear])} lets in "
            f"{lets_in:.2f} of the sun's heat. Low-e double glazing lets in {low:.2f}.",
            *_heat(case, [g.room.id for g in clear]),
        ],
        objects=[g.opening.id for g in clear],
        scene=new,
    )


def turn_building(case: Case) -> Suggestion | None:
    glass: dict[str, list[Glass]] = {}
    for one in _windows(case.scene):
        glass.setdefault(one.building.id, []).append(one)
    others = [covers(b) for b in case.scene.buildings]
    others += [footprint(o) for o in case.scene.objects if o.kind not in GREEN | {"paving"}]
    tree = STRtree(others)
    for index, building in enumerate(case.scene.buildings):
        mine = glass.get(building.id, [])
        sideways = sum(g.area for g in mine if 45 < _from_sun_side(g.facing, 0) < 135)
        total = sum(g.area for g in mine)
        if sideways <= total / 2:
            continue
        moved, before = building.model_copy(), covers(building)
        cx, cy = before.centroid.coords[0]
        x, y = building.position
        moved.position = (round(cx - (y - cy), 4), round(cy + (x - cx), 4))
        moved.rotation_deg = (building.rotation_deg + 90 + 180) % 360 - 180
        after = covers(moved)
        if case.plot is not None and after.difference(case.plot).area > 0.01:
            continue
        near = [others[i] for i in tree.query(after) if i != index]
        if any(after.intersection(o).area > before.intersection(o).area + 0.1 for o in near):
            continue
        new = case.scene.model_copy(deep=True)
        new.buildings[index] = moved
        return Suggestion(
            key="turn_building",
            short="turned a quarter",
            title=f"Turn {building.name or 'the building'} a quarter",
            why="In the east and west the sun stands low, shines straight into windows, and is hard to keep "
            "out. To the north and south it is easier.",
            expect="Less sun in the rooms in the morning and the afternoon.",
            trade_off="Changes the views, the entrance and the garden around it.",
            confidence="depends",
            evidence=[
                f"{sideways:.1f} of its {total:.1f} m² of windows face east or west.",
                "Turned, it still fits on the plot."
                if case.plot is not None
                else "There is no plot yet, so nobody checked whether it still fits.",
                *_heat(case, [g.room.id for g in mine]),
            ],
            objects=[building.id],
            scene=new,
        )
    return None


def plant_trees(case: Case) -> Suggestion | None:
    scene = case.scene
    gardens = [o for o in scene.objects if o.kind in GREEN]
    green = unary_union([footprint(o) for o in gardens])
    buildings = unary_union([covers(b) for b in scene.buildings])
    open_ground = green.difference(buildings)
    if case.plot is not None:
        open_ground = open_ground.intersection(case.plot)
    # Where outlines only touch, what is left holds lines too. Those have no edge to stay away from.
    open_ground = unary_union([part for part in get_parts(open_ground) if part.area])
    trees = [o for o in scene.objects if isinstance(o, Tree)]
    crowns = unary_union([footprint(t) for t in trees])
    if open_ground.area < 1 or crowns.intersection(open_ground).area >= 0.3 * open_ground.area:
        return None
    things = [footprint(o) for o in scene.objects if o.kind not in GREEN and o.kind != "tree"]
    places = _spread(
        open_ground,
        away_from=[
            (open_ground.boundary, 1),
            (buildings, FROM_WALL_M),
            (unary_union(things), 1),
            (MultiPoint([t.position for t in trees]), APART_M),
        ],
    )
    if not places:
        return None
    new = scene.model_copy(deep=True)
    for n, place in enumerate(places, 1):
        new.objects.append(
            Tree(
                id=str(uuid.uuid4()), name=f"New tree {n}", shape="tree", kind="tree", position=place, **TREE
            )
        )
    outdoors = case.results.get("outdoor")
    stress = outdoors and outdoors["strong_heat_stress_mean_h"]
    return Suggestion(
        key="plant_trees",
        short="more trees",
        title="Plant trees in the garden",
        why="On a sunny day, shade keeps most of the sun's heat off the people under it.",
        expect="More shade on the ground, so less heat stress there on a hot day.",
        trade_off="Trees take years to grow, and need water and care. The study sees them as grown.",
        confidence="depends",
        evidence=[
            f"Crowns cover {100 * crowns.intersection(open_ground).area / open_ground.area:.0f} % of the "
            f"{open_ground.area:.0f} m² of lawn and garden. There is room for {len(places)} more.",
            *(
                [f"Outdoor study: strong heat stress for {stress:.1f} h that day, on average."]
                if stress
                else []
            ),
        ],
        objects=[o.id for o in gardens],
        scene=new,
    )


def _spread(ground: Any, away_from: list[tuple[Any, float]]) -> list[tuple[float, float]]:
    """Places inside this ground, as far from one another as they can be."""
    x0, y0, x1, y1 = ground.bounds
    step = max(0.5, math.sqrt((x1 - x0) * (y1 - y0) / 10_000))
    x, y = np.meshgrid(np.arange(x0 + step / 2, x1, step), np.arange(y0 + step / 2, y1, step))
    spots = np.column_stack([x.ravel(), y.ravel()])
    prepare(ground)
    spots = spots[contains_xy(ground, spots)]
    # Growing a tangled outline takes seconds. Measuring from the places to it doesn't.
    for thing, metres in away_from:
        prepare(thing)
        spots = spots[~dwithin(thing, points(spots), metres)]
    found: list[tuple[float, float]] = []
    distance = np.full(len(spots), np.inf)
    while len(spots) and len(found) < MOST_TREES:
        # The first is the one nearest to the middle.
        next_one = int(distance.argmax()) if found else int(np.hypot(*(spots - spots.mean(0)).T).argmin())
        if found and distance[next_one] < APART_M:
            break
        px, py = spots[next_one]
        found.append((round(float(px), 3), round(float(py), 3)))
        distance = np.minimum(distance, np.hypot(*(spots - spots[next_one]).T))
    return found


def shade_parking(case: Case) -> Suggestion | None:
    scene = case.scene
    above = [
        footprint(o) for o in scene.objects if isinstance(o, Tree) or (isinstance(o, Block) and o.clearance_m)
    ]
    cover = unary_union(above)
    buildings = unary_union([covers(b) for b in scene.buildings])
    new = scene.model_copy(deep=True)
    sunny = []
    for thing in scene.objects:
        shape = footprint(thing)
        if thing.kind != "parking" or cover.intersection(shape).area >= shape.area / 2:
            continue
        a, b, c = get_coordinates(shape.minimum_rotated_rectangle)[:3]
        length, width = math.dist(a, b), math.dist(b, c)
        middle = (a + c) / 2
        roof = Block(
            id=str(uuid.uuid4()), name="Shade over the parking", shape="block", kind="canopy",
            position=(round(float(middle[0]), 4), round(float(middle[1]), 4)),
            rotation_deg=round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), 4),
            length_m=round(length, 4), width_m=round(width, 4), height_m=2.7, clearance_m=2.5,
            material_id=case.surfaces["canopy"],
        )  # fmt: skip
        # A roof over an odd shape would cover much that isn't parking, or a building.
        if length * width > 1.3 * shape.area or footprint(roof).intersection(buildings).area > 0.1:
            continue
        new.objects.append(roof)
        sunny.append(thing)
    if not sunny:
        return None
    return Suggestion(
        key="shade_parking",
        short="shaded parking",
        title="Put a roof over the parking",
        why="Asphalt and paving in the sun get far hotter than the air, and so do cars standing on them.",
        expect="Shade for people and cars, and a cooler surface.",
        trade_off="The roof has to be paid for and kept up, and its posts take space. It could carry solar "
        "panels.",
        confidence="well_known",
        evidence=[f"{sum(footprint(o).area for o in sunny):.0f} m² of parking has no shade over most of it."],
        objects=[o.id for o in sunny],
        scene=new,
    )


def wider_windows(case: Case) -> Suggestion | None:
    study = case.results.get("daylight")
    if not study:
        return None
    dark = {
        r["room_id"]: r for r in study["frames"][0]["rooms"] if (r.get("sda_percent") or 0) < ENOUGH_DAYLIGHT
    }
    new = case.scene.model_copy(deep=True)
    widened = []
    for glass in _windows(new):
        if glass.room.id not in dark:
            continue
        window = glass.opening
        left, right = window.offset_m, window.offset_m + window.width_m
        others = [(o.offset_m, o.offset_m + o.width_m) for o in glass.wall.openings if o is not window]
        lowest = max([glass.outside.start_m, *(end for _, end in others if end <= left)]) + 0.1
        highest = min([glass.outside.end_m, *(start for start, _ in others if start >= right)]) - 0.1
        more = window.width_m / 4  # on each side
        left, right = max(min(left, lowest), left - more), min(max(right, highest), right + more)
        if right - left > window.width_m + 0.1:
            window.offset_m, window.width_m = round(left, 4), round(right - left, 4)
            widened.append(glass)
    if not widened:
        return None
    rooms = {g.room.id: dark[g.room.id] for g in widened}
    darkest = min(rooms.values(), key=lambda r: r["sda_percent"] or 0)
    return Suggestion(
        key="wider_windows",
        short="wider windows",
        title="Widen the windows of dark rooms",
        why="Light reaches further into a room through a wider window.",
        expect="More of the floor with enough daylight, and lamps on for less of the day.",
        trade_off="More glass lets in more heat. Shade it, and run the heat study again too.",
        confidence="well_known",
        evidence=[
            f"Daylight study: only {darkest['sda_percent'] or 0:.0f} % of {darkest['name']} gets enough "
            f"daylight. {ENOUGH_DAYLIGHT} % is commonly asked for."
        ],
        objects=[g.opening.id for g in widened],
        scene=new,
    )


def no_window(case: Case) -> Suggestion | None:
    dark = [
        r
        for _, r in _lived_in(case.scene)
        if not any(o.kind == "window" for w in r.walls for o in w.openings)
    ]
    if not dark:
        return None
    return Suggestion(
        key="no_window",
        short="",
        title="Give every room a window",
        why="Without a window a room gets no daylight, and no fresh air when the power is out.",
        expect="Daylight, a view and air.",
        trade_off="A window lets in heat, so choose a side that is easy to shade.",
        confidence="well_known",
        evidence=[f"No window in {_names([r.name for r in dark])}."],
        objects=[r.id for r in dark],
    )


def cross_ventilation(case: Case) -> Suggestion | None:
    faces: dict[str, list[float]] = {}
    for glass in _windows(case.scene):
        faces.setdefault(glass.room.id, []).append(glass.facing)

    def apart(a: float, b: float) -> float:
        return abs((a - b + 180) % 360 - 180)

    beyond = {
        id: parts for b in case.scene.buildings for s in b.storeys for id, parts in stretches(s).items()
    }
    found = []
    for building, room in _lived_in(case.scene):
        windows = faces.get(room.id)
        if not windows or any(apart(windows[0], f) >= 60 for f in windows):
            continue
        outside = [
            facing_deg(building, a, b)
            for wall, a, b in edges(room)
            if any(p.room_id is None and p.end_m - p.start_m > 1 for p in beyond[wall.id])
        ]
        if any(apart(windows[0], f) >= 60 for f in outside):
            found.append(room)
    if not found:
        return None
    return Suggestion(
        key="cross_ventilation",
        short="",
        title="Let air pass through",
        why="Air moves through a room when it can come in on one side and leave on another.",
        expect="More air moving in the evening, which feels cooler and carries heat away.",
        trade_off="More openings to shade and to keep insects and noise out of.",
        confidence="depends",
        evidence=[
            f"{_names([r.name for r in found])}: all windows face one way, though there is another "
            "outside wall.",
            "Wind isn't simulated here, so no study can show how much it helps.",
        ],
        objects=[r.id for r in found],
    )


RULES: list[Callable[[Case], Suggestion | None]] = [
    shade_windows, insulate_roof, white_roof, better_glass, turn_building, plant_trees, shade_parking,
    wider_windows, no_window, cross_ventilation,
]  # fmt: skip
