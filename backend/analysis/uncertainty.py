"""Uncertainty and data quality — kept apart, because they answer different questions.

MODEL UNCERTAINTY (how wrong is this number likely to be?)
  ts_day   empirical: the held-out Landsat RMSE of the served model for the cell's dominant land-cover class
           (validation.errormap, pooled over held-out days). Daytime only; it is the error at ~10:20 local time.
  ts_night not measurable (no night-time satellite pass): NaN, labelled "not validated".
  ta       held-out RMSE against the airport station (one point, so the map is uniform: spatial variation of the
           air-temperature error is unknown until loggers are deployed).
  extrapolation  cells whose ML input features fall outside the 1-99 % range seen in training (the correction
           there is an extrapolation), and cells outside the calibrated area (map views: everywhere).
DATA QUALITY (how good are the inputs here?) — a score from documented indicators, NOT a model confidence:
  thermal  share of the cached Landsat scenes in which the cell was usable (cloud/shadow/QA masks): how often the
           satellite actually saw the cell, so how well the calibration constrains it.
  optical  1 where the cloud-free optical composite (NDVI/NDWI/NDMI/albedo) observed the cell, 0 where imputed.
  score    100 × thermal × optical (an imputed surface state zeroes the score).
  Not scored: population (HRSL writes 0 for both "nobody lives here" and "no data", so coverage cannot be measured).
"""
from __future__ import annotations

import numpy as np

from core.io import read_layer
from core.paths import cache_dir, read_index

DQ_INDICATORS = {
    "thermal": "share of cached Landsat scenes in which the cell was usable (cloud, shadow and ST_QA masks)",
    "optical": "the cloud-free optical composite (NDVI, NDWI, NDMI, albedo) observed the cell (1) or it was imputed (0)",
}


def thermal_coverage(cfg: dict, n: int) -> tuple[np.ndarray, int]:
    try:
        scenes = [s["date"] for s in read_index(cfg).get("scenes", [])]
    except FileNotFoundError:
        scenes = []
    acc, cnt = np.zeros(n), 0
    for d in scenes:
        p = cache_dir(cfg) / "scenes" / f"{d}.tif"
        if p.exists():
            acc += read_layer(p)[0][1].ravel() > 0.5
            cnt += 1
    return (acc / cnt if cnt else np.full(n, np.nan)), cnt


def data_quality(cfg: dict, st) -> dict:
    th, n_sc = thermal_coverage(cfg, st.n)
    static = cache_dir(cfg) / "static"
    opt = np.ones(st.n)
    for name in ("ndvi", "ndwi", "ndmi", "albedo"):
        if (static / f"{name}.tif").exists():
            opt *= np.isfinite(read_layer(static / f"{name}.tif")[0][0].ravel())
    return {"score": 100 * th * opt, "indicators": {"thermal": th, "optical": opt}, "n_scenes": n_sc,
            "definitions": DQ_INDICATORS}


def extrapolation(ctx) -> dict:
    """Per-cell flag: ML features outside the training range at the overpass (baseline surface)."""
    ml = ctx.ml
    if ml is None or not ml.shipped:
        return {"flag": np.zeros(ctx.st.n, bool), "features": [], "note": "No ML layer in use: no feature extrapolation."}
    from ml.apply import _predict
    from ml.features import FEATURES, build, distance_maps
    from model.forcing import day_summary
    st = ctx.st
    surf = ctx.surface if getattr(ctx, "surface", None) is not None else st.surface()
    summ = day_summary(ctx.forcing)
    dw, dg = distance_maps(st.fr, st.grid.shape, st.grid.cell)
    h0 = int(np.floor(ctx.overpass_hour))
    w = ctx.overpass_hour - h0
    tsp = ctx.ts_phys_c.reshape(24, -1)
    ts_ov = (1 - w) * tsp[h0] + w * tsp[h0 + 1]
    X = build(surf, st.height, st.dem, dw, dg, ts_ov, ctx.overpass_hour, summ["mean_wind"], summ["mean_rh"], st.albedo)
    _, oor = _predict(ml, X)
    share = oor.mean(0)
    return {"flag": oor.any(1), "features": [{"feature": FEATURES[i], "share_of_cells": round(float(share[i]), 4)}
                                             for i in np.argsort(-share) if share[i] > 0][:8],
            "note": "Cells where at least one ML input lies outside the 1–99 % range of the calibration data."}


def ts_uncertainty(err: dict, dominant: np.ndarray) -> tuple[np.ndarray, dict]:
    """Map each cell to the held-out RMSE of its dominant class (NaN if that class had too few pixels)."""
    from model.params import CLASSES
    table = {c: v["rmse"] for c, v in (err.get("by_class") or {}).items()}
    lut = np.array([table.get(c, np.nan) for c in CLASSES], float)
    return lut[dominant], table
