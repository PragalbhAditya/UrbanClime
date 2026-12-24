"""Heat outdoors through one day, calculated by SOLWEIG on a level grid 1.1 m above the ground.

SOLWEIG is a program of its own, under its own licence (services/solweig). This module turns a design into the
grids it reads, starts it, and checks and describes what it writes.
"""

import json
import math
import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import shapely
from shapely.geometry import Polygon, shape
from shapely.geometry.base import BaseGeometry

from app.library import MATERIALS
from app.scene import Area, Scene, Strip, footprint
from app.weather import Weather, read_epw
from worker.engines import tables
from worker.engines.shade import Crown, Prism, Surface, floors, neighbours, on_site, whole

NAME = "SOLWEIG"
HOME = Path(os.environ.get("ENGINE_SOLWEIG", "/opt/solweig"))
AROUND_M = 100  # what stands within this distance of the ground asked about is part of the calculation
MOST_CELLS = 400_000  # in the calculation
MOST_SHOWN = 40_000  # in the result
LOWEST_M = 1.0  # SOLWEIG leaves out lower things
STRONG_HEAT_C = 32  # UTCI from here on is "strong heat stress"
CALMEST_M_S, WINDIEST_M_S = 0.5, 17  # the winds UTCI is made for

# SOLWEIG's kinds of ground, each with its own daily course of surface temperature
PAVED, ASPHALT, ROOF, GRASS, SOIL, WATER = 0, 1, 2, 5, 6, 7
KINDS = {"Paving stone": PAVED, "Asphalt": ASPHALT, "Grass": GRASS, "Bare soil": SOIL, "Water": WATER}
GROUND = {material.name: material for material in MATERIALS if material.name in KINDS}
BY_ID = {str(material.id): name for name, material in GROUND.items()}
# For a material of the customer's own
BY_USE = {"lawn": GRASS, "garden": GRASS, "water": WATER, "pool": WATER, "road": ASPHALT, "parking": ASPHALT}
OTHER_GROUND = {"soil": "Bare soil", "grass": "Grass", "paving": "Paving stone", "asphalt": "Asphalt"}

# Our name: file, unit, decimals
MAPS = {
    "utci": ("utci.json", "°C", 1),
    "mean_radiant_temperature": ("mean_radiant_temperature.json", "°C", 1),
    "shade": ("shade.json", "%", 0),
    "global_radiation": ("global_radiation.json", "W/m²", 0),
}

ASSUMPTIONS = [
    "Values are for someone standing in the open, 1.1 m above flat ground.",
    "Air temperature, humidity and wind come from the weather file and are the same everywhere on the site. "
    "SOLWEIG does not calculate how buildings steer the wind, or how plants and water cool the air.",
    "Shadows are for the middle of each hour.",
    "The ground warms through the day by SOLWEIG's own curves for each kind of ground, which come from "
    "measurements in Gothenburg, Sweden. Watering is not included.",
    "Every wall reflects 20% of sunlight and warms like SOLWEIG's standard wall, whatever it is made of.",
    "SOLWEIG's radiation from the sky was 19 to 45 W/m² above measurements in Gothenburg, which makes mean "
    "radiant temperature a few degrees too high there.",
    "Window overhangs and fins, and the trees' trunks, are left out.",
]


class SolweigFailed(Exception):
    pass


