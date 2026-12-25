"""Exact direct-sun geometry: what stands between a point and the sun.

Buildings, walls and boxes are prisms: an outline on the plan between two heights. Seen from above, a ray to
the sun is a line, and only the piece of it between those heights matters. If that piece meets the outline,
the prism is in the way. Tree crowns are ellipsoids. Nothing is approximated by triangles or pixels.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from app.scene import (
    Block,
    Building,
    Room,
    Scene,
    Storey,
    Strip,
    Tree,
    edges,
    footprint,
    outline,
    stretches,
    to_site,
)

MOST_CELLS = 2_000_000  # in all grids together, empty cells included
FRAME_M = 0.06  # width of a window's frame, all round
PLINTH_M = 1.5  # a lowest floor up to this high stands on filled earth, higher ones have air below
SKIN = 0.01  # sample points sit this far off their surface, in metres


class TooFine(Exception):
    """The grids would have more cells than allowed."""


class Cells:
    """Divides surfaces into cells, and stops before the grids get too big. A long thin plot can have a small
    area and still need an enormous grid around it, so this counts the empty cells too."""

    def __init__(self, size_m: float, most: int = MOST_CELLS):
        self.size, self.left = size_m, most

    def split(self, width: float, height: float) -> tuple[int, int]:
        across, up = (max(1, math.ceil(length / self.size - 1e-6)) for length in (width, height))
        self.left -= across * up
        if self.left < 0:
            raise TooFine
        return across, up


@dataclass
class Prism:
    shape: BaseGeometry
    low: float
    high: float


@dataclass
class Crown:
    x: float
    y: float
    z: float  # middle
    across: float  # radius
    up: float  # half its height
    through: float  # share of direct sunlight that passes


@dataclass
class Surface:
    """A flat grid of sample points. Row j, column i is at origin + (i + ½) cell_u u + (j + ½) cell_v v."""

    id: str
    kind: str  # ground, roof or wall
    object_id: str | None
    name: str
    origin: np.ndarray
    u: np.ndarray
    v: np.ndarray
    cell_u: float
    cell_v: float
    nu: int
    nv: int
    keep: np.ndarray = field(repr=False)  # which cells are really on the surface, (nv, nu)

    @property
    def normal(self) -> np.ndarray:
        return np.cross(self.u, self.v)

    def points(self) -> np.ndarray:
        i, j = np.meshgrid(np.arange(self.nu) + 0.5, np.arange(self.nv) + 0.5)
        at = self.origin + i[..., None] * self.cell_u * self.u + j[..., None] * self.cell_v * self.v
        return at[self.keep] + SKIN * self.normal

    def grid(self, values: np.ndarray, digits: int = 3) -> list[float | None]:
        """Values for the kept cells, spread over the whole grid row by row, with None elsewhere."""
        whole = np.full(self.keep.shape, None, dtype=object)
        whole[self.keep] = [round(float(v), digits) for v in values]
        return whole.ravel().tolist()

    def describe(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "object_id": self.object_id, "name": self.name,
            "origin": [round(float(n), 4) for n in self.origin],
            "u": [round(float(n), 9) for n in self.u], "v": [round(float(n), 9) for n in self.v],
            "cell_u": self.cell_u, "cell_v": self.cell_v, "nu": self.nu, "nv": self.nv,
        }  # fmt: skip


def arriving(
    points: np.ndarray, sun: Iterable[float], prisms: list[Prism], crowns: list[Crown]
) -> np.ndarray:
    """The share of direct sunlight that reaches each point, from 0 to 1. `sun` points towards the sun."""
    sx, sy, sz = sun
    share = np.ones(len(points))
    if sz <= 0:
        return np.zeros(len(points))
    flat = math.hypot(sx, sy)
    for prism in prisms:
        start = np.maximum((prism.low - points[:, 2]) / sz, 0)
        end = (prism.high - points[:, 2]) / sz
        maybe = (end > 0) & (share > 0)
        # Skip rays that pass well clear of it, by its bounding circle.
        west, south, east, north = prism.shape.bounds
        reach = math.hypot(east - west, north - south) / 2 + 1e-6
        x, y = points[:, 0] - (west + east) / 2, points[:, 1] - (south + north) / 2
        if flat > 1e-12:
            maybe &= abs(x * sy - y * sx) / flat <= reach
            along = -(x * sx + y * sy) / flat
            maybe &= (along + reach >= start * flat) & (along - reach <= end * flat)
        else:
            maybe &= np.hypot(x, y) <= reach
        index = np.flatnonzero(maybe)
        if not len(index):
            continue
        base = points[index, :2]
        step = np.array([sx, sy])
        ends = np.stack([base + start[index, None] * step, base + end[index, None] * step], axis=1)
        shapely.prepare(prism.shape)
        share[index[shapely.intersects(prism.shape, shapely.linestrings(ends))]] = 0
    for crown in crowns:
        # Stretch space so the crown is a unit sphere.
        scale = np.array([crown.across, crown.across, crown.up])
        o = (points - [crown.x, crown.y, crown.z]) / scale
        d = np.array([sx, sy, sz]) / scale
        a, b, c = d @ d, o @ d, (o * o).sum(1) - 1
        inside = b * b - a * c
        hit = (inside > 0) & (-b + np.sqrt(np.maximum(inside, 0)) > 0)
        share[hit] *= crown.through
    return share


def placed(building: Building, shape: BaseGeometry) -> BaseGeometry:
    return translate(rotate(shape, building.rotation_deg, origin=(0, 0)), *building.position)


def solid(storey: Storey, thickness: dict[str, float]) -> BaseGeometry:
    """Everything a storey takes up, out to the outer face of its walls."""
    rooms = [outline(room) for room in storey.rooms]
    walls = [
        LineString([a, b]).buffer(thickness.get(str(wall.construction_id), 0) / 2, cap_style="square")
        for room in storey.rooms
        for wall, a, b in edges(room)
        if thickness.get(str(wall.construction_id), 0) > 0
    ]
    return unary_union([*rooms, *walls])


def interiors(storey: Storey, thickness: dict[str, float]) -> dict[str, BaseGeometry]:
    """The clear floor of every room: its outline less the walls that stand on it."""
    walls = unary_union(
        [
            LineString([a, b]).buffer(thickness[str(wall.construction_id)] / 2, cap_style="square")
            for room in storey.rooms
            for wall, a, b in edges(room)
            if thickness.get(str(wall.construction_id), 0) > 0
        ]
    )
    return {room.id: outline(room).difference(walls) for room in storey.rooms}


def ceiling_height(building: Building, storey: Storey, room: Room, thickness: dict[str, float]) -> float:
    """From floor to ceiling. The slab above takes its thickness from the top of the storey."""
    above = next((s for s in building.storeys if s.level == storey.level + 1), None)
    over = [r for r in above.rooms if outline(r).intersection(outline(room)).area > 0.01] if above else []
    slabs = [thickness.get(str(r.floor_construction_id), 0) for r in over] or [
        thickness.get(str(room.roof_construction_id), 0)
    ]
    return max(storey.height_m - max(slabs), storey.height_m / 2)


def floors(building: Building) -> list[tuple[Storey, float]]:
    """Every storey with the height of its floor above the site's ground."""
    ground = -sum(s.height_m for s in building.storeys if s.level < 0)
    found, at = [], building.base_m + ground
    for storey in building.storeys:
        found.append((storey, at))
        at += storey.height_m
    return found


