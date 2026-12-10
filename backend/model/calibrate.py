"""`make calibrate` — fit per-class surface parameters to Landsat LST, then train/evaluate the ML residual layer.

Protocol (TRD §6, §7, §10):
  1. Scenes sorted by date; every `holdout_every`-th scene (>= 2) is held out from calibration AND ML.
  2. Up to N valid cells per training scene, stratified by dominant class (seeded). Each scene is run with its own
     forcing (48 h spin-up) and NDVI/NDWI, and Ts is sampled at the acquisition time.
  3. Bounded MAP fit with scipy.optimize.least_squares (trust-region reflective): residuals (Ts - LST)/1.5 K plus
     Gaussian prior residuals (theta - theta0)/((hi - lo)/4), so parameters the data cannot identify stay at their
     priors and are reported as such. The Jacobian is a forward finite difference that re-runs only the columns of
     the perturbed class (all perturbations batched into one integration).
  4. Outputs: params.json, report.json (loss curve, fit table with standard errors, train/holdout metrics).
In sample mode the scenes are synthetic: the report says so and also compares against the hidden truth.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from scipy.optimize import least_squares

from core.config import config_for, data_source
from core.io import read_layer, write_json
from core.log import kv, log, stage
from core.paths import cache_dir, read_index, runs_dir
from model import params as P
from model import seb
from model.forcing import Forcing
from model.run import forcing_for, load_static
from model.surface import Surface, build_columns
from validation.metrics import metrics

SIGMA_OBS = 1.5     # K, assumed LST error scale for the residuals
FD_STEP = 0.02      # finite-difference step in normalised parameter space


@dataclass
class SceneSet:
    """Several scenes stacked into one problem: cells of all scenes share a block-diagonal forcing."""
    dates: list[str]
    scene_of: np.ndarray       # (m,) scene index per sampled cell
    cell_of: np.ndarray        # (m,) grid cell index
    lst: np.ndarray            # (m,) deg C
    surf: Surface              # m cells (per-scene NDVI/NDWI)
    forcing: Forcing
    snaps: np.ndarray          # (nscenes,) fractional substep index of each acquisition
    dominant: np.ndarray       # (m,) dominant class per cell
    wind: np.ndarray           # (nscenes,) day mean wind
    rh: np.ndarray             # (nscenes,) day mean RH

    @property
    def m(self) -> int:
        return len(self.lst)


def stack_forcings(fs: list[Forcing]) -> Forcing:
    n = min(f.n for f in fs)
    pts = {v: np.concatenate([f.pts[v][:n] for f in fs], axis=1) for v in fs[0].pts}
    W = sp.block_diag([sp.csr_matrix(f.W) for f in fs], format="csr")
    return Forcing(fs[0].t[:n], pts, W, np.concatenate([f.dT_lapse for f in fs]), fs[0].day0_utc)


def load_scene(cfg: dict, date: str):
    arr, _ = read_layer(cache_dir(cfg) / "scenes" / f"{date}.tif")
    b = arr.reshape(arr.shape[0], -1)
    lst, valid, ndvi, ndwi = b[0], b[1], b[2], b[3]
    ndmi = b[5] if b.shape[0] > 5 else np.full(lst.shape, np.nan)
    water = b[6] if b.shape[0] > 6 else np.full(lst.shape, np.nan)
    ok = np.isfinite(lst) & (np.nan_to_num(valid) >= 0.5)
    return lst, ok, np.nan_to_num(ndvi), np.nan_to_num(ndwi), ndmi, water


def build_sceneset(cfg: dict, st, scenes: list[dict], max_cells: int | None, seed: int) -> SceneSet:
    from model.forcing import day_summary
    rng = np.random.default_rng(seed)
    dom_all = np.argmax(st.fr, axis=0)
    sc_of, cell_of, lst_all, ndvi_all, ndwi_all, fs, snaps, winds, rhs = [], [], [], [], [], [], [], [], []
    ndmi_all, water_all = [], []
    for k, s in enumerate(scenes):
        lst, ok, ndvi, ndwi, ndmi, water = load_scene(cfg, s["date"])
        cells = np.flatnonzero(ok)
        if max_cells and len(cells) > max_cells:            # stratified by dominant class
            per = []
            for c in range(6):
                cc = cells[dom_all[cells] == c]
                take = int(round(max_cells * len(cc) / len(cells)))
                if len(cc):
                    per.append(rng.choice(cc, size=min(len(cc), max(take, min(len(cc), 50))), replace=False))
            cells = np.sort(np.concatenate(per))
        f = forcing_for(cfg, s["date"], st, cells)
        t = np.datetime64(s["time_utc"].replace("Z", ""), "s")
        snaps.append(float((t - f.t[0]).astype(float) / (f.t[1] - f.t[0]).astype(float)))
        summ = day_summary(f)
        winds.append(summ["mean_wind"])
        rhs.append(summ["mean_rh"])
        fs.append(f)
        sc_of.append(np.full(len(cells), k))
        cell_of.append(cells)
        lst_all.append(lst[cells])
        ndvi_all.append(ndvi[cells])
        ndwi_all.append(ndwi[cells])
        ndmi_all.append(ndmi[cells])
        water_all.append(water[cells])
    cell_of = np.concatenate(cell_of)
    surf = st.surface(cells=cell_of)
    surf.ndvi, surf.ndwi = np.concatenate(ndvi_all), np.concatenate(ndwi_all)
    m = np.concatenate(ndmi_all)
    surf.ndmi = np.where(np.isfinite(m), m, surf.ndmi)
    from model.surface import apply_water
    surf.fr = apply_water(surf.fr, np.concatenate(water_all))
    dom_all = np.argmax(surf.fr, axis=0)
    return SceneSet([s["date"] for s in scenes], np.concatenate(sc_of), cell_of, np.concatenate(lst_all), surf,
                    stack_forcings(fs), np.array(snaps), dom_all, np.array(winds), np.array(rhs))


def predict(ss: SceneSet, prm: P.Params, cols: seb.Columns | None = None, tile: np.ndarray | None = None):
    """Cell Ts (deg C) at each cell's acquisition time. Returns (ts_cell, cols, tile_at_own_snap)."""
    cols = cols or build_columns(ss.surf, prm)
    if tile is None:
        res = seb.integrate(cols, ss.forcing, ss.snaps)["ts"]           # (nscenes, ncol)
        tile = res[ss.scene_of[cols.cell], np.arange(cols.n)]
    ts = seb.mix_cells(cols, tile[None], ss.m)[0] - 273.15
    return ts, cols, tile


