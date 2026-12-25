"""The design itself, as data. Everything is in metres; Three.js only draws it.

Axes: x is east, y is true north, z is up, measured from the design's origin. Inside a building, x and y are
the building's own axes: turn by `rotation_deg` (anticlockwise from above), then move by `position`.

A room is a closed outline of walls, listed anticlockwise from above. Each wall runs from its own start to the
next wall's start, and its length is measured along its centre line. Two rooms share a wall where their
outlines touch, so whether a wall is outside or inside is worked out, never typed in.
"""

import math
import uuid
from collections import defaultdict
from collections.abc import Iterator
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from shapely import STRtree, box, get_coordinates, linestrings
from shapely.affinity import affine_transform, rotate, translate
from shapely.geometry import LineString, Point, Polygon
from shapely.validation import explain_validity

TOLERANCE_M = 0.01  # closer than this counts as touching
MAX_ROOMS = 3000
MAX_WALLS = 20_000
MAX_OPENINGS = 20_000
MAX_CLOSE_PAIRS = 1_000_000
MAX_CORNERS = 50_000
MAX_OBJECTS = 5000
# Pairs of edges whose boxes meet. At this many, merging outlines takes about a second.
MAX_CROSSINGS = 3_000_000
MAX_ROAD_CROSSINGS = 50_000  # of roads and paths, which have to be given a width first

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{8,40}$")]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=120, pattern=r"^[^\x00-\x1f\x7f]*$")
]
Metres = Annotated[float, Field(ge=-20_000, le=20_000, allow_inf_nan=False)]
Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
XY = tuple[Metres, Metres]


def number(ge: float, le: float):
    return Field(ge=ge, le=le, allow_inf_nan=False)


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpeningKind(StrEnum):
    WINDOW = "window"
    DOOR = "door"


class Frame(StrEnum):
    NONE = "none"
    ALUMINIUM = "aluminium"
    STEEL = "steel"
    WOOD = "wood"
    UPVC = "upvc"


class Blind(StrEnum):
    NONE = "none"
    INTERIOR = "interior"
    EXTERIOR = "exterior"


class RoomUse(StrEnum):
    BEDROOM = "bedroom"
    LIVING = "living"
    KITCHEN = "kitchen"
    BATHROOM = "bathroom"
    STUDY = "study"
    OFFICE = "office"
    CLASSROOM = "classroom"
    CONFERENCE = "conference"
    LABORATORY = "laboratory"
    CORRIDOR = "corridor"
    UTILITY = "utility"
    STAIRS = "stairs"
    LIFT = "lift"
    OTHER = "other"


class Opening(Part):
    id: Id
    kind: OpeningKind
    offset_m: Annotated[float, number(0, 1000)]  # from the wall's start to the nearer edge
    width_m: Annotated[float, number(0.1, 100)]
    height_m: Annotated[float, number(0.1, 30)]
    sill_m: Annotated[float, number(0, 30)]  # height of its lower edge above the floor
    construction_id: uuid.UUID
    frame: Frame = Frame.NONE
    overhang_m: Annotated[float, number(0, 10)] = 0
    fin_m: Annotated[float, number(0, 10)] = 0  # depth of a vertical fin on each side
    blind: Blind = Blind.NONE


class Wall(Part):
    id: Id
    start: XY
    construction_id: uuid.UUID
    openings: Annotated[list[Opening], Field(max_length=100)] = []


class Hvac(Part):
    """What the thermal model is told. `None` means that side is off."""

    heating_setpoint_c: Annotated[float, number(5, 35)] | None = None
    cooling_setpoint_c: Annotated[float, number(10, 40)] | None = None


class Room(Part):
    id: Id
    name: Label
    use: RoomUse = RoomUse.OTHER
    walls: Annotated[list[Wall], Field(min_length=3, max_length=200)]
    floor_construction_id: uuid.UUID
    roof_construction_id: uuid.UUID  # used only where nothing is built above
    people: Annotated[float, number(0, 10_000)] = 0
    lighting_w_m2: Annotated[float, number(0, 500)] = 0
    equipment_w_m2: Annotated[float, number(0, 5000)] = 0
    air_changes_per_hour: Annotated[float, number(0, 100)] = 0.5
    hvac: Hvac = Hvac()