@dataclass
class Grid:
    """Square cells with sides to true north. Row 0 is the south; SOLWEIG wants the north first."""

    west: float
    south: float
    cell: float
    nx: int
    ny: int

    @classmethod
    def around(cls, region: BaseGeometry, cell: float, beyond_m: float) -> "Grid":
        west, south, east, north = region.bounds
        more = math.ceil(beyond_m / cell)
        nx, ny = (max(1, math.ceil(size / cell - 1e-6)) for size in (east - west, north - south))
        return cls(west - more * cell, south - more * cell, cell, nx + 2 * more, ny + 2 * more)

    def zeros(self, of: type = np.float32) -> np.ndarray:
        return np.zeros((self.ny, self.nx), of)

    def window(self, region: BaseGeometry) -> tuple[slice, slice]:
        west, south, east, north = region.bounds
        columns = [(x - self.west) / self.cell for x in (west, east)]
        rows = [(y - self.south) / self.cell for y in (south, north)]
        return tuple(  # type: ignore[return-value]
            slice(min(max(math.floor(low), 0), most), min(max(math.ceil(high), 0), most))
            for (low, high), most in ((rows, self.ny), (columns, self.nx))
        )

    def middles(self, rows: slice, columns: slice) -> tuple[np.ndarray, np.ndarray]:
        x = self.west + (np.arange(columns.start, columns.stop) + 0.5) * self.cell
        y = self.south + (np.arange(rows.start, rows.stop) + 0.5) * self.cell
        return np.meshgrid(x, y)  # type: ignore[return-value]

    def inside(self, region: BaseGeometry, *, touching: bool = False) -> np.ndarray:
        """The cells whose middle is in a region, or those that touch it at all."""
        found = self.zeros(bool)
        if region.is_empty:
            return found
        where = self.window(region)
        x, y = self.middles(*where)
        shapely.prepare(region)
        if touching:
            half = self.cell / 2
            found[where] = shapely.intersects(region, shapely.box(x - half, y - half, x + half, y + half))
        else:
            found[where] = shapely.contains_xy(region, x, y)
        return found

    def standing(self, region: BaseGeometry) -> np.ndarray:
        """The cells a thing takes up. A wall thinner than a cell still has to make an unbroken line."""
        if region.area < self.cell**2:
            return self.zeros(bool)
        thin = 2 * region.area / region.length < self.cell
        return self.inside(region, touching=thin)


@dataclass
class Site:
    grid: Grid
    solid: np.ndarray  # height of buildings, walls and boxes above the ground
    top: np.ndarray  # of tree crowns, and of roofs with open space below
    bottom: np.ndarray
    roofed: np.ndarray  # where `top` is a roof
    number: np.ndarray  # which solid thing or roof it is, from 1
    kind: np.ndarray
    albedo: np.ndarray
    emissivity: np.ndarray
    light_through: float
    shown: np.ndarray  # the open ground asked about
    plot: np.ndarray
    warnings: list[str]


@dataclass
class Study:
    data: dict
    scene: Scene
    thickness: dict[str, float]
    plot: Polygon | None
    weather: Weather

    @classmethod
    def load(cls, folder: Path) -> "Study":
        data = json.loads((folder / "input.json").read_text())
        thickness = {
            k: sum(layer["thickness_m"] for layer in c["layers"]) for k, c in data["constructions"].items()
        }
        plot = Polygon(data["plot"][0], data["plot"][1:]) if data["plot"] else None
        text = (folder / "weather.epw").read_text(errors="replace")
        return cls(data, Scene.model_validate(data["scene"]), thickness, plot, read_epw(text))

    @property
    def asked(self) -> dict:
        return self.data["parameters"]

    def region(self) -> BaseGeometry:
        assert self.plot is not None  # noqa: S101 -- validate() has refused a design without a plot
        return self.plot.buffer(self.asked["ground_margin_m"], join_style="mitre")

    def grid(self) -> Grid:
        return Grid.around(self.region(), self.asked["cell_m"], AROUND_M)


def validate(folder: Path) -> list[str]:
    study = Study.load(folder)
    if study.plot is None:
        return ["Draw the plot first. This study is of the ground on it."]
    grid = study.grid()
    inner = Grid.around(study.region(), grid.cell, 0)
    if grid.nx * grid.ny > MOST_CELLS or inner.nx * inner.ny > MOST_SHOWN:
        return ["That is too fine for a site this size. Choose a larger cell."]
    if not describe(study).shown.any():
        return ["There is no open ground on this plot to study."]
    hours = climate(study)
    if any(h["direct_w_m2"] > 0 for h in hours) and not any(h["global_w_m2"] > 0 for h in hours):
        return ["This weather file has direct sunlight but no sunlight on the ground, so it can't be right."]
    return []


