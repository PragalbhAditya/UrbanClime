"""UrbanClime API (FastAPI) — /api/v1. Every response carries data_source and run_id.

Run: `uvicorn app.main:app --port 8000` from backend/ (or `make serve`). OpenAPI docs at /docs.
"""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import json
import shutil
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, Form, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from analysis import provenance as PV
from app import state as S
from app.schemas import Health, PlaceRequest, WhatIfRequest
from core.config import ROOT, active_place, config_for, data_dir, data_source, set_place
from core.datasets import SAMPLE_DATASET, catalogue
from core.io import read_sidecar
from core.log import kv, log
from core.paths import cache_dir
from model import whatif as W
from model.params import CLASSES
from model.params import load as load_params
from model.run import params_path
from model.service import day_context, static_for
from model.zones import RISK_FORMULA, rank, zone_table
from pipeline import place as PL
from validation import airport as airport_val
from validation import loggers as logger_val

VERSION = PV.MODEL_VERSION
API = "/api/v1"


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, detail=None):
        self.status, self.code, self.message, self.detail = status, code, message, detail


_cfg0 = config_for(None)
PLACE_FILE = data_dir(_cfg0) / "place.json"        # the map view being served, kept across restarts


@asynccontextmanager
async def lifespan(_):
    # uvicorn runs this; a bare TestClient(app) does not, so tests never pick up a saved place
    if PLACE_FILE.exists() and (p := PL.saved(json.loads(PLACE_FILE.read_text())["id"])):
        _activate(p)
    yield


app = FastAPI(title="UrbanClime API", version=VERSION, lifespan=lifespan,
              description="100 m urban heat model for Patna, or any map view (POST /place). SAMPLE MODE OUTPUTS "
                          "ARE SYNTHETIC. Every response carries `data_source` and `run_id`.")
app.add_middleware(CORSMiddleware, allow_origins=_cfg0["api"]["cors_origins"], allow_methods=["GET", "POST", "PATCH", "DELETE"],
                   allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=2048)
MAX_BODY = (_cfg0["api"]["upload_limit_mb"] + 1) * 1024 * 1024


class BodyLimit:
    """Pure ASGI middleware: enforce the body limit on the bytes actually received (not just Content-Length)."""

    def __init__(self, app_, limit: int):
        self.app, self.limit = app_, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        cl = headers.get(b"content-length", b"")
        if cl.isdigit() and int(cl) > self.limit:
            return await _err(413, "too_large", f"request body larger than {self.limit // 2**20} MB")(scope, receive, send)
        if scope.get("method") not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        chunks, seen, more = [], 0, True
        while more:                                   # buffer (bounded by the limit), counting real bytes
            msg = await receive()
            if msg["type"] != "http.request":
                return
            chunks.append(msg.get("body", b""))
            seen += len(chunks[-1])
            more = msg.get("more_body", False)
            if seen > self.limit:
                return await _err(413, "too_large", f"request body larger than {self.limit // 2**20} MB")(scope, receive, send)
        body, sent = b"".join(chunks), False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


app.add_middleware(BodyLimit, limit=MAX_BODY)
WHATIF_SLOTS = asyncio.Semaphore(2)          # at most two what-if jobs at once


def _err(status, code, message, detail=None):
    return JSONResponse({"code": code, "message": message, "detail": detail}, status_code=status)


@app.exception_handler(APIError)
async def _api_error(_, e: APIError):
    return _err(e.status, e.code, e.message, e.detail)


@app.exception_handler(S.NoData)
async def _no_data(_, e):
    return _err(503, "no_data", str(e))


@app.exception_handler(S.NotFound)
async def _not_found(_, e):
    return _err(404, "not_found", str(e))


@app.exception_handler(W.WhatIfError)
async def _whatif_error(_, e: W.WhatIfError):
    return _err(e.status, e.code, str(e), e.detail)


@app.exception_handler(RequestValidationError)
async def _validation(_, e: RequestValidationError):
    detail = [{"loc": list(x.get("loc", [])), "msg": x.get("msg")} for x in e.errors()]
    return _err(400, "bad_request", "invalid request: " + "; ".join(f"{'.'.join(map(str, d['loc']))}: {d['msg']}"
                                                                   for d in detail), detail)


@app.exception_handler(StarletteHTTPException)
async def _http(_, e: StarletteHTTPException):
    code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "error")
    return _err(e.status_code, code, str(e.detail))


def tag(c: dict, date: str | None = None, **body) -> dict:
    rid = S.run_id(c, date)
    prov = PV.block(c, date)
    prov["run_id"] = rid
    return {"data_source": data_source(c), "run_id": rid, **({"date": date} if date else {}), **body, "provenance": prov}


