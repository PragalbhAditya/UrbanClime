"""City heat: where an area's surface is hotter or cooler than its typical land, who lives there, what covers
the ground and what has changed, from Landsat, ESA WorldCover and a population map.

It describes the surface as the satellite sees it in the morning. That is not air temperature or felt heat.
"""

import json
import math
import statistics as plain
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2 as httpx
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform, transform_bounds
from rasterio.windows import Window

from app import statistics
from worker.engines import city_files as files
from worker.engines import landsat
from worker.engines.city_files import FINE_M
from worker.engines.landsat import PIXEL_M, READING, Grid, Pass, Problem, patiently

NAME = "City heat study"
METHOD = "1"  # raise it when the same input would give other numbers
FEWEST_PASSES = 3  # in a period
FEWEST_LOOKS = 2  # at a pixel
LIVED_IN = 300  # people per km²: from here on the UN's Degree of Urbanisation speaks of urban places
FEWEST_CELLS = 8  # that are lived in, before the hottest quarter of them means anything
SMALLEST_CHANGE_C = 1.0
FALSE_ALARMS = 0.05
MOST_DAYS_APART = 20  # between the middles of two periods, in the part of the season they show
BANDS_C = (-2, 0, 2, 4)
COVER = {
    "trees": (10, 95),
    "grass": (20, 30, 90, 100),
    "crops": (40,),
    "built": (50,),
    "bare": (60, 70),
    "water": (80,),
}
FORMULAS = [
    "Surface temperature (°C) = number × 0.00341802 + 149.0 - 273.15 (band ST_B10)",
    "Reflectance = number × 0.0000275 - 0.2 (bands SR_B2 to SR_B6)",
    "NDVI = (SR_B5 - SR_B4) / (SR_B5 + SR_B4)",
    "NDBI = (SR_B6 - SR_B5) / (SR_B6 + SR_B5)",
    "A pixel is used on a pass when bits 0 to 5 of QA_PIXEL are 0: no fill, cloud, cloud edge, cirrus, cloud "
    "shadow or snow. Bit 7 marks water.",
    f"A pass is used when at least {landsat.CLEAREST_SHARE:.0%} of the area is clear: the clearest of each "
    f"year in turn, at most {landsat.MOST_PASSES} in a period and at least {FEWEST_PASSES}.",
    "Median polish over land: temperature = warmth of the pass + pattern + rest. Pixels need at least "
    f"{FEWEST_LOOKS} clear passes.",
    "A cell's temperature is the mean of its land pixels, if at least half of it is land.",
    "Change: Welch's test between the passes of the two periods in each cell. A change is clear when it "
    f"is at least {SMALLEST_CHANGE_C:.0f} °C and is among those that Benjamini and Hochberg's method keeps "
    f"with {FALSE_ALARMS:.0%} false alarms.",
    f"Priorities: lived-in cells have at least {LIVED_IN} people per km². Among them, the hottest quarter, "
    "the quarter with most people and the quarter with the lowest NDVI are marked. There are no weights.",
]


@dataclass
class Period:
    years: list[int]
    passes: list[Pass]
    aside: list[tuple[list[landsat.Scene], str]]
    water: np.ndarray  # share of clear looks
    pattern: np.ndarray
    warmth: np.ndarray
    looks: np.ndarray
    uncertainty: np.ndarray
    ndvi: np.ndarray
    ndbi: np.ndarray
    colour: np.ndarray | None  # red, green, blue: only of the later period
    cells: np.ndarray  # [pass, cell row, cell column]: mean relative temperature of its clear land

    @property
    def typical_c(self) -> float:
        return float(np.median(self.warmth))

    @property
    def land(self) -> np.ndarray:
        return self.water <= 0.5


class Steps:
    """Turns finished reads into a share of the whole job."""

    def __init__(self, tell: Callable[[float], None]):
        self.tell, self.start, self.size, self.count, self.done = tell, 0.0, 0.0, 1, 0

    def begin(self, start: float, end: float, count: int) -> None:
        self.start, self.size, self.count, self.done = start, end - start, max(count, 1), 0

    def __call__(self) -> None:
        self.done += 1
        self.tell(round(self.start + self.size * min(self.done / self.count, 1), 4))


def validate(folder: Path) -> list[str]:
    """The request was checked when it was made. What else can go wrong is only known on the way."""
    return []


