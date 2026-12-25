"""Drawings for reports, made from the design's own numbers. Nothing is drawn that isn't in the data.

A figure is an SVG, with its words kept apart so that the report can set them in its own type. Its unit is the
point (1/72 inch), so what is drawn here at 482 is as wide as the text on a page. y runs down.
"""

import base64
import io
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from PIL import Image
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.geometry.base import BaseGeometry

from app.scene import Area, Block, Building, Scene, Storey, Strip, Tree, edges, footprint, stretches
from worker.engines.shade import PLINTH_M, floors, interiors, placed, solid

INK, SOFT, GREY, RULE, FAINT = "#17262b", "#52656a", "#84939a", "#c5d0d0", "#e9eeee"
TEAL, PALE, SUN = "#0f5c63", "#dbe8e8", "#f2b632"
WIDE = 482.0  # the width of the text on a page

Ramp = Sequence[tuple[int, int, int]]
SUN_RAMP: Ramp = [(74, 52, 19), (125, 85, 20), (176, 122, 26), (220, 161, 42), (255, 216, 115)]
LIGHT_RAMP: Ramp = [(23, 37, 74), (44, 76, 132), (84, 122, 178), (143, 173, 211), (222, 233, 245)]
HEAT_RAMP: Ramp = [(216, 150, 185), (192, 108, 150), (161, 70, 122), (123, 42, 93), (80, 17, 59)]


@dataclass
class Figure:
    width: float
    height: float
    parts: list[str] = field(default_factory=list)
    labels: list[dict[str, Any]] = field(default_factory=list)

    def add(self, tag: str, **attributes: Any) -> None:
        written = " ".join(f'{k.replace("_", "-")}="{_short(v)}"' for k, v in attributes.items())
        self.parts.append(f"<{tag} {written}/>")

    def line(self, *points: tuple[float, float], stroke: str = INK, width: float = 0.7, **more: Any) -> None:
        path = "M" + "L".join(f"{_short(x)} {_short(y)}" for x, y in points)
        self.add("path", d=path, fill="none", stroke=stroke, stroke_width=width, **more)

    def text(
        self, x: float, y: float, text: str, size: float = 7, anchor: str = "middle", color: str = INK,
        bold: bool = False,
    ) -> None:  # fmt: skip
        """Its middle is at y. `anchor` is the end that is at x: start, middle or end."""
        place = {"x": round(x, 2), "y": round(y, 2), "size": size, "anchor": anchor}
        self.labels.append({"text": text, **place, "color": color, "bold": bold})

    def drawn(self) -> dict[str, Any]:
        size = f"{_short(self.width)} {_short(self.height)}"
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size}">{"".join(self.parts)}</svg>'
        return {"svg": svg, "width": self.width, "height": self.height, "labels": self.labels}


def _short(value: Any) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


class Plan(Figure):
    """A figure in which places are given in metres, x to the right and y up."""

    def __init__(
        self, bounds: Sequence[float], width: float, tallest: float, margin: float = 0, foot: float = 0
    ):
        west, south, east, north = bounds
        across, up = max(east - west, 0.1), max(north - south, 0.1)
        self.scale = min((width - 2 * margin) / across, (tallest - 2 * margin) / up)
        super().__init__(width, up * self.scale + 2 * margin + foot)
        self.west, self.north = west - (width / self.scale - across) / 2, north + margin / self.scale
        self.foot = foot

    def at(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.west) * self.scale, (self.north - y) * self.scale

    def fill(
        self, region: BaseGeometry, fill: str, stroke: str = "none", width: float = 0, **more: Any
    ) -> None:
        path = "".join(
            "M" + "L".join(" ".join(map(_short, self.at(x, y))) for x, y in ring.coords[:-1]) + "Z"
            for part in shapely.get_parts(region)
            if part.geom_type == "Polygon"
            for ring in (part.exterior, *part.interiors)
        )
        if path:
            self.add(
                "path", d=path, fill=fill, fill_rule="evenodd", stroke=stroke, stroke_width=width, **more
            )

    def compass(self, x: float, y: float, north_deg: float = 0) -> None:
        """An arrow to true north, `north_deg` anticlockwise from straight up."""
        turn = math.radians(north_deg)
        ahead = np.array([-math.sin(turn), -math.cos(turn)])
        side = np.array([ahead[1], -ahead[0]])
        tip, back = np.array([x, y]) + 9 * ahead, np.array([x, y]) - 6 * ahead
        for way, fill in ((1, INK), (-1, "#ffffff")):
            points = [tip, back + way * 4.5 * side, np.array([x, y]) - 3 * ahead]
            path = "M" + "L".join(f"{_short(float(a))} {_short(float(b))}" for a, b in points) + "Z"
            self.add("path", d=path, fill=fill, stroke=INK, stroke_width=0.5)
        over, down = np.array([x, y]) + 15 * ahead
        self.text(float(over), float(down), "N", 7, bold=True)

    def ruler(self, x: float, y: float) -> None:
        length = nice(70 / self.scale)
        end = x + length * self.scale
        self.line((x, y - 2), (x, y), (end, y), (end, y - 2), width=0.7)
        self.text(end + 4, y - 1, f"{length:g} m", 6.5, "start", SOFT)


