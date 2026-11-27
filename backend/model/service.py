"""Per-date model context shared by the what-if engine and the API (loaded once, cached)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from core.config import config_for
from core.io import read_layer
from core.paths import runs_dir
from model import params as P
from model.run import Static, forcing_for, load_ml, load_static, overpass_hour, params_path, winds


@dataclass
class DayContext:
    cfg: dict
    date: str
    st: Static
    prm: P.Params
    forcing: object
    ts_c: np.ndarray        # (24, ny, nx) baseline Ts, deg C (as served)
    ts_phys_c: np.ndarray
    ta_c: np.ndarray        # (24, ny, nx) baseline Ta, deg C
    winds: list
    ml: object
    overpass_hour: float
    manifest: dict
    surface: object = None          # the day's Surface (observed water extent applied)


@lru_cache(maxsize=2)
def static_for(mode: str) -> Static:
    return load_static(config_for(mode))


@lru_cache(maxsize=4)
def day_context(mode: str, date: str) -> DayContext:
    cfg = config_for(mode)
    d = runs_dir(cfg) / date
    if not (d / "manifest.json").exists():
        raise FileNotFoundError(f"no model run for {date}")
    st = static_for(mode)
    prm = P.load(params_path(cfg))
    ts, _ = read_layer(d / "ts.tif")
    tsp, _ = read_layer(d / "ts_physics.tif")
    ta, _ = read_layer(d / "ta.tif")
    f = forcing_for(cfg, date, st)
    ta_ref = np.stack([f.at(int(round(f.hour_index(h))))["ta"] for h in range(24)])
    w = winds(f, tsp.reshape(24, -1) + 273.15, ta_ref)
    manifest = json.loads((d / "manifest.json").read_text())
    from model.run import day_surface
    ctx = DayContext(cfg, date, st, prm, f, ts, tsp, ta, w, load_ml(cfg), overpass_hour(cfg), manifest)
    ctx.surface = day_surface(cfg, date, st)
    return ctx
