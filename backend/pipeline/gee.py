"""REAL MODE: Google Earth Engine exports straight onto the 100 m grid (no Google Drive step).

Needs your own Earth Engine access: a Cloud project registered for (noncommercial) Earth Engine use, set as
EE_PROJECT, and a one-time `earthengine authenticate`. Nothing here runs in sample mode.

Every request uses ee.data.computePixels with an explicit grid (EPSG:32645, 100 m affine, exact dimensions),
so all layers share one extent. Fine layers are aggregated with reduceResolution(mean) = area-weighted mean.
Limits: 48 MB uncompressed per request, 32k px per side; the Patna stack is ~3 MB as float32.
"""
from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio

from core.grid import Grid
from core.io import write_layer
from core.log import kv, log

LANDSAT = ["LANDSAT/LC08/C02/T1_L2", "LANDSAT/LC09/C02/T1_L2"]
QA_CLOUD_BITS = 0b11111   # bit0 fill, bit1 dilated cloud, bit2 cirrus, bit3 cloud, bit4 cloud shadow
WORLDCOVER_GROUPS = {     # model surface -> WorldCover v200 class codes (roof/paved split uses buildings)
    "built": [50], "tree": [10], "lowveg": [20, 30, 40, 90, 95, 100], "bare": [60, 70], "water": [80],
}


# ----------------------------------------------------------------------------- pure helpers (unit-tested)

def qa_clear(qa_pixel: np.ndarray) -> np.ndarray:
    """True where none of fill / dilated cloud / cirrus / cloud / cloud shadow bits are set."""
    return (np.asarray(qa_pixel).astype(np.int64) & QA_CLOUD_BITS) == 0


def st_scale_offset(props: dict) -> tuple[float, float]:
    """Read the ST_B10 scale/offset from the image metadata (TRD: never hard-code them)."""
    return float(props["TEMPERATURE_MULT_BAND_ST_B10"]), float(props["TEMPERATURE_ADD_BAND_ST_B10"])


def sr_scale_offset(props: dict, band: int) -> tuple[float, float]:
    return float(props[f"REFLECTANCE_MULT_BAND_{band}"]), float(props[f"REFLECTANCE_ADD_BAND_{band}"])


def liang_albedo(b2, b4, b5, b6, b7):
    """Liang (2001) shortwave broadband albedo from Landsat OLI reflectances."""
    return 0.356 * b2 + 0.130 * b4 + 0.373 * b5 + 0.085 * b6 + 0.072 * b7 - 0.0018


def grid_spec(grid: Grid) -> dict:
    return {"dimensions": {"width": grid.nx, "height": grid.ny},
            "affineTransform": {"scaleX": grid.cell, "shearX": 0, "translateX": grid.x0,
                                "shearY": 0, "scaleY": -grid.cell, "translateY": grid.y_top},
            "crsCode": grid.crs}