def run(given: Path, out: Path, progress: Callable[[float], None]) -> dict:
    data = json.loads((given / "input.json").read_text())
    try:
        return study(data, out, Steps(progress))
    except Problem as problem:
        (out / "problems.json").write_text(json.dumps([str(problem)]))
        return {}


def study(data: dict, out: Path, steps: Steps) -> dict:
    asked, sources = data["parameters"], data["sources"]
    warnings: list[str] = []
    periods, grid = _periods(asked, sources, steps, warnings)

    steps.begin(0.85, 0.92, 2)
    cover = _land_cover(sources, grid)
    if (blank := (cover == 0).mean()) > 0.01:
        warnings.append(f"The land cover map has nothing for {blank:.0%} of this area.")
    steps()
    people = _people(sources, grid)
    if not people.any():
        warnings.append("The population map has nobody here, so there are no priorities.")
    steps()

    recent, earlier = periods[0], periods[1] if len(periods) > 1 else None
    cells = _cells(grid, recent, earlier, cover, people)
    summary = _summary(grid, recent, earlier, cover, cells, data["time_zone"])
    method = {"name": NAME, "version": files.version(METHOD), "formulas": FORMULAS}
    dataset = files.account(data, grid, periods, summary, warnings, method)
    dataset["view"], pictures = files.pictures(out, grid, recent, cover)
    names = files.write(out, grid, recent, earlier, cover, cells, dataset)
    steps.tell(0.99)
    return {
        "engine": NAME,
        "engine_version": files.version(METHOD),
        "validation": "unvalidated",
        "assumptions": files.ASSUMPTIONS + files.LIMITS,
        "warnings": warnings,
        "summary": summary,
        "outputs": names + pictures,
    }


# From images to a pattern


def _periods(asked: dict, sources: dict, steps: Steps, warnings: list[str]) -> tuple[list[Period], Grid]:
    months, box = asked["months"], asked["box"]
    spans = [asked["years"]] + ([asked["earlier_years"]] if asked["earlier_years"] else [])

    def season_year(when: datetime) -> int:
        return when.year - (months[1] < months[0] and when.month <= months[1])

    with httpx.Client(headers={"User-Agent": sources["user_agent"]}, timeout=40) as client:
        years = [(i, y) for i, (first, last) in enumerate(spans) for y in range(first, last + 1)]
        steps.begin(0, 0.05, len(years))
        found: list[tuple[int, landsat.Scene]] = []
        for i, year in years:
            found += [(i, s) for s in landsat.find(client, sources, box, year, months)]
            steps()
        track, covered = landsat.best_track([s for _, s in found], box)
        if covered < 0.98:
            warnings.append(
                f"One satellite track covers {covered:.0%} of this area. The rest is left blank. A smaller "
                "area, or one further to the side, avoids this."
            )
        grid = landsat.grid_over(track[0], box, asked["cell_m"])
        reader = landsat.Reader(client, sources, grid, steps)
        mine = {s.id for s in track}
        chosen = []
        for i, years_ in enumerate(spans):
            scenes = [s for j, s in found if j == i and s.id in mine]
            steps.begin(0.05 + 0.1 * i, 0.15 + 0.1 * i, landsat.MOST_LOOKED_AT)
            passes, aside = landsat.choose(reader, scenes, season_year)
            if len(passes) < FEWEST_PASSES:
                raise Problem(
                    f"There are only {len(passes)} clear passes of the satellite in {files.span(years_)}, "
                    f"and {FEWEST_PASSES} are needed. Choose more years or months."
                )
            chosen.append((years_, passes, aside))
        periods = _measure(reader, steps, chosen, grid)

    ages = [plain.median(_season_day(p.taken, months) for p in period.passes) for period in periods]
    if (apart := abs(ages[0] - ages[-1])) > MOST_DAYS_APART:
        warnings.append(
            f"The two periods show parts of the season that are {apart:.0f} days apart. Some of the change "
            "can be the time of year, above all on fields."
        )
    return periods, grid


def _season_day(when: datetime, months: list[int]) -> int:
    first = datetime(when.year - (when.month < months[0]), months[0], 1, tzinfo=UTC)
    return (when - first).days


