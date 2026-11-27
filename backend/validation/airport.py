"""Patna airport (VEPT) vs model 2 m air temperature, date-matched hour by hour (UTC-aligned)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from pipeline.airport import at_times, load
from validation.metrics import diurnal_range_error, metrics


def compare(cfg: dict, grid, ta_by_date: dict) -> dict:
    if cfg["mode"] == "sample":
        return {"available": False, "note": "Airport comparison is disabled in sample mode: the city is synthetic, so "
                                            "real airport records cannot validate it (and none are ever generated)."}
    obs = load(cfg)
    if obs is None:
        return {"available": False, "note": "No airport records found. Add data/ground/airport.csv (see "
                                            "`python -m pipeline.airport --help`)."}
    r, c = (int(v) for v in grid.rowcol_lonlat(cfg["airport"]["lon"], cfg["airport"]["lat"]))
    if not (0 <= r < grid.ny and 0 <= c < grid.nx):
        return {"available": False, "note": "The airport lies outside the modelled area."}
    pairs, dranges = [], []
    for date, ta in ta_by_date.items():
        day0 = pd.Timestamp(date, tz="Asia/Kolkata")
        times = [(day0 + pd.Timedelta(hours=hr)).tz_convert("UTC") for hr in range(24)]
        o = at_times(obs, times)
        mod, ob = [], []
        for hr in range(24):
            if np.isfinite(o[hr]):
                pairs.append((hr, float(ta[hr, r, c]), float(o[hr])))
                mod.append(float(ta[hr, r, c]))
                ob.append(float(o[hr]))
        e = diurnal_range_error(mod, ob)
        if e is not None:
            dranges.append(e)
    if not pairs:
        return {"available": False, "note": "Airport records do not overlap any modelled day."}
    p = np.array(pairs)
    by_hour = []
    for hr in range(24):
        m = p[:, 0] == hr
        if m.any():
            by_hour.append({"hour": hr, "bias": round(float(np.mean(p[m, 1] - p[m, 2])), 2), "n": int(m.sum())})
    night = (p[:, 0] >= 20) | (p[:, 0] < 6)
    return {"available": True, "note": "Date-matched hourly comparison at the airport cell. METAR temperatures are "
                                       "whole degrees (±0.5 °C).",
            "metrics": metrics(p[:, 1], p[:, 2]), "by_hour": by_hour,
            "night_bias": float(np.mean(p[night, 1] - p[night, 2])) if night.any() else None,
            "diurnal_range_error": float(np.mean(dranges)) if dranges else None,
            "scatter": [[round(o, 2), round(m, 2)] for _, m, o in pairs[:2000]]}
