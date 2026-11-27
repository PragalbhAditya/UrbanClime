"""Validation metrics, always computed by code (TRD FR-16). bias = mean(model - observed)."""
from __future__ import annotations

import numpy as np
from scipy.stats import spearmanr


def metrics(model, obs) -> dict:
    m, o = np.asarray(model, float), np.asarray(obs, float)
    ok = np.isfinite(m) & np.isfinite(o)
    m, o = m[ok], o[ok]
    n = int(len(o))
    if n == 0:
        return {"n": 0, "rmse": None, "mae": None, "r2": None, "bias": None}
    err = m - o
    ss_tot = float(np.sum((o - o.mean()) ** 2))
    r2 = 1 - float(np.sum(err ** 2)) / ss_tot if ss_tot > 0 else (1.0 if np.allclose(err, 0) else None)
    return {"n": n, "rmse": float(np.sqrt(np.mean(err ** 2))), "mae": float(np.mean(np.abs(err))),
            "r2": r2, "bias": float(np.mean(err))}


def rank_correlation(model, obs) -> float | None:
    """Spearman rank correlation of site means (TRD target >= 0.7 for loggers)."""
    m, o = np.asarray(model, float), np.asarray(obs, float)
    if len(m) < 3:
        return None
    r = spearmanr(m, o).statistic
    return None if np.isnan(r) else float(r)


def diurnal_range_error(model_by_hour, obs_by_hour) -> float | None:
    m, o = np.asarray(model_by_hour, float), np.asarray(obs_by_hour, float)
    ok = np.isfinite(m) & np.isfinite(o)
    if ok.sum() < 12:
        return None
    return float((m[ok].max() - m[ok].min()) - (o[ok].max() - o[ok].min()))