def nice(most: float) -> float:
    """The largest of 1, 2, 5, 10, 20… that isn't more than this."""
    ten = 10.0 ** math.floor(math.log10(most))
    return next(ten * n for n in (5, 2, 1) if ten * n <= most * (1 + 1e-9))


# The site and the design on it


def _lines(geometry: BaseGeometry) -> BaseGeometry:
    return geometry if geometry.geom_type.endswith("LineString") else LineString()


WAYS = {"road": 4, "footpath": 1.5}  # metres wide, where nobody recorded a width


def site_plan(
    site: dict[str, Any], scene: Scene, colours: dict[str, str], thickness: dict[str, float]
) -> Plan:
    """The plot with what is around it, and the design where it stands."""
    plot = shape(site["plot"]).buffer(0)
    west, south, east, north = plot.bounds
    size, alone = max(east - west, north - south), not site["features"]
    around = 0.08 * size if alone else min(max(0.45 * size, 45), 120)
    window = box(west - around, south - around, east + around, north + around)
    plan = Plan(window.bounds, WIDE, 280 if alone else 400, foot=22)
    plan.fill(window, "#f6f8f8")
    ways = {"vegetation": "#d5e3cd", "water": "#c3dbe8", "adjacent_plot": "#eef1f1"}
    for kind in ("adjacent_plot", "vegetation", "water"):
        for row in site["features"]:
            region = shape(row["shape"])
            if row["kind"] == kind and region.geom_type.endswith("Polygon"):
                plan.fill(shapely.make_valid(region).intersection(window), ways[kind], RULE, 0.3)
    paths = [
        _lines(shape(row["shape"])).buffer((row["width_m"] or width) / 2)
        for row in site["features"]
        if (width := WAYS.get(row["kind"]))
    ]
    plan.fill(
        shapely.union_all(paths).intersection(window), "#ffffff", RULE, 0.4
    )  # one, so junctions are open
    for row in site["features"]:
        region = shape(row["shape"])
        if row["kind"] == "building" and region.geom_type.endswith("Polygon"):
            plan.fill(shapely.make_valid(region).intersection(window), "#cdd5d6", GREY, 0.4)
        elif row["kind"] == "tree" and isinstance(region, Point) and window.contains(region):
            x, y = plan.at(region.x, region.y)
            plan.add("circle", cx=x, cy=y, r=2.2, fill="#8fb07c")
    _design_on(plan, scene, colours, thickness)
    plan.fill(plot, "none", TEAL, 1.6)
    plan.compass(plan.width - 18, 26)
    plan.ruler(2, plan.height - 6)
    return plan


def _design_on(plan: Plan, scene: Scene, colours: dict[str, str], thickness: dict[str, float]) -> None:
    for thing in scene.objects:
        if isinstance(thing, Tree):
            continue
        plan.fill(footprint(thing), colours.get(str(thing.material_id), RULE), GREY, 0.25)
    for region in _footprints(scene, thickness):
        plan.fill(region, "#5d767b", INK, 0.5)
    for thing in scene.objects:
        if isinstance(thing, Tree):
            plan.fill(footprint(thing), "#6f9a5c", "#4f7a40", 0.4, fill_opacity=0.75)


def _footprints(scene: Scene, thickness: dict[str, float]) -> list[BaseGeometry]:
    return [
        placed(b, shapely.union_all([solid(s, thickness) for s, low in floors(b) if low + s.height_m > 0]))
        for b in scene.buildings
    ]


# A storey


