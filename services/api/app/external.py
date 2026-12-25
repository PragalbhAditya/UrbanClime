"""Open data from outside. Answers are cached, and requests never name the customer or outline their plot."""

import hashlib
import io
import json
import math
import re
import time
from contextlib import suppress
from datetime import date
from typing import Any

import httpx2 as httpx
from PIL import Image
from redis import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.weather import POWER

# A separate Redis: this one may drop old entries when it fills up, the one with the sign-in limits may not.
cache = Redis.from_url(settings.cache_url, socket_timeout=2, socket_connect_timeout=2)
client = httpx.Client(
    timeout=httpx.Timeout(30, connect=5), headers={"User-Agent": settings.external_user_agent}
)

DAY = 86400
DEADLINE_S = 45  # for a whole answer; the client's own timeout only covers each step
MAX_ANSWER = 30 * 1024 * 1024
MAX_FEATURES = 5000
STOREY_M = 3.0  # assumed when OpenStreetMap has a number of levels but no height

OSM_SOURCE = "OpenStreetMap contributors, through the Overpass API"
OSM_LICENCE = "ODbL 1.0"
TERRAIN_SOURCE = (
    "Mapzen Terrain Tiles on AWS (SRTM, GMTED2010 and others, courtesy of the U.S. Geological Survey)"
)
TERRAIN_LICENCE = "Open data, attribution required"
TERRAIN_RESOLUTION_M = 30  # SRTM, the source for most land between 60 N and 56 S


class SourceUnavailable(Exception):
    """The message is safe to show to the user."""


def _fetch(name: str, method: str, url: str, **request: Any) -> bytes:
    key = hashlib.sha256(json.dumps([method, url, request], sort_keys=True).encode()).hexdigest()
    with suppress(RedisError):
        if (cached := cache.get(key)) is not None:
            return cached  # type: ignore[return-value]
    content = bytearray()
    deadline = time.monotonic() + DEADLINE_S
    try:
        with client.stream(method, url, **request) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                content += chunk
                if len(content) > MAX_ANSWER:
                    raise SourceUnavailable(f"{name} sent more data than we can use. Choose a smaller area.")
                if time.monotonic() > deadline:
                    raise SourceUnavailable(f"{name} is too slow right now. Try again in a few minutes.")
    except httpx.HTTPError as error:
        raise SourceUnavailable(f"{name} didn't answer. Try again in a few minutes.") from error
    with suppress(RedisError):
        cache.set(key, bytes(content), ex=DAY)
    return bytes(content)


def _json(name: str, content: bytes) -> dict[str, Any]:
    try:
        data = json.loads(content)
    except ValueError as error:
        raise SourceUnavailable(f"{name} sent an answer we can't read. Try again later.") from error
    return data if isinstance(data, dict) else {}


def search_places(query: str) -> list[dict[str, Any]]:
    name = "Place search"
    data = _json(name, _fetch(name, "GET", settings.geocoder_url, params={"q": query, "limit": 6}))
    places = []
    for feature in data.get("features", []):
        about = feature.get("properties", {})
        try:
            longitude, latitude = map(float, feature["geometry"]["coordinates"][:2])
        except (KeyError, TypeError, ValueError):
            continue
        title = about.get("name") or about.get("street") or about.get("city") or "Unnamed place"
        parts = [about.get(k) for k in ("street", "district", "city", "state", "country")]
        detail = ", ".join(dict.fromkeys(p for p in parts if p and p != title))
        places.append(
            {
                "name": title,
                "detail": detail,
                "longitude": longitude,
                "latitude": latitude,
                "box": _box(about.get("extent")),
            }
        )
    return places


def _box(extent: Any) -> list[float] | None:
    """Photon gives west, north, east, south. We use west, south, east, north."""
    try:
        west, north, east, south = map(float, extent)
    except (TypeError, ValueError):
        return None
    return [west, south, east, north] if west < east and south < north else None