def obstacles(scene: Scene, thickness: dict[str, float]) -> tuple[list[Prism], list[Crown]]:
    prisms = [
        prism
        for building in scene.buildings
        for storey, low in floors(building)
        for prism in [*whole(building, storey, low, thickness), *shades(building, storey, low, thickness)]
    ]
    blocks, crowns = on_site(scene)
    return [*prisms, *blocks], crowns


def whole(building: Building, storey: Storey, low: float, thickness: dict[str, float]) -> list[Prism]:
    """A storey as one solid piece."""
    if not storey.rooms or low + storey.height_m <= 0:
        return []
    return [Prism(placed(building, solid(storey, thickness)), low, low + storey.height_m)]


def shades(building: Building, storey: Storey, low: float, thickness: dict[str, float]) -> list[Prism]:
    """The overhangs and side fins of a storey's windows and doors."""
    return [
        Prism(placed(building, shape), low + bottom, low + top)
        for room in storey.rooms
        for wall, a, b in edges(room)
        for shape, bottom, top in _shades(wall, a, b, thickness.get(str(wall.construction_id), 0) / 2)
    ]


def on_site(scene: Scene) -> tuple[list[Prism], list[Crown]]:
    """Everything that isn't a building."""
    prisms: list[Prism] = []
    crowns: list[Crown] = []
    for thing in scene.objects:
        if isinstance(thing, Tree):
            middle, half = (
                (thing.height_m + thing.crown_base_m) / 2,
                (thing.height_m - thing.crown_base_m) / 2,
            )
            crowns.append(Crown(*thing.position, middle, thing.crown_m / 2, half, thing.light_through))
        elif isinstance(thing, Block):
            prisms.append(Prism(footprint(thing), thing.clearance_m, thing.height_m))
        elif isinstance(thing, Strip) and thing.height_m > 0:
            prisms.append(Prism(footprint(thing), 0, thing.height_m))
    return prisms, crowns


def _shades(wall, a, b, face: float):
    """Overhangs and side fins: flat shapes in the building's own axes, with their heights above the floor."""
    along = np.subtract(b, a) / math.dist(a, b)
    out = np.array([along[1], -along[0]])
    start = np.array(a) + out * face

    def plate(left: float, right: float, depth: float) -> Polygon:
        p, q = start + along * left, start + along * right
        return Polygon([p, q, q + out * depth, p + out * depth])

    for o in wall.openings:
        top = o.sill_m + o.height_m
        if o.overhang_m > 0:
            yield plate(o.offset_m, o.offset_m + o.width_m, o.overhang_m), top, top + 0.08
        if o.fin_m > 0:
            yield plate(o.offset_m - 0.06, o.offset_m, o.fin_m), o.sill_m, top
            yield plate(o.offset_m + o.width_m, o.offset_m + o.width_m + 0.06, o.fin_m), o.sill_m, top


