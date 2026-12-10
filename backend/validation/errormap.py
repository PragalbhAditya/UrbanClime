"""Where is the model wrong? Per-cell residuals against held-out Landsat scenes (never used for fitting).

The SERVED model output for each held-out day (calibrated physics + the ML layer when it ships, exactly what the
maps show; parameters and ML were fitted on the training days only) is read at the configured overpass time and
compared with that day's Landsat LST on usable pixels (clear in QA_PIXEL, ST_QA < 3 K). bias = model − observed.
Outputs: residual maps (mean over days, count), histogram, metrics per day / per dominant land-cover class / pooled,
and the "pattern" error after removing each day's mean offset.
Baselines on the same held-out pixels (pattern error, so the comparison is about WHERE it is hot):
  uniform              the scene's own mean everywhere (knows nothing about places): pattern RMSE = obs std.
  landcover_regression LST anomaly = Σ_k b_k · fraction_k, fitted by least squares on the TRAINING scenes only.
In sample mode the scenes are synthetic: pipeline tests only.
"""
from __future__ import annotations

import numpy as np

from core.io import read_layer
from core.paths import cache_dir
from model.params import CLASSES
from validation.metrics import metrics


def at_overpass(ctx) -> np.ndarray:
    """(n,) served Ts (deg C) linearly interpolated to the overpass time."""
    h0 = int(np.floor(ctx.overpass_hour))
    w = ctx.overpass_hour - h0
    ts = ctx.ts_c.reshape(24, -1)
    return (1 - w) * ts[h0] + w * ts[min(h0 + 1, 23)]


def scene(cfg: dict, date: str):
    p = cache_dir(cfg) / "scenes" / f"{date}.tif"
    if not p.exists():
        return None
    arr, _ = read_layer(p)
    lst = arr[0].ravel()
    return lst, (arr[1].ravel() > 0.5) & np.isfinite(lst)


def landcover_fit(cfg: dict, fr: np.ndarray, train_dates: list[str]) -> np.ndarray | None:
    X, y = [], []
    for d in train_dates:
        s = scene(cfg, d)
        if s is None or s[1].sum() < 50:
            continue
        lst, ok = s
        X.append(fr[:, ok].T)
        y.append(lst[ok] - lst[ok].mean())
    if not X:
        return None
    return np.linalg.lstsq(np.vstack(X), np.concatenate(y), rcond=None)[0]   # fractions sum to 1: no intercept


def compute(cfg: dict, st, ctx_for, holdout: list[str], train: list[str]) -> dict:
    dom = st.fr.argmax(0)
    coef = landcover_fit(cfg, st.fr, train)
    per_day, res_maps, obs_all, mod_all, cls_all, anom_all, base = [], [], [], [], [], [], {"uniform": [], "lc": []}
    for d in holdout:
        s = scene(cfg, d)
        if s is None:
            continue
        lst, valid = s
        model = at_overpass(ctx_for(d))
        ok = valid & np.isfinite(model)
        if ok.sum() < 50:
            continue
        r = np.where(ok, model - lst, np.nan)
        off = float(np.nanmean(r))
        o_anom = lst[ok] - lst[ok].mean()
        m_anom = model[ok] - model[ok].mean()
        res_maps.append(r)
        per_day.append({"date": d, "offset": round(off, 2), **metrics(model[ok], lst[ok]),
                        "pattern_rmse": float(np.sqrt(np.mean((m_anom - o_anom) ** 2)))})
        obs_all.append(lst[ok])
        mod_all.append(model[ok])
        cls_all.append(dom[ok])
        anom_all.append(m_anom - o_anom)
        base["uniform"].append(o_anom)
        if coef is not None:
            p = st.fr[:, ok].T @ coef
            base["lc"].append(p - p.mean() - o_anom)
    if not per_day:
        return {"available": False, "note": "No held-out scenes with cached Landsat data and a model run."}
    obs, mod, cls, anom = (np.concatenate(x) for x in (obs_all, mod_all, cls_all, anom_all))
    resid = mod - obs
    rms = lambda a: round(float(np.sqrt(np.mean(np.concatenate(a) ** 2))), 3)   # noqa: E731
    by_class = {}
    for i, c in enumerate(CLASSES):
        m = cls == i
        if m.sum() >= 30:
            by_class[c] = {**metrics(mod[m], obs[m]), "pattern_rmse": float(np.sqrt(np.mean(anom[m] ** 2)))}
    edges = np.arange(np.floor(np.percentile(resid, 0.5)), np.ceil(np.percentile(resid, 99.5)) + 0.5, 0.5)
    hist, _ = np.histogram(resid, bins=edges)
    stack = np.stack(res_maps)
    cnt = np.isfinite(stack).sum(0)
    mean_res = np.where(cnt > 0, np.nansum(stack, 0) / np.maximum(cnt, 1), np.nan)
    idx = np.random.default_rng(0).choice(len(obs), size=min(1500, len(obs)), replace=False)
    return {
        "available": True, "days": per_day, "pooled": metrics(mod, obs), "pooled_pattern_rmse": rms([anom]),
        "n_pixels": int(len(obs)), "by_class": by_class,
        "baselines": {"model": rms([anom]), "uniform": rms(base["uniform"]),
                      "landcover_regression": rms(base["lc"]) if base["lc"] else None,
                      "landcover_coefficients": dict(zip(CLASSES, np.round(coef, 2).tolist())) if coef is not None else None,
                      "train_days": len(train)},
        "histogram": {"edges": edges.tolist(), "counts": hist.tolist()},
        "mean_residual": mean_res, "count": cnt,
        "scatter": [[round(float(obs[i]), 2), round(float(mod[i]), 2)] for i in np.sort(idx)],
    }