class Storey(Part):
    id: Id
    name: Label
    level: Annotated[int, Field(ge=-20, le=300)]  # 0 is the ground floor, below that are basements
    height_m: Annotated[float, number(1.5, 50)]  # floor to floor
    rooms: Annotated[list[Room], Field(max_length=500)]


class Building(Part):
    id: Id
    name: Label
    position: XY
    rotation_deg: Annotated[float, number(-360, 360)] = 0
    base_m: Annotated[float, number(-100, 1000)] = 0  # ground floor above the site's ground level
    storeys: Annotated[list[Storey], Field(min_length=1, max_length=150)]


class SitePart(Part):
    id: Id
    name: Label


class Area(SitePart):
    """Flat ground inside an outline. Where two areas or strips overlap, the later one lies on top."""

    shape: Literal["area"]
    kind: Literal["lawn", "garden", "paving", "parking", "water", "pool"]
    points: Annotated[list[XY], Field(min_length=3, max_length=500)]
    material_id: uuid.UUID


class Strip(SitePart):
    """Something that follows a line, with square ends and rounded corners. Flat unless it has a height."""

    shape: Literal["strip"]
    kind: Literal["road", "footpath", "driveway", "boundary_wall"]
    points: Annotated[list[XY], Field(min_length=2, max_length=500)]
    width_m: Annotated[float, number(0.05, 100)]
    height_m: Annotated[float, number(0, 20)] = 0
    material_id: uuid.UUID


class Tree(SitePart):
    """The crown is an ellipsoid between `crown_base_m` and the top. `light_through` is the share of direct
    sunlight that passes through it."""

    shape: Literal["tree"]
    kind: Literal["tree"]
    position: XY
    height_m: Annotated[float, number(0.5, 100)]
    crown_m: Annotated[float, number(0.2, 60)]  # diameter
    crown_base_m: Annotated[float, number(0, 90)]
    light_through: Share


class Block(SitePart):
    """A box, or a flat roof on posts when it has `clearance_m` under it."""

    shape: Literal["block"]
    kind: Literal["structure", "canopy", "solar_carport", "seating", "street_furniture"]
    position: XY  # its middle
    rotation_deg: Annotated[float, number(-360, 360)] = 0
    length_m: Annotated[float, number(0.05, 500)]
    width_m: Annotated[float, number(0.05, 500)]
    height_m: Annotated[float, number(0.05, 300)]  # of its top
    clearance_m: Annotated[float, number(0, 290)] = 0
    material_id: uuid.UUID


SiteObject = Annotated[Area | Strip | Tree | Block, Field(discriminator="shape")]


class Origin(Part):
    longitude: Annotated[float, number(-180, 180)]
    latitude: Annotated[float, number(-85, 85)]


class Scene(Part):
    schema_version: Literal[1] = 1
    origin: Origin
    buildings: Annotated[list[Building], Field(max_length=200)] = []
    objects: Annotated[list[SiteObject], Field(max_length=MAX_OBJECTS)] = []


def to_site(building: Building, point: XY) -> XY:
    """From the building's own axes to the site's: metres east and north of the design's origin."""
    turn = math.radians(building.rotation_deg)
    x, y = point
    return (
        building.position[0] + x * math.cos(turn) - y * math.sin(turn),
        building.position[1] + x * math.sin(turn) + y * math.cos(turn),
    )


def on_site(building: Building, shape: Any) -> Any:
    """A shape in the building's own axes, moved to where it stands."""
    (ox, oy), (ax, ay), (bx, by) = (to_site(building, p) for p in ((0, 0), (1, 0), (0, 1)))
    return affine_transform(shape, [ax - ox, bx - ox, ay - oy, by - oy, ox, oy])


def facing_deg(building: Building, start: XY, end: XY) -> float:
    """The compass direction a wall's outer side faces, clockwise from true north."""
    (ax, ay), (bx, by) = to_site(building, start), to_site(building, end)
    return math.degrees(math.atan2(by - ay, ax - bx)) % 360


class Stretch(BaseModel):
    """Part of a wall with the same thing on its other side: another room, or the outdoors when None."""

    start_m: float
    end_m: float
    room_id: str | None = None
    wall_id: str | None = None


class Problem(BaseModel):
    object_id: str
    message: str