def floor_plan(
    building: Building, storey: Storey, numbers: dict[str, int], thickness: dict[str, float], width: float
) -> Plan:
    """A storey cut through its windows, in the building's own axes, with sizes between outer faces."""
    whole, clear = solid(storey, thickness), interiors(storey, thickness)
    plan = Plan(whole.bounds, width, 330, margin=24, foot=6)
    walls = whole.difference(shapely.union_all(list(clear.values())))
    deepest = max(
        (thickness.get(str(w.construction_id), 0) for r in storey.rooms for w in r.walls), default=0
    )
    holes = [
        (o, _hole(a, b, o.offset_m, o.width_m, deepest + 0.02))
        for room in storey.rooms
        for wall, a, b in edges(room)
        for o in wall.openings
    ]
    plan.fill(walls.difference(shapely.union_all([h for _, h in holes])) if holes else walls, INK)
    for opening, hole in holes:
        gap = hole.intersection(walls)
        if opening.kind == "window":
            plan.fill(gap, "#ffffff", INK, 0.4)
            (ax, ay), (bx, by), (cx, cy), (dx, dy) = hole.exterior.coords[:4]
            middle = ((ax + dx) / 2, (ay + dy) / 2), ((bx + cx) / 2, (by + cy) / 2)
            plan.line(*(plan.at(*p) for p in middle), stroke=TEAL, width=0.9)
        else:
            plan.fill(gap, "#ffffff")
            _door(plan, hole)
    for room in storey.rooms:
        _name(plan, clear[room.id], numbers[room.id], room.name)
    west, south, east, north = whole.bounds
    (x1, y1), (x2, y2) = plan.at(west, north), plan.at(east, south)
    for (ax, ay), (bx, by) in (((x1, y1 - 10), (x2, y1 - 10)), ((x1 - 10, y1), (x1 - 10, y2))):
        level = ay == by
        plan.line((ax, ay), (bx, by), stroke=SOFT, width=0.5)
        for x, y in ((ax, ay), (bx, by)):
            plan.line((x, y - 3) if level else (x - 3, y), (x, y + 3) if level else (x + 3, y), stroke=SOFT)
    plan.text((x1 + x2) / 2, y1 - 17, f"{east - west:.2f} m", 7, color=SOFT)
    plan.text(x1 - 13, (y1 + y2) / 2, f"{north - south:.2f} m", 7, "end", SOFT)
    # North is straight up on the site, so it leans the other way in the building's axes.
    plan.compass(plan.width - 16, 24, -building.rotation_deg)
    plan.ruler(2, plan.height - 3)
    return plan


def _hole(a: Any, b: Any, offset: float, width: float, depth: float) -> Polygon:
    along = np.subtract(b, a) / math.dist(a, b)
    out = np.array([along[1], -along[0]]) * depth / 2
    p, q = np.array(a) + along * offset, np.array(a) + along * (offset + width)
    return Polygon([p + out, q + out, q - out, p - out])


def _door(plan: Plan, hole: Polygon) -> None:
    """The leaf, open, and the quarter circle it swings through. Which way it opens isn't in the design."""
    p, q, r, _ = (np.array(c) for c in hole.exterior.coords[:4])
    inward = (r - q) / np.linalg.norm(r - q)
    hinge, latch = (p + (r - q) / 2), (q + r) / 2
    width = float(np.linalg.norm(latch - hinge))
    leaf = hinge + inward * width
    plan.line(plan.at(*hinge), plan.at(*leaf), stroke=INK, width=0.7)
    turn = [
        hinge + width * (math.cos(t) * inward + math.sin(t) * (latch - hinge) / width)
        for t in np.linspace(0, math.pi / 2, 13)
    ]
    plan.line(*(plan.at(*p) for p in turn), stroke=GREY, width=0.4)


def _name(plan: Plan, clear: BaseGeometry, number: int, name: str) -> None:
    if clear.is_empty:
        return
    part = max(shapely.get_parts(clear), key=lambda p: p.area)
    spot = shapely.maximum_inscribed_circle(part)
    middle = part.centroid
    if part.boundary.distance(middle) < 0.95 * spot.length or not part.contains(middle):
        middle = Point(spot.coords[0])  # where there is most space, when that isn't the middle
    x, y = plan.at(middle.x, middle.y)
    west, _, east, _ = part.bounds
    space = (east - west) * plan.scale
    if len(f"{number}  {name}") * 4.1 < space and spot.length * plan.scale > 9:
        plan.text(x, y - 4, f"{number}  {name}", 7, bold=True)
        plan.text(x, y + 5, f"{clear.area:.1f} m²", 6.5, color=SOFT)
    else:
        plan.text(x, y, str(number), 7, bold=True)


# The building seen from above and to one side


@dataclass
class Style:
    walls: Ramp  # from the darkest side to the lightest
    roof: str
    glass: str
    door: str
    edge: str
    crown: str
    ground: bool = True