def affected_classes(name: str, ci: int | None) -> list[int]:
    if ci is not None:
        return [ci]
    return [P.LOWVEG] if name == "b_ndvi" else [P.LOWVEG, P.BARE]


class Problem:
    def __init__(self, ss: SceneSet, space):
        self.ss, self.space = ss, space
        self.lo = np.array([s[3] for s in space])
        self.hi = np.array([s[4] for s in space])
        self.u0 = (np.array([s[2] for s in space]) - self.lo) / (self.hi - self.lo)
        self.loss_curve: list[float] = []
        self._cache: tuple | None = None

    def params(self, u) -> P.Params:
        p = P.defaults()
        for (name, ci, *_), v in zip(self.space, self.lo + np.clip(u, 0, 1) * (self.hi - self.lo)):
            P.set_value(p, name, ci, float(v))
        return p

    def _base(self, u):
        key = tuple(np.round(u, 12))
        if self._cache is None or self._cache[0] != key:
            ts, cols, tile = predict(self.ss, self.params(u))
            self._cache = (key, ts, cols, tile)
        return self._cache[1:]

    def residuals(self, u):
        ts, _, _ = self._base(u)
        return np.concatenate([(ts - self.ss.lst) / SIGMA_OBS, (u - self.u0) / 0.25])

    def jac(self, u):
        ts0, cols0, tile0 = self._base(u)
        r0 = np.concatenate([(ts0 - self.ss.lst) / SIGMA_OBS, (u - self.u0) / 0.25])
        self.loss_curve.append(float(0.5 * r0 @ r0))
        # batch every perturbation into one integration: only the perturbed class's columns are re-run
        batches, specs = [], []
        for j, (name, ci, *_) in enumerate(self.space):
            uj = u.copy()
            uj[j] = uj[j] + FD_STEP if uj[j] + FD_STEP <= 1 else uj[j] - FD_STEP
            cols_j = build_columns(self.ss.surf, self.params(uj))
            mask = np.isin(cols_j.cls, affected_classes(name, ci))
            batches.append(cols_j.take(np.flatnonzero(mask)))
            specs.append((j, uj[j] - u[j], cols_j, np.flatnonzero(mask)))
        big = seb.Columns(**{k: np.concatenate([getattr(b, k) for b in batches]) for k in cols0.__dict__})
        res = seb.integrate(big, self.ss.forcing, self.ss.snaps)["ts"]
        tile_big = res[self.ss.scene_of[big.cell], np.arange(big.n)]
        J = np.zeros((len(r0), len(u)))
        start = 0
        for (j, h, cols_j, idx), b in zip(specs, batches):
            tile_j = tile0.copy()
            tile_j[idx] = tile_big[start:start + b.n]
            start += b.n
            ts_j = seb.mix_cells(cols_j, tile_j[None], self.ss.m)[0] - 273.15
            J[: self.ss.m, j] = (ts_j - ts0) / SIGMA_OBS / h
            J[self.ss.m + j, j] = 1 / 0.25
        return J


