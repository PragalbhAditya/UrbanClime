"""What a city heat study leaves behind: tables, layers, pictures, and an account of where they came from."""

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject, transform, transform_bounds

from worker.engines import landsat, tables
from worker.engines.landsat import PIXEL_M, Grid

FINE_M = 10  # WorldCover's own size
LANDSAT, COVER, PEOPLE = (
    "Landsat Collection 2 Level-2",
    "ESA WorldCover 2021",
    "High Resolution Settlement Layer",
)
BOTH = f"{LANDSAT}, {PEOPLE}"
THERMAL = "30 m pixels; the thermal camera itself sees about 100 m"
RESIDENTS = "1 arcsecond, about 30 m"

# name: meaning, unit, source and the source's own resolution
VARIABLES = {
    "id": ("Name of the cell: column and row, like on a street map", "none", "", ""),
    "lon": ("Longitude of the middle of the cell, WGS 84", "°", "", ""),
    "lat": ("Latitude of the middle of the cell, WGS 84", "°", "", ""),
    "surface_temperature_c": (
        "Temperature of the land's surface on a typical pass of the period: relative_temperature_c plus how "
        "warm typical land was on the middle pass. Not air temperature.",
        "°C",
        LANDSAT,
        THERMAL,
    ),
    "relative_temperature_c": (
        "How much hotter or cooler the surface is than the area's typical land on the same mornings",
        "°C",
        LANDSAT,
        THERMAL,
    ),
    "looks": ("Passes of the period with a clear view", "passes", LANDSAT, "30 m"),
    "uncertainty_k": (
        "USGS's own estimate of the error of one surface temperature, median over the passes. Much of it is "
        "shared by the whole area, so differences within the area are better known.",
        "K",
        LANDSAT,
        THERMAL,
    ),
    "water_share": ("Share of the clear passes on which the pixel was water", "0 to 1", LANDSAT, "30 m"),
    "ndvi": (
        "Vegetation index (near infrared - red) / (near infrared + red), median over the passes",
        "-1 to 1",
        LANDSAT,
        "30 m",
    ),
    "ndbi": (
        "Built-up index (short-wave infrared - near infrared) / (short-wave infrared + near infrared), "
        "median over the passes. Dry bare soil also scores high.",
        "-1 to 1",
        LANDSAT,
        "30 m",
    ),
    "trees": ("Ground covered by trees or mangroves, 2021", "%", COVER, "10 m"),
    "grass": ("Ground covered by grass, shrubs, wetland plants or moss, 2021", "%", COVER, "10 m"),
    "crops": ("Ground covered by crops, 2021", "%", COVER, "10 m"),
    "built": ("Ground covered by buildings, roads and other built surfaces, 2021", "%", COVER, "10 m"),
    "bare": ("Bare ground, sparse plants, snow and ice, 2021", "%", COVER, "10 m"),
    "water": ("Permanent water, 2021", "%", COVER, "10 m"),
    "land_cover": (
        "WorldCover's class, 2021: 10 trees, 20 shrubs, 30 grass, 40 crops, 50 built, 60 bare, 70 snow and "
        "ice, 80 water, 90 wetland, 95 mangroves, 100 moss and lichen",
        "class",
        COVER,
        "10 m",
    ),
    "people": ("Modelled number of residents", "people", PEOPLE, RESIDENTS),
    "people_per_km2": ("Modelled number of residents per km² of the cell", "people/km²", PEOPLE, RESIDENTS),
    "hottest": ("Among the hottest quarter of the lived-in cells", "yes or no", BOTH, ""),
    "most_people": ("Among the quarter of the lived-in cells with the most people", "yes or no", PEOPLE, ""),
    "least_green": ("Among the quarter of the lived-in cells with the lowest ndvi", "yes or no", BOTH, ""),
    "priority": (
        "How many of hottest, most_people and least_green hold. Empty where few people live.",
        "0 to 3",
        BOTH,
        "",
    ),
}
HISTORY = {
    "earlier_relative_temperature_c": (
        "relative_temperature_c in the earlier period",
        "°C",
        LANDSAT,
        THERMAL,
    ),
    "change_c": (
        "Change of the surface temperature relative to typical land, later minus earlier period",
        "°C",
        LANDSAT,
        THERMAL,
    ),
    "change_error_c": (
        "Standard error of change_c, from how much the passes of each period differ",
        "°C",
        LANDSAT,
        THERMAL,
    ),
    "change_clear": (
        "Whether change_c is large enough to matter and stands out from the differences between passes",
        "yes or no",
        LANDSAT,
        "",
    ),
    "ndvi_change": ("Change of ndvi, later minus earlier period", "-2 to 2", LANDSAT, "30 m"),
    "ndbi_change": ("Change of ndbi, later minus earlier period", "-2 to 2", LANDSAT, "30 m"),
}
DIGITS = {
    "lon": 6, "lat": 6, "looks": 0, "ndvi": 3, "ndbi": 3, "ndvi_change": 3, "ndbi_change": 3, "people": 1,
    "people_per_km2": 0, "priority": 0, "trees": 1, "grass": 1, "crops": 1, "built": 1, "bare": 1, "water": 1,
}  # fmt: skip

