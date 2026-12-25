"""Direct sun and shadows. Geometry only: how long each place can see the sun, not how bright or hot it is."""

import json
import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pvlib
import shapely
from shapely import contains_xy, unary_union
from shapely.geometry import Polygon

from app.scene import Scene, footprint
from worker.engines import tables
from worker.engines.shade import (
    MOST_CELLS,
    Cells,
    Surface,
    TooFine,
    arriving,
    neighbours,
    obstacles,
    surfaces,
)

NAME = "UrbanClime solar geometry"
VERSION = f"1.0 (pvlib {pvlib.__version__}, shapely {shapely.__version__})"
MAX_WORK = 60_000_000  # points x moments
MAX_VALUES = 400_000  # points x dates kept in the result

ASSUMPTIONS = [
    "The sky is always clear: this is the time a place can see the sun, not measured sunshine.",
    "The ground is flat at the height of the plot.",
    "Tree trunks and canopy posts cast no shadow. Buildings are solid, so no light passes through windows.",
    "Sun positions use the NREL SPA method with air refraction at the design's origin.",
]


def sun_positions(
    when: pd.DatetimeIndex,
    latitude: float,
    longitude: float,
    *,
    elevation_m: float = 0,
    pressure_pa: float = 101325,
    celsius: float = 25,
    delta_t: float | None = None,
) -> pd.DataFrame:
    """Altitude above the horizon and azimuth clockwise from true north, in degrees."""
    found = pvlib.solarposition.spa_python(
        when,
        latitude,
        longitude,
        altitude=elevation_m,
        pressure=pressure_pa,
        temperature=celsius,
        delta_t=delta_t,
    )
    return pd.DataFrame({"altitude": found["apparent_elevation"], "azimuth": found["azimuth"]})


def direction(azimuth: float, altitude: float) -> tuple[float, float, float]:
    """A unit vector towards the sun: x east, y north, z up."""
    a, h = math.radians(azimuth), math.radians(altitude)
    return math.sin(a) * math.cos(h), math.cos(a) * math.cos(h), math.sin(h)


def _load(folder: Path):
    data = json.loads((folder / "input.json").read_text())
    scene = Scene.model_validate(data["scene"])
    thickness = {
        k: sum(layer["thickness_m"] for layer in c["layers"]) for k, c in data["constructions"].items()
    }
    plot = Polygon(data["plot"][0], data["plot"][1:]) if data["plot"] else None
    return data, scene, thickness, plot


def _moments(day: str, zone: str, minutes: int) -> pd.DatetimeIndex:
    """The middle of every step of a local day."""
    start = pd.Timestamp(day, tz=zone)
    end = pd.Timestamp(day, tz=zone) + pd.DateOffset(days=1)
    return pd.date_range(start, end, freq=f"{minutes}min", inclusive="left") + pd.Timedelta(
        minutes=minutes / 2
    )


