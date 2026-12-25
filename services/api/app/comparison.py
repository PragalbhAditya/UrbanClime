"""What designs can be compared on: amounts, costs, limits, and the results of their simulations.

Nothing here is estimated. A missing result, price or plot leaves the value out, and says so.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from shapely import get_coordinates
from shapely.geometry import Polygon
from shapely.ops import unary_union

from app.scene import Building, Room, RoomUse, Scene, edges, footprint, on_site, outline, stretches

LIVED_IN = {
    RoomUse.BEDROOM, RoomUse.LIVING, RoomUse.KITCHEN, RoomUse.STUDY, RoomUse.OFFICE, RoomUse.CLASSROOM,
    RoomUse.CONFERENCE, RoomUse.LABORATORY,
}  # fmt: skip
GREEN = {"lawn", "garden"}
SAME = 0.01  # differences under 1 % don't make a design better. Our own judgement
EACH = {"tree": "Tree", "seating": "Seating", "street_furniture": "Street furniture"}
BY_AREA = {
    "lawn": "Lawn", "garden": "Garden", "paving": "Paving", "parking": "Parking", "water": "Water",
    "pool": "Pool", "road": "Road", "footpath": "Footpath", "driveway": "Driveway", "structure": "Structure",
    "canopy": "Canopy", "solar_carport": "Solar carport",
}  # fmt: skip
OTHERS = {"boundary_wall": "Boundary wall", "overhang": "Overhangs", "fin": "Side fins"}


# What a design contains


class Item(BaseModel):
    key: str  # a construction's ID, or the kind of thing
    name: str
    unit: Literal["m²", "each"]
    amount: float


class Place(BaseModel):
    name: str  # of the room
    value: float


class Amounts(BaseModel):
    items: list[Item]
    floor_m2: float  # inside the centre lines of the walls, all storeys
    footprint_m2: float  # basements left out
    plot_m2: float | None
    coverage_percent: float | None  # only what stands on the plot
    outside_m2: float | None  # the ground buildings take outside it
    floor_area_ratio: float | None
    green_m2: float
    green_percent: float | None
    trees: int
    smallest_room: Place | None  # of those people spend time in, as are the next
    narrowest_room: Place | None
    narrowest_door: Place | None


def covers(building: Building) -> Any:
    """The ground a building stands on."""
    rooms = [outline(r) for s in building.storeys if s.level >= 0 for r in s.rooms]
    return on_site(building, unary_union(rooms))


def width(room: Room) -> float:
    a, b, c = get_coordinates(outline(room).minimum_rotated_rectangle)[:3]
    return min(math.dist(a, b), math.dist(b, c))


def exposed_roofs(scene: Scene) -> list[tuple[Room, float]]:
    """Every room with some roof under the sky, and how much."""
    found = []
    for building in scene.buildings:
        for index, storey in enumerate(building.storeys):
            higher = building.storeys[index + 1].rooms if index + 1 < len(building.storeys) else []
            above = unary_union([outline(r) for r in higher])
            for room in storey.rooms:
                area = outline(room).difference(above).area
                if area > 0.01:
                    found.append((room, area))
    return found


def _count(scene: Scene) -> dict[str, float]:
    items: dict[str, float] = defaultdict(float)
    for room, area in exposed_roofs(scene):
        items[str(room.roof_construction_id)] += area
    for storey in (s for b in scene.buildings for s in b.storeys):
        beyond = stretches(storey)
        built_of = {w.id: str(w.construction_id) for r in storey.rooms for w in r.walls}
        for room in storey.rooms:
            items[str(room.floor_construction_id)] += outline(room).area
            for wall, _, _ in edges(room):
                mine = built_of[wall.id]
                # Two rooms each have their own side of the wall between them, so each side counts for half.
                for part in beyond[wall.id]:
                    share = 0.5 if part.wall_id else 1
                    items[mine] += share * (part.end_m - part.start_m) * storey.height_m
                for hole in wall.openings:
                    area, middle = hole.width_m * hole.height_m, hole.offset_m + hole.width_m / 2
                    items[str(hole.construction_id)] += area
                    items["overhang"] += hole.overhang_m * hole.width_m
                    items["fin"] += 2 * hole.fin_m * hole.height_m
                    other = next((p.wall_id for p in beyond[wall.id] if p.start_m <= middle <= p.end_m), None)
                    items[mine] -= area / 2
                    items[built_of[other] if other else mine] -= area / 2
    for thing in scene.objects:
        if thing.kind in EACH:
            items[thing.kind] += 1
        elif thing.shape == "strip" and thing.kind == "boundary_wall":
            items[thing.kind] += footprint(thing).area / thing.width_m * thing.height_m
        else:
            items[thing.kind] += footprint(thing).area
    return items


def amounts(scene: Scene, plot: Any | None, names: dict[UUID, str]) -> Amounts:
    items = _count(scene)
    named = {str(id): name for id, name in names.items()} | EACH | BY_AREA | OTHERS
    rooms = [r for b in scene.buildings for s in b.storeys for r in s.rooms]
    lived_in = [r for r in rooms if r.use in LIVED_IN]
    doors = [(r, o) for r in rooms for w in r.walls for o in w.openings if o.kind == "door"]
    buildings = unary_union([covers(b) for b in scene.buildings])
    green = unary_union([footprint(o) for o in scene.objects if o.kind in GREEN]).difference(buildings)
    if plot is not None:
        green = green.intersection(plot)
    outside = buildings.difference(plot).area if plot is not None else None
    floor = sum(outline(r).area for r in rooms)

    def least(found: list[tuple[Room, float]]) -> Place | None:
        room, value = min(found, key=lambda pair: pair[1], default=(None, 0))
        return Place(name=room.name, value=round(value, 3)) if room else None

    def of_plot(value: float, digits: int, times: float = 1) -> float | None:
        return round(times * value / plot.area, digits) if plot is not None else None

    return Amounts(
        items=sorted(
            (
                Item(key=k, name=named.get(k, k), unit="each" if k in EACH else "m²", amount=round(n, 2))
                for k, n in items.items()
                if n > 0.005
            ),
            key=lambda i: i.name,
        ),
        floor_m2=round(floor, 2),
        footprint_m2=round(buildings.area, 2),
        plot_m2=round(plot.area, 1) if plot is not None else None,
        coverage_percent=of_plot(buildings.area - (outside or 0), 2, 100),
        outside_m2=None if outside is None else round(outside, 2),
        floor_area_ratio=of_plot(floor, 3),
        green_m2=round(green.area, 2),
        green_percent=of_plot(green.area, 2, 100),
        trees=int(items.get("tree", 0)),
        smallest_room=least([(r, outline(r).area) for r in lived_in]),
        narrowest_room=least([(r, width(r)) for r in lived_in]),
        narrowest_door=least([(r, o.width_m) for r, o in doors]),
    )


# Money and limits, which only people can give

Amount = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]
Percent = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Price(Strict):
    build: Amount | None = None  # for one m², or for one
    upkeep: Amount | None = None  # the same, each year


class Limits(Strict):
    """What a design must keep to. Entered by the user, who has to know the rules that apply there."""

    budget: Amount | None = None
    coverage_percent: Percent | None = None
    floor_area_ratio: Amount | None = None
    green_percent: Percent | None = None
    room_m2: Amount | None = None
    room_width_m: Amount | None = None
    door_width_m: Amount | None = None


class ComparisonSettings(Strict):
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "INR"
    electricity_price: Amount | None = None  # for one kWh
    prices: Annotated[
        dict[Annotated[str, StringConstraints(max_length=40)], Price], Field(max_length=500)
    ] = {}
    limits: Limits = Limits()


class Cost(BaseModel):
    build: float | None  # None while anything has no price
    missing: list[str]
    upkeep: float | None  # a year, for the things that were given one


def cost(of: Amounts, prices: dict[str, Price]) -> Cost:
    known = {i.key: prices.get(i.key, Price()) for i in of.items}
    missing = [i.name for i in of.items if known[i.key].build is None]
    upkeep = [i.amount * p for i in of.items if (p := known[i.key].upkeep) is not None]
    return Cost(
        build=None if missing else round(sum(i.amount * (known[i.key].build or 0) for i in of.items), 2),
        missing=missing,
        upkeep=round(sum(upkeep), 2) if upkeep else None,
    )


class Check(BaseModel):
    key: str
    label: str
    limit: float
    value: float | None
    where: str = ""  # the room it was found in
    kept: bool | None  # None when it can't be told


def check(of: Amounts, money: Cost, limits: Limits) -> list[Check]:
    rows: list[tuple[str, str, bool, float | Place | None]] = [
        ("budget", "Construction cost at most", True, money.build),
        ("coverage_percent", "Share of the plot built on at most", True, of.coverage_percent),
        ("floor_area_ratio", "Floor area ratio at most", True, of.floor_area_ratio),
        ("green_percent", "Green share of the plot at least", False, of.green_percent),
        ("room_m2", "Smallest room at least", False, of.smallest_room),
        ("room_width_m", "Narrowest room at least", False, of.narrowest_room),
        ("door_width_m", "Narrowest door at least", False, of.narrowest_door),
    ]
    found = []
    for key, label, at_most, at in rows:
        limit = getattr(limits, key)
        if limit is None:
            continue
        value = at.value if isinstance(at, Place) else at
        kept = None if value is None else (value <= limit + 1e-6 if at_most else value >= limit - 1e-6)
        where = at.name if isinstance(at, Place) else ""
        found.append(Check(key=key, label=label, limit=limit, value=value, where=where, kept=kept))
    return found


# What simulations found


@dataclass(frozen=True)
class Measure:
    key: str
    label: str
    unit: str
    better: Literal["less", "more"] | None  # None: which is better depends on the climate and the season
    study: str | None = None


MEASURES = [
    Measure("floor_m2", "Floor area", "m²", None),
    Measure("coverage_percent", "Share of the plot built on", "%", None),
    Measure("green_percent", "Green share of the plot", "%", "more"),
    Measure("trees", "Trees", "", None),
    Measure("hot_hours", "Time too hot in rooms people use", "h a year", "less", "energy"),
    Measure("hottest_c", "Hottest it feels in any of them", "°C", "less", "energy"),
    Measure("cooling_kwh", "Heat taken out by cooling", "kWh a year", "less", "energy"),
    Measure("heating_kwh", "Heat added by heating", "kWh a year", "less", "energy"),
    Measure("electricity_kwh", "Electricity", "kWh a year", "less", "energy"),
    Measure("electricity_kwh_m2", "Electricity for each m² of floor", "kWh/m² a year", "less", "energy"),
    Measure("enough_daylight", "Floor with enough daylight", "%", "more", "daylight"),
    Measure("useful_daylight", "Time with useful daylight", "%", "more", "daylight"),
    Measure("too_much_sun", "Floor with too much direct sun", "%", "less", "daylight"),
    Measure("felt_c", "How hot it feels outdoors in the hottest hour", "°C", "less", "outdoor"),
    Measure("strong_heat_h", "Time of strong heat stress outdoors", "h a day", "less", "outdoor"),
    Measure("shade", "Shaded ground while the sun is up", "%", "more", "outdoor"),
    Measure("garden_shade", "Shade in the garden", "%", "more", "solar"),
    Measure("parking_shade", "Shade on the parking", "%", "more", "solar"),
    Measure("wall_sun_h", "Direct sun on outside walls", "h a day", None, "solar"),
    Measure("roof_sun_h", "Direct sun on roofs", "h a day", None, "solar"),
    Measure("build_cost", "Construction cost", "money", "less"),
    Measure("upkeep_cost", "Upkeep, where a price is given", "money a year", "less"),
    Measure("running_cost", "Electricity bill", "money a year", "less", "energy"),
]
# What a study is asked, in words
SETTINGS = {
    "weather_id": "weather",
    "hours": "hours rooms are used",
    "closed": "days closed",
    "hvac_hours": "hours of heating and cooling",
    "cooling_cop": "efficiency of cooling",
    "heating_cop": "efficiency of heating",
    "windows_ach": "opening of windows",
    "too_hot_c": "what counts as too hot",
    "terrain": "terrain",
    "ground_reflectance": "light reflected by the ground",
    "include_surroundings": "whether surroundings are included",
    "dates": "dates",
    "date": "date",
    "step_minutes": "time step",
    "cell_m": "spacing of points",
    "ground_margin_m": "ground around the plot",
    "other_ground": "ground where nothing is drawn",
    "plane_m": "height of the points",
    "quality": "quality",
    "reflectance": "light reflected by surfaces",
    "occupied_from": "start of the working day",
    "occupied_to": "end of the working day",
}
USUAL_GOALS = ["electricity_kwh_m2", "hot_hours", "enough_daylight", "strong_heat_h", "build_cost"]
Values = dict[str, float | None]


def _mean(pairs: Sequence[tuple[float, float]]) -> float | None:
    """The mean of (value, weight)."""
    total = sum(weight for _, weight in pairs)
    return round(sum(value * weight for value, weight in pairs) / total, 2) if total else None


def _energy(summary: dict[str, Any], lived_in: set[str]) -> Values:
    rooms = summary["rooms"]
    used = [r for r in rooms if r["room_id"] in lived_in]
    return {
        "hot_hours": _mean([(r["hot_hours_in_use"], r["area_m2"]) for r in used]),
        "hottest_c": max((r["hottest_c"] for r in used), default=None),
        "cooling_kwh": round(sum(r["cooling_kwh"] for r in rooms), 1),
        "heating_kwh": round(sum(r["heating_kwh"] for r in rooms), 1),
        "electricity_kwh": summary["electricity_kwh"],
        "electricity_kwh_m2": summary["electricity_kwh_m2"],
    }


def _daylight(summary: dict[str, Any], _: set[str]) -> Values:
    rooms = summary["frames"][0]["rooms"]

    def mean(key: str) -> float | None:
        return _mean([(r[key], r["area_m2"]) for r in rooms if r.get(key) is not None])

    return {
        "enough_daylight": mean("sda_percent"),
        "useful_daylight": mean("useful_mean"),
        "too_much_sun": mean("ase_percent"),
    }


def _outdoor(summary: dict[str, Any], _: set[str]) -> Values:
    shaded = [(h["shaded_percent"], 1.0) for h in summary["hours"] if h["shaded_percent"] is not None]
    return {
        "felt_c": summary["hottest"]["utci_mean_c"],
        "strong_heat_h": summary["strong_heat_stress_mean_h"],
        "shade": _mean(shaded),
    }


def _solar(summary: dict[str, Any], _: set[str]) -> Values:
    def mean(key: str) -> float | None:
        return _mean([(f[key], 1.0) for f in summary["frames"] if f.get(key) is not None])

    return {
        "garden_shade": mean("garden_shaded_percent"),
        "parking_shade": mean("parking_shaded_percent"),
        "wall_sun_h": mean("wall_mean_h"),
        "roof_sun_h": mean("roof_mean_h"),
    }


READ: dict[str, Callable[[dict[str, Any], set[str]], Values]] = {
    "energy": _energy, "daylight": _daylight, "outdoor": _outdoor, "solar": _solar,
}  # fmt: skip


def lived_in(scene: Scene) -> list[str]:
    return [r.id for b in scene.buildings for s in b.storeys for r in s.rooms if r.use in LIVED_IN]


# Which design is better


def beaten_by(
    values: Sequence[Sequence[float | None]], goals: Sequence[Measure], within_limits: Sequence[bool]
) -> list[list[int] | None]:
    """For each design, the ones that are at least as good on every goal and better on one. What nobody beats
    is a real choice between goals (a Pareto front). None: it can't be judged, because a result is missing."""

    def ahead(mine: float, theirs: float, goal: Measure) -> bool:
        gap = theirs - mine if goal.better == "less" else mine - theirs
        return gap > SAME * max(abs(mine), abs(theirs))

    def beats(one: Sequence[Any], other: Sequence[Any]) -> bool:
        pairs = list(zip(one, other, goals, strict=True))
        return any(ahead(a, b, g) for a, b, g in pairs) and not any(ahead(b, a, g) for a, b, g in pairs)

    judged = [bool(goals) and all(v is not None for v in row) for row in values]
    return [
        [n for n, one in enumerate(values) if n != m and judged[n] and within_limits[n] and beats(one, mine)]
        if judged[m]
        else None
        for m, mine in enumerate(values)
    ]


def plot_shape(geometry: dict[str, Any] | None) -> Polygon | None:
    return Polygon(geometry["coordinates"][0], geometry["coordinates"][1:]) if geometry else None