DAY = Style(
    [(150, 163, 166), (190, 200, 202), (224, 230, 231)],
    "#f4f6f6", "#3f6f78", "#8a6f55", "#6b7c80", "#7fa56b",
)  # fmt: skip
NIGHT = Style(
    [(22, 84, 92), (34, 104, 112), (52, 126, 133)],
    "#4a949b", "#d8ecec", "#a9cfcf", "#bfe0e0", "#2f7f78", ground=False,
)  # fmt: skip


def view(
    scene: Scene, colours: dict[str, str], thickness: dict[str, float], from_deg: float, width: float,
    tallest: float, style: Style = DAY,
) -> Figure:  # fmt: skip
    """The design as someone high up sees it from `from_deg`, without perspective, so that sizes compare.
    The shading of the walls only tells sides apart. It isn't sunlight."""
    turn, tilt = math.radians(from_deg), math.radians(35)
    near = np.array([math.sin(turn), math.cos(turn)])  # on the ground, towards the viewer
    right = np.array([-near[1], near[0]])
    light = 0.35 * near + 0.94 * right  # where the shading of the walls comes from

    def flat(x: float, y: float, z: float) -> tuple[float, float]:
        p = np.array([x, y])
        return float(p @ right), float(-(p @ near) * math.sin(tilt) + z * math.cos(tilt))

    faces: list[tuple[list[tuple[float, float]], str, str, float]] = []

    def face(points: Iterable[tuple[float, float, float]], fill: str, edge: str = "none", width: float = 0):
        faces.append(([flat(*p) for p in points], fill, edge or fill, width))

    def lid(region: BaseGeometry, z: float, fill: str, edge: str) -> None:
        for part in shapely.get_parts(region):
            if part.geom_type == "Polygon":
                face([(x, y, z) for x, y in part.exterior.coords[:-1]], fill, edge, 0.4)

    def upright(a: Any, b: Any, low: float, high: float, fill: str, edge: str = "") -> None:
        (ax, ay), (bx, by) = a, b
        face([(ax, ay, low), (bx, by, low), (bx, by, high), (ax, ay, high)], fill, edge or fill, 0.3)

    def prism(region: BaseGeometry, low: float, high: float, top: str, holes: Sequence[Any] = ()) -> None:
        pieces = []
        for part in shapely.get_parts(region):
            if part.geom_type != "Polygon":
                continue
            for n, ring in enumerate((part.exterior, *part.interiors)):
                corners = np.array(shapely.geometry.polygon.orient(Polygon(ring), 1).exterior.coords)
                inner = -1 if n else 1  # the sides of a hole face into it
                for a, b in zip(corners[:-1], corners[1:], strict=True):
                    along = (b - a) / max(np.linalg.norm(b - a), 1e-9)
                    out = np.array([along[1], -along[0]]) * inner
                    if out @ near <= 1e-6:
                        continue
                    count = max(1, math.ceil(math.dist(a, b) / 2))
                    # In narrow pieces, so that those further back can be drawn first
                    cuts = [a + (b - a) * n / count for n in range(count + 1)]
                    pieces += [((p + q) @ near / 2, p, q, out) for p, q in zip(cuts, cuts[1:], strict=False)]
        order = [(depth, 0, p, q, low, high, out, "") for depth, p, q, out in pieces]
        for p, q, bottom, upper, fill, out in holes:
            if out @ near > 1e-6:
                # After every piece of wall it lies on
                depth = max(p @ near, q @ near) + 0.01
                order.append((depth, 1, p, q, bottom, upper, out, fill))
        for _, _, p, q, bottom, upper, out, fill in sorted(order, key=lambda o: o[:2]):
            if fill:
                upright(p, q, bottom, upper, fill, style.edge)
            else:
                upright(p, q, bottom, upper, _mix(style.walls, (1 + out @ light) / 2))
        lid(region, high, top, style.edge)

    if style.ground:
        for thing in scene.objects:
            if isinstance(thing, Area) or (isinstance(thing, Strip) and not thing.height_m):
                lid(footprint(thing), 0, colours.get(str(thing.material_id), RULE), "none")

    standing: list[tuple[float, Any]] = []
    for building in scene.buildings:
        base = shapely.union_all([solid(s, thickness) for s in building.storeys])
        if not base.is_empty:
            middle = np.array(placed(building, base).centroid.coords[0])
            standing.append((middle @ near, building))
    standing += [(_middle(t) @ near, t) for t in scene.objects if isinstance(t, Tree | Block) or _tall(t)]
    crowns: list[tuple[int, Tree]] = []
    for _, thing in sorted(standing, key=lambda pair: pair[0]):
        if isinstance(thing, Building):
            for n, (storey, low) in enumerate(floors(thing)):
                if low + storey.height_m > 0:
                    earth = n == 0 and low <= PLINTH_M
                    prism(
                        placed(thing, solid(storey, thickness)),
                        0 if earth else max(low, 0), low + storey.height_m, style.roof,
                        list(_glass(thing, storey, low, thickness, style)),
                    )  # fmt: skip
        elif isinstance(thing, Tree):
            crowns.append((len(faces), thing))
        elif isinstance(thing, Block):
            if thing.clearance_m:
                for x, y in footprint(thing).exterior.coords[:4]:
                    face([(x, y, 0), (x, y, thing.clearance_m)], "none", style.edge, 0.6)
            top = colours.get(str(thing.material_id), style.roof) if style.ground else style.roof
            prism(footprint(thing), thing.clearance_m, thing.height_m, top)
        elif isinstance(thing, Strip):
            prism(footprint(thing), 0, thing.height_m, style.roof)

    spots = [p for points, *_ in faces for p in points]
    for _, tree in crowns:
        x, y = flat(*tree.position, (tree.height_m + tree.crown_base_m) / 2)
        reach = max(tree.crown_m, tree.height_m - tree.crown_base_m) / 2
        spots += [(x - reach, y - reach), (x + reach, y + reach), flat(*tree.position, 0)]
    if not spots:
        return Figure(width, 1)
    xs, ys = zip(*spots, strict=True)
    plan = Plan((min(xs), min(ys), max(xs), max(ys)), width, tallest, margin=6)
    waiting = list(crowns)
    for index in range(len(faces) + 1):
        while waiting and waiting[0][0] == index:
            _crown(plan, waiting.pop(0)[1], flat, tilt, style)
        if index < len(faces):
            points, fill, edge, stroke = faces[index]
            path = "M" + "L".join(" ".join(map(_short, plan.at(*p))) for p in points)
            plan.add("path", d=path + ("Z" if fill != "none" else ""), fill=fill, stroke=edge,
                     stroke_width=stroke, stroke_linejoin="round")  # fmt: skip
    return plan