def _writable(c):
    if c["api"]["read_only"]:
        raise APIError(403, "read_only", "this server is read-only (URBANCLIME_READ_ONLY=1): uploads and saves are off")


# ------------------------------------------------------------------------------------------------ endpoints

@app.get(f"{API}/health", response_model=Health)
def health():
    c = S.cfg()
    try:
        rid = S.run_id(c)
    except S.NoData:
        rid = None
    return Health(status="ok" if rid else "no_data", mode=c["mode"], data_source=data_source(c), run_id=rid,
                  read_only=c["api"]["read_only"], ee_configured=bool(c.get("ee_project")), version=VERSION)


@app.get(f"{API}/grid")
def grid():
    c = S.cfg()
    S.latest(c)
    st = static_for(c["mode"])
    g = st.grid
    disp = S.display(c["mode"])
    ml = S.ml_info(c)
    return tag(c, crs=g.crs, cell_size_m=g.cell, shape=[g.ny, g.nx], transform=list(g.transform)[:6],
               bounds_wgs84=list(g.bounds_lonlat()),
               display={"bounds": disp["bounds"], "width": disp["width"], "height": disp["height"],
                        "index": S.envelope(disp["index"], "int32")},
               classes=list(CLASSES), fractions=S.envelope(st.fr.reshape(6, g.ny, g.nx), "uint8", 1 / 255),
               population=S.envelope(st.pop.reshape(g.ny, g.nx), "float32"),
               vulnerable=S.envelope(st.vuln.reshape(g.ny, g.nx), "float32"),
               dates=S.dates(c), overpass_ist=c["model"]["overpass_ist"], uncertainty=S.uncertainty(c),
               place_name=c["aoi"]["name"], tz=S.tz_label(c), place=active_place(),
               ml={"shipped": bool(ml and ml["shipped"]), "reason": ml["reason"] if ml else "no ML layer trained"})


# ------------------------------------------------------------------------------------------------ any map view

_job: dict = {"status": "idle"}            # one place build at a time, in a background thread


def _activate(p: dict | None) -> None:
    set_place(p)
    for f in (static_for, day_context, S.display, S.zones):
        f.cache_clear()
    if p:
        PLACE_FILE.write_text(json.dumps(p))
    else:
        PLACE_FILE.unlink(missing_ok=True)


def _build(p: dict) -> None:
    try:
        _activate(PL.build_place(p, lambda step: _job.update(step=step)))
        _job.update(status="done", step="Ready")
    except Exception as e:  # noqa: BLE001
        log.exception(kv(stage="place", id=p["id"], status="error"))
        _job.update(status="error", message=str(e)[:300])


@app.get(f"{API}/place")
def place_status():
    return {**_job, "active": active_place()}


@app.post(f"{API}/place", status_code=202)
def place_build(req: PlaceRequest):
    _writable(S.cfg())
    if _job["status"] == "running":
        raise APIError(409, "busy", f"already building {_job['place']['name']}; wait for it to finish")
    try:
        p = PL.make_place(req.bbox, req.name)
    except PL.PlaceError as e:
        raise APIError(400, "bad_request", str(e)) from e
    _job.clear()
    _job.update(status="running", place=p, step="Starting", started=dt.datetime.now(dt.timezone.utc).isoformat())
    threading.Thread(target=_build, args=(p,), daemon=True).start()
    return place_status()


@app.delete(f"{API}/place")
def place_clear():
    _writable(S.cfg())
    _activate(None)
    return place_status()


def _arrays(date: str, scenario_id: str | None):
    cx = S.ctx(date)
    if not scenario_id:
        return cx.ts_c, cx.ta_c
    res = S.store().get_recent(scenario_id) or _recompute(scenario_id)
    if res["date"] != date:
        raise APIError(400, "bad_request", f"scenario {scenario_id} was run for {res['date']}, not {date}")
    return S.scenario_arrays(res, cx.ts_c, cx.ta_c)


def _recompute(sid: str) -> dict:
    c = S.cfg()
    req = S.store().request(c["mode"], sid)
    if req is None:
        raise S.NotFound(f"unknown scenario {sid}")
    res = W.run(S.ctx(req["date"]), req, c["api"]["polygon_limit_km2"])
    S.store().remember(res)
    return res


