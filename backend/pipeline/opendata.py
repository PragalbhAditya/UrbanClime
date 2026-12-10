"""REAL MODE without credentials: the same kinds of data from public, no-login mirrors.

  Landsat 8/9 C2 L2 (ST_B10 + SR + QA)  Microsoft Planetary Computer STAC (anonymous SAS tokens)
  ESA WorldCover v200 (2021)            Planetary Computer
  Copernicus DEM GLO-30                 Planetary Computer
  Building footprints                   Microsoft Global ML Building Footprints (public tiles; no heights for India)
  Population + under-5 + 60+            Meta High Resolution Settlement Layer (HRSL) COGs on public AWS S3
  Weather                               ERA5-Land (T2m, dewpoint, soil T) + ERA5 (shortwave, wind, pressure) via the
                                        Open-Meteo archive API; downward longwave from NASA POWER (hourly)
  Airport validation                    Patna airport (VEPT) METAR via Iowa Environmental Mesonet

Every request is a public URL keyed only by the area's coordinates and dates; no personal data is sent. Results
are cached under data/cache/real/<key>/ and reused offline. Check each provider's terms before redistributing.
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import math
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.warp import reproject
from rasterio.windows import from_bounds
from shapely.geometry import Polygon, box, shape

from core.grid import Grid
from core.io import read_layer, write_json, write_layer
from core.log import kv, log, stage
from pipeline.gee import QA_CLOUD_BITS, liang_albedo, rescale_to_total

PC = "https://planetarycomputer.microsoft.com/api"
HRSL = "https://dataforgood-fb-data.s3.amazonaws.com/hrsl-cogs/{layer}/{layer}-latest.vrt"
MS_LINKS = "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
OPEN_METEO = "https://archive-api.open-meteo.com/v1/archive"
POWER = "https://power.larc.nasa.gov/api/temporal/hourly/point"
UA = {"User-Agent": "UrbanClime/0.1 (open-source urban heat model)"}
GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF,.vrt",
                GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="2", VSI_CACHE="TRUE")
WC_GROUPS = {"built": [50], "tree": [10], "lowveg": [20, 30, 40, 90, 95, 100], "bare": [60, 70], "water": [80]}


# ------------------------------------------------------------------------------------------------ http helpers

def http(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 180, tries: int = 4) -> bytes:
    for k in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (fixed https hosts)
                return r.read()
        except Exception as e:  # noqa: BLE001
            if k == tries - 1:
                raise RuntimeError(f"download failed after {tries} tries: {url[:120]} ({e})") from e
            time.sleep(2 * (k + 1))
    raise AssertionError


def http_json(url: str, body: dict | None = None, **kw):
    data = json.dumps(body).encode() if body is not None else None
    hdr = {"content-type": "application/json"} if body is not None else None
    return json.loads(http(url, data, hdr, **kw))


class Signer:
    """Planetary Computer anonymous SAS tokens, one per collection, refreshed before expiry."""

    def __init__(self):
        self.tokens: dict[str, tuple[str, float]] = {}

    def sign(self, href: str, collection: str) -> str:
        tok, exp = self.tokens.get(collection, ("", 0.0))
        if time.time() > exp - 300:
            d = http_json(f"{PC}/sas/v1/token/{collection}")
            exp = dt.datetime.fromisoformat(d["msft:expiry"].replace("Z", "+00:00")).timestamp()
            tok = d["token"]
            self.tokens[collection] = (tok, exp)
        return f"{href}?{tok}"


def pc_search(collections: list[str], bbox, datetime: str | None = None, query: dict | None = None) -> list[dict]:
    body = {"collections": collections, "bbox": list(bbox), "limit": 250}
    if datetime:
        body["datetime"] = datetime
    if query:
        body["query"] = query
    out, url = [], f"{PC}/stac/v1/search"
    while url:
        page = http_json(url, body)
        out += page.get("features", [])
        nxt = next((ln for ln in page.get("links", []) if ln.get("rel") == "next"), None)
        url, body = (nxt["href"], nxt.get("body", body)) if nxt else (None, None)
    return out


# ------------------------------------------------------------------------------------------------ raster helpers

def fine_grid(grid: Grid, factor: int) -> Grid:
    return Grid(grid.crs, grid.x0, grid.y_top, grid.cell / factor, grid.ny * factor, grid.nx * factor)


def block_mean(a: np.ndarray, factor: int) -> np.ndarray:
    ny, nx = a.shape[0] // factor, a.shape[1] // factor
    return a[: ny * factor, : nx * factor].reshape(ny, factor, nx, factor).mean(axis=(1, 3))


def read_window(url: str, grid: Grid, margin_m: float = 300.0):
    """Read the window of a remote raster covering `grid`. Returns (dn, window transform, crs, nodata)."""
    with rasterio.Env(**GDAL_ENV), rasterio.open(url) as src:
        if src.crs is None:
            raise ValueError(f"{url}: the file declares no CRS; refusing to guess its georeferencing")
        xs = [grid.x0 - margin_m, grid.x0 + grid.nx * grid.cell + margin_m]
        ys = [grid.y_top - grid.ny * grid.cell - margin_m, grid.y_top + margin_m]
        t = Transformer.from_crs(grid.crs, src.crs, always_xy=True)
        cx, cy = t.transform([xs[0], xs[1], xs[1], xs[0]], [ys[0], ys[0], ys[1], ys[1]])
        win = from_bounds(min(cx), min(cy), max(cx), max(cy), src.transform).round_offsets().round_lengths()
        m = src.read(1, window=win, boundless=True, masked=True)    # mask = nodata OR outside the file
        nodata = src.nodata if src.nodata is not None else (-9999 if np.issubdtype(m.dtype, np.signedinteger)
                                                          or np.issubdtype(m.dtype, np.floating) else 0)
        dn = np.ma.filled(m, nodata)
        if src.nodata is None and np.ma.is_masked(m):
            dn = np.where(np.ma.getmaskarray(m), np.nan, dn.astype(np.float64)) if not np.issubdtype(m.dtype, np.integer) \
                else dn
        return dn, src.window_transform(win), src.crs, (nodata if src.nodata is not None or np.ma.is_masked(m) else None)


def to_grid(arr: np.ndarray, transform, crs, grid: Grid, resampling=Resampling.average) -> np.ndarray:
    """Reproject a float array (NaN = ignore) onto the grid. 'average' = area-weighted mean of valid pixels."""
    if crs is None:
        raise ValueError("source raster has no CRS; refusing to guess its georeferencing")
    out = np.full(grid.shape, np.nan, np.float32)
    reproject(arr.astype(np.float32), out, src_transform=transform, src_crs=crs, dst_transform=grid.transform,
              dst_crs=grid.crs, resampling=resampling, src_nodata=np.nan, dst_nodata=np.nan)
    return out


def read_to_grid(url: str, grid: Grid, resampling=Resampling.average, scale: float = 1.0, offset: float = 0.0,
                 valid=None) -> np.ndarray:
    dn, wt, crs, nodata = read_window(url, grid)
    ok = np.ones(dn.shape, bool) if nodata is None else (dn != nodata)
    if np.issubdtype(dn.dtype, np.floating):
        ok &= np.isfinite(dn)
    if valid is not None:
        ok &= valid(dn)
    return to_grid(np.where(ok, dn.astype(np.float64) * scale + offset, np.nan), wt, crs, grid, resampling)


# ------------------------------------------------------------------------------------------------ Landsat

def _band(item: dict, key: str):
    a = item["assets"][key]
    rb = (a.get("raster:bands") or [{}])[0]
    return a["href"], float(rb.get("scale") or 1.0), float(rb.get("offset") or 0.0)   # from metadata, not hard-coded


def landsat_candidates(cfg: dict, aoi: Polygon) -> list[dict]:
    c = cfg
    years, months = c["dates"]["calibration_years"], c["dates"]["calibration_months"]
    items = pc_search(["landsat-c2-l2"], c["aoi"]["bbox"], f"{min(years)}-01-01/{max(years)}-12-31",
                      {"platform": {"in": ["landsat-8", "landsat-9"]}, "eo:cloud_cover": {"lt": c["gee"]["max_cloud_cover"]}})
    out = []
    for it in items:
        t = dt.datetime.fromisoformat(it["properties"]["datetime"].replace("Z", "+00:00"))
        if t.month not in months or "L2SP" not in it["id"]:
            continue
        if not shape(it["geometry"]).contains(aoi):                  # scene must cover the whole area
            continue
        out.append(it)
    return sorted(out, key=lambda i: i["properties"]["datetime"])


def _clear(qa: np.ndarray) -> np.ndarray:
    return ((qa.astype(np.int64) & QA_CLOUD_BITS) == 0) & (qa != 1)


def landsat_scene(item: dict, grid: Grid, signer: Signer) -> dict:
    """lst_c, valid, ndvi, ndwi, albedo on the grid. All bands share the 30 m scene grid, so cloud, shadow and
    ST-uncertainty masks are applied at native resolution BEFORE averaging to 100 m."""
    url = lambda k: signer.sign(_band(item, k)[0], "landsat-c2-l2")  # noqa: E731
    qa, wt, crs, _ = read_window(url("qa_pixel"), grid)
    st_dn, wt2, _, st_nd = read_window(url("lwir11"), grid)
    assert st_dn.shape == qa.shape and wt2 == wt, "Landsat bands must share one grid"
    stqa_dn, _, _, stqa_nd = read_window(url("qa"), grid)
    _, s, o = _band(item, "lwir11")
    _, qs, _ = _band(item, "qa")
    good = _clear(qa) & (st_dn != st_nd) & (stqa_dn != stqa_nd) & (stqa_dn * qs < 3.0)
    frac = np.nan_to_num(to_grid(np.where(qa != 1, good.astype(np.float32), np.nan), wt, crs, grid))
    lst = to_grid(np.where(good, st_dn * s + o - 273.15, np.nan), wt, crs, grid)
    refl, native = {}, {}
    for k in ("blue", "green", "red", "nir08", "swir16", "swir22"):
        dn, _, _, nd = read_window(url(k), grid)
        _, s2, o2 = _band(item, k)
        native[k] = np.where(good & (dn != nd), dn * s2 + o2, np.nan)
        refl[k] = to_grid(native[k], wt, crs, grid)
    # Water actually present on this date: MNDWI = (green - SWIR1) / (green + SWIR1) > 0 at 30 m (Xu 2006).
    # In the pre-monsoon the Ganga shrinks; much of its mapped "permanent water" is exposed sand.
    with np.errstate(invalid="ignore", divide="ignore"):
        mndwi = (native["green"] - native["swir16"]) / (native["green"] + native["swir16"])
    water_frac = to_grid(np.where(np.isfinite(mndwi), (mndwi > 0).astype(np.float32), np.nan), wt, crs, grid)
    ok = (frac >= 0.5) & np.isfinite(lst)
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (refl["nir08"] - refl["red"]) / (refl["nir08"] + refl["red"])
        ndwi = (refl["green"] - refl["nir08"]) / (refl["green"] + refl["nir08"])
        ndmi = (refl["nir08"] - refl["swir16"]) / (refl["nir08"] + refl["swir16"])      # Gao (1996) moisture
    alb = liang_albedo(refl["blue"], refl["red"], refl["nir08"], refl["swir16"], refl["swir22"])
    return {"lst_c": np.where(ok, lst, np.nan), "valid": ok.astype(np.float32), "ndvi": ndvi, "ndwi": ndwi,
            "albedo": alb, "ndmi": ndmi, "water_frac": water_frac, "valid_fraction": float(ok.mean()), "scale_offset": {"st_scale": s, "st_offset": o}}


def screen_valid_fraction(item: dict, grid: Grid, signer: Signer, max_unc_k: float = 3.0) -> float:
    """Share of cells that are >= 50 % usable: clear in QA_PIXEL and ST uncertainty (ST_QA) below `max_unc_k`.
    Hazy, humid scenes often fail the uncertainty test even when cloud-free; they are rejected, not used."""
    qa, wt, crs, _ = read_window(signer.sign(_band(item, "qa_pixel")[0], "landsat-c2-l2"), grid)
    q, _, _, qnd = read_window(signer.sign(_band(item, "qa")[0], "landsat-c2-l2"), grid)
    _, qs, _ = _band(item, "qa")
    good = _clear(qa) & (q != qnd) & (q * qs < max_unc_k)
    frac = to_grid(np.where(qa != 1, good.astype(np.float32), np.nan), wt, crs, grid)
    return float((np.nan_to_num(frac) >= 0.5).mean())


# ------------------------------------------------------------------------------------------------ static layers

def worldcover_fractions(grid: Grid, signer: Signer) -> np.ndarray:
    items = [i for i in pc_search(["esa-worldcover"], grid.bounds_lonlat()) if "2021_v200" in i["id"]]
    fine = fine_grid(grid, 10)
    codes = np.zeros(fine.shape, np.float32)
    for it in items:                                                 # nearest onto a 10 m grid nested in the cells
        part = read_to_grid(signer.sign(it["assets"]["map"]["href"], "esa-worldcover"), fine, Resampling.nearest,
                            valid=lambda dn: dn > 0)
        codes = np.where(np.isfinite(part) & (codes == 0), part, codes)
    return np.stack([block_mean(np.isin(codes, v).astype(np.float32), 10) for v in WC_GROUPS.values()])


def dem(grid: Grid, signer: Signer) -> np.ndarray:
    out = np.full(grid.shape, np.nan, np.float32)
    for it in pc_search(["cop-dem-glo-30"], grid.bounds_lonlat()):
        part = read_to_grid(signer.sign(it["assets"]["data"]["href"], "cop-dem-glo-30"), grid)
        out = np.where(np.isfinite(part), part, out)
    return out


def _quadkeys(lon0, lat0, lon1, lat1, z=9) -> set[str]:
    def qk(lat, lon):
        s = math.sin(math.radians(lat))
        x, y = (lon + 180) / 360, 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)
        tx, ty = int(x * 2 ** z), int(y * 2 ** z)
        return "".join(str((tx >> (z - 1 - i) & 1) + 2 * (ty >> (z - 1 - i) & 1)) for i in range(z))
    return {qk(la, lo) for la in (lat0, lat1) for lo in (lon0, lon1)}


def building_fraction(grid: Grid, raw_dir: Path) -> tuple[np.ndarray, int]:
    """Roof (footprint) fraction per cell from Microsoft Global ML Building Footprints."""
    lon0, lat0, lon1, lat1 = grid.bounds_lonlat()
    links = pd.read_csv(io.BytesIO(http(MS_LINKS)), dtype=str)
    rows = links[links.QuadKey.isin(_quadkeys(lon0, lat0, lon1, lat1))]
    to_utm = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True)
    first = re.compile(r'"coordinates":\s*\[\[\[\s*([-\d.]+),\s*([-\d.]+)')
    polys = []
    for _, r in rows.iterrows():
        p = raw_dir / f"buildings_{r.QuadKey}.csv.gz"
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(http(r.Url, timeout=900))
        with gzip.open(p, "rt") as fh:
            for line in fh:
                m = first.search(line)
                if not m or not (lon0 <= float(m.group(1)) <= lon1 and lat0 <= float(m.group(2)) <= lat1):
                    continue
                ring = np.array(json.loads(line)["geometry"]["coordinates"][0])
                x, y = to_utm.transform(ring[:, 0], ring[:, 1])
                polys.append(Polygon(zip(x, y)))
    fine = fine_grid(grid, 10)
    mask = rasterize(((pg, 1) for pg in polys), out_shape=fine.shape, transform=fine.transform, fill=0, dtype="uint8") \
        if polys else np.zeros(fine.shape, np.uint8)
    return block_mean(mask.astype(np.float32), 10), len(polys)


GHSL_H = ("https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/"
          "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100/V1-0/tiles/"
          "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100_V1_0_R{r}_C{c}.zip")


def proxy_height(roof: np.ndarray) -> np.ndarray:
    """Fallback where GHSL has no height: denser roofs are taller, 3 m (sparse) to 15 m (roof fraction >= 0.6)."""
    return np.where(roof > 0.01, 3 + 12 * np.clip(roof / 0.6, 0, 1), 0).astype(np.float32)


def building_height(grid: Grid, roof: np.ndarray, raw_dir: Path) -> tuple[np.ndarray, float]:
    """Mean building height (m) from GHSL GHS-BUILT-H ANBH 2018 (JRC, 100 m, Mollweide 1000 km tiles), the
    density proxy where GHSL reports none. Returns (height, share of built cells that use GHSL)."""
    lon0, lat0, lon1, lat1 = grid.bounds_lonlat()
    t = Transformer.from_crs("EPSG:4326", "ESRI:54009", always_xy=True)
    xs, ys = t.transform([lon0, lon1, lon0, lon1], [lat0, lat0, lat1, lat1])
    tiles = {(int((9e6 - y) // 1e6) + 1, int((x + 18_041_000) // 1e6) + 1) for x, y in zip(xs, ys)}
    h = np.full(grid.shape, np.nan, np.float32)
    for r, c in sorted(tiles):
        p = raw_dir / f"ghsl_h_R{r}_C{c}.zip"
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(http(GHSL_H.format(r=r, c=c), timeout=900))
        part = read_to_grid(f"/vsizip/{p}/{GHSL_H.format(r=r, c=c).rsplit('/', 1)[1][:-4]}.tif", grid,
                            valid=lambda dn: dn >= 0)
        h = np.where(np.isfinite(part), part, h)
    built = roof > 0.01
    use = built & (h >= 2.0)                  # below one storey = GHSL found no measurable building
    return np.where(use, h, proxy_height(roof)).astype(np.float32), float(use.sum() / max(built.sum(), 1))


def population(grid: Grid) -> tuple[np.ndarray, np.ndarray, dict]:
    """HRSL counts -> sum-preserving 100 m counts (density -> area-weighted mean -> x cell area -> rescale)."""
    out, totals = {}, {}
    gpoly = box(grid.x0, grid.y_top - grid.ny * grid.cell, grid.x0 + grid.nx * grid.cell, grid.y_top)
    for layer in ("hrsl_general", "hrsl_children_under_five", "hrsl_elderly_60_plus"):
        url = "/vsicurl/" + HRSL.format(layer=layer)
        with rasterio.Env(**GDAL_ENV), rasterio.open(url) as src:
            lon0, lat0, lon1, lat1 = grid.bounds_lonlat()
            win = from_bounds(lon0 - 0.01, lat0 - 0.01, lon1 + 0.01, lat1 + 0.01, src.transform).round_offsets().round_lengths()
            cnt = src.read(1, window=win, boundless=True, fill_value=0).astype(np.float64)
            wt = src.window_transform(win)
            res = src.res
        cnt = np.where(np.isfinite(cnt) & (cnt > 0), cnt, 0.0)
        rows = np.arange(cnt.shape[0])
        lat_c = wt.f + (rows + 0.5) * wt.e
        px_area = (res[0] * 111320 * np.cos(np.radians(lat_c)))[:, None] * (res[1] * 110574)
        dens = (cnt / px_area).astype(np.float32)
        grid_dens = np.zeros(grid.shape, np.float32)
        reproject(dens, grid_dens, src_transform=wt, src_crs="EPSG:4326", dst_transform=grid.transform,
                  dst_crs=grid.crs, resampling=Resampling.average)
        counts = grid_dens * grid.cell ** 2
        # source total = HRSL pixels whose centres fall inside the grid footprint
        cols = np.arange(cnt.shape[1])
        lon_c = wt.c + (cols + 0.5) * wt.a
        LON, LAT = np.meshgrid(lon_c, lat_c)
        X, Y = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True).transform(LON, LAT)
        minx, miny, maxx, maxy = gpoly.bounds
        inside = (X >= minx) & (X < maxx) & (Y >= miny) & (Y < maxy)
        src_total = float(cnt[inside].sum())
        counts, change = rescale_to_total(counts, src_total)
        out[layer], totals[layer] = counts, {"source_total": round(src_total), "rescale_percent": round(change, 3)}
    vuln = out["hrsl_children_under_five"] + out["hrsl_elderly_60_plus"]
    return out["hrsl_general"], vuln, totals


# ------------------------------------------------------------------------------------------------ weather

def forcing_table(date: str, grid: Grid, spinup_h: int) -> pd.DataFrame:
    """ERA5-Land/ERA5 (Open-Meteo) on a 0.1 deg lattice + NASA POWER longwave -> the model's forcing table."""
    lon0, lat0, lon1, lat1 = grid.bounds_lonlat()
    lats = np.round(np.arange(math.floor(lat0 * 10), math.ceil(lat1 * 10) + 1) / 10, 1)
    lons = np.round(np.arange(math.floor(lon0 * 10), math.ceil(lon1 * 10) + 1) / 10, 1)
    pts = [(la, lo) for la in lats for lo in lons]
    d = dt.date.fromisoformat(date)
    start = d - dt.timedelta(days=math.ceil(spinup_h / 24) + 1)
    end = d + dt.timedelta(days=1)

    def om(model: str, variables: str) -> list[dict]:
        q = {"latitude": ",".join(str(p[0]) for p in pts), "longitude": ",".join(str(p[1]) for p in pts),
             "start_date": start.isoformat(), "end_date": end.isoformat(), "hourly": variables, "models": model,
             "timezone": "GMT", "wind_speed_unit": "ms"}
        r = http_json(f"{OPEN_METEO}?{urllib.parse.urlencode(q)}")
        return r if isinstance(r, list) else [r]

    land = om("era5_land", "temperature_2m,dew_point_2m,soil_temperature_28_to_100cm")
    era5 = om("era5", "shortwave_radiation,wind_speed_10m,wind_direction_10m,surface_pressure")
    q = {"parameters": "ALLSKY_SFC_LW_DWN", "community": "RE", "longitude": round((lon0 + lon1) / 2, 3),
         "latitude": round((lat0 + lat1) / 2, 3), "start": start.strftime("%Y%m%d"), "end": end.strftime("%Y%m%d"),
         "format": "JSON", "time-standard": "UTC"}
    pw = http_json(f"{POWER}?{urllib.parse.urlencode(q)}")["properties"]["parameter"]["ALLSKY_SFC_LW_DWN"]
    lw = pd.Series({pd.Timestamp(dt.datetime.strptime(k, "%Y%m%d%H")): v for k, v in pw.items()}).sort_index()
    lw = lw.where(lw > 0).interpolate(limit_direction="both")
    lw.index = lw.index + pd.Timedelta(hours=1)        # POWER stamps the hour START; the model uses the hour END
    frames = []
    for (la, lo), a, b in zip(pts, land, era5):
        ha, hb = a["hourly"], b["hourly"]
        t = pd.to_datetime(ha["time"])
        ws, wd = np.array(hb["wind_speed_10m"], float), np.radians(np.array(hb["wind_direction_10m"], float))
        df = pd.DataFrame({"t": t, "lon": lo, "lat": la, "t2m_k": np.array(ha["temperature_2m"], float) + 273.15,
                           "d2m_k": np.array(ha["dew_point_2m"], float) + 273.15,
                           "u10": -ws * np.sin(wd), "v10": -ws * np.cos(wd),
                           "sp_pa": np.array(hb["surface_pressure"], float) * 100.0,
                           "sw_wm2": np.array(hb["shortwave_radiation"], float),   # mean over the preceding hour
                           "lw_wm2": lw.reindex(t).interpolate(limit_direction="both").to_numpy(),
                           "tsoil3_k": np.array(ha["soil_temperature_28_to_100cm"], float) + 273.15})
        frames.append(df)
    out = pd.concat(frames).sort_values(["t", "lat", "lon"])
    num = out.columns.drop(["t", "lon", "lat"])
    out[num] = out.groupby(["lon", "lat"])[list(num)].transform(lambda s: s.interpolate(limit_direction="both"))
    if out[num].isna().any().any():
        raise RuntimeError(f"weather for {date} has gaps that cannot be filled")
    out.insert(0, "time", out.pop("t").dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return out


# ------------------------------------------------------------------------------------------------ orchestration

def build(cfg: dict, out: Path, grid: Grid, force: bool = False) -> Path:
    from core.paths import ground_dir
    from model.params import CLASSES
    from pipeline.airport import iem_url, parse
    signer = Signer()
    meta = {"data_source": "real"}
    lon0, lat0, lon1, lat1 = cfg["aoi"]["bbox"]
    aoi = box(lon0, lat0, lon1, lat1)
    raw = out.parent / "raw-tiles" if cfg.get("place") else out / "raw"   # map views share building/height tiles
    need = lambda p: force or not p.exists()  # noqa: E731

    with stage("open_static"):
        if need(out / "static/fractions.tif"):
            wc = worldcover_fractions(grid, signer)
            roof, n_bld = building_fraction(grid, raw)
            built = wc[0]
            paved = np.clip(built - roof, 0, 1)
            fr = np.stack([roof, paved, wc[1], wc[2], wc[3], wc[4]]).clip(0, None)
            fr /= np.maximum(fr.sum(0, keepdims=True), 1e-6)
            write_layer(out / "static/fractions.tif", grid, fr, {**meta, "source": "ESA WorldCover v200 (2021) via "
                        "Planetary Computer + Microsoft Global ML Building Footprints", "buildings": n_bld}, list(CLASSES))
        hp = out / "static/height.tif"
        if need(hp) or "GHS-BUILT-H" not in read_layer(hp)[1].get("source", ""):   # also upgrades old proxy caches
            height, share = building_height(grid, read_layer(out / "static/fractions.tif")[0][0], raw)
            write_layer(hp, grid, height, {**meta, "source": "GHSL GHS-BUILT-H ANBH R2023A (2018, JRC) mean building "
                        "height; footprint-density proxy (3-15 m) where GHSL has none", "ghsl_share": round(share, 3)},
                        ["height"])
            log.info(kv(stage="height", ghsl_share=round(share, 3)))
        if need(out / "static/dem.tif"):
            write_layer(out / "static/dem.tif", grid, dem(grid, signer), {**meta, "source": "Copernicus DEM GLO-30 via "
                        "Planetary Computer"}, ["dem"])
        if need(out / "static/population.tif"):
            pop, vuln, totals = population(grid)
            write_layer(out / "static/population.tif", grid, np.stack([pop, vuln]),
                        {**meta, "source": "Meta High Resolution Settlement Layer (HRSL) v1.5; vulnerable = under-5 + 60+",
                         "totals": totals}, ["pop", "vuln"])
            log.info(kv(stage="population", total=round(float(pop.sum())), vulnerable=round(float(vuln.sum()))))

    with stage("open_landsat"):
        idx_path = out / "scenes" / "screen.json"
        cands = landsat_candidates(cfg, aoi)
        screened = json.loads(idx_path.read_text()) if idx_path.exists() and not force else {}
        thr, quick = cfg["gee"]["min_valid_fraction"], cfg["dates"].get("quick")
        if quick:                              # a map view: clearest scenes first, stop once there are enough
            cands = sorted(cands, key=lambda i: i["properties"].get("eo:cloud_cover", 100))
        for it in cands:
            if quick and len({i["properties"]["datetime"][:10] for i in cands
                              if screened.get(i["id"], 0) >= thr}) >= cfg["dates"]["max_scenes"]:
                break
            if it["id"] not in screened:
                try:
                    screened[it["id"]] = screen_valid_fraction(it, grid, signer)
                except Exception as e:  # noqa: BLE001
                    log.info(kv(stage="landsat_screen", item=it["id"], error=str(e)[:80]))
                    screened[it["id"]] = 0.0
                write_json(idx_path, screened)
        ok = [it for it in cands if screened.get(it["id"], 0) >= thr]
        by_date: dict[str, dict] = {}
        for it in ok:                                                     # one scene per date (best clear share)
            d = it["properties"]["datetime"][:10]
            if d not in by_date or screened[it["id"]] > screened[by_date[d]["id"]]:
                by_date[d] = it
        best = sorted(by_date.values(), key=lambda i: -screened[i["id"]])[: cfg["dates"]["max_scenes"]]
        best = sorted(best, key=lambda i: i["properties"]["datetime"])
        log.info(kv(stage="landsat", candidates=len(cands), clear_enough=len(ok), used=len(best)))
        scenes, stack = [], []
        for it in best:
            d = it["properties"]["datetime"][:10]
            p = out / f"scenes/{d}.tif"
            if need(p) or read_layer(p)[0].shape[0] < 7:          # (re)build scenes missing newer bands
                sc = landsat_scene(it, grid, signer)
                write_layer(p, grid, np.stack([sc["lst_c"], sc["valid"], sc["ndvi"], sc["ndwi"], sc["albedo"], sc["ndmi"],
                                               sc["water_frac"]]),
                            {**meta, "source": "Landsat C2 L2 via Planetary Computer", "item": it["id"], "date": d,
                             **sc["scale_offset"], "mask": "QA_PIXEL bits 0-4 clear, ST_QA < 3 K, >= 50 % clear per cell"},
                            ["lst_c", "valid", "ndvi", "ndwi", "albedo", "ndmi", "water_frac"])
            arr, _ = read_layer(p)
            stack.append(arr)
            t = dt.datetime.fromisoformat(it["properties"]["datetime"].replace("Z", "+00:00"))
            scenes.append({"date": d, "time_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "item": it["id"],
                           "valid_fraction": round(float(np.mean(arr[1] > 0.5)), 3)})
        if stack:                                                         # pre-monsoon composite for the static layers
            s = np.stack(stack)
            for i, k in ((2, "ndvi"), (3, "ndwi"), (4, "albedo"), (5, "ndmi"), (6, "water_frac")):
                write_layer(out / f"static/{k}.tif", grid, np.nanmedian(s[:, i], axis=0),
                            {**meta, "source": f"median of {len(stack)} Landsat C2 L2 pre-monsoon scenes"}, [k])

    run_dates = sorted({s["date"] for s in scenes} | set(cfg["dates"]["run_extra"]))
    with stage("open_weather", dates=len(run_dates)):
        for d in run_dates:
            p = out / f"forcing/{d}.csv"
            if need(p):
                p.parent.mkdir(parents=True, exist_ok=True)
                forcing_table(d, grid, cfg["model"]["spinup_hours"]).to_csv(p, index=False)

    with stage("airport"):
        ap = ground_dir(cfg) / "airport.csv"
        if run_dates and not cfg.get("place") and (force or not ap.exists()):     # Patna airport only
            frames = []
            for y in sorted({d[:4] for d in run_dates}):
                ds = [d for d in run_dates if d.startswith(y)]
                start = (dt.date.fromisoformat(ds[0]) - dt.timedelta(days=1)).isoformat()
                end = (dt.date.fromisoformat(ds[-1]) + dt.timedelta(days=2)).isoformat()
                frames.append(parse(http(iem_url(cfg["airport"]["station"], start, end), timeout=600).decode()))
            df = pd.concat(frames)
            ap.parent.mkdir(parents=True, exist_ok=True)
            df.assign(timestamp=df.time_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ"))[["timestamp", "temp_c"]].to_csv(ap, index=False)
            log.info(kv(stage="airport", rows=len(df), source="IEM METAR VEPT"))

    index = {"data_source": "real", "mode": "real", "source": "open data (no credentials)", "grid": grid.to_dict(),
             "static": ["fractions", "height", "ndvi", "ndwi", "albedo", "dem", "population"],
             "days": [{"date": d, "label": "Landsat clear-sky day, real ERA5 weather"} for d in run_dates],
             "scenes": scenes, "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    write_json(out / "index.json", index)
    return out