def _tall(thing: Any) -> bool:
    return isinstance(thing, Strip) and thing.height_m > 0


def _middle(thing: Any) -> np.ndarray:
    return np.array(footprint(thing).centroid.coords[0])


def _crown(plan: Plan, tree: Tree, flat: Any, tilt: float, style: Style) -> None:
    middle, half = (tree.height_m + tree.crown_base_m) / 2, (tree.height_m - tree.crown_base_m) / 2
    foot, x, y = plan.at(*flat(*tree.position, 0)), *plan.at(*flat(*tree.position, middle))
    plan.line(foot, (x, y), stroke="#6b5a45" if style.ground else style.edge, width=0.8)
    up = math.hypot(half * math.cos(tilt), tree.crown_m / 2 * math.sin(tilt))
    plan.add("ellipse", cx=x, cy=y, rx=tree.crown_m / 2 * plan.scale, ry=up * plan.scale, fill=style.crown,
             fill_opacity=0.88, stroke=style.edge, stroke_width=0.3)  # fmt: skip


def _glass(building: Building, storey: Storey, low: float, thickness: dict[str, float], style: Style):
    """Windows and doors to the outside: their corners on the ground, heights, colour and outward side."""
    beyond = stretches(storey)
    turn = math.radians(building.rotation_deg)
    axes = np.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
    for room in storey.rooms:
        for wall, a, b in edges(room):
            along = np.subtract(b, a) / math.dist(a, b)
            out = np.array([along[1], -along[0]])
            face = np.array(a) + out * thickness.get(str(wall.construction_id), 0) / 2
            for o in wall.openings:
                middle = o.offset_m + o.width_m / 2
                part = next((p for p in beyond[wall.id] if p.start_m <= middle <= p.end_m), None)
                bottom, top = max(low + o.sill_m, 0), low + o.sill_m + o.height_m
                if part is None or part.room_id or top <= 0:
                    continue
                ends = (o.offset_m, o.offset_m + o.width_m)
                p, q = (axes @ (face + along * at) + building.position for at in ends)
                yield p, q, bottom, top, style.glass if o.kind == "window" else style.door, axes @ out


