"""Materials and constructions that come with UrbanClime. Every physical value names its source.

Colours are only for drawing and never enter a simulation. A simulation job keeps its own copy of the
values it used, so changing one here can't change an old result.
"""

import uuid
from typing import Annotated

from pydantic import BaseModel, Field

from app.scene import RoomUse

_IDS = uuid.UUID("6f0f6a52-3c39-4f7e-9d53-6c1c8f1f5a10")

BEE = (
    "Thermal properties of building and insulating materials, Bureau of Energy Efficiency (India), "
    "draft Uttarakhand Eco-Niwas Samhita 2021, Annexure 5, Table 7"
)
ASHRAE = "ASHRAE Handbook of Fundamentals 2005, from EnergyPlus's dataset ASHRAE_2005_HOF_Materials"
LAND_COVER = "SOLWEIG land cover table landcoverclasses_2016a (UMEP)"
SURFACE = "Sunlight absorbed (0.7) and heat radiated (0.9) are EnergyPlus's defaults, not measurements."
WINDOWS = "Centre-of-glass values calculated by the EnergyPlus team, dataset WindowConstructs"

R_INSIDE, R_OUTSIDE = 0.13, 0.04  # ISO 6946 surface resistances for a wall, m²K/W


def built_in_id(name: str) -> uuid.UUID:
    return uuid.uuid5(_IDS, name)


class Material(BaseModel):
    id: uuid.UUID
    name: str
    category: str
    conductivity: float | None = None  # W/(m K)
    density: float | None = None  # kg/m³
    specific_heat: float | None = None  # J/(kg K)
    thermal_resistance: float | None = None  # m²K/W, only for air gaps
    solar_absorptance: float
    thermal_emittance: float
    source: str
    color: str
    built_in: bool = True


class Layer(BaseModel):
    material_id: uuid.UUID
    thickness_m: float


class Construction(BaseModel):
    id: uuid.UUID
    name: str
    kind: str  # opaque or glazing
    layers: list[Layer] = []  # from outside to inside
    u_value: float  # W/(m²K), surface to surface air films included
    shgc: float | None = None
    visible_transmittance: float | None = None
    source: str = ""
    color: str
    built_in: bool = True


def _solid(name, category, density, conductivity, specific_heat, color, source=BEE, absorbs=0.7, emits=0.9):
    return Material(
        id=built_in_id(f"material/{name}"),
        name=name,
        category=category,
        density=density,
        conductivity=conductivity,
        specific_heat=specific_heat,
        solar_absorptance=absorbs,
        thermal_emittance=emits,
        source=f"{source}. {SURFACE}" if (absorbs, emits) == (0.7, 0.9) else source,
        color=color,
    )


def _ground(name, absorbs, emits, color, source=LAND_COVER):
    return Material(
        id=built_in_id(f"material/{name}"),
        name=name,
        category="ground",
        solar_absorptance=absorbs,
        thermal_emittance=emits,
        source=source,
        color=color,
    )


MATERIALS = [
    _solid("Burnt clay brick", "masonry", 1920, 0.98, 800, "#a8604a"),
    _solid("Hollow clay brick", "masonry", 1520, 0.631, 650, "#b56f55"),
    _solid("Fly ash brick", "masonry", 1650, 0.856, 930, "#9a9791"),
    _solid("AAC block", "masonry", 642, 0.184, 1240, "#d5d7d4"),
    _solid("Stabilised soil block", "masonry", 1800, 1.201, 1070, "#b48a62"),
    _solid("Reinforced concrete", "concrete", 2288, 1.58, 880, "#a9adad"),
    _solid("Dense concrete", "concrete", 2410, 1.74, 880, "#a3a7a8"),
    _solid("Foam concrete", "concrete", 400, 0.084, 920, "#c9cccb"),
    _solid("Mud phuska", "roof", 1622, 0.519, 880, "#a98765"),
    _solid("Brick tile", "finish", 1892, 0.798, 880, "#b5674c"),
    _solid("Cement plaster", "finish", 1762, 0.721, 840, "#dcdcd6"),
    _solid(
        "Cement plaster, white coated",
        "finish",
        1762,
        0.721,
        840,
        "#f4f5f2",
        source=f"{BEE}, as cement plaster. Sunlight absorbed and heat radiated: the least that California's "
        "2025 Energy Code, section 140.3, accepts of a low-sloped roof after three years outdoors",
        absorbs=0.37,
        emits=0.75,
    ),
    _solid("Cement mortar", "finish", 1648, 0.719, 920, "#c4c5c1"),
    _solid("Gypsum plaster", "finish", 1120, 0.512, 960, "#ecece8"),
    _solid("Stone", "finish", 2560, 3.17, 790, "#b9b3a6", source=ASHRAE),
    _solid("Timber", "wood", 720, 0.144, 1680, "#a87f55"),
    _solid("Plywood", "wood", 640, 0.174, 1760, "#c09a6b"),
    _solid("Expanded polystyrene", "insulation", 24, 0.035, 1340, "#eef0f0"),
    _solid("Bonded mineral wool", "insulation", 48, 0.042, 1000, "#d9cf9c"),
    _solid("Steel sheet", "metal", 7824, 45.28, 500, "#b4bcc0", source=ASHRAE),
    _ground("Asphalt", 0.82, 0.95, "#4c5154"),
    _ground("Paving stone", 0.80, 0.95, "#a9a8a2"),
    _ground("Grass", 0.84, 0.94, "#7fa668"),
    _ground("Bare soil", 0.75, 0.94, "#a68a6a"),
    _ground("Water", 0.95, 0.98, "#5c97b8"),
]
_BY_NAME = {m.name: m for m in MATERIALS}


