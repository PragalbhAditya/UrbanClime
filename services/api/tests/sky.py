"""A small stand-in for the open data services: a catalogue, a token and satellite images read in parts.

The images show a made-up town whose temperatures are known, so a study of it has right answers. Nothing here
is a measurement.
"""

import json
import math
import re
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as project
from rasterio.warp import transform_bounds

BOX = [85.100, 25.600, 85.130, 25.6305]
UTM = 32645
SIZE = 240  # pixels of 30 m on each side of a scene
SECRET = "made-up-secret-token"
NOISE_C = 0.4

_west, _south, _east, _north = transform_bounds(4326, UTM, *BOX)
WEST = math.floor(_west / 30) * 30 - 60 * 30 + 15  # Landsat's grid runs through the middle of its pixels
NORTH = math.ceil(_north / 30) * 30 + 60 * 30 - 15
X = WEST + (np.arange(SIZE) + 0.5) * 30
Y = NORTH - (np.arange(SIZE) + 0.5) * 30

# Temperature (°C), greenness, builtness, WorldCover's class, people on each 30 m pixel
KINDS = {
    "field": (40.0, 0.40, -0.10, 40, 0.0),
    "town": (44.0, 0.10, 0.20, 50, 20.0),
    "old quarter": (45.0, 0.05, 0.25, 50, 40.0),
    "suburb": (42.0, 0.25, 0.10, 50, 2.0),
    "park": (37.0, 0.70, -0.30, 10, 1.0),
    "river": (28.0, -0.20, -0.30, 80, 0.0),
}
NAMES = list(KINDS)


def at(across: float, up: float) -> tuple[float, float]:
    """A place in the box, as shares of its width and height from the south-west: longitude and latitude."""
    return BOX[0] + across * (BOX[2] - BOX[0]), BOX[1] + up * (BOX[3] - BOX[1])


def _part(rows, columns, x0, y0, x1, y1):
    """A rectangle of the box in shares of its size, on the scene's pixels."""
    across, up = (X[columns] - _west) / (_east - _west), (Y[rows] - _south) / (_north - _south)
    return (across >= x0) & (across < x1) & (up >= y0) & (up < y1)


def ground(year: int) -> np.ndarray:
    """What lies where. The suburb was built between 2016 and 2024; before, it was fields."""
    rows, columns = np.mgrid[0:SIZE, 0:SIZE]
    kind = np.full((SIZE, SIZE), NAMES.index("field"))
    kind[_part(rows, columns, -9, 0.85, 9, 9)] = NAMES.index("river")
    kind[_part(rows, columns, -9, 0.40, 0.5, 0.80)] = NAMES.index("town")
    kind[_part(rows, columns, -9, 0.45, 0.33, 0.80)] = NAMES.index("old quarter")
    kind[_part(rows, columns, 0.55, 0.40, 1.0, 0.80)] = NAMES.index("park")
    if year >= 2020:
        kind[_part(rows, columns, 0.0, 0.0, 0.5, 0.30)] = NAMES.index("suburb")
    return kind


def _look(kind: np.ndarray, column: int) -> np.ndarray:
    return np.array([KINDS[name][column] for name in NAMES])[kind]


def save(path: Path, array: np.ndarray, transform, crs, **options) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    height, width = array.shape
    with rasterio.open(
        path, "w", driver="GTiff", height=height, width=width, count=1, dtype=array.dtype, crs=crs,
        transform=transform, tiled=True, blockxsize=128, blockysize=128, compress="deflate", **options,
    ) as file:  # fmt: skip
        file.write(array, 1)