def _lay(study: Study, grid: Grid) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """What covers the ground: its kind, and the shares of sunlight and warmth it reflects and gives off."""
    kind, albedo, emissivity = grid.zeros(np.uint8), grid.zeros(), grid.zeros()

    def cover(cells: np.ndarray, code: int, absorbs: float, emits: float) -> None:
        kind[cells], albedo[cells], emissivity[cells] = code, 1 - absorbs, emits

    def cover_with(cells: np.ndarray, name: str) -> None:
        cover(cells, KINDS[name], GROUND[name].solar_absorptance, GROUND[name].thermal_emittance)

    cover_with(np.ones_like(kind, bool), OTHER_GROUND[study.asked["other_ground"]])
    nearby = {"water": "Water", "vegetation": "Grass", "road": "Asphalt", "footpath": "Paving stone"}
    for name in ("vegetation", "water", "footpath", "road"):
        for row in study.data["neighbours"]:
            if row["kind"] != name:
                continue
            place = shape(row["geometry"])
            if row["geometry"]["type"] in ("LineString", "MultiLineString"):
                if not row["width_m"]:
                    continue
                place = place.buffer(row["width_m"] / 2, cap_style="flat")
            if place.area > 0:
                cover_with(grid.inside(shapely.make_valid(place)), nearby[name])
    for thing in study.scene.objects:
        if isinstance(thing, Area) or (isinstance(thing, Strip) and thing.height_m == 0):
            made_of = study.data["materials"][str(thing.material_id)]
            known = BY_ID.get(str(thing.material_id))
            code = KINDS[known] if known else BY_USE.get(thing.kind, PAVED)
            cells = grid.inside(footprint(thing))
            cover(cells, code, made_of["solar_absorptance"], made_of["thermal_emittance"])
    return kind, albedo, emissivity


def _raise(grid: Grid, prisms: list[Prism], crowns: list[Crown]):
    """Heights of solid things, and the tops and undersides of what has open space below. A storey that stands
    on another makes it taller; one that juts out over open ground becomes a roof there."""
    solid, top, bottom = grid.zeros(), grid.zeros(), np.full((grid.ny, grid.nx), np.inf, np.float32)
    number = grid.zeros(int)
    small = 0
    for n, prism in enumerate(sorted(prisms, key=lambda p: p.low), 1):
        cells = grid.standing(prism.shape)
        if prism.high < LOWEST_M or not cells.any():
            small += 1
            continue
        stands = cells & (prism.low <= solid + 0.5)
        solid[stands] = np.maximum(solid[stands], prism.high)
        over = cells & ~stands & (solid == 0)
        number[stands | over] = n
        top[over] = np.maximum(top[over], prism.high)
        bottom[over] = np.minimum(bottom[over], prism.low)
    roofed = top > 0
    for crown in crowns:
        cells = grid.inside(shapely.Point(crown.x, crown.y).buffer(crown.across, quad_segs=32))
        if crown.z + crown.up < LOWEST_M or not cells.any():
            small += 1
            continue
        x, y = grid.middles(slice(0, grid.ny), slice(0, grid.nx))
        off = np.hypot(x[cells] - crown.x, y[cells] - crown.y) / crown.across
        half = crown.up * np.sqrt(np.maximum(1 - off**2, 0))
        top[cells] = np.maximum(top[cells], crown.z + half)
        bottom[cells] = np.minimum(bottom[cells], np.maximum(crown.z - half, 0))
    bottom[top == 0] = 0
    return solid, top, bottom, roofed, number, small