def u_value(layers: list[Layer], materials: dict[uuid.UUID, Material]) -> float:
    resistance = R_INSIDE + R_OUTSIDE
    for layer in layers:
        material = materials[layer.material_id]
        if material.thermal_resistance is not None:
            resistance += material.thermal_resistance
        elif material.conductivity:
            resistance += layer.thickness_m / material.conductivity
        else:
            raise ValueError(f"{material.name} is a ground surface, so it can't be a building layer.")
    return 1 / resistance


def _opaque(name: str, *layers: tuple[str, float]) -> Construction:
    made = [Layer(material_id=_BY_NAME[m].id, thickness_m=t) for m, t in layers]
    return Construction(
        id=built_in_id(f"construction/{name}"),
        name=name,
        kind="opaque",
        layers=made,
        u_value=u_value(made, {m.id: m for m in MATERIALS}),
        source="Calculated from its layers with ISO 6946 surface resistances for a wall",
        color=_BY_NAME[layers[0][0]].color,
    )


def _glazing(name: str, u: float, shgc: float, visible: float, dataset_name: str, color="#9cc4cc"):
    return Construction(
        id=built_in_id(f"construction/{name}"),
        name=name,
        kind="glazing",
        u_value=u,
        shgc=shgc,
        visible_transmittance=visible,
        source=f"{WINDOWS}: {dataset_name}",
        color=color,
    )


CONSTRUCTIONS = [
    _opaque(
        "Brick wall, 230 mm, plastered",
        ("Cement plaster", 0.015),
        ("Burnt clay brick", 0.23),
        ("Cement plaster", 0.015),
    ),
    _opaque(
        "Brick partition, 115 mm, plastered",
        ("Cement plaster", 0.012),
        ("Burnt clay brick", 0.115),
        ("Cement plaster", 0.012),
    ),
    _opaque(
        "AAC wall, 200 mm, plastered",
        ("Cement plaster", 0.015),
        ("AAC block", 0.2),
        ("Cement plaster", 0.015),
    ),
    _opaque(
        "Insulated brick wall",
        ("Cement plaster", 0.015),
        ("Burnt clay brick", 0.115),
        ("Expanded polystyrene", 0.05),
        ("Burnt clay brick", 0.115),
        ("Cement plaster", 0.015),
    ),
    _opaque("Concrete wall, 150 mm", ("Reinforced concrete", 0.15), ("Cement plaster", 0.012)),
    _opaque("Stone wall, 300 mm", ("Stone", 0.3), ("Cement plaster", 0.015)),
    _opaque(
        "Concrete floor, tiled", ("Brick tile", 0.02), ("Cement mortar", 0.03), ("Reinforced concrete", 0.12)
    ),
    _opaque(
        "Concrete roof, 150 mm",
        ("Cement plaster", 0.02),
        ("Reinforced concrete", 0.15),
        ("Cement plaster", 0.012),
    ),
    _opaque(
        "Concrete roof with mud phuska",
        ("Brick tile", 0.04),
        ("Mud phuska", 0.075),
        ("Reinforced concrete", 0.15),
        ("Cement plaster", 0.012),
    ),
    _opaque(
        "Insulated concrete roof",
        ("Brick tile", 0.02),
        ("Cement mortar", 0.03),
        ("Expanded polystyrene", 0.075),
        ("Reinforced concrete", 0.15),
        ("Cement plaster", 0.012),
    ),
    _opaque(
        "Concrete roof, white coated",
        ("Cement plaster, white coated", 0.02),
        ("Reinforced concrete", 0.15),
        ("Cement plaster", 0.012),
    ),
    _opaque(
        "Insulated concrete roof, white coated",
        ("Cement plaster, white coated", 0.02),
        ("Cement mortar", 0.03),
        ("Expanded polystyrene", 0.075),
        ("Reinforced concrete", 0.15),
        ("Cement plaster", 0.012),
    ),
    _opaque("Timber door, 35 mm", ("Timber", 0.035)),
    _glazing("Single glazing, clear 6 mm", 5.778, 0.819, 0.881, "Sgl Clr 6mm"),
    _glazing("Double glazing, clear 6 mm with air", 2.67, 0.703, 0.781, "Dbl Clr 6mm/13mm Air"),
    _glazing(
        "Double glazing, low-e with air", 1.761, 0.568, 0.745, "Dbl LoE (e2=.1) Clr 6mm/13mm Air", "#8fb9b5"
    ),
    _glazing("Reflective glazing, single 6 mm", 5.067, 0.4, 0.301, "Sgl Ref-B-H Clr 6mm", "#8296a3"),
]
_CONSTRUCTIONS = {c.name: c.id for c in CONSTRUCTIONS}