def outline(room: Room) -> Polygon:
    return Polygon([wall.start for wall in room.walls])


def footprint(thing: Area | Strip | Tree | Block) -> Polygon:
    """The ground something covers, seen from above, in the site's metres."""
    if isinstance(thing, Area):
        return Polygon(thing.points)
    if isinstance(thing, Strip):
        return LineString(thing.points).buffer(thing.width_m / 2, cap_style="flat")
    if isinstance(thing, Tree):
        return Point(thing.position).buffer(thing.crown_m / 2)
    half = (thing.length_m / 2, thing.width_m / 2)
    return translate(
        rotate(box(-half[0], -half[1], *half), thing.rotation_deg, origin=(0, 0)), *thing.position
    )


def edges(room: Room) -> Iterator[tuple[Wall, XY, XY]]:
    for index, wall in enumerate(room.walls):
        yield wall, wall.start, room.walls[(index + 1) % len(room.walls)].start


class TooDense(ValueError):
    """More walls on top of one another than any real building has."""


def stretches(storey: Storey) -> dict[str, list[Stretch]]:
    """For every wall on a storey, what is on its other side, from its start to its end."""
    every = [(i, room.id, wall.id, a, b) for i, room in enumerate(storey.rooms) for wall, a, b in edges(room)]
    if not every:
        return {}
    owner = np.array([e[0] for e in every])
    starts, ends = np.array([e[3] for e in every], float), np.array([e[4] for e in every], float)
    lengths = np.linalg.norm(ends - starts, axis=1)
    along = (ends - starts) / np.maximum(lengths, 1e-12)[:, None]
    lines = np.asarray(linestrings(np.stack([starts, ends], axis=1)), dtype=object)
    tree = STRtree(lines)

    shared: dict[int, list[Stretch]] = defaultdict(list)
    compared = 0
    for first in range(0, len(every), 100):
        chunk = slice(first, first + 100)
        near = tree.query(lines[chunk], predicate="dwithin", distance=TOLERANCE_M)
        mine, other = near[0] + first, near[1]
        compared += len(mine)
        if compared > MAX_CLOSE_PAIRS:
            raise TooDense
        apart = owner[mine] != owner[other]
        mine, other = mine[apart], other[apart]
        c, d = starts[other] - starts[mine], ends[other] - starts[mine]
        ahead = along[mine]
        off = np.maximum(
            abs(ahead[:, 0] * c[:, 1] - ahead[:, 1] * c[:, 0]),
            abs(ahead[:, 0] * d[:, 1] - ahead[:, 1] * d[:, 0]),
        )
        low = np.maximum((d * ahead).sum(1), 0)  # neighbours run the other way
        high = np.minimum((c * ahead).sum(1), lengths[mine])
        for k in np.flatnonzero((off <= TOLERANCE_M) & (high - low > TOLERANCE_M)):
            _, room_id, wall_id, _, _ = every[other[k]]
            piece = Stretch(start_m=low[k], end_m=high[k], room_id=room_id, wall_id=wall_id)
            shared[int(mine[k])].append(piece)

    result: dict[str, list[Stretch]] = {}
    for index, (_, _, wall_id, _, _) in enumerate(every):
        parts, reached, length = [], 0.0, float(lengths[index])
        for piece in sorted(shared[index], key=lambda s: s.start_m):
            if piece.start_m - reached > TOLERANCE_M:
                parts.append(Stretch(start_m=reached, end_m=piece.start_m))
            parts.append(piece)
            reached = max(reached, piece.end_m)
        if length - reached > TOLERANCE_M:
            parts.append(Stretch(start_m=reached, end_m=length))
        result[wall_id] = parts
    return result


