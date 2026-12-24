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
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from shapely import STRtree
from shapely.geometry import LineString, Polygon
from shapely.validation import explain_validity

TOLERANCE_M = 0.01  # closer than this counts as touching
MAX_ROOMS = 3000
MAX_WALLS = 20_000
MAX_OPENINGS = 20_000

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


class Origin(Part):
    longitude: Annotated[float, number(-180, 180)]
    latitude: Annotated[float, number(-85, 85)]


class Scene(Part):
    schema_version: Literal[1] = 1
    origin: Origin
    buildings: Annotated[list[Building], Field(max_length=200)] = []


def to_site(building: Building, point: XY) -> XY:
    """From the building's own axes to the site's: metres east and north of the design's origin."""
    turn = math.radians(building.rotation_deg)
    x, y = point
    return (
        building.position[0] + x * math.cos(turn) - y * math.sin(turn),
        building.position[1] + x * math.sin(turn) + y * math.cos(turn),
    )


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


def edges(room: Room) -> Iterator[tuple[Wall, XY, XY]]:
    for index, wall in enumerate(room.walls):
        yield wall, wall.start, room.walls[(index + 1) % len(room.walls)].start


def stretches(storey: Storey) -> dict[str, list[Stretch]]:
    """For every wall on a storey, what is on its other side, from its start to its end."""
    every = [(room, wall, np.array(a), np.array(b)) for room in storey.rooms for wall, a, b in edges(room)]
    if not every:
        return {}
    tree = STRtree([LineString([a, b]) for _, _, a, b in every])
    result: dict[str, list[Stretch]] = {}
    for room, wall, a, b in every:
        length = float(np.linalg.norm(b - a))
        if length < TOLERANCE_M:
            result[wall.id] = []
            continue
        along = (b - a) / length
        across = np.array([-along[1], along[0]])
        shared: list[Stretch] = []
        nearby = tree.query(LineString([a, b]), predicate="dwithin", distance=TOLERANCE_M)
        for other_room, other_wall, c, d in (every[i] for i in sorted(nearby)):
            if other_room.id == room.id or max(abs((c - a) @ across), abs((d - a) @ across)) > TOLERANCE_M:
                continue
            start, end = float((d - a) @ along), float((c - a) @ along)  # neighbours run the other way
            start, end = max(start, 0.0), min(end, length)
            if end - start > TOLERANCE_M:
                shared.append(Stretch(start_m=start, end_m=end, room_id=other_room.id, wall_id=other_wall.id))
        shared.sort(key=lambda s: s.start_m)
        parts, reached = [], 0.0
        for piece in shared:
            if piece.start_m - reached > TOLERANCE_M:
                parts.append(Stretch(start_m=reached, end_m=piece.start_m))
            parts.append(piece)
            reached = max(reached, piece.end_m)
        if length - reached > TOLERANCE_M:
            parts.append(Stretch(start_m=reached, end_m=length))
        result[wall.id] = parts
    return result


def problems(scene: Scene) -> list[Problem]:
    """Everything that makes this design impossible to build, or to simulate."""
    found: list[Problem] = []
    seen: set[str] = set()

    def say(part, message: str) -> None:
        found.append(Problem(object_id=part.id, message=message))

    def new(part) -> None:
        if part.id in seen:
            say(part, "Two parts of this design have the same ID.")
        seen.add(part.id)

    rooms = [room for building in scene.buildings for storey in building.storeys for room in storey.rooms]
    walls = [wall for room in rooms for wall in room.walls]
    openings = sum(len(wall.openings) for wall in walls)
    for count, limit, what in (
        (len(rooms), MAX_ROOMS, "rooms"),
        (len(walls), MAX_WALLS, "walls"),
        (openings, MAX_OPENINGS, "windows and doors"),
    ):
        if count > limit:
            return [Problem(object_id="", message=f"This design has {count} {what}. The limit is {limit}.")]
    for building in scene.buildings:
        new(building)
        levels = [storey.level for storey in building.storeys]
        if levels != list(range(levels[0], levels[0] + len(levels))):
            say(building, f"{building.name}: storeys must follow one another without gaps.")
        for storey in building.storeys:
            new(storey)
            _check_storey(storey, new, say)
    return found


def _check_storey(storey: Storey, new, say) -> None:
    shapes = []
    for room in storey.rooms:
        new(room)
        for wall in room.walls:
            new(wall)
            for opening in wall.openings:
                new(opening)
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
    if shapes:
        tree = STRtree(shapes)
        for first, shape in enumerate(shapes):
            for second in tree.query(shape):
                if first < second and shape.intersection(shapes[second]).area > 0.01:
                    one, other = storey.rooms[first], storey.rooms[second]
                    say(one, f"{one.name} and {other.name} overlap on {storey.name}.")
                    return

    # Holes in each wall, including those cut from the room on the other side.
    holes: dict[str, list[tuple[float, float, float, float, str]]] = defaultdict(list)
    beyond = stretches(storey)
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
                holes[wall.id].append((left, right, opening.sill_m, top, opening.id))
                if part.wall_id:
                    (a, b), (c, d) = starts[wall.id], starts[part.wall_id]
                    along, other = (b - a) / np.linalg.norm(b - a), (d - c) / np.linalg.norm(d - c)
                    far, near = (float((a + along * at - c) @ other) for at in (left, right))
                    holes[part.wall_id].append((near, far, opening.sill_m, top, opening.id))
    for room in storey.rooms:
        for wall in room.walls:
            cut = holes[wall.id]
            for i, (left, right, low, high, _) in enumerate(cut):
                if any(
                    left < b - 1e-6 and a < right - 1e-6 and low < d - 1e-6 and c < high - 1e-6
                    for a, b, c, d, _ in cut[i + 1 :]
                ):
                    say(wall, f"{room.name}: two openings overlap on the same wall.")
                    break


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
