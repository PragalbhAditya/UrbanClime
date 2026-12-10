# Data sources

All data is free. The default real mode needs **no account or login**. The live list of sources actually used by the running server, with acquisition dates and cache integrity, is in the app's **Data Explorer** (`GET /api/v1/datasets`).

**Native resolution is not output resolution.** Everything is resampled to the 100 m model grid. Where a source is coarser than 100 m (thermal bands, weather), the 100 m map carries sub-pixel detail from the finer inputs (land cover, buildings) through the physics. It does not resolve the coarse input more finely.

## Real mode, default (`real_source: open`)

| Data | Source and access | Native resolution | Date(s) | Used for | Licence |
|---|---|---|---|---|---|
| Land surface temperature, optical indices (NDVI, NDWI, NDMI, albedo), water extent | Landsat 8/9 Collection 2 Level 2, Microsoft Planetary Computer STAC (`L2SP`; QA_PIXEL cloud/shadow mask and ST_QA < 3 K) | Thermal 100 m (delivered at 30 m); optical 30 m | 16 clear scenes, Mar–Jun 2021–2025, about 10:20 IST | Calibration target, held-out validation, per-day surface state | USGS, public domain |
| Land cover | ESA WorldCover v200 (Planetary Computer) | 10 m | 2021 | Six surface-class fractions per cell | CC BY 4.0 |
| Elevation | Copernicus DEM GLO-30 (Planetary Computer) | 30 m | 2011–2015 acquisitions | Lapse-rate correction, ML feature | Copernicus DEM licence (free, attribution) |
| Building footprints | Microsoft Global ML Building Footprints | Vector | 2014–2023 imagery | Roof fraction | ODbL |
| Building height | GHSL GHS-BUILT-H ANBH R2023A (JRC) | 100 m | 2018 | Roughness, air coupling | CC BY 4.0 |
| Population, under-5, 60+ | Meta High Resolution Settlement Layer v1.5 | About 30 m | 2015–2020, census-based | Exposure, sensitivity, beneficiaries | CC BY 4.0 |
| Hourly weather | ERA5-Land (0.1°) and ERA5 (0.25°) via the Open-Meteo archive API | 0.1–0.25°, hourly | Each run date plus 48 h spin-up | Model forcing | Copernicus (C3S) licence; Open-Meteo CC BY 4.0 |
| Downward longwave | NASA POWER (`ALLSKY_SFC_LW_DWN`) | About 0.5°, hourly | Each run date | Model forcing | NASA, free with attribution |
| Air-temperature check | Patna airport (VEPT) METAR via Iowa Environmental Mesonet | Point, every 30 min, whole °C | Scene and run dates | Air-temperature calibration and validation | Free; check IEM's terms |
| Station history | Same (VEPT METAR) | Point | 2000–today; full coverage from 2016 | Heat Forecast history | Same |
| Weather forecast | Open-Meteo forecast API (best-match NWP blend) | About 1–25 km depending on model, hourly | Up to 16 days ahead | Heat-risk outlook | CC BY 4.0, free for non-commercial use |

## Optional: Earth Engine (`real_source: gee`)

These replace or add to the open sources:
- Sentinel-2 (10–20 m), for optical indices;
- Google Open Buildings 2.5D, for heights;
- WorldPop (100 m), for population, with 65+ instead of 60+;
- SRTM (30 m), for elevation;
- ERA5-Land, from the Earth Engine catalogue.

This mode needs a Google Cloud project registered for non-commercial Earth Engine use.

## Uploaded by users

| Data | Format | Used for |
|---|---|---|
| Street-level logger CSV | `logger_id,lat,lon,timestamp,temp_c`, with optional `# height_m=`, `# shield=` lines | Street-level air-temperature validation (date-matched) |
| Ward boundaries (optional) | GeoJSON (`zones.wards_geojson`) | Aggregation by ward instead of 1 km blocks. No open, current Patna ward GeoJSON was found. |

## Sample mode (synthetic)

A seeded generator (seed 42) builds a Patna-*like* city, weather and "satellite" scenes:
- the scenes are the physics with hidden parameters plus noise;
- it exists so the whole app runs offline with no downloads;
- every output is labelled **SYNTHETIC** (badge, API `data_source`, exports, reports), and the forecast and airport checks are disabled in this mode.

## Base map

- **Tiles.** OpenStreetMap tiles shown in greyscale, with attribution. CARTO tiles are used when `VITE_CARTO_KEY` is set.
- **Offline use.** Base-map tiles need internet. The heat layers do not.

## Not available, so not used

There is no reliable open 100 m data for Patna on:
- AC ownership or access to cooling centres;
- income;
- housing quality;
- health status.

The HVI lists these as excluded rather than approximating them. Intervention unit costs have no sourced Patna schedule of rates, so the configured values are **labelled placeholders**.
