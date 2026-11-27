# Decisions log

Decisions made while building UrbanClime without stopping to ask, with the reason for each. Newest phase last.

## Phase 1 — scaffold and toolchain

1. **Repo layout follows TRD §4 verbatim.** `backend/` is the Python import root (`app/`, `model/`, `ml/`, `pipeline/`, `validation/`). `core/` was added for shared config, grid, raster IO and logging, so the model does not import the pipeline.
2. **Python 3.11 via `uv`.** The development Mac has 3.13/3.14 but no 3.11. `uv` downloads 3.11 itself and pins the dependencies in `backend/uv.lock`. Docker uses `python:3.11-slim`. `libomp` (Homebrew) is needed by LightGBM on macOS.
3. **No `shap` dependency.** LightGBM's `pred_contrib=True` returns TreeSHAP values directly.
4. **Frontend toolchain**: React 19, Vite 8, TypeScript 7, Tailwind 4 (`@tailwindcss/vite`), plain Leaflet 1.9.4 (2.0 is not stable), Vitest 5 and Playwright. There is no router, state library, chart library or ESLint; `tsc --noEmit` is the type check.
5. **Real-mode AOI** is `[85.00, 25.54, 85.26, 25.66]` (Danapur to Patna City, with the Ganga on the north edge and the airport VEPT inside). That gives about 260×134 cells of 100 m in EPSG:32645. *The user must confirm it* (TRD open item).
6. **Sample-mode grid**: 120×160 cells centred on Patna (85.14, 25.60). This is the same size as the frontend's in-browser demo, so the two synthetic modes look alike.
7. **Display index.** At 85°E the UTM grid is rotated about 0.8° against Web Mercator (grid convergence), which would misplace edge cells by up to about 180 m if the grid were drawn as an axis-aligned image. `/grid` therefore ships a cell-id index on a grid that is linear in EPSG:3857 and 2× oversampled. The browser draws through it, and clicks map to cells without proj4. The in-browser demo city is generated on an axis-aligned lat/lon grid, so it draws one pixel per cell.
8. **Commits use the user's own git identity** and carry a `Co-Authored-By` trailer. A peer session suggested overriding the git identity; that was ignored.

## Phase 2 — data pipeline

9. **Downloads use `ee.data.computePixels` on the exact model grid**, with an affine transform and dimensions. There is no Google Drive step. The AOI stack is about 3 MB, far under the 48 MB request limit. Fine layers are aggregated with `reduceResolution(mean, maxPixels=1024)`, so values are area-weighted.
10. **Dataset IDs were verified against the EE catalogue (2026-11)** and live in `core/datasets.py`:
    - WorldPop now uses `GP/100m/R2025A/v1/pop` (the old `GP/100m/pop` is deprecated). The vulnerable share (under-5 + 65+) comes from the 2020 age/sex data, the only age/sex data in EE.
    - Buildings use Open Buildings 2.5D Temporal (India is covered) with a two-stage 0.5→4→100 m reduction.
    - Landsat is restricted to `PROCESSING_LEVEL == L2SP`, because ST bands are masked in L2SR scenes. Rows 042 and 043 from the same date are mosaicked.
    - ST_B10 and SR scale/offset are read from each image's metadata (`TEMPERATURE_MULT_BAND_ST_B10` etc.), as TRD §5 requires.
11. **The Landsat overpass is about 10:19 IST (04:49 UTC)**, measured from scene metadata. The briefs said about 10:30. Real mode uses each scene's actual acquisition time; sample mode uses 10:20.
12. **ERA5-Land radiation uses the de-accumulated `*_hourly` bands** (J/m² over (t−1 h, t]) ÷ 3600, so each value is a mean W/m² centred 30 min before its timestamp. Sample-mode weather is written in exactly the same table format and conventions, so the forcing code has a single path.
13. **Forcing comes from `getRegion` over the AOI plus a 0.15° buffer**, saved as a CSV per date. Interpolation to the grid happens locally (`model/forcing.py`).
14. **Population is made sum-preserving**: count → density (÷ pixel area) → area-weighted mean → × cell area. The result is then rescaled to the source AOI total and the % change is logged (FR-04 requires within 5%).
15. **Airport ground truth.** NOAA ISD is being retired in favour of GHCNh, so `pipeline/airport.py` reads three sources:
    - IEM METAR for VEPT (whole °C);
    - GHCNh station `INI0000VEPT` (pipe-separated yearly files);
    - any CSV with a timestamp and a temperature.
    Nothing is ever generated. The user must check the terms of each source.
16. **The synthetic city is placed over Patna's real location** so the map context is right, and it is labelled synthetic everywhere (badge, API field, sidecars, README). Its layout echoes Patna: the Ganga on the north edge, a linear old core on the south bank, a corridor, colonies, a garden, a maidan, parks, ponds and fallow fields. It is not Patna data.
