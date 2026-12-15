# UrbanClime frontend

React 19 + Vite + TypeScript + Tailwind 4 + plain Leaflet 1.9. The sidebar lists the modules this mode can run: all eleven with the API server (Heat Forecast only on real data), four in the in-browser demo.

## Two data modes, one interface

Every view talks to the `Backend` interface in `src/backend/types.ts` (`load`, `day`, `hotspots`, `runWhatIf`, `validation`, `uploadLoggers`, `about`). `createBackend()` chooses the implementation at start-up:

| `VITE_API_URL` | Backend | Data |
|---|---|---|
| unset | `BrowserBackend` | A synthetic Patna-like city (160 × 120 cells of ~100 m, seeded) and a **toy** diurnal model, all running in the browser. No server needed. |
| set, e.g. `http://localhost:8000`, or `/` for same origin | `ApiBackend` | The FastAPI service (`docs/API.md`): the calibrated physics model, in sample mode (synthetic) or real mode. |

A persistent badge shows **Synthetic data** or **Real data** on every view, taken from the backend's `data_source`. Synthetic numbers are never presented as results.

## Run

```bash
npm install
npm run dev                                         # in-browser synthetic demo on :5173
VITE_API_URL=http://localhost:8000 npm run dev      # against the API (start it with `make serve-api` in the repo root)
npm run build && npm run preview                    # production build
npm test                                            # Vitest: toy model sanity, CSV parser, metrics, zones, colour scales, API contract
npm run typecheck                                   # tsc --noEmit
npx playwright install chromium && npm run e2e      # one end-to-end flow on the in-browser demo
E2E_BASE_URL=http://localhost:5173 npm run e2e      # the same flow against a running API-mode app
```

Optional: set `VITE_CARTO_KEY` to use the CARTO light (Positron) base map. CARTO raster tiles have needed a free API key since 2026. Without a key the app falls back to OpenStreetMap tiles rendered in greyscale. The attribution is shown either way.

## The API contract the frontend expects

The full contract, with examples, is in [`../docs/API.md`](../docs/API.md). `src/backend/fixtures/api.json.gz` holds real responses captured from the backend in sample mode (`make fixtures`), and `src/backend/api.test.ts` decodes them, so drift breaks a test.

- Base path `/api/v1`. Every JSON response includes `data_source` (`synthetic` | `real`) and `run_id`.
- **Array envelope**: `{shape, dtype, scale, nodata, data}`. `data` is base64 little-endian; value = raw × scale.
  - Temperatures: `int16`, scale 0.01 °C, nodata −32768.
  - Fractions: `uint8`, scale 1/255.
  - Display index: `int32`.
  - Population: `float32`.
  - Arrays are in model-cell order (row-major, north row first).
- `GET /grid`: `shape [ny, nx]`, `display {bounds [[s,w],[n,e]], width, height, index}`, `classes`, `fractions [6,ny,nx]`, `population`, `vulnerable`, `dates [{date,label}]`, `overpass_ist`, `uncertainty {ts_day, ts_night, ta}`, `ml {shipped, reason}`.
  - `display.index` maps each pixel of a Web-Mercator-linear raster to a model cell (−1 = outside). The UTM grid is rotated about 0.8° at Patna, so the browser draws through this index and maps clicks to cells with it.
- `GET /temperature?date&variable=ts|ta[&hour][&scenario_id]`: `array` is `[24, ny, nx]` when `hour` is omitted, so the slider never refetches. `range [min, max]` is fixed for the whole day.
- `GET /hotspots?date&hour&n&by=temperature|risk[&scenario_id]`: `items[{rank, zone_id, name, mean_ts, peak_ts, mean_ta, population, exposed, risk, polygon [[lon,lat],…]}]`.
- `POST /whatif` takes `{date, type: trees|park|water|cool_roof, intensity 0–1, polygon: GeoJSON Polygon}` and returns:
  - `scenario_id`, `mean_delta_c {ts,ta}`, `peak_delta_c {ts,ta}`, `range_c {ts:[lo,hi], ta:[lo,hi]}`, `peak_hour`;
  - `window {row0,col0,nrows,ncols}`, with `delta_ts` and `delta_ta` envelopes of shape `[24, nrows, ncols]`;
  - `assumptions[]`, `low_confidence {flag, reasons[]}`, `uncertainty_note`, `literature_range`, `area_km2`, `affected_cells`, `runtime_ms`.
- `GET /validation?date` returns `notice` plus three blocks, `landsat`, `airport` and `loggers`, each `{available, note, …}`.
  - `landsat` also carries `holdout {physics, physics_ml}`, `prior_holdout`, `n_scenes` and `scatter [[obs, model], …]`.
  - `ml {shipped, reason}`.
- `POST /loggers` (multipart `file`, `date`) returns `{accepted, rejected [{line, error}], items [{logger_id, lat, lon, n, mode, metrics, by_hour}], overall, note}`.
- `GET /about` returns `{datasets[], reference_datasets[], limits[], method, risk_formula, shap [{feature, mean_abs}], ml_shipped}`.
- Errors: `{code, message, detail}` with 400/403/404/413/422/503/504. The UI shows `message` in a banner.

## Notes

- The map is **one** canvas image overlay: the canvas is painted from in-memory arrays, then `toDataURL`, then `L.imageOverlay` with `image-rendering: pixelated`. Changing the hour only repaints, with no network call. The e2e test checks the repaint takes under 300 ms.
- **Colour.** The temperature scale is perceptually uniform (inferno), with luminance that rises monotonically with heat. The delta scale is diverging RdBu, blue for cooling and centred on zero. Both ranges are fixed for the whole day. A test checks monotonic luminance under simulated protanopia, deuteranopia and tritanopia.
- **Saved what-if scenarios** are kept as *requests* in `localStorage` and recomputed when the app loads, in both modes.
- **PNG export** uses an offscreen canvas without the base map, so the canvas is never tainted. It includes the title, legend, date, hour, scenario, data-source badge and error note.
- **What is real.** In browser mode everything is synthetic, including the "toy" physics. The server's sample mode is also synthetic. Only real mode (Earth Engine inputs) produces Patna results, and those are only as accurate as the Validation tab shows.