def problems(scene: Scene) -> list[Problem]:
    """Everything that makes this design impossible to build, or to simulate."""
    found: list[Problem] = []

    def say(part, message: str) -> None:
        found.append(Problem(object_id=part.id, message=message))

    rooms = [room for building in scene.buildings for storey in building.storeys for room in storey.rooms]
    walls = [wall for room in rooms for wall in room.walls]
    openings = sum(len(wall.openings) for wall in walls)
    corners = sum(len(thing.points) for thing in scene.objects if isinstance(thing, Area | Strip))
    for count, limit, what in (
        (len(rooms), MAX_ROOMS, "rooms"),
        (len(walls), MAX_WALLS, "walls"),
        (openings, MAX_OPENINGS, "windows and doors"),
        (corners, MAX_CORNERS, "corners in lawns, roads and other ground"),
        (len(scene.objects), MAX_OBJECTS, "things on its site"),  # code can add more than a request may hold
    ):
        if count > limit:
            return [Problem(object_id="", message=f"This design has {count} {what}. The limit is {limit}.")]
    seen: set[str] = set()
    parts: tuple[Building | Storey | Room | Wall | Opening | SitePart, ...] = (
        *scene.objects,
        *scene.buildings,
        *(storey for building in scene.buildings for storey in building.storeys),
        *rooms,
        *walls,
        *(opening for wall in walls for opening in wall.openings),
    )
    for part in parts:
        if part.id in seen:
            return [Problem(object_id=part.id, message="Two parts of this design have the same ID.")]
        seen.add(part.id)
    for building in scene.buildings:
        levels = [storey.level for storey in building.storeys]
        if levels != list(range(levels[0], levels[0] + len(levels))):
            say(building, f"{building.name}: storeys must follow one another without gaps.")
        for storey in building.storeys:
            _check_storey(storey, say)
    for thing in scene.objects:
        if reason := _misshapen(thing):
            say(thing, f"{thing.name or thing.kind}: {reason}")
    if not found and _tangled(scene):
        reason = "The outlines on this site cross each other too often. Draw them simpler."
        found.append(Problem(object_id="", message=reason))
    return found


def _tangled(scene: Scene) -> bool:
    """Whether outlines cross so often that merging them would take long. Counted from the points as drawn,
    because making a road's outline is already slow when the road crosses itself. Trees don't count: however
    many circles there are, their outline stays simple."""
    rooms = [(b, room) for b in scene.buildings for s in b.storeys for room in s.rooms]
    rings = [np.array([to_site(b, w.start) for w in room.walls]) for b, room in rooms]
    # Storeys often repeat one plan, so walls in exactly the same place count once.
    walls = np.unique(np.vstack([_boxes(ring) for ring in rings]), axis=0) if rings else np.empty((0, 4))
    areas = [_boxes(np.array(thing.points)) for thing in scene.objects if isinstance(thing, Area)]
    blocks = [
        _boxes(get_coordinates(footprint(thing))[:-1]) for thing in scene.objects if isinstance(thing, Block)
    ]
    roads = [
        _boxes(np.array(thing.points), closed=False) + thing.width_m / 2 * np.array([-1, -1, 1, 1])
        for thing in scene.objects
        if isinstance(thing, Strip)
    ]
    if roads and _crossings(np.vstack(roads), MAX_ROAD_CROSSINGS) > MAX_ROAD_CROSSINGS:
        return True
    return _crossings(np.vstack([walls, *areas, *blocks, *roads]), MAX_CROSSINGS) > MAX_CROSSINGS


def _boxes(points: np.ndarray, closed: bool = True) -> np.ndarray:
    """The box around each edge: west, south, east, north."""
    ends = np.roll(points, -1, axis=0) if closed else points[1:]
    starts = points if closed else points[:-1]
    return np.hstack([np.minimum(starts, ends), np.maximum(starts, ends)])


def _crossings(boxes: np.ndarray, enough: int) -> int:
    """How often edges come together, from their boxes. Each also meets itself and two neighbours."""
    shapes = box(*boxes.T)
    tree, found = STRtree(shapes), 0
    for first in range(0, len(shapes), 100):
        chunk = shapes[first : first + 100]
        found += tree.query(chunk).shape[1] - 3 * len(chunk)
        if found > enough:
            break
    return found


def _misshapen(thing: Area | Strip | Tree | Block) -> str | None:
    if isinstance(thing, Area):
        shape = footprint(thing)
        if not shape.is_valid:
            return "its edges cross each other."
        return "it is too small." if shape.area < 0.1 else None
    if isinstance(thing, Strip):
        close = any(math.dist(a, b) < TOLERANCE_M for a, b in pairwise(thing.points))
        return "two of its points are in the same place." if close else None
    if isinstance(thing, Tree):
        return "its crown must start below its top." if thing.crown_base_m >= thing.height_m else None
    return "its underside must be below its top." if thing.clearance_m >= thing.height_m else None