def _grids(data, scene, thickness, plot) -> list[Surface]:
    asked = data["parameters"]
    cells = Cells(asked["cell_m"], MOST_CELLS // len(asked["dates"]))
    return surfaces(scene, thickness, plot, cells, asked["ground_margin_m"])


def _places(scene: Scene, points: np.ndarray) -> dict[str, np.ndarray]:
    """Which points of the ground lie in the garden, and which on the parking."""
    found = {}
    for name, kinds in (("garden", {"lawn", "garden"}), ("parking", {"parking"})):
        shape = unary_union([footprint(o) for o in scene.objects if o.kind in kinds])
        inside = contains_xy(shape, points[:, :2])
        if inside.any():
            found[name] = inside
    return found


def validate(folder: Path) -> list[str]:
    data, scene, thickness, plot = _load(folder)
    asked = data["parameters"]
    if not asked["dates"]:
        return ["Choose at least one date."]
    try:
        points = sum(int(s.keep.sum()) for s in _grids(data, scene, thickness, plot))
    except TooFine:
        return ["That is too fine for a site this size. Choose a larger cell."]
    if points == 0:
        return ["There is nothing to analyse yet. Add a plot or a building."]
    moments = len(asked["dates"]) * 12 * 60 / asked["step_minutes"]
    if points * moments > MAX_WORK or points * len(asked["dates"]) > MAX_VALUES:
        return [f"That is {points:,} points, which is too many. Choose a larger cell or fewer dates."]
    return []


def run(folder: Path, out: Path, progress: Callable[[float], None]) -> dict:
    data, scene, thickness, plot = _load(folder)
    asked, zone = data["parameters"], data["time_zone"]
    prisms, crowns = obstacles(scene, thickness)
    around, _, warnings = neighbours(data["neighbours"])
    prisms += around
    grids = _grids(data, scene, thickness, plot)
    points = [grid.points() for grid in grids]
    every = np.concatenate(points)
    normals = np.concatenate([np.tile(g.normal, (len(p), 1)) for g, p in zip(grids, points, strict=True)])
    ground = next((slice(0, len(p)) for g, p in zip(grids, points, strict=True) if g.kind == "ground"), None)
    split = np.cumsum([len(p) for p in points])[:-1]
    places = _places(scene, every[ground]) if ground is not None else {}
    step_h = asked["step_minutes"] / 60

    frames, hours = [], []
    for number, day in enumerate(asked["dates"]):
        moments = _moments(day, zone, asked["step_minutes"])
        sun = sun_positions(moments, scene.origin.latitude, scene.origin.longitude)
        total = np.zeros(len(every))
        shade = []
        sun = sun[sun.altitude > 0]
        up = list(zip(pd.DatetimeIndex(sun.index).strftime("%H:%M"), sun.altitude, sun.azimuth, strict=True))
        for count, (when, altitude, azimuth) in enumerate(up):
            towards = np.array(direction(azimuth, altitude))
            facing = normals @ towards > 1e-9
            light = np.zeros(len(every))
            light[facing] = arriving(every[facing], towards, prisms, crowns)
            total += light * step_h
            if ground is not None:
                shaded = 100 * (1 - light[ground].mean())
                shade.append({"time": when, "shaded_percent": round(float(shaded), 2)})
            progress((number + (count + 1) / len(up)) / len(asked["dates"]))
        hours.append(np.split(total, split))
        possible = len(up) * step_h
        by_kind = {
            f"{kind}_mean_h": round(float(np.concatenate(found).mean()), 3)
            for kind in ("ground", "roof", "wall")
            if (found := [h for g, h in zip(grids, hours[-1], strict=True) if g.kind == kind])
        }
        by_place = {
            f"{name}_shaded_percent": round(100 * (1 - float(total[ground][inside].mean()) / possible), 2)
            for name, inside in places.items()
            if possible
        }
        frames.append(
            {"label": day, "possible_h": round(possible, 3), **by_kind, **by_place, "ground_shade": shade}
        )

    result = {
        "variable": "direct_sun_hours", "unit": "h", "period": "day",
        "frames": [f["label"] for f in frames],
        "surfaces": [
            {**grid.describe(), "values": [grid.grid(day[index]) for day in hours]}
            for index, grid in enumerate(grids)
        ],
    }  # fmt: skip
    (out / "surfaces.json").write_text(json.dumps(result, separators=(",", ":")))
    tables.write(
        out / "direct_sun_hours.csv",
        ["surface", "kind", "x_m", "y_m", "z_m", *(f"direct_sun_hours_{f['label']}" for f in frames)],
        (
            [
                grid.id,
                grid.kind,
                *np.round(point, 3).tolist(),
                *(round(float(day[index][n]), 3) for day in hours),
            ]
            for index, grid in enumerate(grids)
            for n, point in enumerate(points[index])
        ),
    )
    return {
        "engine": NAME, "engine_version": VERSION, "validation": "benchmarked",
        "outputs": ["surfaces.json", "direct_sun_hours.csv"],
        "warnings": warnings, "assumptions": ASSUMPTIONS,
        "summary": {"frames": frames, "points": len(every)},
    }  # fmt: skip
