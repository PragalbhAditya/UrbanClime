"""Dataset catalogue: Earth Engine IDs (verified against the EE catalogue, 2026-11) and what each provides.

Used by the pipeline (exports), the cache key (versions) and the About page (resolution and date).
"""

DATASET_VERSION = "2026-11"   # bump when any ID below changes, so the cache key changes too

DATASETS = {
    "landsat": {
        "ids": ["LANDSAT/LC08/C02/T1_L2", "LANDSAT/LC09/C02/T1_L2"],
        "name": "Landsat 8/9 Collection 2 Level 2 (ST_B10, SR_B1-7, QA_PIXEL)",
        "provides": "Land surface temperature (calibration target); same-date NDVI, NDWI, albedo",
        "resolution": "100 m thermal (delivered at 30 m), 30 m optical",
        "date": "pre-monsoon (Mar-Jun) scenes, 2021-2025; overpass ~10:19 IST",
    },
    "sentinel2": {
        "ids": ["COPERNICUS/S2_SR_HARMONIZED", "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"],
        "name": "Sentinel-2 L2A harmonized + Cloud Score+",
        "provides": "Reference NDVI, NDWI, albedo proxy (median pre-monsoon composite)",
        "resolution": "10-20 m",
        "date": "configured composite window (gee.s2_composite)",
    },
    "worldcover": {
        "ids": ["ESA/WorldCover/v200"],
        "name": "ESA WorldCover v200",
        "provides": "Land-cover class fractions",
        "resolution": "10 m",
        "date": "2021",
    },
    "dem": {
        "ids": ["USGS/SRTMGL1_003"],
        "name": "SRTM GL1 v3",
        "provides": "Elevation (lapse-rate correction, ML feature)",
        "resolution": "30 m",
        "date": "2000",
    },
    "era5land": {
        "ids": ["ECMWF/ERA5_LAND/HOURLY"],
        "name": "ERA5-Land hourly",
        "provides": "Forcing: shortwave/longwave down, 2 m temperature and dewpoint, 10 m wind, pressure, soil temperature",
        "resolution": "0.1 deg (~9-11 km), hourly",
        "date": "each modelled day plus 48 h spin-up",
    },
    "buildings": {
        "ids": ["GOOGLE/Research/open-buildings-temporal/v1", "GOOGLE/Research/open-buildings/v3/polygons"],
        "name": "Google Open Buildings 2.5D Temporal (fallback: v3 polygons)",
        "provides": "Roof (building footprint) fraction and building height",
        "resolution": "4 m effective (0.5 m pixels) / vector",
        "date": "2023",
    },
    "worldpop": {
        "ids": ["WorldPop/GP/100m/R2025A/v1/pop", "WorldPop/GP/100m/pop_age_sex"],
        "name": "WorldPop Global2 R2025A (total) + 2020 age/sex structure",
        "provides": "Population; vulnerable share (under-5 and 65+)",
        "resolution": "~93 m (3 arc-sec)",
        "date": "total: configured year (2025); age/sex: 2020",
    },
    "airport": {
        "ids": ["VEPT (Patna airport) METAR via Iowa Environmental Mesonet, or a manual CSV"],
        "name": "Patna airport (VEPT) hourly air temperature",
        "provides": "Ta validation (date-matched)",
        "resolution": "point",
        "date": "scene / run dates",
    },
    "loggers": {
        "ids": ["user upload"],
        "name": "Low-cost shielded temperature loggers",
        "provides": "Street-level Ta validation, night-time check",
        "resolution": "point",
        "date": "deployment period",
    },
}

OPEN_DATASETS = {   # real_source: open (the default) — what pipeline/opendata.py actually downloads
    "landsat": {
        "ids": ["landsat-c2-l2 (Microsoft Planetary Computer STAC)"],
        "name": "Landsat 8/9 Collection 2 Level 2 (lwir11 ST, SR, QA_PIXEL, ST_QA)",
        "provides": "Land surface temperature (calibration target); same-date NDVI, NDMI, NDWI, albedo, water extent",
        "resolution": "100 m thermal (delivered at 30 m), 30 m optical",
        "date": "pre-monsoon (Mar-Jun) scenes, 2021-2025; overpass ~10:19 IST",
    },
    "worldcover": {
        "ids": ["esa-worldcover v200 (Planetary Computer)"],
        "name": "ESA WorldCover v200", "provides": "Land-cover class fractions", "resolution": "10 m", "date": "2021",
    },
    "dem": {
        "ids": ["cop-dem-glo-30 (Planetary Computer)"],
        "name": "Copernicus DEM GLO-30", "provides": "Elevation (lapse-rate correction, ML feature)",
        "resolution": "30 m", "date": "2011-2015 acquisitions",
    },
    "buildings": {
        "ids": ["Microsoft Global ML Building Footprints"],
        "name": "Microsoft building footprints", "provides": "Roof (building footprint) fraction",
        "resolution": "vector", "date": "2014-2023 imagery",
    },
    "heights": {
        "ids": ["GHS-BUILT-H ANBH R2023A (JRC)"],
        "name": "GHSL average net building height", "provides": "Building height (roughness, air coupling)",
        "resolution": "100 m", "date": "2018",
    },
    "population": {
        "ids": ["Meta HRSL v1.5 (general, children_under_five, elderly_60_plus)"],
        "name": "Meta High Resolution Settlement Layer",
        "provides": "Population; vulnerable population (under-5 + 60+)", "resolution": "~30 m", "date": "2015-2020 census-based",
    },
    "weather": {
        "ids": ["ERA5-Land and ERA5 via Open-Meteo archive", "NASA POWER ALLSKY_SFC_LW_DWN"],
        "name": "ERA5-Land / ERA5 hourly + NASA POWER longwave",
        "provides": "Forcing: 2 m temperature and dewpoint, soil temperature, shortwave, wind, pressure, longwave",
        "resolution": "0.1 deg (ERA5-Land), 0.25 deg (ERA5), 0.5 deg (POWER); hourly",
        "date": "each modelled day plus 48 h spin-up",
    },
    "airport": DATASETS["airport"],
    "loggers": DATASETS["loggers"],
}


def catalogue(cfg: dict) -> dict:
    """The datasets this configuration really uses (real mode only)."""
    return DATASETS if cfg.get("real_source") == "gee" else OPEN_DATASETS


SAMPLE_DATASET = {
    "name": "UrbanClime synthetic Patna-like city (seeded generator)",
    "provides": "ALL inputs in sample mode: land cover, buildings, population, weather and synthetic 'satellite' scenes",
    "resolution": "100 m",
    "date": "synthetic days (no real date)",
}