def _measure(reader: landsat.Reader, steps: Steps, chosen: list, grid: Grid) -> list[Period]:
    waters = []
    for _, passes, _ in chosen:
        looks = np.sum([p.clear for p in passes], 0)
        wet = np.sum([p.clear & p.water for p in passes], 0)
        waters.append(np.where(looks > 0, wet / np.maximum(looks, 1), np.nan))
    # One zero for both periods: what was land in both.
    land = np.logical_and.reduce([water <= 0.5 for water in waters])
    if land.mean() < 0.05:
        raise Problem("There is hardly any land in this area.")
    total = sum(len(passes) for _, passes, _ in chosen)
    begun = 0.25
    periods: list[Period] = []
    for (years, passes, aside), water in zip(chosen, waters, strict=True):
        names = ["temperature_c", "uncertainty_k", "red", "near", "short"]
        if not periods:
            names += ["green", "blue"]
        share = 0.6 * len(passes) / total
        steps.begin(begun, begun + share, len(names) * len(passes))
        begun += share
        bands = reader.bands(passes, names)
        temperature, error = bands["temperature_c"], bands["uncertainty_k"]
        for one, of in zip(passes, error, strict=True):
            one.uncertainty_k = float(np.nanmedian(of))
        pattern, warmth = landsat.level(temperature, land)
        looks = np.isfinite(temperature).sum(0)
        pattern[looks < FEWEST_LOOKS] = np.nan
        red, near, short = bands["red"], bands["near"], bands["short"]
        with np.errstate(divide="ignore", invalid="ignore"):
            ndvi = landsat.middle((near - red) / (near + red))
            ndbi = landsat.middle((short - near) / (short + near))
        colour = None if periods else np.stack([landsat.middle(bands[b]) for b in ("red", "green", "blue")])
        by_pass = [
            mean_where(one - warm, water <= 0.5, grid.cell_px, 0.5)
            for one, warm in zip(temperature, warmth, strict=True)
        ]
        periods.append(
            Period(
                years=years,
                passes=passes,
                aside=aside,
                water=water,
                pattern=pattern,
                warmth=warmth,
                looks=looks,
                uncertainty=landsat.middle(error),
                ndvi=ndvi,
                ndbi=ndbi,
                colour=colour,
                cells=np.stack(by_pass),
            )
        )
    return periods


def blocks(array: np.ndarray, size: int) -> np.ndarray:
    """[row, column] to [cell row, cell column, pixel in the cell]."""
    rows, columns = array.shape[0] // size, array.shape[1] // size
    return array.reshape(rows, size, columns, size).swapaxes(1, 2).reshape(rows, columns, -1)


def mean_where(values: np.ndarray, wanted: np.ndarray, size: int, least: float) -> np.ndarray:
    """Each cell's mean over the wanted pixels, where they are at least this share of the cell."""
    good = blocks(wanted & np.isfinite(values), size)
    total = np.where(good, blocks(values, size), 0).sum(-1, dtype=float)
    count = good.sum(-1)
    return np.where(count >= max(least * size * size, 1), total / np.maximum(count, 1), np.nan)


# The other maps


def _land_cover(sources: dict, grid: Grid) -> np.ndarray:
    """WorldCover's classes on the study's grid at 10 m. 0 where it has no map, which is open sea."""
    fine = PIXEL_M // FINE_M
    shape = (grid.shape[0] * fine, grid.shape[1] * fine)
    west, south, east, north = transform_bounds(grid.epsg, 4326, *grid.bounds)
    whole = np.zeros(shape, np.uint8)
    for lat in range(math.floor(south / 3) * 3, math.floor(north / 3) * 3 + 1, 3):
        for lon in range(math.floor(west / 3) * 3, math.floor(east / 3) * 3 + 1, 3):
            name = f"{'S' if lat < 0 else 'N'}{abs(lat):02}{'W' if lon < 0 else 'E'}{abs(lon):03}"
            part = _tile(f"{sources['land_cover']}/ESA_WorldCover_10m_2021_v200_{name}_Map.tif", grid, shape)
            whole = np.where(whole == 0, part, whole)
    return whole


def _tile(address: str, grid: Grid, shape: tuple[int, int]) -> np.ndarray:
    part = np.zeros(shape, np.uint8)

    def read():
        answer = httpx.head(address, timeout=20)
        if answer.status_code == 404:
            return None
        answer.raise_for_status()
        return _window(address, grid)

    found = patiently("The WorldCover land cover map", read)
    if found and found[0].size:
        reproject(
            found[0], part, src_transform=found[1], src_crs=4326, src_nodata=0,
            dst_transform=grid.transform(FINE_M), dst_crs=grid.epsg, dst_nodata=0,
            resampling=Resampling.nearest,
        )  # fmt: skip
    return part


