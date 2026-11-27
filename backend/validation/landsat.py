"""Held-out Landsat checks beyond plain RMSE: how well the model reproduces the SPATIAL PATTERN of each unseen day.

Day-to-day offsets come mostly from the weather inputs (ERA5 air temperature, radiation and haze). The pattern within
a day — which neighbourhoods are hotter than others — is what drives hotspot ranking and intervention effects, so it
is reported separately: RMSE after removing each scene's mean offset, and the spatial correlation per scene.
"""
from __future__ import annotations

import numpy as np

from validation.metrics import metrics


def pattern_metrics(dates: list[str], scene_of: np.ndarray, model: np.ndarray, obs: np.ndarray) -> dict:
    per, pooled_m, pooled_o = [], [], []
    for k, d in enumerate(dates):
        m = scene_of == k
        if m.sum() < 30:
            continue
        mo, ob = model[m], obs[m]
        off = float(np.mean(mo - ob))
        per.append({"date": d, "offset": round(off, 2), "rmse": round(float(np.sqrt(np.mean((mo - ob) ** 2))), 2),
                    "rmse_offset_removed": round(float(np.sqrt(np.mean((mo - ob - off) ** 2))), 2),
                    "spatial_r": round(float(np.corrcoef(mo, ob)[0, 1]), 3)})
        pooled_m.append(mo - mo.mean())
        pooled_o.append(ob - ob.mean())
    anomalies = metrics(np.concatenate(pooled_m), np.concatenate(pooled_o)) if per else None
    return {"per_scene": per, "anomaly_metrics": anomalies,
            "mean_spatial_r": round(float(np.mean([p["spatial_r"] for p in per])), 3) if per else None}