def split_built(built: np.ndarray, roof: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """roof = building footprint fraction (capped by built-up + roofs outside WorldCover built), paved = rest."""
    roof = np.clip(roof, 0, 1)
    return roof, np.clip(built - roof, 0, 1)


def rescale_to_total(pop: np.ndarray, source_total: float) -> tuple[np.ndarray, float]:
    """Make the 100 m population sum match the source AOI total (FR-04: within 5%). Returns (pop, % change)."""
    s = float(np.nansum(pop))
    if s <= 0 or source_total <= 0:
        return pop, 0.0
    return pop * (source_total / s), 100.0 * (source_total / s - 1)


# ----------------------------------------------------------------------------- Earth Engine (needs credentials)

class EE:
    """Thin wrapper so `--dry-run` can print every request without importing or initialising ee."""

    def __init__(self, cfg: dict, grid: Grid, dry_run: bool = False):
        self.cfg, self.grid, self.dry = cfg, grid, dry_run
        self.planned: list[str] = []
        if not dry_run:
            import ee
            if not cfg.get("ee_project"):
                raise SystemExit("EE_PROJECT is not set. Put your Earth Engine Cloud project ID in .env (see README).")
            try:
                ee.Initialize(project=cfg["ee_project"])
            except Exception as e:  # noqa: BLE001
                raise SystemExit(f"Earth Engine init failed ({e}). Run `earthengine authenticate` once, then retry.") from e
            self.ee = ee
            lon0, lat0, lon1, lat1 = cfg["aoi"]["bbox"]
            self.aoi = ee.Geometry.Rectangle([lon0, lat0, lon1, lat1])

    def plan(self, what: str) -> None:
        self.planned.append(what)
        log.info(kv(stage="gee", planned=what.replace(" ", "_")))

    def fetch(self, image, bands: list[str], path: Path, meta: dict) -> Path:
        """computePixels on the exact grid -> COG + sidecar."""
        if self.dry:
            self.plan(f"computePixels {path.name} bands={bands}")
            return path
        raw = self.ee.data.computePixels({"expression": image.select(bands).toFloat(), "fileFormat": "GEO_TIFF",
                                          "bandIds": bands, "grid": grid_spec(self.grid)})
        with rasterio.open(io.BytesIO(raw)) as src:
            arr = src.read().astype(np.float32)
        return write_layer(path, self.grid, arr, {**meta, "data_source": "real"}, bands)

    # -- layers ---------------------------------------------------------------------------------------------

    def _mean100(self, img):
        ee = self.ee
        return img.reduceResolution(ee.Reducer.mean(), maxPixels=1024).reproject(
            crs=self.grid.crs, crsTransform=[self.grid.cell, 0, self.grid.x0, 0, -self.grid.cell, self.grid.y_top])

    def landsat_dates(self) -> list[dict]:
        """Candidate scene dates: L2SP, pre-monsoon months, valid AOI fraction >= min_valid_fraction."""
        c = self.cfg
        if self.dry:
            self.plan("Landsat 8/9 C2 L2 scene search (L2SP, months 3-6, valid AOI >= 70%)")
            return []
        ee = self.ee
        years, months = c["dates"]["calibration_years"], c["dates"]["calibration_months"]
        col = (ee.ImageCollection(LANDSAT[0]).merge(ee.ImageCollection(LANDSAT[1])).filterBounds(self.aoi)
               .filter(ee.Filter.calendarRange(min(years), max(years), "year"))
               .filter(ee.Filter.calendarRange(min(months), max(months), "month"))
               .filter(ee.Filter.eq("PROCESSING_LEVEL", "L2SP"))
               .filter(ee.Filter.lt("CLOUD_COVER", c["gee"]["max_cloud_cover"])))

        def valid_frac(img):
            ok = img.select("QA_PIXEL").bitwiseAnd(QA_CLOUD_BITS).eq(0).And(img.select("QA_RADSAT").eq(0))
            f = ok.reduceRegion(ee.Reducer.mean(), self.aoi, 100, maxPixels=1e8).get("QA_PIXEL")
            return ee.Feature(None, {"date": img.date().format("YYYY-MM-dd"), "t": img.get("system:time_start"),
                                     "valid": f, "cloud": img.get("CLOUD_COVER")})

        rows = ee.FeatureCollection(col.map(valid_frac)).getInfo()["features"]
        best: dict[str, dict] = {}
        for r in rows:          # one entry per date; rows 042/043 are mosaicked later
            p = r["properties"]
            if p.get("valid") is None:
                continue
            if p["date"] not in best or p["valid"] > best[p["date"]]["valid"]:
                best[p["date"]] = p
        ok = [p for p in best.values() if p["valid"] >= c["gee"]["min_valid_fraction"]]
        ok.sort(key=lambda p: -p["valid"])
        ok = sorted(ok[: c["dates"]["max_scenes"]], key=lambda p: p["date"])
        return [{"date": p["date"], "time_utc": dt.datetime.fromtimestamp(p["t"] / 1000, dt.timezone.utc)
                 .strftime("%Y-%m-%dT%H:%M:%SZ"), "valid_fraction": round(p["valid"], 3), "cloud_cover": p["cloud"]}
                for p in ok]

    def landsat_scene(self, date: str, path: Path) -> Path:
        """Same-date mosaic (rows 042/043): lst_c, valid, ndvi, ndwi, albedo. Scale/offset from metadata."""
        if self.dry:
            return self.fetch(None, ["lst_c", "valid", "ndvi", "ndwi", "albedo"], path, {})
        ee = self.ee
        d0 = ee.Date(date)
        col = (ee.ImageCollection(LANDSAT[0]).merge(ee.ImageCollection(LANDSAT[1])).filterBounds(self.aoi)
               .filterDate(d0, d0.advance(1, "day")).filter(ee.Filter.eq("PROCESSING_LEVEL", "L2SP")))
        first = ee.Image(col.first())
        props = first.toDictionary().getInfo()
        st_mult, st_add = st_scale_offset(props)

        def prep(img):
            ok = (img.select("QA_PIXEL").bitwiseAnd(QA_CLOUD_BITS).eq(0).And(img.select("QA_RADSAT").eq(0))
                  .And(img.select("ST_QA").multiply(0.01).lt(3.0)))
            lst = img.select("ST_B10").multiply(st_mult).add(st_add - 273.15).rename("lst_c")
            sr = {}
            for b in (2, 3, 4, 5, 6, 7):
                m, a = sr_scale_offset(props, b)
                sr[b] = img.select(f"SR_B{b}").multiply(m).add(a)
            ndvi = sr[5].subtract(sr[4]).divide(sr[5].add(sr[4])).rename("ndvi")
            ndwi = sr[3].subtract(sr[5]).divide(sr[3].add(sr[5])).rename("ndwi")
            alb = liang_albedo(sr[2], sr[4], sr[5], sr[6], sr[7]).rename("albedo")
            return ee.Image.cat([lst, ndvi, ndwi, alb]).updateMask(ok).addBands(ok.rename("valid").toFloat())

        # reduceResolution weights by the per-band mask, so lst/ndvi/... are means of clear pixels only and
        # 'valid' (unmasked 0/1) becomes the clear fraction of each 100 m cell; cells < 0.5 are dropped locally.
        img = self._mean100(col.map(prep).mosaic())
        meta = {"source": "Landsat 8/9 C2 L2", "ids": LANDSAT, "date": date, "st_scale": st_mult, "st_offset": st_add,
                "mask": "QA_PIXEL bits 0-4 clear, QA_RADSAT==0, ST_QA<3K; mosaic of same-date rows"}
        return self.fetch(img, ["lst_c", "valid", "ndvi", "ndwi", "albedo"], path, meta)

    def worldcover(self, path: Path) -> Path:
        bands = list(WORLDCOVER_GROUPS)
        if self.dry:
            return self.fetch(None, bands, path, {})
        ee = self.ee
        wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
        img = ee.Image.cat([self._mean100(wc.remap(codes, [1] * len(codes), 0).rename(name).toFloat())
                            for name, codes in WORLDCOVER_GROUPS.items()])
        return self.fetch(img, bands, path, {"source": "ESA WorldCover v200", "ids": ["ESA/WorldCover/v200"], "date": "2021"})

    def buildings(self, path: Path) -> Path:
        bands = ["roof", "height"]
        if self.dry:
            return self.fetch(None, bands, path, {})
        ee = self.ee
        year = self.cfg["gee"]["buildings_year"]
        col = ee.ImageCollection("GOOGLE/Research/open-buildings-temporal/v1").filterBounds(self.aoi)
        t = ee.Date.fromYMD(year, 6, 30).advance(7, "hour").millis()
        mos = col.filter(ee.Filter.eq("system:time_start", t)).mosaic()
        presence = mos.select("building_presence").gt(0.5).toFloat()
        height = mos.select("building_height").updateMask(presence)
        # two-stage reduction: 0.5 m -> 4 m -> 100 m (one 100 m cell holds 40 000 px)
        stage1 = {"crs": self.grid.crs, "scale": 4}
        p4 = presence.reduceResolution(ee.Reducer.mean(), maxPixels=128).reproject(**stage1)
        h4 = height.reduceResolution(ee.Reducer.mean(), maxPixels=128).reproject(**stage1)
        img = ee.Image.cat([self._mean100(p4).rename("roof"), self._mean100(h4).rename("height")])
        return self.fetch(img, bands, path, {"source": "Google Open Buildings 2.5D Temporal", "year": year,
                                             "ids": ["GOOGLE/Research/open-buildings-temporal/v1"],
                                             "note": "roof = mean(building_presence>0.5); height = presence-masked mean"})

    def sentinel2(self, path: Path) -> Path:
        bands = ["ndvi", "ndwi", "albedo"]
        if self.dry:
            return self.fetch(None, bands, path, {})
        ee = self.ee
        start, end = self.cfg["gee"]["s2_composite"]
        cs = ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED")
        s2 = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(self.aoi).filterDate(start, end)
              .linkCollection(cs, ["cs_cdf"]).map(lambda i: i.updateMask(i.select("cs_cdf").gte(0.6)).divide(10000)))
        m = s2.median()
        ndvi = m.normalizedDifference(["B8", "B4"]).rename("ndvi")
        ndwi = m.normalizedDifference(["B3", "B8"]).rename("ndwi")
        alb = liang_albedo(m.select("B2"), m.select("B4"), m.select("B8"), m.select("B11"), m.select("B12")).rename("albedo")
        img = self._mean100(ee.Image.cat([ndvi, ndwi, alb]))
        return self.fetch(img, bands, path, {"source": "Sentinel-2 SR harmonized median, Cloud Score+ cs_cdf>=0.6",
                                             "window": [start, end]})

    def dem(self, path: Path) -> Path:
        if self.dry:
            return self.fetch(None, ["dem"], path, {})
        img = self._mean100(self.ee.Image("USGS/SRTMGL1_003").select("elevation").rename("dem"))
        return self.fetch(img, ["dem"], path, {"source": "SRTM GL1 v3", "ids": ["USGS/SRTMGL1_003"]})

    def population(self, path: Path) -> Path:
        """Total (R2025A, configured year) as a sum-preserving 100 m count; vulnerable = 2020 age/sex share x total."""
        bands = ["pop", "vuln"]
        if self.dry:
            return self.fetch(None, bands, path, {})
        ee = self.ee
        year = self.cfg["gee"]["worldpop_year"]
        tot = (ee.ImageCollection("WorldPop/GP/100m/R2025A/v1/pop").filter(ee.Filter.eq("country", "IND"))
               .filter(ee.Filter.eq("year", year)).mosaic().select("population"))
        ages = ee.ImageCollection("WorldPop/GP/100m/pop_age_sex").filter(ee.Filter.eq("country", "IND")).mosaic()
        young = ["M_0", "M_1", "F_0", "F_1"]
        old = [f"{s}_{a}" for s in "MF" for a in (65, 70, 75, 80)]
        share = ages.select(young + old).reduce(ee.Reducer.sum()).divide(ages.select("population").max(1))
        area = ee.Image.pixelArea()
        dens = tot.divide(area)                               # people per m2 -> area-weighted mean -> x 1e4 m2
        pop100 = self._mean100(dens).multiply(self.grid.cell ** 2).rename("pop")
        vuln100 = self._mean100(dens.multiply(share)).multiply(self.grid.cell ** 2).rename("vuln")
        source_total = tot.reduceRegion(ee.Reducer.sum(), self.aoi, tot.projection().nominalScale(), maxPixels=1e9)
        p = self.fetch(ee.Image.cat([pop100, vuln100]), bands, path,
                       {"source": "WorldPop R2025A + 2020 age/sex", "year": year,
                        "source_total": source_total.getInfo().get("population")})
        return p

    def era5(self, date: str, spinup_h: int, path: Path) -> Path:
        """ERA5-Land hourly table (getRegion) for local day `date` (IST) plus spin-up, AOI + 0.15 deg buffer."""
        if self.dry:
            self.plan(f"getRegion ERA5-Land {date} (-{spinup_h}h spin-up)")
            return path
        ee = self.ee
        d0 = dt.datetime.fromisoformat(date) - dt.timedelta(hours=5, minutes=30)
        start, end = d0 - dt.timedelta(hours=spinup_h + 6), d0 + dt.timedelta(hours=31)
        bands = {"temperature_2m": "t2m_k", "dewpoint_temperature_2m": "d2m_k", "u_component_of_wind_10m": "u10",
                 "v_component_of_wind_10m": "v10", "surface_pressure": "sp_pa",
                 "surface_solar_radiation_downwards_hourly": "sw_j", "surface_thermal_radiation_downwards_hourly": "lw_j",
                 "soil_temperature_level_3": "tsoil3_k"}
        lon0, lat0, lon1, lat1 = self.cfg["aoi"]["bbox"]
        region = ee.Geometry.Rectangle([lon0 - 0.15, lat0 - 0.15, lon1 + 0.15, lat1 + 0.15])
        col = ee.ImageCollection("ECMWF/ERA5_LAND/HOURLY").filterDate(start.isoformat(), end.isoformat()).select(list(bands))
        rows = col.getRegion(region, 11132).getInfo()
        df = pd.DataFrame(rows[1:], columns=rows[0]).rename(columns=bands).dropna()
        df["time"] = pd.to_datetime(df["time"], unit="ms", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        df["sw_wm2"] = df.pop("sw_j") / 3600.0      # J m-2 over (t-1h, t] -> mean W m-2
        df["lw_wm2"] = df.pop("lw_j") / 3600.0
        df = df.rename(columns={"longitude": "lon", "latitude": "lat"}).drop(columns=["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
        return path