@app.get(f"{API}/temperature")
def temperature(date: str, variable: str = Query("ts", pattern="^(ts|ta)$"), hour: int | None = Query(None, ge=0, le=23),
                scenario_id: str | None = None):
    c = S.cfg()
    ts, ta = _arrays(date, scenario_id)
    arr = ts if variable == "ts" else ta
    lo, hi = np.nanpercentile(arr, 1), np.nanpercentile(arr, 99)
    data = arr if hour is None else arr[hour]
    return tag(c, date, variable=variable, scenario_id=scenario_id, hours=list(range(24)) if hour is None else [hour],
               range=[round(float(lo), 2), round(float(hi), 2)], array=S.envelope(data))


def _zone_rows(date, hour, scenario_id):
    c = S.cfg()
    ts, ta = _arrays(date, scenario_id)
    st = static_for(c["mode"])
    return zone_table(S.zones(c["mode"]), ts[hour].ravel(), ta[hour].ravel(), st.pop, st.vuln,
                      S.land_fraction(c["mode"]), c["zones"]["min_land_fraction"], c["risk"]["vulnerable_weight"])


@app.get(f"{API}/hotspots")
def hotspots(date: str, hour: int = Query(14, ge=0, le=23), n: int = Query(20, ge=1, le=500),
             by: str = Query("temperature", pattern="^(temperature|risk)$"), scenario_id: str | None = None):
    c = S.cfg()
    items = rank(_zone_rows(date, hour, scenario_id), by, n)
    return tag(c, date, hour=hour, by=by, scenario_id=scenario_id, items=items)


@app.get(f"{API}/risk")
def risk(date: str, hour: int = Query(14, ge=0, le=23), scenario_id: str | None = None):
    c = S.cfg()
    return tag(c, date, hour=hour, scenario_id=scenario_id, formula=RISK_FORMULA.format(w=c["risk"]["vulnerable_weight"]),
               items=rank(_zone_rows(date, hour, scenario_id), "risk", None))


def _whatif_json(c, res: dict) -> dict:
    out = {k: v for k, v in res.items() if k not in ("delta_ts", "delta_ta", "date")}
    return tag(c, res["date"], **out, delta_ts=S.envelope(res["delta_ts"]), delta_ta=S.envelope(res["delta_ta"]))


@app.post(f"{API}/whatif")
async def whatif(req: WhatIfRequest):
    c = S.cfg()
    if req.save:
        _writable(c)
    cx = S.ctx(req.date)
    body = req.model_dump()
    limit = c["api"]["whatif_timeout_s"]
    try:
        async with WHATIF_SLOTS:
            # the solver checks this deadline itself, so a timed-out job stops instead of running on in its thread
            deadline = time.monotonic() + limit
            res = await asyncio.wait_for(run_in_threadpool(W.run, cx, body, c["api"]["polygon_limit_km2"], deadline),
                                         timeout=limit + 2)
    except (asyncio.TimeoutError, TimeoutError) as e:
        raise APIError(504, "timeout", f"what-if exceeded {limit} s; draw a smaller area") from e
    S.store().remember(res)
    if req.save:
        S.store().save(c["mode"], res, body, req.name)
    log.info(kv(stage="whatif", type=req.type, cells=res["affected_cells"], ms=res["runtime_ms"]))
    return _whatif_json(c, res)


@app.get(f"{API}/scenarios")
def scenarios():
    c = S.cfg()
    return tag(c, items=S.store().list(c["mode"]))


@app.get(f"{API}/scenarios/{{sid}}")
def scenario(sid: str):
    c = S.cfg()
    res = S.store().get_recent(sid) or _recompute(sid)
    return _whatif_json(c, res)


@app.delete(f"{API}/scenarios/{{sid}}")
def delete_scenario(sid: str):
    c = S.cfg()
    _writable(c)
    if not S.store().delete(c["mode"], sid):
        raise S.NotFound(f"unknown scenario {sid}")
    return tag(c, deleted=sid)


def _logger_files(c) -> list[Path]:
    d = data_dir(c) / "uploads" / "loggers" / c["mode"]
    return sorted(d.glob("*.csv")) if d.exists() else []


def _loggers_block(c, date: str) -> dict:
    files = _logger_files(c)
    if not files:
        return {"available": False, "note": "No logger data uploaded yet. Upload a CSV (logger_id,lat,lon,timestamp,"
                                            "temp_c) to compare the model with street-level loggers."}
    import pandas as pd
    st = static_for(c["mode"])
    rows = pd.concat([logger_val.parse(f.read_text()).rows for f in files])
    res = logger_val.compare(logger_val.Parsed(rows), st.grid, S.ta_by_date(c), date)
    return {"available": bool(res["items"]), "note": f"{len(files)} uploaded file(s)", **res}