def _window(address: str, grid: Grid):
    """The part of a map in degrees that covers the grid, with a little to spare, and where that part lies."""
    west, south, east, north = transform_bounds(grid.epsg, 4326, *grid.bounds)
    more = 0.001
    with rasterio.Env(**READING), rasterio.open(f"/vsicurl/{address}") as file:
        place = file.transform
        x0, x1 = ((lon - place.c) / place.a for lon in (west - more, east + more))
        y0, y1 = ((lat - place.f) / place.e for lat in (north + more, south - more))
        left, right = max(math.floor(x0), 0), min(math.ceil(x1), file.width)
        top, bottom = max(math.floor(y0), 0), min(math.ceil(y1), file.height)
        if left >= right or top >= bottom:
            return np.zeros((0, 0), file.dtypes[0]), place
        window = Window(left, top, right - left, bottom - top)
        return file.read(1, window=window), file.window_transform(window)


def _people(sources: dict, grid: Grid) -> np.ndarray:
    """People in each cell. Every spot of the map counts once, in the cell its middle is in."""
    values, place = patiently("The population map", lambda: _window(sources["population"], grid))
    cells = np.zeros((grid.down, grid.across))
    rows, columns = np.nonzero(np.nan_to_num(values) > 0)
    if rows.size:
        lon, lat = place.c + (columns + 0.5) * place.a, place.f + (rows + 0.5) * place.e
        x, y = (np.asarray(v) for v in transform(4326, grid.epsg, lon, lat))
        size = grid.cell_px * PIXEL_M
        column = np.floor((x - grid.west) / size).astype(int)
        row = np.floor((grid.north - y) / size).astype(int)
        inside = (column >= 0) & (column < grid.across) & (row >= 0) & (row < grid.down)
        np.add.at(cells, (row[inside], column[inside]), values[rows, columns][inside])
    return cells


# Cells, and what they add up to