ASSUMPTIONS = [
    "The values are the temperature of surfaces such as roofs, roads, fields and treetops, seen from above. "
    "They are not air temperature, mean radiant temperature or how hot it feels.",
    "Landsat passes at the same time each morning. At other hours the pattern is different, above all at "
    "night.",
    "Relative temperature is 0 °C for the area's typical land: the median of its land pixels on the same "
    "mornings. Weather that warms or cools the whole area alike cancels out.",
    "Pixels with cloud, cloud shadow, thin cirrus, snow or no data on a pass are left out of that pass.",
    "Land cover is of 2021 and right for about 77% of places worldwide. Population is modelled, not counted.",
]
LIMITS = [
    "Which places are hotter is surer than how hot they are. Over Patna the pattern agreed with NASA's MODIS "
    "satellite (r = 0.86), but on seven shared mornings MODIS, passing 10 to 80 minutes earlier, read 1 to "
    "6 °C less.",
    "Metal roofs give off little heat radiation and can look cooler than they are.",
    "The emissivity behind the temperatures comes from satellite images of 2000 to 2008, adjusted for "
    "plants. Places built up since then can be off, also in the history.",
    "Near clouds the temperatures are less certain, even where the view was clear.",
    "If most of the area warmed alike, the history does not show it, because each period is compared with "
    "its own typical land.",
    "Priorities are a first screening by surface heat, residents and vegetation. They know nothing about "
    "age, health, income, work outdoors or cooling at home.",
    "These results have not been checked against thermometers on the ground.",
]


def version(method: str) -> str:
    return f"{method} (GDAL {rasterio.__gdal_version__}, rasterio {rasterio.__version__})"


def span(years: list[int]) -> str:
    return str(years[0]) if years[0] == years[1] else f"{years[0]} to {years[1]}"