def _metres(value: str | None) -> float | None:
    """Reads OpenStreetMap lengths such as "12", "12.5 m" and "40 ft". Anything else is unknown."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(m|ft|')?\s*", value or "")
    if not match:
        return None
    metres = float(match[1]) * (0.3048 if match[2] in ("ft", "'") else 1)
    return round(metres, 2) if 0 < metres <= 1000 else None


def _height(tags: dict[str, str]) -> tuple[float | None, str | None]:
    if (tagged := _metres(tags.get("height"))) is not None:
        return tagged, "tagged"
    if re.fullmatch(r"\d{1,3}(\.\d)?", tags.get("building:levels", "")) and float(tags["building:levels"]):
        return float(tags["building:levels"]) * STOREY_M, "estimated_from_levels"
    return None, None


WALKING = {"footway", "path", "pedestrian", "steps", "cycleway", "bridleway", "corridor"}


def _kind(tags: dict[str, str]) -> str | None:
    if tags.get("building", "no") != "no":
        return "building"
    if "highway" in tags:
        return "footpath" if tags["highway"] in WALKING else "road"
    if tags.get("natural") == "tree":
        return "tree"
    if tags.get("natural") == "water" or "waterway" in tags:
        return "water"
    if tags.get("natural") in {"wood", "scrub", "grassland"} or "leisure" in tags or "landuse" in tags:
        return "vegetation"
    return "infrastructure" if {"railway", "power", "barrier"} & tags.keys() else None


def _line(points: list[dict[str, float] | None]) -> list[list[float]]:
    return [[p["lon"], p["lat"]] for p in points if p]


def _stitch(lines: list[list[list[float]]]) -> list[list[list[float]]]:
    """Join pieces of outline end to end into closed rings. Pieces that never close are left out."""
    rings, lines = [], [line for line in lines if len(line) > 1]
    while lines:
        ring = lines.pop()
        while ring[0] != ring[-1]:
            piece = next((x for x in lines if ring[-1] in (x[0], x[-1])), None)
            if piece is None:
                break
            lines.remove(piece)
            ring = ring + (piece if piece[0] == ring[-1] else piece[::-1])[1:]
        if ring[0] == ring[-1] and len(ring) >= 4:
            rings.append(ring)
    return rings


def _inside(point: list[float], ring: list[list[float]]) -> bool:
    x, y, inside = point[0], point[1], False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _shapes(element: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    if element["type"] == "node":
        return [{"type": "Point", "coordinates": [element["lon"], element["lat"]]}]
    if element["type"] == "relation":
        parts: dict[str, list] = {"outer": [], "inner": []}
        for member in element.get("members", []):
            if member.get("geometry") and member.get("role") in parts:
                parts[member["role"]].append(_line(member["geometry"]))
        holes = _stitch(parts["inner"])
        return [
            {"type": "Polygon", "coordinates": [outer, *(h for h in holes if _inside(h[0], outer))]}
            for outer in _stitch(parts["outer"])
        ]
    line = _line(element.get("geometry", []))
    if len(line) >= 4 and line[0] == line[-1] and kind not in ("road", "footpath", "infrastructure"):
        return [{"type": "Polygon", "coordinates": [line]}]
    if len(line) >= 2 and kind not in ("building", "vegetation"):
        return [{"type": "LineString", "coordinates": line}]
    return []


KEPT_TAGS = (
    "building", "highway", "surface", "lanes", "oneway", "natural", "waterway", "leisure", "landuse",
    "railway", "power", "barrier", "species", "building:levels", "building:material", "roof:shape",
)  # fmt: skip

QUERY = """[out:json][timeout:25][maxsize:67108864];(
way["building"]({box});relation["building"]["type"="multipolygon"]({box});way["highway"]({box});
node["natural"="tree"]({box});way["natural"~"^(water|wood|scrub|grassland)$"]({box});
relation["natural"="water"]["type"="multipolygon"]({box});way["waterway"]({box});
way["leisure"~"^(park|garden|pitch)$"]({box});way["landuse"~"^(grass|forest|recreation_ground|meadow)$"]({box});
way["railway"]({box});way["power"]({box});way["barrier"]({box}););out tags geom;"""


def surroundings(west: float, south: float, east: float, north: float) -> tuple[list[dict[str, Any]], int]:
    """OpenStreetMap features in a box, and how many had to be left out because their outline is broken."""
    box = ",".join(f"{n:.3f}" for n in (south, west, north, east))
    data = _json(
        "OpenStreetMap",
        _fetch("OpenStreetMap", "POST", settings.overpass_url, data={"data": QUERY.format(box=box)}),
    )
    if "elements" not in data or data.get("remark"):  # Overpass reports its own timeouts in a "remark"
        raise SourceUnavailable("OpenStreetMap couldn't finish this request. Choose a smaller area.")
    if len(data["elements"]) > MAX_FEATURES:
        raise SourceUnavailable("OpenStreetMap has too much detail here. Choose a smaller area.")
    found, skipped = [], 0
    for element in data["elements"]:
        tags = element.get("tags", {})
        if (kind := _kind(tags)) is None:
            continue
        shapes = _shapes(element, kind)
        skipped += not shapes
        height, height_source = _height(tags) if kind in ("building", "tree") else (None, None)
        for number, shape in enumerate(shapes):
            found.append(
                {
                    "external_id": f"{element['type']}/{element['id']}" + (f"/{number}" if number else ""),
                    "kind": kind,
                    "name": (tags.get("name") or "")[:160],
                    "geometry": shape,
                    "height_m": height,
                    "height_source": height_source,
                    "width_m": _metres(tags.get("width")),
                    "properties": {k: tags[k][:200] for k in KEPT_TAGS if k in tags},
                    "data_date": data.get("osm3s", {}).get("timestamp_osm_base"),
                }
            )
    return found, skipped


def elevations(points: list[list[float]]) -> list[float]:
    """Ground height above sea level at each point, in metres."""
    zoom = 14
    tiles: dict[tuple[int, int], Image.Image] = {}
    heights = []
    for longitude, latitude in points:
        across = (longitude + 180) / 360 * 2**zoom
        down = (1 - math.asinh(math.tan(math.radians(latitude))) / math.pi) / 2 * 2**zoom
        tile = int(across), int(down)
        if tile not in tiles:
            url = f"{settings.terrain_url}/{zoom}/{tile[0]}/{tile[1]}.png"
            try:
                image = Image.open(io.BytesIO(_fetch("The elevation service", "GET", url)), formats=["PNG"])
                if image.size != (256, 256):
                    raise ValueError("unexpected tile size")
                tiles[tile] = image.convert("RGB")
            except (OSError, ValueError) as error:
                raise SourceUnavailable("The elevation service sent a tile we can't read.") from error
        # ponytail: nearest pixel, about 9 m wide in Patna. The source is 30 m, so blending adds no accuracy.
        pixel = tiles[tile].getpixel((int(across % 1 * 256), int(down % 1 * 256)))
        red, green, blue = pixel  # type: ignore[misc]
        heights.append(round(red * 256 + green + blue / 256 - 32768, 1))
    return heights


def power_hours(latitude: float, longitude: float, start: date, end: date) -> dict[str, Any]:
    """Hourly weather from NASA POWER for some days, in UTC. Its newest days are missing or marked -999."""
    asked = {
        "start": f"{start:%Y%m%d}", "end": f"{end:%Y%m%d}", "latitude": latitude, "longitude": longitude,
        "community": "RE", "parameters": "T2M,RH2M,ALLSKY_SFC_SW_DWN", "format": "json",
        "time-standard": "utc",
    }  # fmt: skip
    return _json("NASA POWER", _fetch("NASA POWER", "GET", settings.nasa_power_url, params=asked))


def power_year(latitude: float, longitude: float, year: int) -> dict[str, Any]:
    """Hourly weather from NASA POWER, in UTC, with a day either side so every clock has its whole year."""
    name = "NASA POWER"
    asked = {
        "start": f"{year - 1}1231",
        "end": f"{year + 1}0101",
        "latitude": latitude,
        "longitude": longitude,
        "community": "RE",
        "parameters": ",".join(POWER),
        "format": "json",
        "time-standard": "utc",
    }
    return _json(name, _fetch(name, "GET", settings.nasa_power_url, params=asked))