def describe(study: Study) -> Site:
    grid = study.grid()
    prisms = [
        prism
        for building in study.scene.buildings
        for storey, low in floors(building)
        for prism in whole(building, storey, low, study.thickness)
    ]
    blocks, crowns = on_site(study.scene)
    around, _, warnings = neighbours(study.data["neighbours"])
    region = study.region()
    near = [p for p in around if p.shape.distance(region) <= AROUND_M]
    solid, top, bottom, roofed, number, small = _raise(grid, [*prisms, *blocks, *near], crowns)
    if small:
        warnings.append(
            f"{small} {'thing is' if small == 1 else 'things are'} smaller than a cell or lower than "
            f"{LOWEST_M:g} m, and cast no shadow here."
        )
    kind, albedo, emissivity = _lay(study, grid)
    raised = solid > 0
    # What a roof is made of doesn't change the ground beside it in SOLWEIG, so these are its own values.
    kind[raised], albedo[raised], emissivity[raised] = ROOF, 0.18, 0.95

    # SOLWEIG has one number for the light that passes through everything it treats as a crown.
    shares = [(math.pi * c.across**2, c.through) for c in crowns]
    if roofed.any():
        shares.append((float(roofed.sum()) * grid.cell**2, 0.0))
    through = sum(a * t for a, t in shares) / sum(a for a, _ in shares) if shares else 0.0
    if shares and max(t for _, t in shares) - min(t for _, t in shares) > 0.02:
        warnings.append(
            "Trees and roofs with open space below let different shares of sunlight through, but SOLWEIG has "
            f"one number for all of them. Here it is {100 * through:.0f}%, their average by area."
        )
    if roofed.any():
        warnings.append(
            "Canopies, carports and storeys that jut out are treated like dense tree crowns. They give "
            "shade, but the heat of their own underside is not. Under sheet metal it is hotter than shown."
        )
    if any(r["kind"] in ("road", "footpath") and not r["width_m"] for r in study.data["neighbours"]):
        warnings.append("Nearby roads and paths without a recorded width are left out.")
    assert study.plot is not None  # noqa: S101 -- validate() has refused a design without a plot
    return Site(
        grid, solid, top, bottom, roofed, number, kind, albedo, emissivity, through,
        shown=grid.inside(region) & ~raised, plot=grid.inside(study.plot), warnings=warnings,
    )  # fmt: skip


def hours_of(study: Study) -> tuple[slice, datetime]:
    """The rows of the weather file for the day asked for, or its hottest day, and when they start in UTC."""
    air = study.weather["dry_bulb_c"].reshape(365, 24)
    first = study.weather.middles()[0]
    if study.asked["date"] is None:
        number = int(air.mean(axis=1).argmax())
    else:
        month, day = (int(n) for n in study.asked["date"][5:].split("-"))
        local = first + timedelta(hours=study.weather.zone_h)
        number = (
            datetime(local.year, month, min(day, 28) if month == 2 else day) - datetime(local.year, 1, 1)
        ).days
    return slice(number * 24, number * 24 + 24), first + timedelta(hours=number * 24, minutes=-30)


def climate(study: Study) -> list[dict]:
    """The weather of the day, as SOLWEIG reads it. Each hour is named by its end, on the file's own clock."""
    rows, start = hours_of(study)
    w = {name: values[rows] for name, values in study.weather.table.items()}
    ends = [start + timedelta(hours=study.weather.zone_h + n + 1) for n in range(24)]
    return [
        {
            "ends": ends[n].replace(tzinfo=None).isoformat(),
            "air_c": float(w["dry_bulb_c"][n]),
            "humidity": float(w["relative_humidity"][n]),
            "wind_m_s": float(np.clip(w["wind_speed_m_s"][n], CALMEST_M_S, WINDIEST_M_S)),
            "pressure_hpa": float(w["pressure_pa"][n]) / 100,
            "global_w_m2": float(w["global_w_m2"][n]),
            "direct_w_m2": float(w["direct_w_m2"][n]),
            "diffuse_w_m2": float(w["diffuse_w_m2"][n]),
        }
        for n in range(24)
    ]


def solve(
    grids: dict[str, np.ndarray], asked: dict, progress: Callable[[float], None]
) -> tuple[dict[str, np.ndarray], str]:
    """Run SOLWEIG. Grids go in and come out with row 0 in the south: (hours, rows, columns)."""
    with tempfile.TemporaryDirectory() as work:
        np.savez(Path(work, "grids.npz"), **{name: grid[::-1] for name, grid in grids.items()})  # type: ignore[arg-type]
        Path(work, "asked.json").write_text(json.dumps(asked))
        command = [str(HOME / ".venv/bin/python"), str(HOME / "run.py"), work]
        with subprocess.Popen(  # noqa: S603 -- our own command; nothing in it comes from customers
            command, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
        ) as running:
            said, version = [], ""
            for line in running.stdout or ():
                word, _, rest = line.strip().partition(" ")
                if word == "progress":
                    progress(float(rest))
                elif word == "version":
                    version = rest
                else:
                    said.append(line)
        if running.returncode != 0 or not version:
            raise SolweigFailed("".join(said)[-4000:])
        with np.load(Path(work, "results.npz")) as results:
            found = {name: results[name][:, ::-1] for name in results.files}
    shape_of = (len(asked["hours"]), *grids["dsm"].shape)
    if any(values.shape != shape_of for values in found.values()):
        raise SolweigFailed("The results don't have the size of the site.")
    return found, version


