"""Apply the residual layer to model days and what-if edits.

The model is trained on daytime overpass scenes (~10:20 IST) only, so:
  * the correction is computed per cell from features at the overpass time of the modelled day,
  * scaled to other daylight hours by the shortwave ratio SW(h) / SW(overpass) (residuals are mostly
    radiation-driven), clipped to +-5 C, and
  * NOT applied at night (night output is physics-only and labelled so).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import lightgbm as lgb
import numpy as np

from ml.features import FEATURES, build, distance_maps
from model.forcing import day_summary


@dataclass
class MLModel:
    booster: lgb.Booster
    features: list[str]
    ranges: dict
    shipped: bool
    reason: str
    clip: float
    info: dict


def load_ml(path: Path) -> MLModel:
    info = json.loads(Path(path).read_text())
    booster = lgb.Booster(model_file=str(Path(path).with_name("model.txt")))
    shipped, reason = info["shipped"], info["reason"]
    if info.get("features") != FEATURES:            # trained with an older feature set: never apply it silently
        shipped, reason = False, "ML layer is stale (trained with an older feature set) — re-run `make calibrate`"
    return MLModel(booster, info["features"], info["ranges"], shipped, reason, info["clip_c"], info)


def _sw_scale(forcing, overpass_hour: float) -> np.ndarray:
    sw = forcing.hourly("sw")
    sw_ov = float(np.mean(forcing.pts["sw"][int(round(forcing.hour_index(overpass_hour)))]))
    return np.where(sw > 5.0, np.clip(sw / max(sw_ov, 1.0), 0, 1.5), 0.0)


def _predict(ml: MLModel, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Clipped correction and a (n, n_features) mask of values outside the training range."""
    lo = np.array([ml.ranges[f][0] for f in FEATURES])
    hi = np.array([ml.ranges[f][1] for f in FEATURES])
    out_of_range = (X < lo - 1e-9) | (X > hi + 1e-9)
    return np.clip(ml.booster.predict(X), -ml.clip, ml.clip), out_of_range


def correction_by_hour(ml: MLModel, cfg: dict, st, out: dict, surf) -> np.ndarray:
    """(24, n) deg C correction for a full model day."""
    f = out["forcing"]
    summ = day_summary(f)
    dw, dg = distance_maps(st.fr, st.grid.shape, st.grid.cell)
    from model.run import overpass_hour
    h_ov = overpass_hour(cfg)
    X = build(surf, st.height, st.dem, dw, dg, out["ts_overpass"] - 273.15, h_ov, summ["mean_wind"], summ["mean_rh"],
              st.albedo)
    corr, _ = _predict(ml, X)
    return _sw_scale(f, h_ov)[:, None] * corr[None, :]


def whatif_correction(ctx, cells: np.ndarray, surf, ts_overpass_k: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(24, k) correction for edited cells from the edited features, plus the (k, n_features) out-of-range mask."""
    st = ctx.st
    summ = day_summary(ctx.forcing)
    dw, dg = distance_maps(st.fr, st.grid.shape, st.grid.cell)
    # observed albedo follows the edit: class albedo x change in fractions (+ cool-roof coating)
    from model.params import ROOF
    dfr = surf.fr - st.fr[:, cells]
    alb = st.albedo[cells] + np.tensordot(ctx.prm.alpha, dfr, 1)
    alb = alb + surf.fr[ROOF] * np.nan_to_num(surf.roof_alpha - ctx.prm.alpha[ROOF])
    X = build(surf, st.height[cells], st.dem[cells], dw[cells], dg[cells], ts_overpass_k - 273.15, ctx.overpass_hour,
              summ["mean_wind"], summ["mean_rh"], alb)
    corr, oor = _predict(ctx.ml, X)
    return _sw_scale(ctx.forcing, ctx.overpass_hour)[:, None] * corr[None, :], oor