def _check_storey(storey: Storey, say) -> None:
    shapes = []
    for room in storey.rooms:
        shape = outline(room)
        if not shape.is_valid:
            crossed = "Self-intersection" in explain_validity(shape)
            say(room, f"{room.name}: its walls {'cross each other' if crossed else 'do not form a room'}.")
            return
        if shape.area < 0.5:
            say(room, f"{room.name}: rooms must be at least half a square metre.")
            return
        if not shape.exterior.is_ccw:
            say(room, f"{room.name}: walls must be listed anticlockwise.")
            return
        if any(math.dist(a, b) < 0.1 for _, a, b in edges(room)):
            say(room, f"{room.name}: walls must be at least 0.1 m long.")
            return
        shapes.append(shape)

    # Stop at the first overlap: comparing the walls below is only fast when rooms lie side by side.
    tree, compared = STRtree(shapes), 0
    for first, shape in enumerate(shapes):
        beside = tree.query(shape, predicate="intersects")
        beside = beside[beside > first]
        compared += len(beside)
        if compared > 20 * len(shapes) + 200:
            say(storey, f"{storey.name}: too many rooms meet at one place.")
            return
        for second in beside:
            if shape.intersection(shapes[second]).area > 0.01:
                one, other = storey.rooms[first], storey.rooms[second]
                say(one, f"{one.name} and {other.name} overlap on {storey.name}.")
                return
    try:
        beyond = stretches(storey)
    except TooDense:
        say(storey, f"{storey.name}: too many walls lie on top of one another.")
        return

    # Holes in each wall, including those cut from the room on the other side.
    holes: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)  # left, low, right, high
    lengths = {wall.id: math.dist(a, b) for room in storey.rooms for wall, a, b in edges(room)}
    starts = {wall.id: (np.array(a), np.array(b)) for room in storey.rooms for wall, a, b in edges(room)}
    for room in storey.rooms:
        for wall in room.walls:
            for opening in wall.openings:
                left, right = opening.offset_m, opening.offset_m + opening.width_m
                top = opening.sill_m + opening.height_m
                name = f"{room.name}: a {opening.kind}"
                if right > lengths[wall.id] + 1e-6:
                    say(opening, f"{name} is wider than the space left on its wall.")
                    continue
                if top > storey.height_m + 1e-6:
                    say(opening, f"{name} is taller than the storey.")
                    continue
                part = next(
                    (
                        s
                        for s in beyond[wall.id]
                        if s.start_m - TOLERANCE_M <= left and right <= s.end_m + TOLERANCE_M
                    ),
                    None,
                )
                if part is None:
                    say(opening, f"{name} must open to one place only. It spans the end of a shared wall.")
                    continue
                holes[wall.id].append((left, opening.sill_m, right, top))
                if part.wall_id:
                    (a, b), (c, d) = starts[wall.id], starts[part.wall_id]
                    along, other = (b - a) / np.linalg.norm(b - a), (d - c) / np.linalg.norm(d - c)
                    far, near = (float((a + along * at - c) @ other) for at in (left, right))
                    holes[part.wall_id].append((near, opening.sill_m, far, top))
    for room in storey.rooms:
        for wall in room.walls:
            left, low, right, high = np.array(holes[wall.id], float).reshape(-1, 4).T
            shapes = box(left + 1e-6, low + 1e-6, right - 1e-6, high - 1e-6)
            tree = STRtree(shapes)
            if any((tree.query(shape) > index).any() for index, shape in enumerate(shapes)):
                say(wall, f"{room.name}: two openings overlap on the same wall.")


def used_constructions(scene: Scene) -> dict[uuid.UUID, set[str]]:
    """Every construction the design refers to, with the roles it plays."""
    used: dict[uuid.UUID, set[str]] = defaultdict(set)
    for building in scene.buildings:
        for room in (room for storey in building.storeys for room in storey.rooms):
            used[room.floor_construction_id].add("floor")
            used[room.roof_construction_id].add("roof")
            for wall in room.walls:
                used[wall.construction_id].add("wall")
                for opening in wall.openings:
                    used[opening.construction_id].add(opening.kind)
    return used
