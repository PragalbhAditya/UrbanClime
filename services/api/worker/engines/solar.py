"""Direct sun and shadows. Geometry only: how long each place can see the sun, not how bright or hot it is."""

import csv
import json
import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pvlib
import shapely
from shapely.geometry import Polygon

from app.scene import Scene, outline
from worker.engines.shade import Surface, arriving, neighbours, obstacles, surfaces

NAME = "UrbanClime solar geometry"
VERSION = f"1.0 (pvlib {pvlib.__version__}, shapely {shapely.__version__})"
MAX_WORK = 60_000_000  # points x moments
MAX_VALUES = 400_000  # points x dates kept in the result

ASSUMPTIONS = [
    "The sky is always clear: this is the time a place can see the sun, not measured sunshine.",
    "The ground is flat at the height of the plot.",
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
    return surfaces(scene, thickness, plot, asked["cell_m"], asked["ground_margin_m"])


def validate(folder: Path) -> list[str]:
    data, scene, thickness, plot = _load(folder)
    asked = data["parameters"]
    if not asked["dates"]:
        return ["Choose at least one date."]
    # Count roughly before building anything, so a tiny cell size can't fill the memory.
    ground = plot.buffer(asked["ground_margin_m"]).area if plot else 0
    built = sum(
        outline(room).area + outline(room).length * storey.height_m
        for building in scene.buildings
        for storey in building.storeys
        for room in storey.rooms
    )
    if (ground + built) / asked["cell_m"] ** 2 > MAX_VALUES:
        return ["That is too fine for a site this size. Choose a larger cell."]
    points = sum(int(s.keep.sum()) for s in _grids(data, scene, thickness, plot))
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
        frames.append({"label": day, "possible_h": round(possible, 3), **by_kind, "ground_shade": shade})

    result = {
        "variable": "direct_sun_hours", "unit": "h", "period": "day",
        "frames": [f["label"] for f in frames],
        "surfaces": [
            {**grid.describe(), "values": [grid.grid(day[index]) for day in hours]}
            for index, grid in enumerate(grids)
        ],
    }  # fmt: skip
    (out / "surfaces.json").write_text(json.dumps(result, separators=(",", ":")))
    with (out / "direct_sun_hours.csv").open("w", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(
            ["surface", "kind", "x_m", "y_m", "z_m", *(f"direct_sun_hours_{f['label']}" for f in frames)]
        )
        for index, grid in enumerate(grids):
            for n, point in enumerate(points[index]):
                rows.writerow(
                    [grid.id, grid.kind, *np.round(point, 3), *(round(float(d[index][n]), 3) for d in hours)]
                )
    return {
        "engine": NAME, "engine_version": VERSION, "validation": "benchmarked",
        "outputs": ["surfaces.json", "direct_sun_hours.csv"],
        "warnings": warnings, "assumptions": ASSUMPTIONS,
        "summary": {"frames": frames, "points": len(every)},
    }  # fmt: skip
