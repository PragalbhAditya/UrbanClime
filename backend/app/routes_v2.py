"""UrbanClime 2.0 API: decision-support modules on top of the v1 model outputs (same /api/v1 prefix).

provenance · hvi · comfort (+ point PET) · optimizer · forecast (+ history) · uncertainty · validation/errormap ·
datasets (+ integrity, GeoTIFF download) · assistant · actionplan · scenario rename / compare / export · loggers ·
background jobs. Every response goes through main.tag() (data_source, run_id, provenance).
Long computations run as ONE background job per kind (POST /jobs/{kind}, poll GET /jobs/{kind}); results are cached
under data/runs/<mode>/derived/. Mounted by app.main after its own routes.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
from fastapi import APIRouter, Query
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from analysis import actionplan as AP
from analysis import assistant as AI
from analysis import comfort as CF
from analysis import forecast as FC
from analysis import hvi as HV
from analysis import optimize as OP
from analysis import provenance as PV
from analysis import uncertainty as UN
from app import state as S
from app.main import API, LIMITS, APIError, _recompute, _whatif_json, _writable, _zone_rows, tag
from core.config import data_dir, data_source
from core.datasets import SAMPLE_DATASET, catalogue
from core.io import read_sidecar, verify
from core.log import kv, log
from core.paths import cache_dir, read_index, runs_dir
from model import whatif as W
from model.params import load as load_params
from model.run import day_surface, overpass_hour, params_path, served_day
from model.service import day_context, static_for
from model.zones import rank
from validation import errormap as EM

router = APIRouter(prefix=API, tags=["v2"])


def _key(c: dict, date: str | None = None) -> tuple:
    """Cache key that changes whenever the served runs change."""
    return c["mode"], str(c.get("place")), S.run_id(c, date) if date else S.run_id(c)


def _g(c: dict, a) -> np.ndarray:
    ny, nx = static_for(c["mode"]).grid.shape
    return np.asarray(a, float).reshape(ny, nx)


def _derived(c: dict, *parts: str):
    p = runs_dir(c) / "derived" / "/".join(parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _date(c: dict, date: str | None) -> str:
    date = date or S.dates(c)[0]["date"]
    S.check_date(c, date)
    return date


def _strip(r: dict) -> dict:
    return {k: v for k, v in r.items() if k not in ("polygon", "center", "fractions", "components")}


# ------------------------------------------------------------------------------------------------ jobs

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _start(kind: str, fn, **info) -> dict:
    with _jobs_lock:
        if _jobs.get(kind, {}).get("status") == "running":
            raise APIError(409, "busy", f"a {kind} job is already running; poll GET {API}/jobs/{kind}")
        job = _jobs[kind] = {"kind": kind, "status": "running", "step": "Starting",
                             "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **info}

    def run():
        try:
            job["result"] = fn(lambda step: job.update(step=step))
            job.update(status="done", step="Done")
        except Exception as e:  # noqa: BLE001 — reported to the client, logged in full
            log.exception(kv(stage="job", kind=kind, status="error"))
            job.update(status="error", message=str(e)[:300])
    threading.Thread(target=run, daemon=True).start()
    return job


class JobRequest(BaseModel):
    date: str | None = None
    hour: int = Field(14, ge=0, le=23)
    dta: float = Field(2.0, ge=-5, le=5, description="weather scenario: °C added to the day's air temperature")


@router.get("/jobs/{kind}")
def job_status(kind: str = PathParam(..., pattern="^(optimizer|forecast|history|weather)$")):
    return _jobs.get(kind, {"kind": kind, "status": "idle"})


@router.post("/jobs/{kind}", status_code=202)
def job_start(kind: str = PathParam(..., pattern="^(optimizer|forecast|history|weather)$"), req: JobRequest | None = None):
    c, req = S.cfg(), req or JobRequest()
    if kind == "optimizer":
        cx = S.ctx(_date(c, req.date))
        path = _tables_path(c, cx, req.hour)
        if path.exists():
            return {"kind": kind, "status": "done", "step": "Already computed", "date": cx.date, "hour": req.hour}
        ints = c["interventions"]["optimizer"]["intensity"]
        return _start(kind, lambda p: (OP.response_tables(cx, ints, req.hour, path, p), {"file": path.name})[1],
                      date=cx.date, hour=req.hour)
    _writable(c)
    if kind == "weather":
        date, dta = _date(c, req.date), round(req.dta, 1)
        if _weather_path(c, date, dta).exists():
            return {"kind": kind, "status": "done", "step": "Already computed", "date": date, "dta": dta}
        return _start(kind, lambda p: _weather_job(c, date, dta, p), date=date, dta=dta)
    if data_source(c) == "synthetic":
        raise APIError(400, "synthetic", "the forecast and station history need real data (MODE=real or a map view); "
                                         "the sample city is synthetic")
    if kind == "forecast":
        return _start(kind, lambda p: _forecast_job(c, p))
    if c.get("place"):
        raise APIError(400, "not_available", "station history is only wired for Patna airport (VEPT)")
    return _start(kind, lambda p: _history_job(c, p))


# ------------------------------------------------------------------------------------------------ provenance

@router.get("/provenance")
def provenance(date: str | None = None):
    c = S.cfg()
    return tag(c, _date(c, date), integrity_hint=f"{API}/datasets?verify_hashes=true")


# ------------------------------------------------------------------------------------------------ HVI

def _noise(c: dict) -> dict:
    """Measured hazard-input error (deg C) for the HVI Monte Carlo: held-out pattern RMSE (Ts), airport RMSE (Ta)."""
    if c.get("place"):
        chk = json.loads((runs_dir(c) / "place.json").read_text()).get("check") or {}
        return {"ts": float(chk.get("pattern_rmse") or 0), "ta": 0.0}
    rep, ml = S.report(c) or {}, S.ml_info(c) or {}
    pat = (ml.get("holdout_pattern") or {}).get("physics_ml" if ml.get("shipped") else "physics") or {}
    ta = ((rep.get("air") or {}).get("rmse_fitted") or {}).get("holdout")
    return {"ts": float((pat.get("anomaly_metrics") or {}).get("rmse") or 0), "ta": float(ta or 0)}


def _weights(c: dict, **over) -> tuple:
    w = {**c["hvi"]["weights"], **{k: v for k, v in over.items() if v is not None}}
    if any(v < 0 for v in w.values()) or sum(w.values()) <= 0:
        raise APIError(400, "bad_request", "HVI weights must be >= 0 and not all zero")
    tot = sum(w[k] for k in HV.COMPONENTS)
    return tuple(round(w[k] / tot, 4) for k in HV.COMPONENTS)


@lru_cache(maxsize=6)
def _hvi_cached(key: tuple, date: str, hour: int, wt: tuple):
    c, cx = S.cfg(), S.ctx(date)
    x = HV.Inputs(cx.ts_c[hour].ravel(), cx.ta_c[hour].ravel(), cx.st.pop, cx.st.vuln, cx.surface.fr)
    w = dict(zip(HV.COMPONENTS, wt))
    z = S.zones(c["mode"])
    res = HV.compute(x, w, z.labels, z.n, _noise(c), c["hvi"].get("draws", 200))
    return res, HV.zone_rows(res, x, z, w)


def hvi_for(c: dict, date: str, hour: int | None = None, wt: tuple | None = None):
    return _hvi_cached(_key(c, date), date, c["hvi"]["hour"] if hour is None else hour, wt or _weights(c))


@router.get("/hvi")
def hvi(date: str, hour: int | None = Query(None, ge=0, le=23), hazard: float | None = Query(None, ge=0),
        exposure: float | None = Query(None, ge=0), sensitivity: float | None = Query(None, ge=0),
        adaptive: float | None = Query(None, ge=0)):
    c = S.cfg()
    S.check_date(c, date)
    hour = c["hvi"]["hour"] if hour is None else hour
    wt = _weights(c, hazard=hazard, exposure=exposure, sensitivity=sensitivity, adaptive=adaptive)
    res, rows = hvi_for(c, date, hour, wt)
    nan_neg = lambda a: np.where(np.asarray(a) >= 0, a, np.nan)   # noqa: E731
    maps = {"hvi": S.envelope(_g(c, res["hvi"]), "int16", 0.001),
            "category": S.envelope(_g(c, nan_neg(res["category"])), "int16", 1),
            "dominant": S.envelope(_g(c, nan_neg(res["dominant"])), "int16", 1),
            "stability": S.envelope(_g(c, res["stability"]), "int16", 0.001),
            **{f"component_{k}": S.envelope(_g(c, np.where(res["valid"], res["components"][k], np.nan)), "int16", 0.001)
               for k in HV.COMPONENTS}}
    return tag(c, date, hour=hour, weights=dict(zip(HV.COMPONENTS, wt)), components=list(HV.COMPONENTS),
               labels=HV.LABELS, categories=HV.CATEGORIES, cuts=res["cuts"], maps=maps, zones=rows,
               sensitivity=res["sensitivity"], excluded=HV.EXCLUDED, valid_cells=int(res["valid"].sum()),
               indicators={k: sorted(v) for k, v in res["raw"].items()},
               note="Relative index: each indicator is a percentile rank among populated land cells of this area, "
                    "so HVI compares places with each other. It is not a probability of illness or death.")


# ------------------------------------------------------------------------------------------------ comfort

@lru_cache(maxsize=4)
def _comfort_cached(key: tuple, date: str, shade: bool) -> dict:
    return CF.day_comfort(S.ctx(date), shade)


def _utci_classes(u: np.ndarray, pop: np.ndarray, vuln: np.ndarray) -> list[dict]:
    out, hi = [], np.inf
    for lo, name in CF.UTCI_CLASSES:
        m = (u >= lo) & (u < hi)
        out.append({"name": name, "min_c": lo, "max_c": None if hi == np.inf else hi, "cells": int(m.sum()),
                    "population": int(round(float(pop[m].sum()))), "vulnerable": int(round(float(vuln[m].sum())))})
        hi = lo
    return out


@router.get("/comfort")
def comfort(date: str, hour: int = Query(14, ge=0, le=23), shade: bool = False):
    c = S.cfg()
    S.check_date(c, date)
    cm = _comfort_cached(_key(c, date), date, shade)
    st = static_for(c["mode"])
    u = cm["utci"]
    umax = np.where(np.isfinite(u).any(0), np.nanmax(np.where(np.isfinite(u), u, -np.inf), 0), np.nan)
    w = st.pop / max(float(st.pop.sum()), 1.0)
    return tag(c, date, hour=hour, shade=shade,
               maps={"utci": S.envelope(_g(c, u[hour])), "tmrt": S.envelope(_g(c, cm["tmrt"][hour])),
                     "utci_max": S.envelope(_g(c, umax))},
               classes=_utci_classes(u[hour], st.pop, st.vuln), classes_daily_max=_utci_classes(umax, st.pop, st.vuln),
               hourly_pop_mean_utci=[round(float(np.nansum(u[h] * w) / max(np.sum(w[np.isfinite(u[h])]), 1e-9)), 2)
                                     for h in range(24)],
               outside_validity_share=round(float(np.isnan(u[hour]).mean()), 4),
               method="Tmrt: ERA5-HEAT formulation (Di Napoli et al. 2020) with Erbs diffuse split, cell surface "
                      "temperature and albedo; UTCI: pythermalcomfort (Bröde et al. 2012 scale), wind clipped to "
                      "0.5 m/s; NaN where inputs leave UTCI's validity range (never extrapolated). "
                      + ("Shade: direct beam removed." if shade else "Sun-exposed pedestrian."),
               note="Thermal comfort is modelled, not measured: it combines modelled air and surface temperature "
                    "with reanalysis humidity, wind and radiation.")


@router.get("/comfort/point")
def comfort_point(date: str, lon: float, lat: float, hour: int = Query(14, ge=0, le=23)):
    c = S.cfg()
    S.check_date(c, date)
    st = static_for(c["mode"])
    w, s_, e, n = st.grid.bounds_lonlat()
    r, col = st.grid.rowcol_lonlat(lon, lat) if (w <= lon <= e and s_ <= lat <= n) else (-1, -1)
    if not (0 <= r < st.grid.ny and 0 <= col < st.grid.nx):
        raise APIError(400, "outside", "point is outside the modelled area")
    i = int(r * st.grid.nx + col)
    cx = S.ctx(date)
    ta = float(cx.ta_c[hour].ravel()[i])
    out = {}
    for shade in (False, True):
        cm = _comfort_cached(_key(c, date), date, shade)
        t_mrt, rh, wnd, p = (float(cm[k][hour, i]) for k in ("tmrt", "rh", "wind10", "p_hpa"))
        u = float(cm["utci"][hour, i])
        out["shade" if shade else "sun"] = {
            "tmrt_c": round(t_mrt, 1), "utci_c": None if np.isnan(u) else round(u, 1),
            "utci_category": None if np.isnan(u) else CF.category(u), "pet_c": round(CF.pet(ta, t_mrt, wnd, rh, p), 1)}
    return tag(c, date, hour=hour, lon=lon, lat=lat, cell=i, ts_c=round(float(cx.ts_c[hour].ravel()[i]), 1),
               ta_c=round(ta, 1), rh_pct=round(rh, 0), wind10_ms=round(wnd, 1), **out,
               pet_person=CF.PET_PERSON, note="PET for a standing 35-year-old, 75 kg, 1.75 m, 0.5 clo (steady state).")


# ------------------------------------------------------------------------------------------------ optimizer

def _tables_path(c: dict, cx, hour: int):
    ints = c["interventions"]["optimizer"]["intensity"]
    return _derived(c, "optimizer") / f"{cx.date}_{hour:02d}_{OP.table_key(cx, ints, hour)}.npz"


@lru_cache(maxsize=2)
def _tables(path: str, mtime: float) -> dict:
    return OP.response_tables(None, {}, 0, cache=Path(path))   # cache hit: ctx unused


_last_plan: dict[str, dict] = {}


class Caps(BaseModel):
    water_lpd: float | None = Field(None, ge=0)
    area_m2: float | None = Field(None, ge=0)
    canopy_m2: float | None = Field(None, ge=0)
    maintenance: float | None = Field(None, ge=0)
    max_zones: int | None = Field(None, ge=1)


class OptimizeRequest(BaseModel):
    date: str
    hour: int = Field(14, ge=0, le=23)
    budget: float = Field(..., gt=0, description="capital budget in the configured currency")
    types: list[Literal["trees", "park", "water", "cool_roof", "green_roof", "depave", "greening"]] | None = None
    zone_ids: list[str] | None = Field(None, max_length=5000)
    caps: Caps = Field(default_factory=Caps)


@router.post("/optimizer")
def optimizer(req: OptimizeRequest):
    c = S.cfg()
    cx = S.ctx(req.date)
    path = _tables_path(c, cx, req.hour)
    if not path.exists():
        raise APIError(409, "needs_precompute", f"response tables for {req.date} {req.hour:02d}:00 are not computed yet: "
                       f"POST {API}/jobs/optimizer first (a few minutes, once per day and hour)",
                       {"date": req.date, "hour": req.hour})
    resp = _tables(str(path), path.stat().st_mtime)
    iv = c["interventions"]
    res_h, rows = hvi_for(c, req.date)
    zone_hvi = {r["zone_id"]: r["hvi"] for r in rows}
    z, st = S.zones(c["mode"]), cx.st
    sc = OP.zone_scores(cx, resp, z, st.pop, res_h["hvi"], req.hour, st.grid.cell ** 2, iv["unit_cost"])
    allowed = np.ones((z.n, len(W.TYPES)), bool)
    if req.types:
        allowed[:, [j for j, t in enumerate(W.TYPES) if t not in req.types]] = False
    if req.zone_ids:
        allowed[~np.isin(np.array(z.ids), req.zone_ids)] = False
    plans = OP.plans(sc, allowed, req.budget, req.caps.model_dump())
    base = dict(hour=req.hour, budget=req.budget, currency=iv.get("currency", "INR"), cost_source=iv["cost_source"],
                intensities=iv["optimizer"]["intensity"],
                notes=["Benefit = residents of cells whose modelled 2 m air temperature drops by ≥ 0.1 °C at the "
                       "scoring hour of this day; a modelled estimate, not a health outcome.",
                       "Ranges = low/high-effect assumption sets (shade, irrigation, albedo, evaporation).",
                       "Each zone receives at most one intervention at the configured intensity.",
                       "Water = added evapotranspiration from the model's latent heat flux (rainfall not counted)."])
    if not plans:
        return tag(c, req.date, available=False, plans={}, **base,
                   note="No feasible plan: the budget is below the cheapest zone, or the constraints exclude every option.")
    out = {}
    for name, x in plans.items():
        d = OP.describe(cx, resp, z, x, sc, st.pop, st.vuln, res_h["category"], zone_hvi, base["currency"])
        d_ta, d_ts = OP.plan_fields(cx, resp, z, x, sc)
        out[name] = {"label": OP.PLAN_LABELS[name], **d, "delta_ta": S.envelope(_g(c, d_ta), "int16", 0.001),
                     "delta_ts": S.envelope(_g(c, d_ts), "int16", 0.01)}
    best = out["max_cooling"]
    _last_plan[c["mode"]] = {"available": True, "objective": "max_cooling", "budget": req.budget,
                             "run_id": S.run_id(c, req.date), "date": req.date,
                             "plan": {k: v for k, v in best.items() if k not in ("delta_ta", "delta_ts", "label")} |
                             {"allocation": [_strip(a) for a in best["allocation"]]}}
    return tag(c, req.date, available=True, plans=out, **base)


# ------------------------------------------------------------------------------------------------ forecast

def _forecast_dir(c: dict):
    return _derived(c, "forecast")


def _forecast_job(c: dict, progress) -> dict:
    from pipeline.opendata import http_json
    st, z = static_for(c["mode"]), S.zones(c["mode"])
    prm = load_params(params_path(c))
    fc, tz = c["forecast"], c["aoi"].get("tz", "Asia/Kolkata")
    progress("Downloading the weather forecast (Open-Meteo)")
    df, meta = FC.forecast_table(c["aoi"]["bbox"], fc["days"], fc["past_days"], http_json)
    d = _forecast_dir(c)
    df.to_csv(d / "forcing.csv", index=False)
    today = dt.datetime.now(ZoneInfo(tz)).date()
    days = [(today + dt.timedelta(days=i)).isoformat() for i in range(fc["days"])]
    progress(f"Running the model and UTCI for {len(days)} days")
    out = FC.run_outlook(c, st, prm, day_surface(c, days[0], st), z, d / "forcing.csv", meta, days, tz)
    maps = {}
    for day in out["days"]:
        maps[f"{day['date']}|utci_max"] = day.pop("utci_max")
        maps[f"{day['date']}|ta_max"] = day.pop("ta_max")
    np.savez_compressed(d / "maps.npz", **maps)
    rid = "fc-" + hashlib.sha256(f"{meta['issued_utc']}|{c['aoi']['bbox']}".encode()).hexdigest()[:8]
    res = {"days": out["days"], "weather": meta, "run_id": rid, "disclaimer": FC.DISCLAIMER, "tz": tz,
           "model": "calibrated physics only (the ML layer is trained on Landsat days, not forecasts)",
           "skill": _skill(c, today, progress)}
    FC.save_json(d / "latest.json", res)
    return {"run_id": rid, "days": days}


def _skill(c: dict, today: dt.date, progress) -> dict:
    """Measured skill of the forecast weather at the airport (needs the METAR history; Patna only)."""
    hp = _history_path(c)
    if c.get("place") or not hp.exists():
        return {"available": False, "note": "Not scored: needs the airport record (Heat Forecast → download history)."}
    from pipeline.opendata import http_json
    progress("Scoring archived forecasts against the airport record")
    end = f"{today.year if today >= dt.date(today.year, 6, 30) else today.year - 1}-06-30"
    try:
        arch = http_json(FC.skill_url(c["airport"]["lat"], c["airport"]["lon"], "2022-03-01", end,
                                      c["aoi"].get("tz", "Asia/Kolkata")), timeout=120)
        return FC.skill(arch, FC.daily_max(hp.read_text(), c["aoi"].get("tz", "Asia/Kolkata")))
    except Exception as e:      # the outlook stands without its score; say why
        return {"available": False, "note": f"Not scored this time: {e}"}


def forecast_summary(c: dict) -> dict:
    p = runs_dir(c) / "derived" / "forecast" / "latest.json"
    if not p.exists():
        return {"available": False}
    res = json.loads(p.read_text())
    days = [{k: v for k, v in d.items() if k != "priority_zones"} | {"priority_zones": [_strip(z) for z in
                                                                                         d["priority_zones"]]}
            for d in res["days"]]
    return {"available": True, **{k: v for k, v in res.items() if k != "days"}, "days": days}


@lru_cache(maxsize=2)
def _lw(key: tuple):
    return FC.lw_check(sorted((cache_dir(S.cfg()) / "forcing").glob("*.csv")))


@router.get("/forecast")
def forecast(day: int = Query(0, ge=0, le=15)):
    c = S.cfg()
    p = _forecast_dir(c) / "latest.json"
    if not p.exists():
        return tag(c, available=False, disclaimer=FC.DISCLAIMER,
                   note=f"No outlook computed yet: POST {API}/jobs/forecast (needs internet; real data only).")
    res = json.loads(p.read_text())
    if day >= len(res["days"]):
        raise APIError(400, "bad_request", f"day must be < {len(res['days'])}")
    npz = np.load(_forecast_dir(c) / "maps.npz")
    d = res["days"][day]["date"]
    return tag(c, available=True, day=day, **res,
               maps={"utci_max": S.envelope(_g(c, npz[f"{d}|utci_max"])), "ta_max": S.envelope(_g(c, npz[f"{d}|ta_max"]))},
               lw_check=_lw(_key(c)) if data_source(c) == "real" else None, classes=[
                   {"name": n, "min_c": lo} for lo, n in CF.UTCI_CLASSES])


# ------------------------------------------------------------------------------------------------ weather scenario

def _weather_path(c: dict, date: str, dta: float) -> Path:
    return _derived(c, "weather") / f"{date}_{dta:+.1f}.json"


def _weather_job(c: dict, date: str, dta: float, progress) -> dict:
    st, z = static_for(c["mode"]), S.zones(c["mode"])
    prm, tz = load_params(params_path(c)), c["aoi"].get("tz", "Asia/Kolkata")
    src, out = cache_dir(c) / "forcing" / f"{date}.csv", _weather_path(c, date, dta)
    warm = out.with_suffix(".forcing.csv")
    FC.warmer_forcing(src, warm, dta)
    surf = day_surface(c, date, st)
    try:
        progress("Modelling the day as it was (physics only)")
        base = FC.run_outlook(c, st, prm, surf, z, src, {}, [date], tz)["days"][0]
        progress(f"Modelling the same day {dta:+.1f} °C warmer")
        scen = FC.run_outlook(c, st, prm, surf, z, warm, {}, [date], tz)["days"][0]
    finally:
        warm.unlink(missing_ok=True)
    np.savez_compressed(out.with_suffix(".npz"), utci_max=scen.pop("utci_max"),
                        ta_max_change=scen.pop("ta_max") - base.pop("ta_max"))
    base.pop("utci_max")
    keep = ("max_ta_c", "mean_max_ta_c", "max_utci_c", "peak_hour", "categories", "top_category", "advice")
    FC.save_json(out, {"date": date, "dta": dta, "assumptions": FC.WARMER_ASSUMPTIONS,
                       "base": {k: base[k] for k in keep}, "scenario": {k: scen[k] for k in keep}})
    return {"date": date, "dta": dta}


@router.get("/weather-scenario")
def weather_scenario(date: str | None = None, dta: float = Query(2.0, ge=-5, le=5)):
    c = S.cfg()
    date, dta = _date(c, date), round(dta, 1)
    p = _weather_path(c, date, dta)
    if not p.exists():
        raise APIError(409, "needs_precompute", f"the {dta:+.1f} °C scenario for {date} is not computed yet: "
                       f"POST {API}/jobs/weather first (about a minute)", {"date": date, "dta": dta})
    npz = np.load(p.with_suffix(".npz"))
    res = {k: v for k, v in json.loads(p.read_text()).items() if k != "date"}
    return tag(c, date, **res, maps={
        "utci_max": S.envelope(_g(c, npz["utci_max"])), "ta_max_change": S.envelope(_g(c, npz["ta_max_change"]))},
        classes=[{"name": n, "min_c": lo} for lo, n in CF.UTCI_CLASSES])


def _history_path(c: dict):
    return data_dir(c) / "ground" / "vept_history.csv"


def _history_job(c: dict, progress) -> dict:
    from pipeline.airport import iem_url
    from pipeline.opendata import http
    today = dt.date.today()
    parts = []
    for y in range(2000, today.year + 1):     # one year per request: a single 26-year request gets cut off mid-stream
        progress(f"Downloading the Patna airport METAR record (IEM), {y}")
        end = today.isoformat() if y == today.year else f"{y + 1}-01-01"
        body = http(iem_url("VEPT", f"{y}-01-01", end), timeout=120, tries=3).decode().splitlines()
        parts += body if not parts else body[1:]          # keep the CSV header once
    text = "\n".join(parts) + "\n"
    p = _history_path(c)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return {"rows": text.count("\n"), "file": p.name}


@lru_cache(maxsize=2)
def _history_cached(path: str, mtime: float, tz: str) -> dict:
    return FC.history(open(path).read(), tz)


def history_summary(c: dict) -> dict:
    p = _history_path(c)
    if c.get("place") or not p.exists():
        return {"available": False, "note": "No station history downloaded (POST /jobs/history, Patna only)."}
    return _history_cached(str(p), p.stat().st_mtime, c["aoi"].get("tz", "Asia/Kolkata"))


@router.get("/forecast/history")
def forecast_history():
    c = S.cfg()
    return tag(c, **history_summary(c))


# ------------------------------------------------------------------------------------------------ validation lab

@lru_cache(maxsize=2)
def _errormap_cached(key: tuple) -> dict:
    c = S.cfg()
    rep = S.report(c)
    if rep is None or c.get("place"):
        return {"available": False, "note": "No held-out Landsat days here: Patna's parameters are transferred "
                                            "without calibration." if c.get("place") else "No calibration run yet."}
    runs, st = S.latest(c)["runs"], static_for(c["mode"])
    prm = load_params(params_path(c))

    def ctx_for(d):     # held-out days without a stored run are computed exactly as run_date would serve them
        if d in runs:
            return day_context(c["mode"], d)
        return SimpleNamespace(ts_c=served_day(c, d, st, prm)[0], overpass_hour=overpass_hour(c))
    return EM.compute(c, st, ctx_for, rep["split"]["holdout"], rep["split"]["train"])


def errormap_summary(c: dict) -> dict:
    em = _errormap_cached(_key(c))
    return {k: v for k, v in em.items() if k not in ("mean_residual", "count", "scatter")}


@router.get("/validation/errormap")
def errormap():
    c = S.cfg()
    em = _errormap_cached(_key(c))
    rep, ml = S.report(c), S.ml_info(c)
    body = {k: v for k, v in em.items() if k not in ("mean_residual", "count")}
    if em.get("available"):
        body["maps"] = {"mean_residual": S.envelope(_g(c, em["mean_residual"])),
                        "count": S.envelope(_g(c, em["count"]), "int16", 1)}
        pat = lambda d: ((d or {}).get("anomaly_metrics") or {}).get("rmse")   # noqa: E731
        ph = rep.get("pattern_holdout") or {}
        body["ablation"] = [
            {"stage": "Physics, literature parameters (prior)", **rep["metrics"]["prior"]["holdout"],
             "pattern_rmse": pat(ph.get("prior"))},
            {"stage": "Physics, calibrated", **rep["metrics"]["calibrated"]["holdout"]["all"],
             "pattern_rmse": pat(ph.get("calibrated"))},
            *([{"stage": "Physics + ML residual (as evaluated)", **ml["holdout"]["physics_ml"],
                "pattern_rmse": pat(ml["holdout_pattern"]["physics_ml"])}] if ml else []),
            {"stage": "Served maps (what the app shows)", **em["pooled"], "pattern_rmse": em["pooled_pattern_rmse"]}]
        body["split"] = {"train": rep["split"]["train"], "holdout": rep["split"]["holdout"],
                         "rule": "every n-th scene by date is held out; held-out scenes are never used for fitting"}
    notice = ("Sample mode: SYNTHETIC scenes generated by the sample truth model — tests the pipeline only."
              if data_source(c) == "synthetic" else
              "Real Landsat 8/9 surface temperature (QA-masked), held-out days only, model at the 10:20 IST overpass.")
    return tag(c, notice=notice, **body)


# ------------------------------------------------------------------------------------------------ uncertainty

@router.get("/uncertainty")
def uncertainty(date: str):
    c = S.cfg()
    S.check_date(c, date)
    cx = S.ctx(date)
    em = _errormap_cached(_key(c))
    if em.get("available"):
        ts_map, table = UN.ts_uncertainty(em, cx.surface.fr.argmax(0))
        ts_note = "Held-out Landsat RMSE of each cell's dominant land cover (served model, ~10:20 IST)."
    else:
        ts_map, table, ts_note = np.full(cx.st.n, np.nan), {}, em.get("note", "")
    rep = S.report(c) or {}
    ta_rmse = ((rep.get("air") or {}).get("rmse_fitted") or {}).get("holdout")
    dq = UN.data_quality(c, cx.st)
    ex = UN.extrapolation(cx)
    return tag(c, date, maps={"ts_day_rmse": S.envelope(_g(c, ts_map)),
                              "data_quality": S.envelope(_g(c, dq["score"]), "int16", 0.1),
                              "dq_thermal": S.envelope(_g(c, dq["indicators"]["thermal"]), "int16", 0.001),
                              "dq_optical": S.envelope(_g(c, dq["indicators"]["optical"]), "int16", 1),
                              "extrapolation": S.envelope(_g(c, ex["flag"].astype(float)), "int16", 1)},
               ts_day={"by_class_rmse": table, "note": ts_note},
               ts_night={"note": "Not validated: no night-time satellite pass and no street-level loggers yet."},
               ta={"rmse": ta_rmse, "note": "Uniform: one airport station measures air temperature, so how the error "
                                            "varies in space is unknown until loggers are deployed." if ta_rmse else
                   "Not validated here."},
               extrapolation={"share": round(float(ex["flag"].mean()), 4), "features": ex["features"], "note": ex["note"]},
               data_quality={"n_scenes": dq["n_scenes"], "definitions": dq["definitions"],
                             "mean_score": round(float(np.nanmean(dq["score"])), 1),
                             "not_scored": "population (HRSL does not separate 'nobody' from 'no data')"},
               distinction="Model uncertainty = how wrong a number is likely to be (measured on held-out data). Data "
                           "quality = how well the inputs observed a place. A cell can have good data and a large "
                           "model error, or the reverse.")


# ------------------------------------------------------------------------------------------------ datasets

LAYER_RE = re.compile(r"^(static/[a-z_]+|scene/\d{4}-\d{2}-\d{2}|run/\d{4}-\d{2}-\d{2}/(ts|ta|ts_physics))$")


def _layer_path(c: dict, layer: str):
    kind, rest = layer.split("/", 1)
    if kind == "static":
        return cache_dir(c) / "static" / f"{rest}.tif"
    if kind == "scene":
        return cache_dir(c) / "scenes" / f"{rest}.tif"
    date, var = rest.split("/")
    return runs_dir(c) / date / f"{var}.tif"


@router.get("/datasets")
def datasets(verify_hashes: bool = False):
    c = S.cfg()
    files = []
    for p in sorted((cache_dir(c) / "static").glob("*.tif")):
        side = read_sidecar(p)
        files.append({"layer": f"static/{p.stem}", "source": side.get("source"), "created": side.get("created"),
                      "bytes": p.stat().st_size, "integrity": verify(p) if verify_hashes else None})
    try:
        scenes = read_index(c).get("scenes", [])
    except FileNotFoundError:
        scenes = []
    for s in scenes:
        p = _layer_path(c, f"scene/{s['date']}")
        if p.exists():
            files.append({"layer": f"scene/{s['date']}", "source": s.get("item") or ("synthetic" if s.get("synthetic")
                                                                                     else "Landsat"),
                          "created": s.get("time_utc"), "bytes": p.stat().st_size, "valid_fraction": s.get("valid_fraction"),
                          "integrity": verify(p) if verify_hashes else None})
    runs = [{"date": d, "run_id": rid, "layers": [f"run/{d}/{v}" for v in ("ts", "ta", "ts_physics")]}
            for d, rid in S.latest(c)["runs"].items()]
    cat = ([{**SAMPLE_DATASET, "version": f"seed {c['sample']['seed']}"}] if data_source(c) == "synthetic"
           else list(catalogue(c).values()))
    return tag(c, catalogue=cat, files=files, runs=runs, download=f"{API}/datasets/download?layer=<layer>",
               integrity_note="sha256 recorded when a layer is written (v2+); 'unrecorded' = cached before v2, "
                              "'mismatch' = the file changed after it was written.")


@router.get("/datasets/download")
def dataset_download(layer: str):
    c = S.cfg()
    if not LAYER_RE.match(layer):
        raise APIError(400, "bad_request", "layer must look like static/<name>, scene/<date> or run/<date>/<ts|ta|ts_physics>")
    p = _layer_path(c, layer)
    if not p.exists():
        raise S.NotFound(f"no layer {layer}")
    src = data_source(c)
    return FileResponse(p, media_type="image/tiff", filename=f"urbanclime_{src}_{layer.replace('/', '_')}.tif",
                        headers={"X-Data-Source": src})


# ------------------------------------------------------------------------------------------------ assistant & report

def facts(c: dict, date: str, hour: int = 14) -> dict:
    prov = PV.block(c, date)
    run = {"run_id": S.run_id(c, date), "date": date, **{k: prov[k] for k in ("data_mode", "data_source", "synthetic",
                                                                                "grid_m", "resolution_note")},
           "aoi": prov["aoi"]["name"], "model_version": prov["model"]["version"], "sources": prov.get("sources", [])}
    _, rows = hvi_for(c, date)
    em = errormap_summary(c)
    return {
        "run": run, "hour": hour, "accuracy": S.uncertainty(c),
        "hotspots": [_strip(r) for r in rank(_zone_rows(date, hour, None), "temperature", 10)],
        "hvi": {"top": [_strip(r) for r in rows[:10]], "n_zones": len(rows), "excluded_indicators": HV.EXCLUDED,
                "note": "Relative ranking within the area; not a probability of illness or death."},
        "validation": {k: em[k] for k in ("pooled", "pooled_pattern_rmse", "baselines", "by_class", "days") if k in em}
        if em.get("available") else {"available": False},
        "forecast": forecast_summary(c), "optimizer": _last_plan.get(c["mode"], {"available": False}),
        "history": {k: v for k, v in history_summary(c).items() if k != "hottest"},
        "interventions": {"types": list(W.TYPES), "cost_note": c["interventions"]["cost_source"],
                          "literature": W.LITERATURE},
        "limitations": LIMITS,
    }


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    date: str | None = None
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)


@router.post("/assistant")
def assistant(req: AskRequest):
    c = S.cfg()
    date = _date(c, req.date)
    f = facts(c, date)
    res = AI.answer(req.question, f, [h.model_dump() for h in req.history])
    return tag(c, date, **res, facts_sections=sorted(f))


def _area(c: dict, date: str, rows: list[dict], zone_id: str | None) -> dict:
    """Residents, land cover and buildings of the whole area, or of one populated zone (an area report)."""
    z, sf = S.zones(c["mode"]), S.ctx(date).surface
    hit = [r for r in rows if r["zone_id"] == zone_id] if zone_id else rows
    if zone_id and not hit:
        raise S.NotFound(f"no populated zone {zone_id!r} on {date}")
    m = z.labels == z.ids.index(zone_id) if zone_id else z.labels >= 0
    fr, built = sf.fr[:, m], sf.fr[0, m] > 0.02
    return {"name": hit[0]["name"] if zone_id else c["aoi"]["name"], "zone": hit[0] if zone_id else None,
            "km2": round(int(m.sum()) * (c["aoi"]["cell_size_m"] / 1000) ** 2, 1),
            "fractions": {k: float(fr[j].mean()) for j, k in enumerate(("roof", "paved", "tree", "lowveg", "bare", "water"))},
            "building_height_m": round(float(np.nanmedian(sf.height[m][built])), 1) if built.any() else None,
            "ndvi": round(float(np.nanmean(sf.ndvi[m])), 2),
            **{k: sum(r[k] for r in hit) for k in ("population", "vulnerable", "exposed_high", "vulnerable_high")}}


@router.get("/actionplan")
def actionplan(date: str | None = None, zone_id: str | None = Query(None, max_length=64)):
    c = S.cfg()
    date = _date(c, date)
    f = facts(c, date)
    _, rows = hvi_for(c, date)
    area = _area(c, date, rows, zone_id)
    return tag(c, date, title=f"{c['aoi']['name']} Heat Action Intelligence" + (f": {area['name']}" if zone_id else ""),
               generated_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), zone_id=zone_id,
               zones=[{"zone_id": r["zone_id"], "name": r["name"], "category": r["category"]} for r in rows],
               sections=AP.build(f, rows, errormap_summary(c), history_summary(c), area))


# ------------------------------------------------------------------------------------------------ scenarios & loggers

class RenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)


@router.patch("/scenarios/{sid}")
def rename_scenario(sid: str, req: RenameRequest):
    c = S.cfg()
    _writable(c)
    if not S.store().rename(c["mode"], sid, req.name.strip()):
        raise S.NotFound(f"unknown saved scenario {sid}")
    return tag(c, scenario_id=sid, name=req.name.strip())


COMPARE_KEYS = ("type", "intensity", "area_km2", "peak_hour", "mean_delta_c", "peak_delta_c", "range_c", "water",
                "benefit", "cost", "low_confidence")


@router.get("/scenario-comparison")
def compare_scenarios(ids: str = Query(..., description="comma-separated scenario ids (2-6)")):
    c = S.cfg()
    sids = [s for s in ids.split(",") if s][:6]
    if len(sids) < 2:
        raise APIError(400, "bad_request", "give at least two scenario ids")
    names = {s["scenario_id"]: s["name"] for s in S.store().list(c["mode"])}
    items = []
    for sid in sids:
        res = S.store().get_recent(sid) or _recompute(sid)
        items.append({"scenario_id": sid, "name": names.get(sid), "date": res["date"],
                      **{k: res[k] for k in COMPARE_KEYS}})
    return tag(c, items=items)


@router.get("/scenarios/{sid}/export")
def export_scenario(sid: str):
    c = S.cfg()
    res = S.store().get_recent(sid) or _recompute(sid)
    body = _whatif_json(c, res)
    body["request"] = S.store().request(c["mode"], sid)
    return Response(json.dumps(body, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="urbanclime_scenario_{sid}.json"',
                             "X-Data-Source": data_source(c)})


@router.get("/loggers")
def loggers():
    c = S.cfg()
    d = data_dir(c) / "uploads" / "loggers" / c["mode"]
    items = []
    for p in sorted(d.glob("*.csv")) if d.exists() else []:
        meta = p.with_suffix(".json")
        items.append({"file": p.name, "rows": max(p.read_text().count("\n") - 1, 0), "bytes": p.stat().st_size,
                      "metadata": json.loads(meta.read_text()) if meta.exists() else {}})
    return tag(c, items=items)