def _mix(ramp: Ramp, share: float) -> str:
    at = min(max(share, 0), 1) * (len(ramp) - 1)
    low = min(int(at), len(ramp) - 2)
    r, g, b = (round(p + (q - p) * (at - low)) for p, q in zip(ramp[low], ramp[low + 1], strict=True))
    return f"#{r:02x}{g:02x}{b:02x}"


# The sun


def sun_path(days: Sequence[dict[str, Any]], width: float) -> Figure:
    """The sun's way across the sky, seen from below with north at the top. The edge is the horizon and the
    middle is straight above. Each day: its name, and (hour, altitude, azimuth) while the sun is up."""
    size = width - 40
    fig = Figure(width, width)
    middle, reach = width / 2, size / 2

    def at(altitude: float, azimuth: float) -> tuple[float, float]:
        r, turn = reach * (90 - altitude) / 90, math.radians(azimuth)
        return middle + r * math.sin(turn), middle - r * math.cos(turn)

    for altitude in (0, 30, 60):
        colour, thick = (RULE, 0.4) if altitude else (GREY, 0.8)
        r = reach * (90 - altitude) / 90
        fig.add("circle", cx=middle, cy=middle, r=r, fill="none", stroke=colour, stroke_width=thick)
        if altitude:
            fig.text(*at(altitude, 180), f"{altitude}°", 6, color=GREY)
    for azimuth in range(0, 360, 30):
        fig.line(at(0, azimuth), at(90, azimuth), stroke=RULE, width=0.3)
    for name, azimuth in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
        x, y = at(-9, azimuth)
        fig.text(x, y, name, 8, bold=name == "N")
    for day in days:
        way = [at(altitude, azimuth) for _, altitude, azimuth in day["way"]]
        if len(way) > 1:
            fig.line(*way, stroke="#c98a12", width=1.4)
        for hour, altitude, azimuth in day["way"]:
            if abs(hour - round(hour)) < 1e-6:
                x, y = at(altitude, azimuth)
                fig.add("circle", cx=x, cy=y, r=1.6, fill=SUN, stroke="#8a5f0c", stroke_width=0.4)
                if day.get("hours") and round(hour) % 3 == 0:
                    fig.text(x, y - 6.5, str(round(hour)), 6, color=SOFT)
    return fig


# Results


def even_stops(lowest: float, highest: float) -> list[float]:
    """Five round numbers, evenly spread, that hold everything. The same rule as on the screen."""
    ten = 0.1
    while True:
        for step, multiple in ((1, 0.5), (1.5, 1.5), (2, 1), (2.5, 2.5), (4, 2), (5, 5), (6, 2)):
            size, unit = round(step * ten, 9), round(multiple * ten, 9)
            first = math.floor(round(lowest / unit, 9)) * unit
            if round(first + 4 * size, 9) >= highest:
                return [round(first + n * size, 9) for n in range(5)]
        ten *= 10


def along(stops: Sequence[float], values: np.ndarray) -> np.ndarray:
    """How far along the scale each value is, from 0 to 1. The same amount of colour goes between stops."""
    return np.interp(values, stops, np.linspace(0, 1, len(stops)))


