"""Writes a design as Radiance geometry, and runs Radiance's programs.

A storey that holds a room being studied is written in full: walls with their real thickness, reveals, glass,
frames, floors and ceilings. Everything else is only in the way of light, so it is written as solid blocks.
"""

import math
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pyradiance
import shapely
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from app.scene import Building, Opening, Room, Scene, Storey, edges, outline, stretches
from worker.engines.shade import Crown, Prism, floors, neighbours, on_site, placed, shades, solid, whole

HOME = Path(pyradiance.__file__).parent
FRAME_M = 0.06  # width of a window's frame, all round
GROUND_M = 2000
VERSION = "Radiance 6.1 (pyradiance 1.3.1)"


class RadianceFailed(Exception):
    pass


def tool(command: list[str], folder: Path, given: bytes | None = None) -> bytes:
    """Run one of Radiance's programs in a folder."""
    env = {
        **os.environ,
        "PATH": f"{HOME / 'bin'}:{os.environ.get('PATH', '')}",
        "RAYPATH": f".:{HOME / 'lib'}",
    }
    done = subprocess.run(  # noqa: S603 -- our own commands; values from customers are numbers
        [str(HOME / "bin" / command[0]), *command[1:]], cwd=folder, env=env, input=given, capture_output=True
    )
    if done.returncode != 0:
        raise RadianceFailed(f"{command[0]}: {done.stderr.decode(errors='replace')[-2000:]}")
    return done.stdout