def fit(ss: SceneSet, max_iter: int = 12, space=None) -> tuple[P.Params, dict]:
    space = space or P.calibration_space()
    prob = Problem(ss, space)
    sol = least_squares(prob.residuals, prob.u0, jac=prob.jac, bounds=(0, 1), method="trf", max_nfev=max_iter,
                        x_scale=1.0)
    u = sol.x
    J = sol.jac
    try:
        cov = np.linalg.inv(J.T @ J)
        se_u = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        se_u = np.full(len(u), np.nan)
    prm = prob.params(u)
    table = []
    for j, (name, ci, d, lo, hi) in enumerate(space):
        val = lo + u[j] * (hi - lo)
        se = se_u[j] * (hi - lo)
        table.append({"param": name, "class": None if ci is None else P.CLASSES[ci], "prior": d, "fitted": float(val),
                      "se": float(se), "lo": lo, "hi": hi, "at_bound": bool(u[j] < 1e-3 or u[j] > 1 - 1e-3),
                      "identified": bool(se < 0.5 * (hi - lo) / 4)})
    info = {"loss_curve": prob.loss_curve + [float(sol.cost)], "nfev": int(sol.nfev), "status": int(sol.status),
            "message": sol.message, "fit_table": table, "se_u": se_u.tolist(), "space": space}
    return prm, info


def evaluate(ss: SceneSet, prm: P.Params) -> dict:
    ts, _, _ = predict(ss, prm)
    out = {"all": metrics(ts, ss.lst), "by_class": {}}
    for c in range(6):
        m = ss.dominant == c
        if m.sum() >= 20:
            out["by_class"][P.CLASSES[c]] = metrics(ts[m], ss.lst[m])
    return out


def split_scenes(scenes: list[dict], every: int) -> tuple[list[dict], list[dict]]:
    scenes = sorted(scenes, key=lambda s: s["date"])
    hold = [s for i, s in enumerate(scenes) if (i + 1) % every == 0]
    if len(hold) < 2 and len(scenes) >= 4:
        hold = scenes[-2:]
    train = [s for s in scenes if s not in hold]
    return train, hold


def robustness(cfg: dict, st, prm: P.Params, info: dict) -> dict:
    """NFR-06: top-20 zone overlap at 14:00 when every identified parameter moves by +-1 standard error."""
    from model.run import physics_day, read_index
    from model.zones import rank, top_overlap, zone_table, zones_for
    date = read_index(cfg)["days"][0]["date"]
    z = zones_for(cfg, st.grid)
    land = 1 - st.fr[P.WATER]

    def top(p):
        out = physics_day(cfg, date, st, p)
        rows = zone_table(z, out["ts"][14] - 273.15, out["ta"][14] - 273.15, st.pop, st.vuln, land,
                          cfg["zones"]["min_land_fraction"])
        return rank(rows, "temperature", 20)

    base = top(prm)
    res = {}
    for sign in (+1, -1):
        p = prm.copy()
        for row, (name, ci, *_) in zip(info["fit_table"], info["space"]):
            if np.isfinite(row["se"]):
                P.set_value(p, name, ci, float(np.clip(row["fitted"] + sign * row["se"], row["lo"], row["hi"])))
        res["plus" if sign > 0 else "minus"] = top_overlap(base, top(p))
    return {"date": date, "hour": 14, "top20_overlap_plus_1se": res["plus"], "top20_overlap_minus_1se": res["minus"],
            "top20_overlap": min(res.values()), "target": 0.8}