DEFAULTS = {
    "wall": _CONSTRUCTIONS["Brick wall, 230 mm, plastered"],
    "floor": _CONSTRUCTIONS["Concrete floor, tiled"],
    "roof": _CONSTRUCTIONS["Concrete roof, 150 mm"],
    "window": _CONSTRUCTIONS["Single glazing, clear 6 mm"],
    "door": _CONSTRUCTIONS["Timber door, 35 mm"],
}

# What each thing on a site is made of until someone chooses otherwise
SURFACES = {
    kind: _BY_NAME[material].id
    for material, kinds in {
        "Grass": ("lawn", "garden"),
        "Paving stone": ("paving", "footpath", "driveway", "street_furniture"),
        "Asphalt": ("road", "parking"),
        "Water": ("water", "pool"),
        "Burnt clay brick": ("boundary_wall",),
        "Reinforced concrete": ("structure",),
        "Steel sheet": ("canopy", "solar_carport"),
        "Timber": ("seating",),
    }.items()
    for kind in kinds
}


Hour = Annotated[int, Field(ge=0, le=24)]


class RoomHours(BaseModel):
    """When a kind of room is in use, on the clock on its wall. From 21 to 7 runs through the night."""

    people: tuple[Hour, Hour]  # equipment runs in the same hours
    lights: tuple[Hour, Hour]
    every_day: bool = True  # or only on working days


# Our own starting values, not measurements or a standard's. Everyone running a study can change them.
HOURS = {
    RoomUse.BEDROOM: RoomHours(people=(21, 7), lights=(21, 23)),
    RoomUse.LIVING: RoomHours(people=(17, 22), lights=(18, 22)),
    RoomUse.KITCHEN: RoomHours(people=(18, 21), lights=(18, 21)),
    RoomUse.BATHROOM: RoomHours(people=(6, 8), lights=(6, 8)),
    RoomUse.STUDY: RoomHours(people=(18, 21), lights=(18, 21)),
    RoomUse.OFFICE: RoomHours(people=(9, 18), lights=(9, 18), every_day=False),
    RoomUse.CLASSROOM: RoomHours(people=(8, 15), lights=(8, 15), every_day=False),
    RoomUse.CONFERENCE: RoomHours(people=(10, 16), lights=(10, 16), every_day=False),
    RoomUse.LABORATORY: RoomHours(people=(9, 18), lights=(9, 18), every_day=False),
    RoomUse.CORRIDOR: RoomHours(people=(6, 23), lights=(18, 23)),
    RoomUse.UTILITY: RoomHours(people=(8, 10), lights=(8, 10)),
    RoomUse.STAIRS: RoomHours(people=(6, 23), lights=(18, 23)),
    RoomUse.LIFT: RoomHours(people=(6, 23), lights=(6, 23)),
    RoomUse.OTHER: RoomHours(people=(9, 18), lights=(9, 18)),
}