def processors() -> int:
    return int(os.environ.get("ENGINE_CPUS", 0)) or max(1, (os.cpu_count() or 2) // 3)


def _plastic(name: str, reflectance: float) -> str:
    return f"void plastic {name}\n0\n0\n5 {reflectance:g} {reflectance:g} {reflectance:g} 0 0\n"


def _glass(name: str, transmittance: float) -> str:
    """Radiance wants transmission through the material; makers give it for the whole pane."""
    t = max(transmittance, 1e-4)
    through = (math.sqrt(0.8402528435 + 0.0072522239 * t * t) - 0.9166530661) / 0.0036261119 / t
    return f"void glass {name}\n0\n0\n3 {through:g} {through:g} {through:g}\n"


def _leaves(name: str, through: float) -> str:
    """A crown is a closed shell. Light crosses it twice, so each side lets the square root through."""
    straight, reflect = math.sqrt(through), 0.15 * (1 - through)
    colour = min(1.0, straight + reflect)
    share = straight / colour if colour else 0
    return f"void trans {name}\n0\n0\n7 {colour:g} {colour:g} {colour:g} 0 0 {share:g} 1\n"


class Model:
    """Collects surfaces as Radiance text."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.count = 0

    def face(self, material: str, corners) -> None:
        self.count += 1
        points = " ".join(f"{n:.5f}" for corner in corners for n in corner)
        self.lines.append(f"{material} polygon f{self.count}\n0\n0\n{3 * len(corners)} {points}\n")

    def level(self, material: str, shape: BaseGeometry, z: float) -> None:
        for part in _pieces(shape):
            for triangle in shapely.get_parts(shapely.constrained_delaunay_triangles(part)):
                self.face(material, [(x, y, z) for x, y in triangle.exterior.coords[:3]])

    def upright(self, material: str, shape: BaseGeometry, low: float, high: float, inside=None) -> None:
        """The sides of a shape. `inside` names the material of sides that face a room."""
        for part in _pieces(shape):
            for ring in (part.exterior, *part.interiors):
                for (ax, ay), (bx, by) in zip(ring.coords[:-1], ring.coords[1:], strict=True):
                    used = material
                    if inside and inside((ax + bx) / 2, (ay + by) / 2):
                        used = "wall"
                    self.face(used, [(ax, ay, low), (bx, by, low), (bx, by, high), (ax, ay, high)])

    def block(self, material: str, prism: Prism) -> None:
        self.upright(material, prism.shape, prism.low, prism.high)
        self.level(material, prism.shape, prism.low)
        self.level(material, prism.shape, prism.high)

    def crown(self, material: str, crown: Crown) -> None:
        around, tall = 16, 8

        def at(i: int, j: int):
            turn, rise = 2 * math.pi * i / around, math.pi * j / tall
            flat = crown.across * math.sin(rise)
            return (
                crown.x + flat * math.cos(turn), crown.y + flat * math.sin(turn),
                crown.z - crown.up * math.cos(rise),
            )  # fmt: skip

        for j in range(tall):
            for i in range(around):
                a, b, c, d = at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)
                if j > 0:
                    self.face(material, [a, b, c])
                if j < tall - 1:
                    self.face(material, [a, c, d])


def _pieces(shape: BaseGeometry) -> Iterator[Polygon]:
    for part in shapely.get_parts(shape):
        if isinstance(part, Polygon) and part.area > 1e-6:
            yield part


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


def _holes(storey: Storey, thickness: dict[str, float], ceiling: float):
    """Every opening with its wall's line, and the piece of plan it cuts from the walls."""
    built = {wall.id: thickness.get(str(wall.construction_id), 0) for r in storey.rooms for wall in r.walls}
    beyond = stretches(storey)
    for room in storey.rooms:
        for wall, a, b in edges(room):
            along = np.subtract(b, a) / math.dist(a, b)
            out = np.array([along[1], -along[0]])
            for opening in wall.openings:
                middle = opening.offset_m + opening.width_m / 2
                other = next(
                    (s.wall_id for s in beyond[wall.id] if s.wall_id and s.start_m <= middle <= s.end_m), None
                )
                deep = max(built[wall.id], built.get(other or "", 0)) / 2 + 1e-4
                p = np.array(a) + along * opening.offset_m
                q = p + along * opening.width_m
                cut = Polygon([p - out * deep, q - out * deep, q + out * deep, p + out * deep])
                yield opening, p, along, cut, min(opening.sill_m + opening.height_m, ceiling)


def masonry(storey: Storey, thickness: dict[str, float], ceiling: float):
    """The walls of a storey as slices between heights: (plan, from, to), with every opening left out."""
    inner = unary_union(list(interiors(storey, thickness).values()))
    walls = solid(storey, thickness).difference(inner)
    cuts = [(cut, o.sill_m, top) for o, _, _, cut, top in _holes(storey, thickness, ceiling)]
    heights = sorted({0.0, storey.height_m, *(h for _, low, top in cuts for h in (low, top) if h > 0)})
    return [
        (walls.difference(unary_union([c for c, a, b in cuts if a <= low and b >= high])), low, high)
        for low, high in zip(heights[:-1], heights[1:], strict=True)
        if high - low > 1e-6
    ]


def ceiling_height(building: Building, storey: Storey, room: Room, thickness: dict[str, float]) -> float:
    """From floor to ceiling. The slab above takes its thickness from the top of the storey."""
    above = next((s for s in building.storeys if s.level == storey.level + 1), None)
    over = [r for r in above.rooms if outline(r).intersection(outline(room)).area > 0.01] if above else []
    slabs = [thickness.get(str(r.floor_construction_id), 0) for r in over] or [
        thickness.get(str(room.roof_construction_id), 0)
    ]
    return max(storey.height_m - max(slabs), storey.height_m / 2)


def _detailed(model: Model, building: Building, storey: Storey, low: float, thickness, glass: dict[str, str]):
    clear = interiors(storey, thickness)
    ceilings = {room.id: ceiling_height(building, storey, room, thickness) for room in storey.rooms}
    lowest = min(ceilings.values())
    inner = placed(building, unary_union(list(clear.values())).buffer(0.005))
    shapely.prepare(inner)

    def faces_room(x: float, y: float) -> bool:
        return bool(shapely.contains_xy(inner, x, y))

    slices = masonry(storey, thickness, lowest)
    for index, (plan, bottom, top) in enumerate(slices):
        model.upright("outside", placed(building, plan), low + bottom, low + top, faces_room)
        if index + 1 < len(slices):
            above = slices[index + 1][0]
            for flat in (plan.difference(above), above.difference(plan)):  # sills, then heads
                model.level("wall", placed(building, flat), low + top)
    for room in storey.rooms:
        floor = placed(building, clear[room.id])
        model.level("floor", floor, low + 0.001)  # just clear of whatever is under it
        model.level("ceiling", floor, low + ceilings[room.id])
    model.level("outside", placed(building, solid(storey, thickness)), low + storey.height_m)

    for opening, p, along, _, top in _holes(storey, thickness, lowest):
        _fill(model, building, opening, p, along, low, top, glass)


def _fill(
    model: Model,
    building: Building,
    opening: Opening,
    p,
    along,
    low: float,
    top: float,
    glass: dict[str, str],
) -> None:
    """What stands in an opening: a pane with its frame, or a closed door."""

    def corner(s: float, z: float):
        x, y = placed(building, shapely.Point(p + along * s)).coords[0]
        return x, y, low + z

    whole_opening = box(0, opening.sill_m, opening.width_m, top)
    pane = glass.get(str(opening.construction_id))
    clear = whole_opening
    if pane and opening.frame != "none":
        clear = whole_opening.buffer(-FRAME_M, join_style="mitre")
        for triangle in shapely.get_parts(
            shapely.constrained_delaunay_triangles(whole_opening.difference(clear))
        ):
            model.face("wall", [corner(s, z) for s, z in triangle.exterior.coords[:3]])
    if not clear.is_empty:
        model.face(pane or "wall", [corner(s, z) for s, z in clear.exterior.coords[:4]])


def write(
    data: dict, scene: Scene, thickness: dict[str, float], studied: set[str], shading: bool = True
) -> str:
    """The whole design as Radiance text, without a sky."""
    reflect = data["parameters"]["reflectance"]
    model = Model()
    text = [_plastic(name, reflect[name]) for name in ("ceiling", "wall", "floor", "ground", "outside")]
    glass = {
        id: f"glass{n}" for n, (id, c) in enumerate(data["constructions"].items()) if c["kind"] == "glazing"
    }
    text += [_glass(name, data["constructions"][id]["visible_transmittance"]) for id, name in glass.items()]
    for building in scene.buildings:
        for storey, low in floors(building):
            if any(room.id in studied for room in storey.rooms):
                _detailed(model, building, storey, low, thickness, glass)
            else:
                for prism in whole(building, storey, low, thickness):
                    model.block("outside", prism)
            if shading:
                for prism in shades(building, storey, low, thickness):
                    model.block("outside", prism)
    blocks, crowns = on_site(scene)
    around, _, _ = neighbours(data["neighbours"])
    for prism in (*blocks, *around):
        model.block("outside", prism)
    leaves = {crown.through: f"leaves{n}" for n, crown in enumerate(crowns)}
    text += [_leaves(name, through) for through, name in leaves.items()]
    for crown in crowns:
        model.crown(leaves[crown.through], crown)
    model.level("ground", box(-GROUND_M, -GROUND_M, GROUND_M, GROUND_M), 0)
    return "\n".join([*text, *model.lines])