@app.get(f"{API}/validation")
def validation(source: str | None = Query(None, pattern="^(landsat|airport|loggers)$"), date: str | None = None):
    c = S.cfg()
    date = date or S.dates(c)[0]["date"]
    S.check_date(c, date)
    rep, ml = S.report(c), S.ml_info(c)
    synthetic = data_source(c) == "synthetic"
    out = {"notice": ("Sample mode: every metric here compares the model with SYNTHETIC scenes it helped generate. "
                      "They test the pipeline only and say nothing about real accuracy.") if synthetic else None}
    if source in (None, "landsat"):
        if rep is None:
            out["landsat"] = {"available": False, "note": "Not calibrated or validated here: Patna's parameters are used "
                              "as they are." if c.get("place") else "No calibration run yet (`make calibrate`)."}
        else:
            cal = rep["metrics"]["calibrated"]
            out["landsat"] = {
                "available": True, "note": rep["notice"],
                "n_scenes": {"train": len(rep["split"]["train"]), "holdout": len(rep["split"]["holdout"])},
                "train": {"physics": cal["train"]["all"]},
                "holdout": {"physics": cal["holdout"]["all"],
                            **({"physics_ml": ml["holdout"]["physics_ml"]} if ml else {})},
                "prior_holdout": rep["metrics"]["prior"]["holdout"], "by_class": cal["holdout"]["by_class"],
                "pattern": (ml or {}).get("holdout_pattern"),
                "scatter": rep.get("holdout_scatter", []), "fit_table": rep["fit"]["fit_table"],
                "loss_curve": rep["fit"]["loss_curve"], "truth_comparison": rep.get("truth_comparison")}
    if source in (None, "airport"):
        ap = airport_val.compare(c, static_for(c["mode"]).grid, S.ta_by_date(c))
        air = (rep or {}).get("air") or {}
        if ap.get("available") and air.get("available"):
            ap["note"] = (f"{ap['note']} Covers all modelled days. The air-temperature parameters were fitted on "
                          f"{len(air['train_dates'])} calibration days; on the {len(air['holdout_dates'])} held-out days "
                          f"the RMSE is {air['rmse_fitted']['holdout']:.2f} °C (ERA5 alone: "
                          f"{air['rmse_era5_only']['holdout']:.2f} °C).")
            ap["holdout"] = {k: air[k] for k in ("rmse_fitted", "rmse_era5_only", "bias_by_hour_holdout", "holdout_dates")}
        out["airport"] = ap
    if source in (None, "loggers"):
        out["loggers"] = _loggers_block(c, date)
    if source is None:
        out["ml"] = ({"shipped": ml["shipped"], "reason": ml["reason"], "cv": ml["cv"], "holdout": ml["holdout"]}
                     if ml else {"shipped": False, "reason": "no ML layer trained"})
        out["robustness"] = rep.get("robustness") if rep else None
    return tag(c, date, **out)


@app.post(f"{API}/loggers")
async def upload_loggers(file: UploadFile = File(...), logger_id: str | None = Form(None), lat: float | None = Form(None),
                         lon: float | None = Form(None), date: str | None = Form(None)):
    c = S.cfg()
    _writable(c)
    raw = await file.read(logger_val.MAX_BYTES + 1)
    try:
        text = logger_val.read_upload(raw)
        if len(raw) > logger_val.MAX_BYTES:
            raise logger_val.CSVError(0, "file is larger than 5 MB")
        st = static_for(c["mode"])
        parsed = logger_val.parse(text, {"logger_id": logger_id, "lat": lat, "lon": lon}, st.grid.bounds_lonlat())
    except logger_val.CSVError as e:
        if e.line == 0:
            raise APIError(413, "too_large", e.message) from e
        raise APIError(422, "bad_csv", str(e), {"line": e.line, "error": e.message}) from e
    date = date or S.dates(c)[0]["date"]
    S.check_date(c, date)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
    safe = "".join(ch for ch in Path(file.filename or "loggers.csv").stem if ch.isalnum() or ch in "-_")[:40] or "loggers"
    d = data_dir(c) / "uploads" / "loggers" / c["mode"]
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{stamp}_{safe}.csv"
    path.write_text(logger_val.to_text(parsed.rows))                     # only id, location, time, temperature kept
    path.with_suffix(".json").write_text(json.dumps({**parsed.meta, "uploaded_utc": stamp, "original_name": safe}))
    backup = data_dir(c) / "backups" / "loggers" / c["mode"]
    backup.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup / path.name)
    res = logger_val.compare(parsed, static_for(c["mode"]).grid, S.ta_by_date(c), date)
    note = ("Sample mode: the model is a synthetic city, so these metrics only test the pipeline."
            if data_source(c) == "synthetic" else "Compared with model 2 m air temperature at the nearest 100 m cell.")
    return tag(c, date, accepted=int(len(parsed.rows)), rejected=parsed.rejected, metadata=parsed.meta,
               stored_as=path.name, note=note, **res)


