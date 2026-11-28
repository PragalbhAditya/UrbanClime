"""Model any map view: the same open data and physics as real mode, for the box the user is looking at.

Inputs come from the no-login mirrors in pipeline.opendata. Parameters are NOT re-fitted: the Patna calibration
(data/runs/real/calibration/params.json) is transferred as is, the ML layer is not used, and there is no airport
check, so results for a place are physics-only and unvalidated there. Each place has its own cache
(data/cache/real/<key>/) and runs (data/runs/places/<id>/); a place already built switches instantly.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import urllib.parse
from zoneinfo import ZoneInfo

from core.config import load_config, place_config
from core.grid import grid_for
from core.io import write_json
from core.log import kv, log
from core.paths import cache_dir, read_index, runs_dir

MAX_KM2 = 400.0      # about the Patna AOI (26 x 13 km): one place builds in minutes on a laptop
MIN_KM = 3.0         # at least a few 1 km zones


class PlaceError(Exception):
    pass


def make_place(bbox, name: str | None = None) -> dict:
    """Snap a map view [lon_min, lat_min, lon_max, lat_max] to a buildable box: shrunk around its centre to
    MAX_KM2, grown to MIN_KM a side. Pure (no network)."""
    w, s, e, n = (float(v) for v in bbox)
    if not (-180 <= w < e <= 180 and -60 <= s < n <= 75):
        raise PlaceError("the view must lie between 60° S and 75° N (Landsat and population coverage)")
    lon, lat = (w + e) / 2, (s + n) / 2
    kx, ky = 111.32 * math.cos(math.radians(lat)), 110.57          # km per degree
    wk, hk = (e - w) * kx, (n - s) * ky
    f = min(1.0, math.sqrt(MAX_KM2 / (wk * hk)))
    hw, hh = max(wk * f, MIN_KM) / 2 / kx, max(hk * f, MIN_KM) / 2 / ky
    box = [round(lon - hw, 4), round(lat - hh, 4), round(lon + hw, 4), round(lat + hh, 4)]
    zone = int((lon + 180) // 6) + 1
    return {"id": hashlib.sha256(json.dumps(box).encode()).hexdigest()[:10], "bbox": box,
            "name": (name or f"{abs(lat):.3f}° {'N' if lat >= 0 else 'S'}, {abs(lon):.3f}° {'E' if lon >= 0 else 'W'}")[:80],
            "crs": f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"}


def time_zone(lat: float, lon: float) -> str:
    """IANA zone from Open-Meteo (the weather source already used); a whole-hour offset zone if that fails."""
    from pipeline.opendata import OPEN_METEO, http_json
    try:
        q = {"latitude": round(lat, 3), "longitude": round(lon, 3), "start_date": "2024-01-01", "end_date": "2024-01-01",
             "hourly": "temperature_2m", "timezone": "auto"}
        tz = http_json(f"{OPEN_METEO}?{urllib.parse.urlencode(q)}", timeout=30, tries=2)["timezone"]
        ZoneInfo(tz)
        return tz
    except Exception as e:  # noqa: BLE001
        off = round(lon / 15)
        log.info(kv(stage="place_tz", fallback=off, error=str(e)[:80]))
        return "UTC" if off == 0 else f"Etc/GMT{-off:+d}"          # Etc/ signs are inverted


def saved(place_id: str) -> dict | None:
    """The stored record of a place that finished building, else None."""
    d = runs_dir({**load_config(), "place": place_id}) / "place.json"
    if not d.exists() or not (d.parent / "latest.json").exists():
        return None
    return json.loads(d.read_text())


def _overpass_local(scenes: list[dict], tz: str) -> str:
    mins = [t.hour * 60 + t.minute for t in (dt.datetime.fromisoformat(s["time_utc"].replace("Z", "+00:00"))
                                             .astimezone(ZoneInfo(tz)) for s in scenes)]
    m = round(sum(mins) / len(mins))
    return f"{m // 60:02d}:{m % 60:02d}"


def landsat_check(cfg: dict, dates: list[str]) -> dict:
    """Model Ts at the overpass vs this place's own Landsat LST. Nothing here was fitted to these scenes (Patna
    parameters), so it is an honest out-of-area test: absolute error, and the pattern error with each day's mean
    offset removed."""
    import numpy as np

    from core.io import read_layer
    hh, mm = cfg["model"]["overpass_ist"].split(":")
    h = int(hh) + int(mm) / 60
    errs, pats = [], []
    for d in dates:
        ts = read_layer(runs_dir(cfg) / d / "ts.tif")[0]
        obs = read_layer(cache_dir(cfg) / "scenes" / f"{d}.tif")[0][0]
        mod = ts[int(h)] + (h - int(h)) * (ts[int(h) + 1] - ts[int(h)])
        ok = np.isfinite(obs) & np.isfinite(mod)
        e = mod[ok] - obs[ok]
        errs.append(e)
        pats.append(e - e.mean())
    e, a = np.concatenate(errs), np.concatenate(pats)
    return {"days": len(dates), "cells": int(e.size), "rmse": round(float(np.sqrt((e ** 2).mean())), 2),
            "bias": round(float(e.mean()), 2), "pattern_rmse": round(float(np.sqrt((a ** 2).mean())), 2)}


def build_place(p: dict, progress=lambda step: None) -> dict:
    """Download inputs and run 24 h maps for every clear day of `p` (from make_place). Returns the finished record."""
    if done := saved(p["id"]):
        return done
    from model import params as P
    from model.run import load_static, params_path, run_date
    from pipeline import opendata
    lon, lat = (p["bbox"][0] + p["bbox"][2]) / 2, (p["bbox"][1] + p["bbox"][3]) / 2
    p = {**p, "tz": time_zone(lat, lon)}
    cfg = place_config(p)
    progress("Downloading land cover, buildings, heights, elevation, population, Landsat and weather (a few minutes)")
    opendata.build(cfg, cache_dir(cfg), grid_for(cfg))
    idx = read_index(cfg)
    if not idx["scenes"]:
        raise PlaceError("no clear Landsat scene covers this whole view in the warm season of 2021–2025; "
                         "pan a little or zoom in and try again")
    p = {**p, "overpass_local": _overpass_local(idx["scenes"], p["tz"])}
    cfg = place_config(p)
    base = {**load_config(), "mode": "real"}
    prm = P.load(params_path(base))                     # Patna's calibrated parameters, transferred
    prm.meta = {**prm.meta, "transferred_from": "Patna calibration (not re-fitted for this place)"}
    write_json(params_path(cfg), prm.to_dict())
    st = load_static(cfg)
    manifests = []
    for i, d in enumerate(idx["days"]):
        progress(f"Running the model: day {i + 1} of {len(idx['days'])}")
        manifests.append(run_date(cfg, d["date"], st, prm))
    out = runs_dir(cfg)
    write_json(out / "latest.json", {"data_source": "real", "days": idx["days"],
                                     "runs": {m["date"]: m["run_id"] for m in manifests}})
    p = {**p, "check": landsat_check(cfg, [m["date"] for m in manifests])}
    log.info(kv(stage="place", id=p["id"], **p["check"]))
    write_json(out / "place.json", p)
    return p