def level(
    id, kind, object_id, name, region: BaseGeometry, z: float, cells: Cells, building: Building | None = None
):
    """A level grid over a region given in the building's axes, or in the site's when there is no building."""
    west, south, east, north = region.bounds
    nu, nv = cells.split(east - west, north - south)
    cu, cv = (east - west) / nu, (north - south) / nv
    i, j = np.meshgrid(np.arange(nu) + 0.5, np.arange(nv) + 0.5)
    keep = shapely.contains_xy(region, west + i * cu, south + j * cv)
    if not keep.any():
        return None
    turn = math.radians(building.rotation_deg) if building else 0.0
    x, y = to_site(building, (west, south)) if building else (west, south)
    u = np.array([math.cos(turn), math.sin(turn), 0])
    v = np.array([-math.sin(turn), math.cos(turn), 0])
    return Surface(id, kind, object_id, name, np.array([x, y, z]), u, v, cu, cv, nu, nv, keep)


def surfaces(
    scene: Scene, thickness: dict[str, float], plot: Polygon | None, cells: Cells, margin_m: float
) -> list[Surface]:
    """The ground of the plot, and every roof and outside wall of the design."""
    found: list[Surface | None] = []
    built = [
        placed(b, solid(s, thickness))
        for b in scene.buildings
        for s, low in floors(b)
        if s.rooms and low <= 0.5 < low + s.height_m
    ]
    standing = [
        footprint(o)
        for o in scene.objects
        if (isinstance(o, Block) and o.clearance_m == 0) or (isinstance(o, Strip) and o.height_m > 0)
    ]
    if plot is not None:
        ground = plot.buffer(margin_m, join_style="mitre") if margin_m else plot
        open_ground = ground.difference(unary_union([*built, *standing]))
        if not open_ground.is_empty:
            found.append(level("ground", "ground", None, "Ground", open_ground, 0.0, cells))
    for building in scene.buildings:
        for index, (storey, low) in enumerate(floors(building)):
            if low + storey.height_m <= 0:
                continue
            above = building.storeys[index + 1] if index + 1 < len(building.storeys) else None
            top = solid(storey, thickness)
            if above is not None and above.rooms:
                top = top.difference(solid(above, thickness))
            for n, piece in enumerate(shapely.get_parts(top)):
                if piece.area >= 0.5:
                    name = f"Roof of {building.name}, {storey.name}"
                    z = low + storey.height_m
                    found.append(
                        level(f"{storey.id}@roof{n}", "roof", storey.id, name, piece, z, cells, building)
                    )
            if low < -0.5:
                continue
            beyond = stretches(storey)
            for room in storey.rooms:
                for wall, a, b in edges(room):
                    face = thickness.get(str(wall.construction_id), 0) / 2
                    for part in beyond[wall.id]:
                        if part.room_id is None:
                            found.append(
                                _wall(building, room.name, wall.id, a, b, part, face, low, storey, cells)
                            )
    return [s for s in found if s is not None]


def _wall(building, room_name, wall_id, a, b, part, face, low, storey, cells: Cells) -> Surface:
    along = np.subtract(b, a) / math.dist(a, b)
    out = np.array([along[1], -along[0]])
    start = np.array(a) + along * part.start_m + out * face
    p, q = to_site(building, tuple(start)), to_site(building, tuple(start + along))
    length = part.end_m - part.start_m
    nu, nv = cells.split(length, storey.height_m)
    return Surface(
        f"{wall_id}@{part.start_m:g}", "wall", wall_id, f"Wall of {room_name}", np.array([*p, low]),
        np.array([q[0] - p[0], q[1] - p[1], 0]), np.array([0.0, 0, 1]),
        length / nu, storey.height_m / nv, nu, nv,
        np.ones((nv, nu), bool),
    )  # fmt: skip


def neighbours(rows: list[dict]) -> tuple[list[Prism], list[Crown], list[str]]:
    """What stands around the plot. Anything of unknown height is left out and reported, never guessed."""
    prisms: list[Prism] = []
    unknown = trees = 0
    for row in rows:
        if row["kind"] == "building" and row["geometry"]["type"] == "Polygon":
            if row["height_m"]:
                rings = row["geometry"]["coordinates"]
                prisms.append(Prism(shapely.make_valid(Polygon(rings[0], rings[1:])), 0, row["height_m"]))
            else:
                unknown += 1
        elif row["kind"] == "tree":
            trees += 1
    warnings = []
    if unknown:
        many = "1 nearby building has" if unknown == 1 else f"{unknown} nearby buildings have"
        warnings.append(f"{many} no recorded height, so no shadow from there is included.")
    if trees:
        many = "1 nearby tree has" if trees == 1 else f"{trees} nearby trees have"
        warnings.append(f"{many} no recorded crown size, so no shadow from there is included.")
    return prisms, [], warnings