def painted(grid: dict[str, Any], frame: int, ramp: Ramp, stops: Sequence[float]) -> bytes:
    """A picture with one square of colour for each cell, north or the far side at the top."""
    values = np.array([math.nan if v is None else v for v in grid["values"][frame]], float)
    values = values.reshape(grid["nv"], grid["nu"])
    share = along(stops, np.nan_to_num(values))
    colours = np.stack(
        [np.interp(share, np.linspace(0, 1, len(ramp)), [c[n] for c in ramp]) for n in range(3)], axis=-1
    )
    alpha = np.where(np.isnan(values), 0, 255)[..., None]
    pixels = np.concatenate([np.round(colours), alpha], axis=-1).astype(np.uint8)[::-1]
    times = max(1, 600 // max(pixels.shape[:2]))  # large squares, so that no reader blurs them
    pixels = pixels.repeat(times, axis=0).repeat(times, axis=1)
    out = io.BytesIO()
    Image.fromarray(pixels, "RGBA").save(out, "PNG", optimize=False)
    return out.getvalue()


def ground_map(
    grids: list[dict[str, Any]], frame: int, ramp: Ramp, stops: Sequence[float], plot: BaseGeometry | None,
    scene: Scene, thickness: dict[str, float], width: float, tallest: float,
) -> Plan:  # fmt: skip
    """Results on the ground, with the outline of the plot, the buildings and the crowns of the trees."""
    corners = [_corners(g) for g in grids]
    around = shapely.union_all([*corners, *([plot] if plot is not None else [])])
    plan = Plan(around.bounds, width, tallest, margin=2)
    for grid in grids:
        _paste(plan, grid, painted(grid, frame, ramp, stops))
    for region in _footprints(scene, thickness):
        plan.fill(region, "#ffffff", INK, 0.6)
    for thing in scene.objects:
        if isinstance(thing, Tree):
            plan.fill(footprint(thing), "none", INK, 0.4, stroke_dasharray="1.5 1.2")
    if plot is not None:
        plan.fill(plot, "none", TEAL, 1.2)
    return plan


def room_map(
    building: Building, storey: Storey, grids: list[dict[str, Any]], ramp: Ramp, stops: Sequence[float],
    thickness: dict[str, float], width: float, tallest: float,
) -> Plan:  # fmt: skip
    """Results on the floor of a storey, turned back to the building's own axes like the floor plans."""
    whole, clear = solid(storey, thickness), interiors(storey, thickness)
    plan = Plan(whole.bounds, width, tallest, margin=2)
    plan.fill(whole.difference(shapely.union_all(list(clear.values()))), "#8b9a9d")
    for grid in grids:
        turn = -math.radians(building.rotation_deg)
        axes = np.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
        origin = axes @ (np.array(grid["origin"][:2]) - building.position)
        u, v = axes @ np.array(grid["u"][:2]), axes @ np.array(grid["v"][:2])
        moved = {**grid, "origin": origin.tolist(), "u": u.tolist(), "v": v.tolist()}
        _paste(plan, moved, painted(grid, 0, ramp, stops))
    return plan


def _corners(grid: dict[str, Any]) -> Polygon:
    o, u, v = (np.array(grid[k][:2]) for k in ("origin", "u", "v"))
    a, b = u * grid["cell_u"] * grid["nu"], v * grid["cell_v"] * grid["nv"]
    return Polygon([o, o + a, o + a + b, o + b])


def _paste(plan: Plan, grid: dict[str, Any], png: bytes) -> None:
    """The picture covers the grid exactly, turned with it."""
    p, q, _, s = (np.array(plan.at(*c)) for c in _corners(grid).exterior.coords[:4])
    a, b = q - p, p - s  # along the picture's width, and down its height
    matrix = " ".join(f"{n:.6f}" for n in (*a, *b, *s))
    content = base64.b64encode(png).decode()
    plan.add("image", width=1, height=1, preserveAspectRatio="none", transform=f"matrix({matrix})",
             href=f"data:image/png;base64,{content}")  # fmt: skip


def scale_bar(ramp: Ramp, stops: Sequence[float], unit: str, width: float = 220) -> Figure:
    """The colours with their values, for the maps beside it."""
    fig, count = Figure(width, 24), 60
    for n in range(count):
        fill = _mix(ramp, (n + 0.5) / count)
        fig.add("rect", x=width * n / count, y=0, width=width / count + 0.3, height=7, fill=fill)
    for n, stop in enumerate(stops):
        x = width * n / (len(stops) - 1)
        anchor = "start" if n == 0 else "end" if n == len(stops) - 1 else "middle"
        fig.text(x, 14, f"{stop:,.10g}", 7, anchor, SOFT)
    fig.text(width + 6, 14, unit, 7, "start", SOFT)
    return fig


def bars(rows: Sequence[tuple[str, float]], read: Any, width: float, first: str = GREY) -> Figure:
    """One bar for each row, from zero, with its value at the end. The first may have a colour of its own."""
    name_width = min(width * 0.42, 6 + max(len(name) for name, _ in rows) * 3.7)
    most = max(max(value for _, value in rows), 1e-9)
    fig, space = Figure(width, 15.0 * len(rows) + 2), width - name_width - 58
    for n, (name, value) in enumerate(rows):
        y = 15 * n + 1
        length = max(space * value / most, 0)
        letters = int(name_width / 3.7)
        fig.text(0, y + 6, name if len(name) <= letters + 1 else name[: letters - 1] + "…", 7.5, "start")
        fig.add("rect", x=name_width, y=y, width=length, height=11.0, fill=GREY if n else first, rx=1)
        fig.text(name_width + length + 4, y + 6, read(value), 7.5, "start", SOFT)
    return fig


def stacked(
    columns: Sequence[str],
    series: Sequence[tuple[str, str, Sequence[float]]],
    unit: str,
    width: float,
    height: float,
    most: float,
) -> Figure:  # fmt: skip
    """One column for each month, split by what it is for. Each series: name, colour, values. `most` is the
    highest column of all charts that will be compared."""
    fig = Figure(width, height)
    left, top, bottom = 30.0, 20.0, 16.0
    stops = even_stops(0, max(most, 1e-6))
    ground, tall = height - bottom, height - bottom - top
    for stop in stops:
        y = ground - tall * stop / stops[-1]
        fig.line((left, y), (width, y), stroke=GREY if stop == 0 else RULE, width=0.4)
        fig.text(left - 4, y, f"{stop:,.10g}", 6.5, "end", SOFT)
    step = (width - left) / len(columns)
    for n, name in enumerate(columns):
        x, at = left + step * n + step * 0.18, ground
        for _, colour, values in series:
            tall_part = tall * max(values[n], 0) / stops[-1]
            if tall_part > 0:
                fig.add("rect", x=x, y=at - tall_part, width=step * 0.64, height=tall_part, fill=colour,
                        stroke="#ffffff", stroke_width=0.6)  # fmt: skip
            at -= tall_part
        fig.text(left + step * (n + 0.5), ground + 8, name, 6.5, color=SOFT)
    x = left
    fig.text(0, 5, unit, 6.5, "start", SOFT)
    for name, colour, _ in series:
        fig.add("rect", x=x + 4, y=2, width=7, height=7, fill=colour)
        fig.text(x + 14, 5.5, name, 7, "start")
        x += 24 + len(name) * 3.7
    return fig


def lines(
    columns: Sequence[str], series: Sequence[tuple[str, str, Sequence[float | None]]],
    band: tuple[str, Sequence[float | None], Sequence[float | None]] | None, unit: str, width: float,
    height: float = 160,
) -> Figure:  # fmt: skip
    """Lines through the hours of a day, each named at its end, over a band from lowest to highest."""
    fig = Figure(width, height)
    left, right, top, bottom = 26.0, 92.0, 12.0, 16.0
    known = [v for _, _, values in series for v in values if v is not None]
    if band:
        known += [v for values in band[1:] for v in values if v is not None]  # type: ignore[union-attr]
    if not known:
        return Figure(width, 1)
    stops = even_stops(min(known), max(known))
    ground, tall = height - bottom, height - bottom - top
    step = (width - left - right) / max(len(columns) - 1, 1)

    def at(n: int, value: float) -> tuple[float, float]:
        return left + step * n, ground - tall * (value - stops[0]) / (stops[-1] - stops[0])

    if band:
        there = [n for n in range(len(columns)) if band[1][n] is not None and band[2][n] is not None]
        if there:
            edge = [at(n, band[2][n] or 0) for n in there] + [at(n, band[1][n] or 0) for n in reversed(there)]
            fig.add("path", d="M" + "L".join(" ".join(map(_short, p)) for p in edge) + "Z", fill=PALE)
    for stop in stops:
        y = at(0, stop)[1]
        fig.line((left, y), (width - right, y), stroke=RULE, width=0.4)
        fig.text(left - 4, y, f"{stop:g}", 6.5, "end", SOFT)
    for n in range(0, len(columns), 3):
        fig.text(at(n, stops[0])[0], ground + 8, columns[n], 6.5, color=SOFT)
    ends = []
    for name, colour, values in series:
        run: list[tuple[float, float]] = []
        for n, value in enumerate([*values, None]):
            if value is not None:
                run.append(at(n, value))
            elif run:
                if len(run) > 1:
                    fig.line(*run, stroke=colour, width=1.5, stroke_linejoin="round")
                run = []
        points = [at(n, value) for n, value in enumerate(values) if value is not None]
        if points:
            ends.append((points[-1][1], name, colour))
    lowest = -math.inf
    for y, name, colour in sorted(ends):
        y = lowest = max(y, lowest + 10)  # names that would touch move apart
        x = width - right + 6
        fig.line((x, y), (x + 8, y), stroke=colour, width=1.5)
        fig.text(x + 12, y, name, 7, "start")
    fig.text(0, 3, unit, 6.5, "start", SOFT)
    return fig


def turned(region: BaseGeometry, building: Building) -> BaseGeometry:
    """From the site back to the building's own axes."""
    x, y = building.position
    return rotate(translate(region, -x, -y), -building.rotation_deg, origin=(0, 0))


def clear_size(region: BaseGeometry) -> tuple[float, float]:
    """The longer and shorter side of the smallest rectangle around a room."""
    if region.is_empty:
        return 0.0, 0.0
    a, b, c = shapely.get_coordinates(region.minimum_rotated_rectangle)[:3]
    longer, shorter = sorted((math.dist(a, b), math.dist(b, c)), reverse=True)
    return longer, shorter