def within_utci(air: np.ndarray, humidity: np.ndarray, radiant: np.ndarray) -> np.ndarray:
    """Whether UTCI is defined for these conditions. Outside them its formula means nothing."""
    vapour = humidity / 100 * 6.112 * np.exp(17.62 * air / (243.12 + air))  # hPa
    air, vapour = air[:, None, None], vapour[:, None, None]
    return (abs(air) <= 50) & (vapour <= 50) & (radiant - air >= -30) & (radiant - air <= 70)


def run(folder: Path, out: Path, progress: Callable[[float], None]) -> dict:
    study = Study.load(folder)
    site, hours = describe(study), climate(study)
    grid = site.grid
    progress(0.1)
    found, version = solve(
        {
            "dsm": site.solid, "canopy": site.top, "trunks": site.bottom, "land_cover": site.kind,
            "albedo": site.albedo, "emissivity": site.emissivity,
        },
        {
            "cell_m": grid.cell, "latitude": study.scene.origin.latitude,
            "longitude": study.scene.origin.longitude, "zone_h": study.weather.zone_h,
            "light_through": site.light_through, "hours": hours,
        },
        lambda share: progress(0.1 + 0.8 * share),
    )  # fmt: skip
    if not all(np.isfinite(values[:, site.shown]).all() for values in found.values()):
        raise SolweigFailed("Some results are not numbers.")
    from worker.engines.envimet import area_file  # which needs this module

    (out / "site.INX").write_text(area_file(study, site))
    return _write(study, site, hours, found, version, out)


def _write(study: Study, site: Site, hours: list[dict], found: dict, version: str, out: Path) -> dict:
    grid, warnings = site.grid, [*site.warnings]
    air, humidity = (np.array([h[name] for h in hours]) for name in ("air_c", "humidity"))
    sun_up = np.array([h["global_w_m2"] > 0 for h in hours])
    fits = within_utci(air, humidity, found["tmrt"])
    if not fits[:, site.shown].all():
        warnings.append("Some hours are beyond what UTCI is made for, and are left blank.")
    values = {
        "utci": np.where(fits, found["utci"], np.nan),
        "mean_radiant_temperature": found["tmrt"],
        "shade": np.where(sun_up[:, None, None], 100 * (1 - found["shadow"]), np.nan),
        "global_radiation": found["kdown"],
    }
    # Counted from the values as they are shown, so that the maps agree
    stress = (np.round(values["utci"], MAPS["utci"][2]) >= STRONG_HEAT_C).sum(axis=0).astype(float)

    _, first = hours_of(study)
    clock = _clock(study, first)
    starts = [(first + clock + timedelta(hours=n)).strftime("%Y-%m-%dT%H:%M") for n in range(24)]
    day = (first + clock + timedelta(hours=12)).strftime("%Y-%m-%d")

    rows, columns = grid.window(study.region())
    keep = site.shown[rows, columns]
    surface = Surface(
        "ground", "ground", None, "Ground",
        np.array([grid.west + columns.start * grid.cell, grid.south + rows.start * grid.cell, 0.0]),
        np.array([1.0, 0, 0]), np.array([0.0, 1, 0]), grid.cell, grid.cell,
        keep.shape[1], keep.shape[0], keep,
    )  # fmt: skip

    def cells(frame: np.ndarray, digits: int) -> list[float | None]:
        return [
            None if v is None or math.isnan(v) else v
            for v in surface.grid(frame[rows, columns][keep], digits)
        ]

    def save(
        file: str, variable: str, unit: str, period: str, frames: list[str], maps: list, digits: int
    ) -> None:
        (out / file).write_text(json.dumps({
            "variable": variable, "unit": unit, "period": period, "frames": frames,
            "surfaces": [{**surface.describe(), "values": [cells(m, digits) for m in maps]}],
        }, separators=(",", ":")))  # fmt: skip

    for name, (file, unit, digits) in MAPS.items():
        save(file, name, unit, "hour", starts, list(values[name]), digits)
    save("strong_heat_stress.json", "strong_heat_stress", "h", "day", [day], [stress], 0)

    by_hour = _by_hour(site, hours, starts, values, sun_up)
    tables.write(out / "hourly.csv", by_hour[0].keys(), (row.values() for row in by_hour))
    x, y = grid.middles(rows, columns)
    tables.write(
        out / "places.csv",
        ["x_m", "y_m", "utci_highest_c", "mean_radiant_temperature_highest_c", "hours_of_shade_in_daytime",
         "hours_of_strong_heat_stress"],
        np.round(np.column_stack([
            x[keep], y[keep],
            *(np.fmax.reduce(values[v], axis=0)[rows, columns][keep]
              for v in ("utci", "mean_radiant_temperature")),
            np.nansum(values["shade"] / 100, axis=0)[rows, columns][keep], stress[rows, columns][keep],
        ]), 2).tolist(),
    )  # fmt: skip
    hottest = max(
        by_hour, key=lambda row: row["utci_mean_c"] if row["utci_mean_c"] is not None else -math.inf
    )
    return {
        "engine": NAME, "engine_version": version, "validation": "benchmarked",
        "outputs": [
            *(file for file, _, _ in MAPS.values()),
            "strong_heat_stress.json", "hourly.csv", "places.csv", "site.INX",
        ],
        "assumptions": ASSUMPTIONS, "warnings": warnings,
        "summary": {
            "maps": [
                *({"file": file, "variable": name} for name, (file, _, _) in MAPS.items()),
                {"file": "strong_heat_stress.json", "variable": "strong_heat_stress"},
            ],
            "date": day, "cell_m": grid.cell, "points": int(keep.sum()), "hours": by_hour, "hottest": hottest,
            "strong_heat_stress_mean_h": round(float(stress[site.shown].mean()), 2),
            "cover": _cover(site), "weather": study.data["weather"]["name"],
        },
    }  # fmt: skip