def _utc(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def account(data: dict, grid: Grid, periods: list, summary: dict, warnings: list[str], method: dict) -> dict:
    """Everything someone else needs to repeat the study or to check it."""
    zone = ZoneInfo(data["time_zone"])
    described = VARIABLES | (HISTORY if len(periods) > 1 else {})
    cells = f"{summary['cell_m']} m cells"
    return {
        "title": f"Surface heat study of {data['parameters']['name']}",
        "made": _utc(datetime.now(UTC)),
        "asked": data["parameters"],
        "time_zone": data["time_zone"],
        "satellite_path": periods[0].passes[0].scenes[0].path,
        "grid": {
            "crs": f"EPSG:{grid.epsg}",
            "bounds_m": grid.bounds,
            "pixel_m": PIXEL_M,
            "cell_m": summary["cell_m"],
            "across": grid.across,
            "down": grid.down,
        },
        "periods": [
            {
                "years": period.years,
                "months": data["parameters"]["months"],
                "typical_land_c": round(period.typical_c, 2),
                "passes": [
                    _pass(one, float(warm), zone)
                    for one, warm in zip(period.passes, period.warmth, strict=True)
                ],
                "set_aside": [
                    {"time_utc": _utc(scenes[0].taken), "scenes": [s.id for s in scenes], "reason": reason}
                    for scenes, reason in period.aside
                ],
            }
            for period in periods
        ],
        "variables": [
            {
                "name": name,
                "meaning": meaning,
                "unit": unit,
                "source": source or "The grid of this study",
                "resolution": cells + (f", from {own}" if own else ""),
            }
            for name, (meaning, unit, source, own) in described.items()
        ],
        "sources": _sources(data["sources"]),
        "method": method,
        "assumptions": ASSUMPTIONS,
        "limits": LIMITS,
        "warnings": warnings,
        "summary": summary,
    }


def _pass(one: landsat.Pass, warm: float, zone: ZoneInfo) -> dict:
    return {
        "time_utc": _utc(one.taken),
        "time_local": one.taken.astimezone(zone).isoformat(timespec="seconds"),
        "path": one.scenes[0].path,
        "clear_share": round(one.clear_share, 3),
        "typical_land_c": round(warm, 2),
        "uncertainty_k": round(one.uncertainty_k, 2),
        "scenes": [{"id": s.id, "cloud_percent": s.cloud, "files": landsat.folder(s)} for s in one.scenes],
    }


def _sources(addresses: dict[str, str]) -> list[dict]:
    today = f"{datetime.now(UTC):%-d %B %Y}"
    return [
        {
            "name": LANDSAT,
            "provider": "U.S. Geological Survey, read through Microsoft's Planetary Computer",
            "address": addresses["catalogue"],
            "licence": "No restrictions on use (USGS Landsat Data Distribution Policy)",
            "credit": "USGS/NASA Landsat Program",
            "doi": "https://doi.org/10.5066/P9OGBGM6",
            "accessed": today,
        },
        {
            "name": COVER,
            "provider": "European Space Agency",
            "address": addresses["land_cover"],
            "licence": "CC BY 4.0",
            "credit": "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) "
            "processed by ESA WorldCover consortium",
            "doi": "https://doi.org/10.5281/zenodo.7254221",
            "accessed": today,
        },
        {
            "name": PEOPLE,
            "provider": "Meta and CIESIN, Columbia University",
            "address": addresses["population"],
            "licence": "CC BY 4.0",
            "credit": "Meta and Center for International Earth Science Information Network - CIESIN - "
            "Columbia University. 2022. High Resolution Settlement Layer (HRSL). Source imagery for HRSL "
            f"© 2016 Maxar. Accessed {today}.",
            "doi": None,
            "accessed": today,
        },
    ]


def pictures(out: Path, grid: Grid, recent, cover: np.ndarray) -> tuple[dict, list[str]]:
    """The layers as pictures for a web map. Red and green hold the number, blue says whether there is one."""
    height, width = grid.shape
    there, across, down = calculate_default_transform(grid.epsg, 3857, width, height, *grid.bounds)

    def lay(values: np.ndarray, pixel_m: int) -> np.ndarray:
        laid = np.full((down, across), np.nan, np.float32)
        reproject(
            values.astype(np.float32), laid, src_transform=grid.transform(pixel_m), src_crs=grid.epsg,
            src_nodata=np.nan, dst_transform=there, dst_crs=3857, dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )  # fmt: skip
        return laid

    layers: list[dict] = []
    for name, values, pixel_m, scale in (
        ("surface_temperature_c", recent.pattern + recent.typical_c, PIXEL_M, 100),
        ("ndvi", recent.ndvi, PIXEL_M, 1000),
        ("ndbi", recent.ndbi, PIXEL_M, 1000),
        ("land_cover", np.where(cover == 0, np.nan, cover), FINE_M, 1),
    ):
        laid = lay(values, pixel_m)
        known = np.isfinite(laid)
        number = np.where(known, np.round(np.nan_to_num(laid) * scale) + 32768, 0).clip(0, 65535).astype(int)
        file = f"view_{name}.png"
        Image.fromarray(np.dstack([number >> 8, number & 255, known]).astype(np.uint8)).save(out / file)
        layers.append({"variable": name, "file": file, "scale": scale})

    colour = np.dstack([lay(band, PIXEL_M) for band in recent.colour])
    low, high = np.nanpercentile(colour, [1, 99])
    bright = ((np.nan_to_num(colour, nan=high) - low) / max(high - low, 1e-6)).clip(0, 1) ** 0.8
    picture = "view_picture.jpg"
    Image.fromarray((bright * 255).astype(np.uint8)).save(out / picture, quality=88)

    corners = rasterio.transform.array_bounds(down, across, there)
    view = {
        "bounds": transform_bounds(3857, 4326, *corners),
        "width": across,
        "height": down,
        "picture": picture,
        "layers": layers,
    }
    return view, [layer["file"] for layer in layers] + [picture]


def _plain(name: str, value) -> object:
    """A number as people and JSON can read it, or nothing where there is none."""
    if isinstance(value, np.str_):
        return str(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if not np.isfinite(value):
        return None
    digits = DIGITS.get(name, 2)
    return round(float(value), digits) if digits else round(float(value))


def write(out: Path, grid: Grid, recent, earlier, cover, cells: dict, dataset: dict) -> list[str]:
    _layers(out, grid, recent, earlier, cover, dataset)
    rows = [
        {name: _plain(name, values[r, c]) for name, values in cells.items()}
        for r in range(grid.down)
        for c in range(grid.across)
    ]
    tables.write(out / "cells.csv", list(cells), [row.values() for row in rows])
    outlines = _outlines(grid)
    features = [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": row}
        for ring, row in zip(outlines, rows, strict=True)
    ]
    collection = {"type": "FeatureCollection", "features": features}
    (out / "cells.geojson").write_text(json.dumps(collection, separators=(",", ":")))
    (out / "dataset.json").write_text(json.dumps(dataset, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "README.txt").write_text(_readme(dataset), encoding="utf-8")
    names = ["dataset.json", "cells.geojson", "cells.csv", "layers_30m.tif", "land_cover_10m.tif"]
    return [*names, "README.txt"]


def _layers(out: Path, grid: Grid, recent, earlier, cover, dataset: dict) -> None:
    layers = {
        "surface_temperature_c": recent.pattern + recent.typical_c,
        "relative_temperature_c": recent.pattern,
        "looks": recent.looks,
        "uncertainty_k": recent.uncertainty,
        "ndvi": recent.ndvi,
        "ndbi": recent.ndbi,
        "water_share": recent.water,
    }
    if earlier:
        layers["earlier_relative_temperature_c"] = earlier.pattern
    described = {v["name"]: v for v in dataset["variables"]}
    credits = {s["name"]: s["credit"] for s in dataset["sources"]}
    common = {"driver": "GTiff", "crs": grid.epsg, "compress": "deflate", "tiled": True}
    with rasterio.open(
        out / "layers_30m.tif", "w", height=grid.shape[0], width=grid.shape[1], count=len(layers),
        dtype="float32", nodata=np.nan, transform=grid.transform(), predictor=3, **common,
    ) as file:  # fmt: skip
        file.update_tags(TITLE=dataset["title"], CREDIT=credits[LANDSAT], YEARS=span(recent.years))
        for i, (name, values) in enumerate(layers.items(), 1):
            file.write(values.astype(np.float32), i)
            file.set_band_description(i, name)
            file.set_band_unit(i, described[name]["unit"])
            file.update_tags(i, MEANING=described[name]["meaning"])
    with rasterio.open(
        out / "land_cover_10m.tif", "w", height=cover.shape[0], width=cover.shape[1], count=1, dtype="uint8",
        nodata=0, transform=grid.transform(FINE_M), **common,
    ) as file:  # fmt: skip
        file.update_tags(CREDIT=credits[COVER], MEANING=described["land_cover"]["meaning"])
        file.write(cover, 1)


def _outlines(grid: Grid) -> list[list[list[float]]]:
    size = grid.cell_px * PIXEL_M
    x, y = np.meshgrid(
        grid.west + np.arange(grid.across + 1) * size, grid.north - np.arange(grid.down + 1) * size
    )
    lon, lat = (np.round(np.reshape(v, x.shape), 6) for v in transform(grid.epsg, 4326, x.ravel(), y.ravel()))
    return [
        [
            [float(lon[at]), float(lat[at])]
            for at in ((r + 1, c), (r + 1, c + 1), (r, c + 1), (r, c), (r + 1, c))
        ]
        for r in range(grid.down)
        for c in range(grid.across)
    ]


def _readme(dataset: dict) -> str:
    summary = dataset["summary"]
    lines = [
        dataset["title"],
        "",
        f"Surface temperature in the morning, about {summary['local_time']} local time, from "
        f"{summary['passes']} clear passes of Landsat 8 and 9 between {summary['first_pass']} and "
        f"{summary['last_pass']}.",
        "This is not air temperature and not how hot it feels.",
        "",
        "FILES",
        "cells.csv, cells.geojson   One row for each cell",
        "layers_30m.tif             The finer layers, for a GIS program",
        "land_cover_10m.tif         What covered the ground in 2021",
        "dataset.json               Every image used, the method, variables, sources and licences",
        "",
        "VARIABLES",
        *(f"{v['name']} ({v['unit']}): {v['meaning']}" for v in dataset["variables"]),
        "",
        "KNOW THIS BEFORE YOU USE IT",
        *(f"- {text}" for text in dataset["assumptions"] + dataset["limits"] + dataset["warnings"]),
        "",
        "SOURCES. Name them wherever you show these results.",
        *(f"- {s['credit']} ({s['licence']})" for s in dataset["sources"]),
        "",
    ]
    return "\n".join(lines)