@app.get(f"{API}/export/zones.csv")
def export_zones(date: str, hour: int = Query(14, ge=0, le=23), scenario_id: str | None = None,
                 by: str = Query("temperature", pattern="^(temperature|risk)$")):
    c = S.cfg()
    rows = rank(_zone_rows(date, hour, scenario_id), by, None)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["rank", "zone_id", "name", "mean_ts_c", "peak_ts_c", "mean_ta_c", "population", "exposed_population",
                "risk", "date", "hour", "scenario", "data_source"])
    src, scen = data_source(c), scenario_id or "baseline"

    def safe(v):  # formula-injection guard for spreadsheet users (ward names come from user GeoJSON)
        return f"'{v}" if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    for r in rows:
        w.writerow([r["rank"], r["zone_id"], safe(r["name"]), r["mean_ts"], r["peak_ts"], r["mean_ta"], r["population"],
                    r["exposed"], r["risk"], date, hour, scen, src])
    name = f"urbanclime_zones_{date}_{hour:02d}00_{scen}_{src}.csv"
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Data-Source": src,
                             "X-Run-Id": S.run_id(c, date)})


@app.get(f"{API}/about")
def about():
    c = S.cfg()
    synthetic = data_source(c) == "synthetic"
    if synthetic:
        datasets = [{**SAMPLE_DATASET, "version": f"seed {c['sample']['seed']}"}]
    else:
        static = cache_dir(c) / "static"
        datasets = []
        for d in catalogue(c).values():
            item = {k: d[k] for k in ("name", "provides", "resolution", "date")}
            item["version"] = ", ".join(d["ids"])
            datasets.append(item)
        for name in ("fractions", "population"):
            try:
                datasets.append({"name": f"cached layer: {name}", "provides": read_sidecar(static / f'{name}.tif')
                                 .get("source", ""), "resolution": "100 m", "date": read_sidecar(static / f'{name}.tif')
                                 .get("created", ""), "version": ""})
            except FileNotFoundError:
                pass
    ml = S.ml_info(c)
    prm = load_params(params_path(c))
    return tag(c, datasets=datasets, reference_datasets=list(catalogue(c).values()) if synthetic else None,
               parameters=prm.to_dict(), shap=ml["shap"] if ml else [], ml_shipped=bool(ml and ml["shipped"]),
               risk_formula=RISK_FORMULA.format(w=c["risk"]["vulnerable_weight"]), overpass_ist=c["model"]["overpass_ist"],
               limits=LIMITS, method=METHOD_SUMMARY)


METHOD_SUMMARY = (
    "Each 100 m cell is a mix of up to six surfaces (roofs, paving, trees, low vegetation, bare ground, water). "
    "For each surface the model solves the surface energy balance every 10 minutes, forced by ERA5-Land weather: "
    "net radiation = sensible + latent + ground heat. Heat storage follows the force-restore method, turbulence uses "
    "Monin-Obukhov similarity. The cell surface temperature is the radiometric mean a satellite would see. Air "
    "temperature at 2 m comes from the surface excess through a log-profile coupling and a downwind mixing kernel. "
    "Parameters per surface class are calibrated against Landsat surface temperature (~10:20 IST), a LightGBM layer "
    "corrects remaining daytime residuals when it beats physics on held-out scenes, and night values are modelled only.")
LIMITS = [
    "Landsat passes ~10:20 IST only: night-time values are modelled, not satellite-observed.",
    "No anthropogenic heat or street-canyon radiation: night-time air heat islands are likely underestimated.",
    "100 m cells: results are neighbourhood-scale, not street- or building-scale.",
    "One overpass time cannot identify every parameter; unidentified parameters stay at literature priors.",
    "What-if results are model estimates with assumption ranges, not guarantees; large edits ignore feedbacks.",
    "Accuracy is only what the validation page shows; no other accuracy is claimed.",
]


# ------------------------------------------------------------------------------------------------ v2 modules

from app import routes_v2  # noqa: E402  (imports tag/APIError from this module, so it comes after them)

app.include_router(routes_v2.router)


# ------------------------------------------------------------------------------------------------ static frontend

DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return _err(404, "not_found", f"no API route /{path}")
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