def _clock(study: Study, at: datetime) -> timedelta:
    """How far the clock on the wall is ahead of UTC on that day, daylight saving time included."""
    return at.astimezone(ZoneInfo(study.data["time_zone"])).utcoffset() or timedelta()


def _by_hour(
    site: Site, hours: list[dict], starts: list[str], values: dict, sun_up: np.ndarray
) -> list[dict]:
    found = []
    for n, hour in enumerate(hours):
        utci, radiant = (values[name][n][site.shown] for name in ("utci", "mean_radiant_temperature"))
        shade = values["shade"][n][site.shown]
        known = utci[~np.isnan(utci)]
        lowest, mean, highest = (
            round(float(of(known)), 1) if len(known) else None for of in (np.min, np.mean, np.max)
        )
        found.append({
            "starts_at": starts[n], "air_c": round(hour["air_c"], 1),
            "humidity_percent": round(hour["humidity"]), "wind_m_s": round(hour["wind_m_s"], 1),
            "global_w_m2": round(hour["global_w_m2"]),
            "shaded_percent": round(float(shade.mean()), 1) if sun_up[n] else None,
            "utci_mean_c": mean, "utci_lowest_c": lowest, "utci_highest_c": highest,
            "mean_radiant_temperature_mean_c": round(float(radiant.mean()), 1),
        })  # fmt: skip
    return found


def _cover(site: Site) -> dict[str, float]:
    """The share of the plot under each kind of cover, in percent. Crowns lie over the others."""
    of_plot = max(int(site.plot.sum()), 1)
    kinds = {"built": [ROOF], "paved": [PAVED, ASPHALT], "grass": [GRASS], "soil": [SOIL], "water": [WATER]}
    found = {name: site.plot & np.isin(site.kind, codes) for name, codes in kinds.items()}
    found["under_crowns_or_canopies"] = site.plot & (site.top > 0) & (site.solid == 0)
    return {name: round(100 * float(cells.sum()) / of_plot, 1) for name, cells in found.items()}