class Sky:
    """The services' address, what they hold, what they were asked, and which of them are out of order."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.scenes: list[dict] = []
        self.asked: list[dict] = []
        self.down: set[str] = set()
        sky = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def answer(self, status, content=b"", **headers):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(content)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                sky.asked.append(body)
                if "catalogue" in sky.down:
                    return self.answer(503, b"busy")
                found = {"type": "FeatureCollection", "features": [s for s in sky.scenes if wanted(s, body)]}
                self.answer(200, json.dumps(found).encode(), Content_Type="application/geo+json")

            def do_HEAD(self):
                self.do_GET()

            def do_GET(self):
                url = urlsplit(self.path)
                service = url.path.split("/")[1]
                if service in sky.down:
                    return self.answer(503, b"busy")
                if service == "token":
                    return self.answer(200, json.dumps({"token": f"sig={SECRET}&se=2030"}).encode())
                if service == "landsat" and parse_qs(url.query).get("sig") != [SECRET]:
                    return self.answer(403)
                path = sky.folder / url.path.lstrip("/")
                if ".." in url.path or not path.is_file():
                    return self.answer(404)
                content = path.read_bytes()
                if part := re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", "")):
                    first, last = int(part[1]), min(int(part[2] or len(content)), len(content) - 1)
                    span = f"bytes {first}-{last}/{len(content)}"
                    return self.answer(
                        206, content[first : last + 1], Content_Range=span, Accept_Ranges="bytes"
                    )
                self.answer(200, content, Accept_Ranges="bytes")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def sources(self) -> dict[str, str]:
        return {
            "catalogue": f"{self.url}/search",
            "token": f"{self.url}/token",
            "files": f"{self.url}/landsat/",
            "land_cover": f"{self.url}/cover",
            "population": f"{self.url}/people/people.tif",
            "user_agent": "climate-design-app/test",
        }

    def take(self, day: str, warmth=0.0, clouds=(), path=141, row=42, platform=8, tier="T1", listed=5.0,
             rows=slice(None)) -> dict:  # fmt: skip
        """Add one scene. `clouds` are parts of the box; `rows` limits which pixel rows it covers."""
        when = datetime.fromisoformat(f"{day}T04:48:10+00:00")
        name = f"LC0{platform}_L2SP_{path}0{row}_{when:%Y%m%d}_{when:%Y%m%d}_02_{tier}"
        random = np.random.default_rng(int(f"{when:%Y%m%d}"))
        kind = ground(when.year)
        i, j = np.mgrid[0:SIZE, 0:SIZE]
        covered = np.zeros((SIZE, SIZE), bool)
        covered[rows] = True
        cloudy = np.zeros((SIZE, SIZE), bool)
        for part in clouds:
            cloudy |= _part(i, j, *part)
        temperature = _look(kind, 0) + warmth + random.normal(0, NOISE_C, kind.shape)
        temperature = np.where(cloudy, 5.0, temperature)
        red = np.full(kind.shape, 0.10)
        near = red * (1 + _look(kind, 1)) / (1 - _look(kind, 1))
        short = near * (1 + _look(kind, 2)) / (1 - _look(kind, 2))
        water = kind == NAMES.index("river")
        bits = np.where(cloudy, 1 << 3, np.where(water, (1 << 6) | (1 << 7), 1 << 6))

        def reflectance(share):
            share = np.where(cloudy, 0.8, share)
            return np.where(covered, np.round((share + 0.2) / 2.75e-5), 0).astype(np.uint16)

        bands = {
            "lwir11": np.where(covered, np.round((temperature + 273.15 - 149) / 0.00341802), 0).astype("u2"),
            "qa": np.where(covered, 210, -9999).astype(np.int16),
            "qa_pixel": np.where(covered, bits, 1).astype(np.uint16),
            "blue": reflectance(np.full(kind.shape, 0.08)),
            "green": reflectance(np.full(kind.shape, 0.09)),
            "red": reflectance(red),
            "nir08": reflectance(near),
            "swir16": reflectance(short),
        }
        place = from_origin(WEST, NORTH, 30, 30)
        for band, array in bands.items():
            save(self.folder / "landsat" / name / f"{band}.TIF", array, place, UTM)
        top, bottom = np.flatnonzero(covered.any(1))[[0, -1]]
        w, s, e, n = transform_bounds(
            UTM, 4326, X[0] - 15, Y[bottom] - 15, X[-1] + 15, Y[top] + 15
        )  # fmt: skip
        scene = {
            "type": "Feature",
            "id": f"LC0{platform}_L2SP_{path}0{row}_{when:%Y%m%d}_02_{tier}",
            "geometry": {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]},
            "properties": {
                "datetime": when.isoformat().replace("+00:00", "Z"),
                "platform": f"landsat-{platform}",
                "eo:cloud_cover": listed,
                "proj:epsg": UTM,
                "proj:transform": [30.0, 0.0, WEST, 0.0, -30.0, NORTH],
                "proj:shape": [SIZE, SIZE],
                "landsat:wrs_path": f"{path:03}",
                "landsat:wrs_row": f"{row:03}",
                "landsat:collection_category": tier,
            },
            "assets": {b: {"href": f"{self.url}/landsat/{name}/{b}.TIF"} for b in bands},
        }
        self.scenes.append(scene)
        return scene

    def map(self) -> None:
        """The land cover of 2021 and the people, each on its own grid in degrees."""
        fine = 1 / 12000  # WorldCover's 10 m
        lon = np.arange(85.08, 85.15, fine) + fine / 2
        lat = np.arange(25.65, 25.58, -fine) - fine / 2
        save(
            self.folder / "cover" / "ESA_WorldCover_10m_2021_v200_N24E084_Map.tif",
            _look(_under(lon, lat), 3).astype(np.uint8), from_origin(85.08, 25.65, fine, fine), 4326,
            nodata=0,
        )  # fmt: skip
        second = 1 / 3600
        lon = np.arange(85.08, 85.15, second) + second / 2
        lat = np.arange(25.65, 25.58, -second) - second / 2
        people = _look(_under(lon, lat), 4)
        people = np.where(people > 0, people, np.nan)
        save(self.folder / "people" / "people.tif", people, from_origin(85.08, 25.65, second, second), 4326,
             nodata=np.nan)  # fmt: skip


def _under(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """What lies under points given in degrees, in 2021."""
    gx, gy = np.meshgrid(lon, lat)
    x, y = project(4326, UTM, gx.ravel(), gy.ravel())
    column = ((np.array(x) - WEST) // 30).astype(int).clip(0, SIZE - 1)
    row = ((NORTH - np.array(y)) // 30).astype(int).clip(0, SIZE - 1)
    return ground(2021)[row, column].reshape(gx.shape)


def wanted(scene: dict, body: dict) -> bool:
    """What a catalogue does with a question: dates, area and the limits on each property."""
    facts = scene["properties"]
    first, last = body["datetime"].split("/")
    w, s, e, n = body["bbox"]
    ring = scene["geometry"]["coordinates"][0]
    apart = ring[1][0] < w or ring[0][0] > e or ring[2][1] < s or ring[0][1] > n
    tests = {
        "in": lambda a, b: a in b,
        "eq": lambda a, b: a == b,
        "lt": lambda a, b: a < b,
    }
    limits = all(
        tests[how](facts[name], limit) for name, rule in body["query"].items() for how, limit in rule.items()
    )
    return not apart and first <= facts["datetime"] <= last and limits