def fit_air(cfg: dict, st, prm: P.Params, train_dates: list[str], hold_dates: list[str]) -> dict | None:
    """Fit the 2 m air-temperature coupling gamma and mixing width sigma0 against Patna airport records
    (TRD §6: kernel width calibrated against airport/logger Ta). Train on the calibration dates, report the
    held-out dates. Ta = Ta_ref + gamma * K_sigma0 (*) excess + beta * N_s(h) * F: linear in (gamma, beta), so each
    (sigma0, s) pair is a bounded 2-parameter least-squares fit. s is the shortwave at which the night term N has
    faded out: urban heat lingers after sunrise and builds before sunset, so 300 W m-2 is only a first guess."""
    import pandas as pd

    from model import airtemp
    from model.run import physics_day
    from pipeline.airport import at_times, load
    obs = load(cfg) if cfg["mode"] == "real" else None
    if obs is None or obs.empty:
        return None
    r, c = (int(v) for v in st.grid.rowcol_lonlat(cfg["airport"]["lon"], cfg["airport"]["lat"]))
    if not (0 <= r < st.grid.ny and 0 <= c < st.grid.nx):
        return None
    from scipy.optimize import lsq_linear
    sigmas = [100.0, 200.0, 350.0, 500.0, 700.0, 1000.0]
    sw_offs = [300.0, 450.0, 600.0, 800.0, 1000.0]
    p1 = prm.copy()
    p1.ta_gamma, p1.ta_urban_beta = 1.0, 0.0      # urban term is rebuilt below for every threshold
    rows = []                                    # (split, hour, ta_ref, obs, [U_s ...], [S_sigma ...])
    ny, nx = st.grid.shape
    cell = r * nx + c
    F = float(airtemp.urban_field((st.fr[0] + st.fr[1]).reshape(ny, nx))[r, c])
    for split, dates in (("train", train_dates), ("holdout", hold_dates)):
        for d in dates:
            try:
                out = physics_day(cfg, d, st, p1)
            except FileNotFoundError:
                continue
            day0 = pd.Timestamp(d, tz="Asia/Kolkata")
            o = at_times(obs, [(day0 + pd.Timedelta(hours=h)).tz_convert("UTC") for h in range(24)])
            ex = out["excess"].reshape(24, ny, nx)
            N = np.stack([airtemp.night_weight(out["forcing"].hourly("sw"), s) for s in sw_offs])   # (nsw, 24)
            for h in range(24):
                if not np.isfinite(o[h]):
                    continue
                u, v, stable = out["winds"][h]
                S = [float(airtemp.smooth(ex[h], airtemp.kernel(u, v, stable, sg, st.grid.cell))[r, c]) for sg in sigmas]
                rows.append((split, h, float(out["ta_ref"][h, cell]) - 273.15, float(o[h]), list(F * N[:, h]), S))
    tr = [x for x in rows if x[0] == "train"]
    ho = [x for x in rows if x[0] == "holdout"]
    if len(tr) < 24:
        return {"available": False, "note": f"only {len(tr)} airport hours overlap the training dates"}

    def pred(rs, g, beta, k, j=0):
        return np.array([ref + g * S[k] + beta * U[j] for _, _, ref, _, U, S in rs])

    def rmse(rs, g, beta, k, j=0):
        return float(np.sqrt(np.mean((pred(rs, g, beta, k, j) - np.array([x[3] for x in rs])) ** 2))) if rs else None

    def bias_by_hour(rs, g, beta, k, j):
        if not rs:
            return []
        err = pred(rs, g, beta, k, j) - np.array([x[3] for x in rs])
        hrs = np.array([x[1] for x in rs])
        return [{"hour": h, "bias": round(float(err[hrs == h].mean()), 2)} for h in range(24) if (hrs == h).any()]

    best = None
    y = np.array([ob - ref for _, _, ref, ob, _, _ in tr])
    for k, sg in enumerate(sigmas):
        for j, sw_off in enumerate(sw_offs):
            A = np.array([[S[k], U[j]] for _, _, _, _, U, S in tr])
            sol = lsq_linear(A, y, bounds=([0.0, 0.0], [3.0, 15.0]))
            g, beta = (float(v) for v in sol.x)
            e = rmse(tr, g, beta, k, j)
            if best is None or e < best[0]:
                best = (e, g, beta, sg, k, sw_off, j)
    _, g, beta, sg, k, sw_off, j = best
    k0 = sigmas.index(200.0)
    prm.ta_gamma, prm.ta_urban_beta, prm.ta_sigma0, prm.ta_night_sw = g, beta, sg, sw_off
    return {"available": True, "gamma": g, "urban_beta_k": beta, "sigma0_m": sg, "night_sw_wm2": sw_off,
            "train_hours": len(tr), "holdout_hours": len(ho), "train_dates": train_dates, "holdout_dates": hold_dates,
            "rmse_era5_only": {"train": rmse(tr, 0, 0, k), "holdout": rmse(ho, 0, 0, k)},
            "rmse_default": {"train": rmse(tr, 1.0, 0, k0), "holdout": rmse(ho, 1.0, 0, k0)},
            "rmse_fitted": {"train": rmse(tr, g, beta, k, j), "holdout": rmse(ho, g, beta, k, j)},
            "bias_by_hour_holdout": bias_by_hour(ho, g, beta, k, j),
            "note": "Coupling gamma, urban night term beta (and its fade-out), mixing width sigma0 fitted on the calibration dates "
                    "against Patna airport METAR; the held-out dates are reported as the independent check."}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["sample", "real"])
    ap.add_argument("--max-iter", type=int, default=12)
    ap.add_argument("--skip-ml", action="store_true")
    ap.add_argument("--ml-only", action="store_true", help="retrain the ML layer on the saved calibration")
    a = ap.parse_args(argv)
    cfg = config_for(a.mode)
    idx = read_index(cfg)
    scenes = idx.get("scenes", [])
    if len(scenes) < 3:
        raise SystemExit(f"need >= 3 accepted Landsat scenes to calibrate, found {len(scenes)} (run `make data`)")
    st = load_static(cfg)
    train, hold = split_scenes(scenes, cfg["dates"]["holdout_every"])
    seed = cfg["sample"]["seed"]
    with stage("calibrate_prepare", train=len(train), holdout=len(hold)):
        ss_train = build_sceneset(cfg, st, train, cfg["model"]["calibration_cells_per_scene"], seed)
        ss_hold = build_sceneset(cfg, st, hold, None, seed + 1)
    out = runs_dir(cfg) / "calibration"
    if a.ml_only:
        from ml.train import train_and_evaluate
        report = json.loads((out / "report.json").read_text())
        train_and_evaluate(cfg, st, P.load(out / "params.json"), ss_train, ss_hold, report)
        write_json(out / "report.json", report)
        return
    prior = P.defaults()
    with stage("calibrate_fit", cells=ss_train.m, params=len(P.calibration_space())):
        prm, info = fit(ss_train, a.max_iter)
    prm.meta = {"source": "calibrated", "data_source": data_source(cfg), "train_scenes": ss_train.dates,
                "holdout_scenes": ss_hold.dates,
                "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    report = {"data_source": data_source(cfg), "mode": cfg["mode"],
              "notice": ("SYNTHETIC: these scenes are generated by the sample-mode truth model; metrics test the "
                         "pipeline only, not real accuracy.") if cfg["mode"] == "sample" else
                        "Real Landsat scenes; holdout scenes were never used for calibration or ML training.",
              "split": {"train": ss_train.dates, "holdout": ss_hold.dates, "train_cells": ss_train.m,
                        "holdout_cells": ss_hold.m},
              "fit": {k: v for k, v in info.items() if k not in ("se_u", "space")},
              "metrics": {"prior": {"train": evaluate(ss_train, prior)["all"], "holdout": evaluate(ss_hold, prior)["all"]},
                          "calibrated": {"train": evaluate(ss_train, prm), "holdout": evaluate(ss_hold, prm)}}}
    from validation.landsat import pattern_metrics
    report["pattern_holdout"] = {k: pattern_metrics(ss_hold.dates, ss_hold.scene_of, predict(ss_hold, p_)[0], ss_hold.lst)
                                 for k, p_ in (("prior", prior), ("calibrated", prm))}
    if cfg["mode"] == "sample" and "truth" in idx:
        truth = P.Params.from_dict(idx["truth"])
        report["truth_comparison"] = [{"param": r["param"], "class": r["class"], "truth": P.get_value(
            truth, r["param"], None if r["class"] is None else P.CLASSES.index(r["class"])), "fitted": r["fitted"],
            "prior": r["prior"]} for r in info["fit_table"]]
    write_json(out / "params.json", prm.to_dict())
    with stage("calibrate_robustness"):
        report["robustness"] = robustness(cfg, st, prm, info)
    write_json(out / "report.json", report)
    h = report["metrics"]["calibrated"]["holdout"]["all"]
    log.info(kv(stage="calibrate", holdout_rmse=round(h["rmse"], 2), holdout_r2=round(h["r2"], 3),
                prior_holdout_rmse=round(report["metrics"]["prior"]["holdout"]["rmse"], 2),
                data_source=data_source(cfg)))
    if not a.skip_ml:
        from ml.train import train_and_evaluate
        train_and_evaluate(cfg, st, prm, ss_train, ss_hold, report)
        write_json(out / "report.json", report)
    with stage("calibrate_air"):
        air = fit_air(cfg, st, prm, ss_train.dates, ss_hold.dates)
    if air is not None:
        report["air"] = air
        write_json(out / "params.json", prm.to_dict())
        write_json(out / "report.json", report)
        if air.get("available"):
            log.info(kv(stage="calibrate_air", gamma=round(air["gamma"], 2), beta=round(air["urban_beta_k"], 2),
                        sigma0=air["sigma0_m"],
                        holdout_rmse=round(air["rmse_fitted"]["holdout"] or -1, 2)))


if __name__ == "__main__":
    main()
