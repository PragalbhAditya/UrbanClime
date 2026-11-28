# UrbanClime API contract (v1)

Base path: `/api/v1`. Interactive OpenAPI docs: `http://localhost:8000/docs`.

## Common rules

- **Every JSON response** carries `data_source` (`"synthetic"` or `"real"`) and `run_id`. Responses that refer to a model day or hour also carry `date` and `hour`.
- **Array envelope.** Grids are returned as `{"shape": [..], "dtype": "int16", "scale": 0.01, "nodata": -32768, "data": "<base64, little-endian>"}`.
  - Decode with `value = int16 * scale` (°C).
  - Arrays are in **model cell order**, row-major with row 0 at the north edge.
  - Fractions use `dtype: "uint8"` with `scale: 1/255`. Cell-id indexes use `dtype: "int32"` with `scale: 1`.
- **Errors** always return `{"code": str, "message": str, "detail": any}`.

| Status | When | `code` |
|---|---|---|
| 400 | malformed polygon, unknown intervention type, bad query value | `bad_request` |
| 403 | write attempted while `URBANCLIME_READ_ONLY=1` | `read_only` |
| 404 | unknown scenario id, or a date with no model run | `not_found` |
| 413 | polygon > 25 km², or upload > 5 MB | `too_large` |
| 422 | bad CSV (`detail.line` is the first failing line) | `bad_csv` |
| 503 | real mode with no downloaded data / no model run | `no_data` |
| 504 | what-if took longer than 30 s | `timeout` |

## Endpoints

### `GET /health`

Returns `{status: "ok", mode, data_source, run_id, read_only, ee_configured, version}`.

### `GET /grid`

```jsonc
{
  "data_source": "synthetic", "run_id": "…",
  "crs": "EPSG:32645", "cell_size_m": 100, "shape": [120, 160],
  "transform": [100, 0, x0, 0, -100, y_top],
  "bounds_wgs84": [lon_min, lat_min, lon_max, lat_max],
  "display": { "bounds": [[lat_s, lon_w], [lat_n, lon_e]], "width": W, "height": H,
               "index": <int32 envelope, shape [H, W]; -1 = outside grid> },
  "classes": ["roof", "paved", "tree", "lowveg", "bare", "water"],
  "fractions": <uint8 envelope, shape [6, ny, nx]>,
  "population": <float32 envelope, shape [ny, nx]>,
  "vulnerable": <float32 envelope, shape [ny, nx]>,
  "dates": [{"date": "2025-05-20", "label": "Hot clear day (synthetic weather)"}],
  "overpass_ist": "10:20",            // local clock time of the Landsat pass (also for non-IST places)
  "uncertainty": { "ts_day": "…", "ts_night": "…", "ta": "…" },
  "ml": { "shipped": false, "reason": "…" },
  "place_name": "Patna", "tz": "IST",  // local-time label for every hour in the API
  "place": null                        // or {id, name, bbox, crs, tz, overpass_local} while a map view is served
}
```

Population arrays use `dtype: "float32"` with `scale: 1`; `data` holds base64 float32 values.

### `POST /place` · `GET /place` · `DELETE /place` — model any map view

`POST {"bbox": [lon_min, lat_min, lon_max, lat_max], "name"?: "…"}` → `202` and starts one background build: the box
is shrunk around its centre to ≤ 400 km² (grown to ≥ 3 km a side), the open real-mode inputs are downloaded for it
(3 clearest warm-season Landsat days), and 24 h maps are run with **Patna's calibrated parameters, physics only, no ML,
not validated there**. When it finishes the API serves that place (every endpoint, kept across restarts); a place
already built switches instantly. `GET` → `{status: idle|running|done|error, step, message?, place?, active}`.
`DELETE` → back to the configured AOI. `409 busy` while a build runs, `400` for views outside 60° S–75° N,
`403` when read-only.

### `GET /temperature?date=YYYY-MM-DD&variable=ts|ta[&hour=0..23][&scenario_id=…]`

Returns `{data_source, run_id, date, variable, hours: [..], range: [min, max], array: <int16 envelope>}`.

- Without `hour`, `array` has shape `[24, ny, nx]`: the whole day in one request, so the slider never refetches.
- With `hour`, it has shape `[ny, nx]`.
- `range` holds the fixed colour range (p1–p99 over all 24 hours) for that date and variable.

### `GET /hotspots?date&hour[&n=20][&by=temperature|risk][&scenario_id]`

Returns `{data_source, run_id, date, hour, by, items: [ZoneRow]}`. Each `ZoneRow` is:

