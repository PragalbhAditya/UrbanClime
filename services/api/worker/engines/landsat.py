"""Landsat 8 and 9 over an area: which images there are, reading only the part that is needed, and the pattern
of surface temperature they agree on.

Bands, scale factors, valid ranges and quality bits are those of the USGS Landsat 8-9 Collection 2 Level 2
Science Product Guide (LSDS-1619, version 6).
"""

import calendar
import logging
import math
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime

import httpx2 as httpx
import numpy as np
import rasterio
from rasterio.errors import RasterioError
from rasterio.transform import Affine
from rasterio.warp import transform_bounds
from rasterio.windows import Window
from shapely.geometry import box as rectangle
from shapely.geometry import shape
from shapely.ops import unary_union

PIXEL_M = 30
# Our name: the catalogue's name, no-data value, lowest and highest valid number, scale, offset
BANDS = {
    "temperature_c": ("lwir11", 0, 293, 61440, 0.00341802, 149.0 - 273.15),
    "uncertainty_k": ("qa", -9999, 0, 32767, 0.01, 0.0),
    "blue": ("blue", 0, 7273, 43636, 2.75e-5, -0.2),
    "green": ("green", 0, 7273, 43636, 2.75e-5, -0.2),
    "red": ("red", 0, 7273, 43636, 2.75e-5, -0.2),
    "near": ("nir08", 0, 7273, 43636, 2.75e-5, -0.2),
    "short": ("swir16", 0, 7273, 43636, 2.75e-5, -0.2),
}
QUALITY = "qa_pixel"
UNUSABLE = 0b111111  # fill, wide cloud edge, cirrus, cloud, cloud shadow, snow
WATER = 1 << 7
CLOUDIEST = 60  # percent of the whole image, as listed. Over the area it is measured
CLEAREST_SHARE = 0.6  # a pass must show at least this much of the area
MOST_PASSES = 8  # in a period
MOST_LOOKED_AT = 24
AT_ONCE = 8
PATIENCE_S: tuple[float, ...] = (0, 2, 6)  # waits before each try

# GDAL would otherwise list folders, and wait for ever.
READING = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MULTIRANGE": "YES",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_CONNECTTIMEOUT": 10,
    "GDAL_HTTP_TIMEOUT": 60,
}
# Its messages repeat whole addresses, and with them the key to the images.
logging.getLogger("rasterio").setLevel(logging.CRITICAL + 1)


class Problem(Exception):
    """Its message is shown to the person who asked for the study."""


@dataclass(frozen=True)
class Grid:
    """Landsat's own 30 m pixels over the area, in whole cells. Row 0 is the north."""

    epsg: int
    west: float
    north: float
    cell_px: int
    across: int  # cells
    down: int

    @property
    def shape(self) -> tuple[int, int]:
        return self.down * self.cell_px, self.across * self.cell_px

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        height, width = self.shape
        return self.west, self.north - height * PIXEL_M, self.west + width * PIXEL_M, self.north

    def transform(self, pixel_m: float = PIXEL_M) -> Affine:
        return Affine(pixel_m, 0, self.west, 0, -pixel_m, self.north)


@dataclass(frozen=True)
class Scene:
    id: str
    taken: datetime
    path: int
    cloud: float
    epsg: int
    corner: tuple[float, float]  # west and north of its first pixel
    outline: dict
    files: dict[str, str]


@dataclass
class Pass:
    """One flight over the area: the images of one day and track, joined."""

    scenes: list[Scene]
    clear: np.ndarray
    water: np.ndarray
    uncertainty_k: float = math.nan  # known once its bands have been read

    @property
    def taken(self) -> datetime:
        return self.scenes[0].taken

    @property
    def clear_share(self) -> float:
        return float(self.clear.mean())


def patiently[T](what: str, attempt: Callable[[], T]) -> T:
    """Services stumble now and then. Try again, and otherwise say which one didn't answer."""
    for wait in PATIENCE_S:
        time.sleep(wait)
        try:
            return attempt()
        except (httpx.HTTPError, RasterioError, OSError, ValueError, KeyError):
            continue
    raise Problem(f"{what} didn't answer. Nothing was estimated in its place. Try again later.")


def season(year: int, months: list[int]) -> tuple[str, str]:
    """From the first to the last month, counted from this year. December to February runs into the next."""
    first, last = months
    ends = year + (last < first)
    day = calendar.monthrange(ends, last)[1]
    return f"{year}-{first:02}-01T00:00:00Z", f"{ends}-{last:02}-{day}T23:59:59Z"


