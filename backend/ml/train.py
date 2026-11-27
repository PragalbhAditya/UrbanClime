"""Train and evaluate the LightGBM residual layer (TRD §7).

  target   residual = Landsat LST - calibrated physics Ts, per cell and training scene
  model    shallow, strongly regularised LightGBM; hyperparameters by nested spatial cross-validation
           (outer GroupKFold(5) / inner GroupKFold(3) over 2 km blocks, so neighbours never sit in train and test)
  hold-out whole scenes never used in calibration or training
  ship     only if physics+ML (clipped to +-5 C) beats physics-only on the held-out scenes AND in spatial CV;
           otherwise the system ships physics-only and says so.
"""
from __future__ import annotations

import itertools

import lightgbm as lgb
import numpy as np
from sklearn.model_selection import GroupKFold

from core.io import write_json
from core.log import kv, log, stage
from core.paths import runs_dir
from ml.features import CATEGORICAL, FEATURES, build, distance_maps, spatial_blocks
from validation.metrics import metrics

CLIP_C = 5.0
GRID = [dict(num_leaves=nl, min_data_in_leaf=md, lambda_l2=l2) for nl, md, l2 in
        itertools.product([7, 15], [200, 500], [1.0, 10.0])]
BASE = dict(objective="regression", learning_rate=0.05, n_estimators=250, feature_fraction=0.8, bagging_fraction=0.8,
            bagging_freq=1, verbose=-1, seed=42, deterministic=True, num_threads=4)


def _model(cfg_):
    return lgb.LGBMRegressor(**BASE, **cfg_)


def _fit(X, y, cfg_):
    m = _model(cfg_)
    m.fit(X, y, categorical_feature=[FEATURES.index(c) for c in CATEGORICAL])
    return m


def _cv_rmse(X, y, groups, cfg_, k=3):
    folds = GroupKFold(n_splits=min(k, len(np.unique(groups))))
    errs = []
    for tr, te in folds.split(X, y, groups):
        pred = np.clip(_fit(X[tr], y[tr], cfg_).predict(X[te]), -CLIP_C, CLIP_C)
        errs.append(np.mean((pred - y[te]) ** 2))
    return float(np.sqrt(np.mean(errs)))


def table(ss, ts_phys_c, st):
    """Feature matrix, residual target and groups for a SceneSet given physics Ts (deg C) per sampled cell."""
    dw, dg = distance_maps(st.fr, st.grid.shape, st.grid.cell)
    hours = np.array([float(_local_hour(ss, k)) for k in range(len(ss.dates))])
    X = build(ss.surf, st.height[ss.cell_of], st.dem[ss.cell_of], dw[ss.cell_of], dg[ss.cell_of], ts_phys_c,
              hours[ss.scene_of], ss.wind[ss.scene_of], ss.rh[ss.scene_of], st.albedo[ss.cell_of])
    return X, ss.lst - ts_phys_c, spatial_blocks(ss.cell_of, st.grid.nx)


def _local_hour(ss, k):
    t = ss.forcing.t[0] + np.timedelta64(int(round(ss.snaps[k] * 600)), "s")
    return ((t - ss.forcing.day0_utc).astype(float) / 3600.0) % 24


def nested_cv(X, y, groups, outer_k=5):
    """Outer spatial folds: pick config on the inner folds, score on the outer fold. Returns metrics + choice."""
    outer = GroupKFold(n_splits=min(outer_k, len(np.unique(groups))))
    pred = np.zeros_like(y)
    chosen = []
    for tr, te in outer.split(X, y, groups):
        best = min(GRID, key=lambda c: _cv_rmse(X[tr], y[tr], groups[tr], c))
        chosen.append(best)
        pred[te] = np.clip(_fit(X[tr], y[tr], best).predict(X[te]), -CLIP_C, CLIP_C)
    # residual space: physics-only predicts 0 residual
    return {"physics": metrics(np.zeros_like(y), y), "physics_ml": metrics(pred, y), "configs": chosen}


def train_and_evaluate(cfg, st, prm, ss_train, ss_hold, report: dict) -> dict:
    from model.calibrate import predict
    out = runs_dir(cfg) / "ml"
    with stage("ml_table"):
        ts_tr = predict(ss_train, prm)[0]
        ts_ho = predict(ss_hold, prm)[0]
        Xtr, ytr, gtr = table(ss_train, ts_tr, st)
        Xho, yho, _ = table(ss_hold, ts_ho, st)
    with stage("ml_nested_cv", rows=len(ytr), blocks=len(np.unique(gtr))):
        cv = nested_cv(Xtr, ytr, gtr)
    with stage("ml_final_fit"):
        best = min(GRID, key=lambda c: _cv_rmse(Xtr, ytr, gtr, c))
        model = _fit(Xtr, ytr, best)
    corr_ho = np.clip(model.predict(Xho), -CLIP_C, CLIP_C)
    hold_phys = metrics(ts_ho, ss_hold.lst)
    hold_ml = metrics(ts_ho + corr_ho, ss_hold.lst)
    wins_hold = hold_ml["rmse"] < hold_phys["rmse"]
    wins_cv = cv["physics_ml"]["rmse"] < cv["physics"]["rmse"]
    shipped = bool(wins_hold and wins_cv)
    reason = ("ML beats physics-only on held-out scenes and in spatial CV" if shipped else
              "ML does not beat physics-only on " + " and ".join(
                  [s for s, w in (("held-out scenes", wins_hold), ("spatial CV", wins_cv)) if not w]))
    contrib = model.booster_.predict(Xtr, pred_contrib=True)[:, :-1]          # TreeSHAP values (last col = bias)
    shap = sorted(({"feature": f, "mean_abs": float(np.mean(np.abs(contrib[:, i])))} for i, f in enumerate(FEATURES)),
                  key=lambda d: -d["mean_abs"])
    ranges = {f: [float(np.nanpercentile(Xtr[:, i], 1)), float(np.nanpercentile(Xtr[:, i], 99))]
              for i, f in enumerate(FEATURES)}
    out.mkdir(parents=True, exist_ok=True)
    model.booster_.save_model(str(out / "model.txt"))
    rng = np.random.default_rng(0)
    pick = rng.choice(len(yho), size=min(2000, len(yho)), replace=False)
    final = ts_ho + (corr_ho if shipped else 0)
    from validation.landsat import pattern_metrics
    pattern = {"physics": pattern_metrics(ss_hold.dates, ss_hold.scene_of, ts_ho, ss_hold.lst),
               "physics_ml": pattern_metrics(ss_hold.dates, ss_hold.scene_of, ts_ho + corr_ho, ss_hold.lst)}
    info = {"shipped": shipped, "reason": reason, "holdout_pattern": pattern, "features": FEATURES, "ranges": ranges, "config": best,
            "clip_c": CLIP_C, "cv": {"physics": cv["physics"], "physics_ml": cv["physics_ml"]},
            "holdout": {"physics": hold_phys, "physics_ml": hold_ml}, "shap": shap, "train_rows": int(len(ytr)),
            "daytime_only": True, "data_source": report["data_source"]}
    write_json(out / "model.json", info)
    report["ml"] = info
    report["holdout_scatter"] = [[round(float(o), 2), round(float(m), 2)] for o, m in zip(ss_hold.lst[pick], final[pick])]
    log.info(kv(stage="ml", shipped=shipped, holdout_rmse_physics=round(hold_phys["rmse"], 3),
                holdout_rmse_ml=round(hold_ml["rmse"], 3), cv_rmse_ml=round(cv["physics_ml"]["rmse"], 3)))
    return info