```jsonc
{ "rank": 1, "zone_id": "R03C07", "name": "Block R03-C07",
  "mean_ts": 41.2, "peak_ts": 44.0, "mean_ta": 38.1,
  "population": 41250, "vulnerable": 5400, "exposed": 46650, "risk": 87.3,
  "polygon": [[lon, lat], …], "center": [lat, lon] }
```

### `GET /risk?date&hour[&scenario_id]`

Returns the same rows for **all** zones, sorted by risk, plus a `formula` string.

### `POST /whatif`

Request body:

```json
{ "date": "2025-05-20", "type": "trees|park|water|cool_roof", "intensity": 0.4,
  "polygon": {"type": "Polygon", "coordinates": [[[lon, lat], …]]},
  "save": false, "name": "optional label" }
```

Response:

```jsonc
{
  "data_source": "synthetic", "run_id": "…", "scenario_id": "sha-…", "date": "…", "type": "trees", "intensity": 0.4,
  "area_km2": 0.82, "affected_cells": 84, "runtime_ms": 640,
  "mean_delta_c": {"ts": -2.1, "ta": -0.6},     // edited cells, coverage-weighted, at the baseline's hottest hour
  "peak_delta_c": {"ts": -4.3, "ta": -1.1},     // most negative cell change at any hour
  "range_c": {"ts": [-2.7, -1.5], "ta": [-0.8, -0.4]},   // low/high-effect assumption sets
  "peak_hour": 14,
  "mean_by_hour": {"ts": [24 numbers], "ta": [24 numbers]},
  "window": {"row0": 30, "col0": 40, "nrows": 25, "ncols": 31},
  "delta_ts": <int16 envelope [24, nrows, ncols]>,
  "delta_ta": <int16 envelope [24, nrows, ncols]>,
  "assumptions": ["tree fraction +0.32 from paved/low vegetation/bare", "…"],
  "low_confidence": {"flag": false, "reasons": []},
  "uncertainty_note": "…",
  "literature_range": "Parks ~0.9 °C cooler air (Bowler et al. 2010) …"
}
```

Delta is scenario − baseline, so negative means cooling. Outside the window the delta is 0.

### `GET /scenarios` · `GET /scenarios/{id}` · `DELETE /scenarios/{id}`

Saved scenarios (stored when `save: true`; SQLite). The list returns `{items: [{scenario_id, name, date, type, intensity, area_km2, mean_delta_c, created}]}`. `GET /scenarios/{id}` returns the full what-if response.

### `GET /validation[?source=landsat|airport|loggers][&date=…]`

```jsonc
{
  "data_source": "synthetic", "run_id": "…", "notice": "Sample mode: metrics only test the pipeline …",
  "landsat": { "available": true, "note": "…", "n_scenes": {"train": 6, "holdout": 2},
               "holdout": {"physics": Metrics, "physics_ml": Metrics}, "train": {"physics": Metrics},
               "scatter": [[obs, model], …], "by_class": {"paved": Metrics, …} },
  "airport": { "available": false, "note": "No airport records in data/ground/airport.csv …" },
  "loggers": { "available": false, "note": "…", "items": [LoggerResult] },
  "ml": { "shipped": true, "reason": "…", "cv": {"physics": Metrics, "physics_ml": Metrics} },
  "robustness": { "top20_overlap": 0.9 }
}
```

`Metrics` is `{n, rmse, mae, r2, bias}`, with bias = model − observed in °C.

### `POST /loggers` (multipart)

- Fields: `file` (CSV), plus optional `logger_id`, `lat`, `lon` and `date` (the model day to compare against).
- CSV header: `logger_id,lat,lon,timestamp,temp_c`. Leading `# key=value` lines (height, shield) are allowed. If the CSV omits the id, lat or lon columns, the form fields supply them.
- Response: `{data_source, run_id, accepted, rejected: [{line, error}], items: [LoggerResult], overall: Metrics, note}`.
- Each `LoggerResult` is `{logger_id, lat, lon, cell: [row, col], n, metrics: Metrics, by_hour: [{hour, obs, model, bias}]}`.
- A file with a bad header, or with no valid rows, returns 422 with the first failing line.

### `GET /export/zones.csv?date&hour[&scenario_id][&by]`

- CSV columns: `rank,zone_id,name,mean_ts_c,peak_ts_c,mean_ta_c,population,exposed_population,risk,date,hour,scenario,data_source`.
- File name: `urbanclime_zones_{date}_{HH}00_{scenario|baseline}_{data_source}.csv`.

### `GET /about`

Returns `{data_source, run_id, datasets: [{name, provides, resolution, date, version}], parameters, shap: [{feature, mean_abs}], limits: [..], risk_formula, method}`.