def find(client: httpx.Client, sources: dict, box: list[float], year: int, months: list[int]) -> list[Scene]:
    body = {
        "collections": ["landsat-c2-l2"],
        "bbox": box,
        "datetime": "/".join(season(year, months)),
        "query": {
            "platform": {"in": ["landsat-8", "landsat-9"]},
            "landsat:collection_category": {"eq": "T1"},
            "eo:cloud_cover": {"lt": CLOUDIEST},
        },
        "limit": 500,
    }

    def ask() -> list[dict]:
        answer = client.post(sources["catalogue"], json=body)
        answer.raise_for_status()
        return answer.json()["features"]

    return [_scene(item, sources["files"]) for item in patiently("The Landsat catalogue", ask)]


def _scene(item: dict, prefix: str) -> Scene:
    facts = item["properties"]
    names = [QUALITY, *(band[0] for band in BANDS.values())]
    files = {name: item["assets"][name]["href"] for name in names if name in item["assets"]}
    if any(not address.startswith(prefix) or ".." in address for address in files.values()):
        raise Problem("The Landsat catalogue pointed to files at an other address than the one set up.")
    place = facts["proj:transform"]
    return Scene(
        id=item["id"],
        taken=datetime.fromisoformat(facts["datetime"]),
        path=int(facts["landsat:wrs_path"]),
        cloud=float(facts["eo:cloud_cover"]),
        epsg=int(facts.get("proj:epsg") or facts["proj:code"].removeprefix("EPSG:")),
        corner=(place[2], place[5]),
        outline=item["geometry"],
        files=files,
    )


def best_track(scenes: list[Scene], box: list[float]) -> tuple[list[Scene], float]:
    """The images of the one track that shows most of the area, and what share that is. Keeping to one track
    keeps the time of day and the angle the same in every pass."""
    tracks = defaultdict(list)
    for scene in scenes:
        if len(scene.files) == len(BANDS) + 1:
            tracks[scene.path, scene.epsg].append(scene)
    if not tracks:
        raise Problem("Landsat has no images of this area in those months that aren't mostly cloud.")
    west, south, east, north = box
    area = rectangle(west, south, east, north)

    def covered(of: list[Scene]) -> float:
        return unary_union([shape(s.outline) for s in of]).intersection(area).area / area.area

    best = max(tracks.values(), key=lambda of: (round(covered(of), 2), len({s.taken.date() for s in of})))
    return best, covered(best)