def place(row: int, column: int) -> str:
    letters = ""
    column += 1
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def _cells(grid: Grid, recent: Period, earlier: Period | None, cover, people) -> dict[str, np.ndarray]:
    px = grid.cell_px
    size = px * PIXEL_M
    x, y = np.meshgrid(
        grid.west + (np.arange(grid.across) + 0.5) * size, grid.north - (np.arange(grid.down) + 0.5) * size
    )
    lon, lat = (np.reshape(v, x.shape) for v in transform(grid.epsg, 4326, x.ravel(), y.ravel()))
    relative = mean_where(recent.pattern, recent.land, px, 0.5)
    fine = blocks(cover, size // FINE_M)
    cells = {
        "id": np.array([[place(r, c) for c in range(grid.across)] for r in range(grid.down)]),
        "lon": lon,
        "lat": lat,
        "surface_temperature_c": relative + recent.typical_c,
        "relative_temperature_c": relative,
        "looks": np.median(blocks(recent.looks, px), -1),
        "ndvi": mean_where(recent.ndvi, recent.land, px, 0.5),
        "ndbi": mean_where(recent.ndbi, recent.land, px, 0.5),
        **{name: np.isin(fine, classes).mean(-1) * 100 for name, classes in COVER.items()},
        "people": people,
        "people_per_km2": people / (size / 1000) ** 2,
    }
    cells |= _priorities(cells)
    if earlier:
        cells |= _changes(grid, recent, earlier, cells)
    return cells


def _priorities(cells: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    heat, people, green = (cells[k] for k in ("relative_temperature_c", "people", "ndvi"))
    lived_in = (cells["people_per_km2"] >= LIVED_IN) & np.isfinite(heat) & np.isfinite(green)
    if lived_in.sum() < FEWEST_CELLS:
        never = np.zeros(heat.shape, bool)
        return {"hottest": never, "most_people": never, "least_green": never, "priority": heat * np.nan}
    hottest = lived_in & (heat >= np.quantile(heat[lived_in], 0.75))
    most = lived_in & (people >= np.quantile(people[lived_in], 0.75))
    least = lived_in & (green <= np.quantile(green[lived_in], 0.25))
    count = np.where(lived_in, hottest.astype(float) + most + least, np.nan)
    return {"hottest": hottest, "most_people": most, "least_green": least, "priority": count}


def _changes(grid: Grid, recent: Period, earlier: Period, cells: dict) -> dict[str, np.ndarray]:
    change, error, p = statistics.welch(earlier.cells, recent.cells)
    here = np.isfinite(cells["relative_temperature_c"])
    change, error, p = (np.where(here, v, np.nan) for v in (change, error, p))
    clear = statistics.stands_out(p, FALSE_ALARMS) & (np.abs(np.nan_to_num(change)) >= SMALLEST_CHANGE_C)

    def before(values: np.ndarray) -> np.ndarray:
        return mean_where(values, earlier.land, grid.cell_px, 0.5)

    return {
        "earlier_relative_temperature_c": before(earlier.pattern),
        "change_c": change,
        "change_error_c": error,
        "change_clear": clear,
        "ndvi_change": cells["ndvi"] - before(earlier.ndvi),
        "ndbi_change": cells["ndbi"] - before(earlier.ndbi),
    }


def _summary(grid: Grid, recent: Period, earlier: Period | None, cover, cells: dict, time_zone: str) -> dict:
    pattern = np.where(recent.land, recent.pattern, np.nan)
    low, high = np.nanpercentile(pattern, [5, 95])
    cell_m2 = (grid.cell_px * PIXEL_M) ** 2
    people, lived_in = cells["people"], np.isfinite(cells["priority"])
    residents = float(people[lived_in].sum())
    trees_m2 = float(cells["trees"][lived_in].sum()) / 100 * cell_m2
    first = cells["priority"] == 3
    times = [p.taken.astimezone(ZoneInfo(time_zone)) for p in recent.passes]
    minute = round(plain.median(t.hour * 60 + t.minute for t in times))
    return {
        "area_km2": round(grid.across * grid.down * cell_m2 / 1e6, 1),
        "cells": grid.across * grid.down,
        "cell_m": grid.cell_px * PIXEL_M,
        "years": recent.years,
        "passes": len(recent.passes),
        "first_pass": min(times).date().isoformat(),
        "last_pass": max(times).date().isoformat(),
        "local_time": f"{minute // 60:02}:{minute % 60:02}",
        "typical_land_c": round(recent.typical_c, 1),
        "coolest_5_c": round(float(low), 1),
        "hottest_5_c": round(float(high), 1),
        "uncertainty_k": round(float(np.nanmedian(recent.uncertainty[recent.land])), 1),
        "people": round(float(people.sum())),
        "exposure": _exposure(cells),
        "by_cover": _by_cover(pattern, cover),
        "tree_m2_per_person": round(trees_m2 / residents, 1) if residents else None,
        "priority_cells": int(first.sum()),
        "priority_people": round(float(people[first].sum())),
        "history": _history(earlier, cells) if earlier else None,
    }


def _exposure(cells: dict) -> list[dict]:
    """How many people live where the surface is this much hotter or cooler than typical land."""
    heat, people = cells["relative_temperature_c"], cells["people"]
    found = []
    if (nowhere := float(people[~np.isfinite(heat)].sum())) >= 1:
        found.append({"from_c": None, "to_c": None, "people": round(nowhere)})
    for start, end in zip((None, *BANDS_C), (*BANDS_C, None), strict=True):
        inside = np.isfinite(heat)
        if start is not None:
            inside &= heat >= start
        if end is not None:
            inside &= heat < end
        found.append({"from_c": start, "to_c": end, "people": round(float(people[inside].sum()))})
    return found


def _by_cover(pattern: np.ndarray, cover: np.ndarray) -> list[dict]:
    """The mean of the pixels that are almost all one kind of ground."""
    nine = blocks(cover, PIXEL_M // FINE_M)
    found = []
    for name, classes in COVER.items():
        inside = np.isin(nine, classes)
        mostly = (inside.sum(-1) >= 8) & np.isfinite(pattern)
        if name != "water" and mostly.sum() >= 50:
            found.append(
                {
                    "cover": name,
                    "area_share": round(float(inside.mean()), 4),
                    "relative_temperature_c": round(float(pattern[mostly].mean()), 2),
                }
            )
    return found


def _history(earlier: Period, cells: dict) -> dict:
    clear, change = cells["change_clear"], np.nan_to_num(cells["change_c"])
    return {
        "years": earlier.years,
        "passes": len(earlier.passes),
        "typical_land_c": round(earlier.typical_c, 1),
        "compared": int(np.isfinite(cells["change_c"]).sum()),
        "warmer": int((clear & (change > 0)).sum()),
        "cooler": int((clear & (change < 0)).sum()),
    }