def grid_over(scene: Scene, box: list[float], cell_m: int) -> Grid:
    west, south, east, north = transform_bounds(4326, scene.epsg, *box)
    x0, y0 = scene.corner
    west = x0 + math.floor((west - x0) / PIXEL_M) * PIXEL_M
    north = y0 - math.floor((y0 - north) / PIXEL_M) * PIXEL_M
    across, down = (math.ceil(round(size / cell_m, 6)) for size in (east - west, north - south))
    return Grid(scene.epsg, west, north, cell_m // PIXEL_M, across, down)


def _part(address: str, grid: Grid, empty: int) -> np.ndarray:
    """The area's pixels from one file, and nothing where the image doesn't reach."""
    with rasterio.Env(**READING), rasterio.open(f"/vsicurl/{address}") as file:
        place = file.transform
        column, row = (grid.west - place.c) / PIXEL_M, (place.f - grid.north) / PIXEL_M
        if file.crs.to_epsg() != grid.epsg or column % 1 or row % 1:
            raise Problem("One of Landsat's images isn't on the same grid as the others.")
        x, y = int(column), int(row)
        height, width = grid.shape
        found = np.full(grid.shape, empty, file.dtypes[0])
        x0, x1 = max(x, 0), min(x + width, file.width)
        y0, y1 = max(y, 0), min(y + height, file.height)
        if x0 < x1 and y0 < y1:
            found[y0 - y : y1 - y, x0 - x : x1 - x] = file.read(1, window=Window(x0, y0, x1 - x0, y1 - y0))
    return found


class Reader:
    """Reads files side by side with a key that is kept out of every message."""

    def __init__(self, client: httpx.Client, sources: dict, grid: Grid, step: Callable[[], None]):
        self.grid, self.step = grid, step

        def ask() -> str:
            answer = client.get(sources["token"])
            answer.raise_for_status()
            return answer.json()["token"]

        self._key = patiently("Landsat's image store", ask)

    def _joined(self, scenes: list[Scene], name: str, empty: int) -> np.ndarray:
        def read(scene: Scene) -> np.ndarray:
            address = f"{scene.files[name]}?{self._key}"
            return patiently("Landsat's image store", lambda: _part(address, self.grid, empty))

        parts = [read(scene) for scene in scenes]
        whole = parts[0]
        for part in parts[1:]:
            whole = np.where(whole == empty, part, whole)
        return whole

    def _all[K](self, wanted: dict[K, tuple[list[Scene], str, int]]) -> dict[K, np.ndarray]:
        with ThreadPoolExecutor(AT_ONCE) as pool:
            waiting = {pool.submit(self._joined, *what): key for key, what in wanted.items()}
            found = {}
            try:
                for future in as_completed(waiting):
                    found[waiting[future]] = future.result()
                    self.step()
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
        return found

    def look(self, flights: list[list[Scene]]) -> list[Pass]:
        quality = self._all({i: (scenes, QUALITY, 1) for i, scenes in enumerate(flights)})
        return [
            Pass(scenes, (quality[i] & UNUSABLE) == 0, (quality[i] & WATER) != 0)
            for i, scenes in enumerate(flights)
        ]

    def bands(self, flight: list[Pass], names: list[str]) -> dict[str, np.ndarray]:
        """Each band of each pass, as [pass, row, column], with gaps where it wasn't clear or valid."""
        numbered = list(enumerate(flight))
        raw = self._all(
            {(name, i): (p.scenes, BANDS[name][0], BANDS[name][1]) for name in names for i, p in numbered}
        )
        found = {}
        for name in names:
            _, _, lowest, highest, scale, offset = BANDS[name]
            stack = np.empty((len(flight), *self.grid.shape), np.float32)
            for i, one in enumerate(flight):
                number = raw.pop((name, i))
                good = one.clear & (number >= lowest) & (number <= highest)
                stack[i] = np.where(good, number * scale + offset, np.nan)
            found[name] = stack
        return found


def flights(scenes: list[Scene]) -> list[list[Scene]]:
    days = defaultdict(list)
    for scene in sorted(scenes, key=lambda s: (s.taken, s.id)):
        days[scene.taken.date()].append(scene)
    return list(days.values())


def in_turn[T](items: list[T], year: Callable[[T], int], worst: Callable[[T], float]) -> list[T]:
    """The best of each year, then the second best of each, so one clear year can't stand for the others."""
    years = defaultdict(list)
    for item in sorted(items, key=worst):
        years[year(item)].append(item)
    turns = [(n, y, item) for y, of in years.items() for n, item in enumerate(of)]
    return [item for _, _, item in sorted(turns, key=lambda t: t[:2])]


def choose(reader: Reader, scenes: list[Scene], season_year: Callable[[datetime], int]):
    """The clearest passes of a period, and those that were set aside with the reason."""
    listed = in_turn(
        flights(scenes), lambda f: season_year(f[0].taken), lambda f: sum(s.cloud for s in f) / len(f)
    )
    seen = reader.look(listed[:MOST_LOOKED_AT])
    clear = [p for p in seen if p.clear_share >= CLEAREST_SHARE]
    clear = in_turn(clear, lambda p: season_year(p.taken), lambda p: -p.clear_share)
    aside = [
        (p.scenes, f"Only {p.clear_share:.0%} of the area was clear.")
        for p in seen
        if p.clear_share < CLEAREST_SHARE
    ]
    aside += [(p.scenes, "Clearer passes were enough.") for p in clear[MOST_PASSES:]]
    aside += [(f, "Not looked at: clearer passes were enough.") for f in listed[MOST_LOOKED_AT:]]
    return sorted(clear[:MOST_PASSES], key=lambda p: p.taken), aside


def middle(stack: np.ndarray) -> np.ndarray:
    """The median along the first axis, leaving out gaps. (NumPy's own is many times slower.)"""
    ordered = np.sort(stack, axis=0)  # gaps go last
    count = np.isfinite(stack).sum(0)
    low = np.take_along_axis(ordered, np.maximum((count - 1) // 2, 0)[None], 0)[0]
    high = np.take_along_axis(ordered, np.minimum(count // 2, len(stack) - 1)[None], 0)[0]
    return np.where(count > 0, (low + high) / 2, np.nan)


def level(stack: np.ndarray, land: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Split passes into one pattern, whose typical land is 0, and how warm typical land was on each.
    Each pass is compared with the others where both could see, so clouds over the hot part of a city don't
    make the rest look hotter. This is Tukey's median polish."""
    warmth = np.array([np.nanmedian(one[land]) for one in stack])
    for _ in range(10):
        pattern = middle(stack - warmth[:, None, None])
        pattern -= np.nanmedian(pattern[land])
        better = np.array([np.nanmedian((one - pattern)[land]) for one in stack])
        settled = np.abs(better - warmth).max() < 0.005
        warmth = better
        if settled:
            break
    return pattern, warmth


def folder(scene: Scene) -> str:
    """The folder of an image without the key: enough for anyone to fetch the same files."""
    return scene.files[QUALITY].rsplit("/", 1)[0] + "/"
