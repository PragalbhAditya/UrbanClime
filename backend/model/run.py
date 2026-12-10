"""`make model` — run the 24 h surface/air temperature model for every run date.

Outputs per date in data/runs/<mode>/<date>/: ts.tif (24 bands, deg C, physics + ML if shipped), ts_physics.tif,
ta.tif and manifest.json (run_id, data_source, config hash, data versions, git commit, params, timings).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from core.config import ROOT, config_for, config_hash, data_source
from core.grid import Grid, grid_for
from core.io import read_layer, write_json, write_layer
from core.log import kv, log, stage
from core.paths import cache_dir, read_index, runs_dir
from model import airtemp, seb
from model import forcing as F
from model import params as P
from model.surface import Surface, build_columns, coupling

HOURS = list(range(24))


def overpass_hour(cfg: dict) -> float:
    h, m = cfg["model"]["overpass_ist"].split(":")
    return int(h) + int(m) / 60


@dataclass
class Static:
    grid: Grid
    fr: np.ndarray        # (6, n)
    height: np.ndarray
    ndvi: np.ndarray
    ndwi: np.ndarray
    albedo: np.ndarray
    dem: np.ndarray
    pop: np.ndarray
    vuln: np.ndarray
    lon: np.ndarray
    lat: np.ndarray
    versions: dict
    ndmi: np.ndarray | None = None

    @property
    def n(self) -> int:
        return self.grid.size

    def surface(self, cells=None, ndvi=None, ndwi=None, ndmi=None) -> Surface:
        idx = np.arange(self.n) if cells is None else np.asarray(cells)
        m = ndmi if ndmi is not None else self.ndmi
        return Surface(self.fr[:, idx].astype(float), self.height[idx].astype(float),
                       (self.ndvi if ndvi is None else ndvi)[idx].astype(float),
                       (self.ndwi if ndwi is None else ndwi)[idx].astype(float),
                       ndmi=None if m is None else np.asarray(m)[idx].astype(float))


def load_static(cfg: dict) -> Static:
    d = cache_dir(cfg) / "static"
    if not d.exists():
        raise FileNotFoundError(f"no cached inputs in {d}; run `make data MODE={cfg['mode']}`")
    grid = grid_for(cfg)
    lay, ver = {}, {}
    for name in ("fractions", "height", "ndvi", "ndwi", "albedo", "dem", "population"):
        arr, side = read_layer(d / f"{name}.tif")
        lay[name] = np.nan_to_num(arr.reshape(arr.shape[0], -1))
        ver[name] = side.get("created", "")
    ndmi = None
    if (d / "ndmi.tif").exists():
        arr, side = read_layer(d / "ndmi.tif")
        ndmi = arr.reshape(-1)
        ver["ndmi"] = side.get("created", "")
    lon, lat = grid.lonlat
    fr = lay["fractions"]
    fr = fr / np.maximum(fr.sum(0, keepdims=True), 1e-6)
    return Static(grid, fr, lay["height"][0], lay["ndvi"][0], lay["ndwi"][0], lay["albedo"][0], lay["dem"][0],
                  lay["population"][0], lay["population"][1], lon.ravel(), lat.ravel(), ver,
                  None if ndmi is None else _fill_ndmi(ndmi, fr))


def _fill_ndmi(ndmi: np.ndarray, fr: np.ndarray) -> np.ndarray:
    from model.surface import NDMI_REF
    est = np.tensordot(NDMI_REF, fr, 1)
    return np.where(np.isfinite(ndmi), ndmi, est)


def forcing_for(cfg: dict, date: str, st: Static, cells=None) -> F.Forcing:
    idx = np.arange(st.n) if cells is None else np.asarray(cells)
    path = cache_dir(cfg) / "forcing" / f"{date}.csv"
    if not path.exists():
        raise FileNotFoundError(f"no forcing for {date}; run `make data`")
    return F.load(path, date, st.lon[idx], st.lat[idx], st.dem[idx], cfg["model"]["spinup_hours"],
                  cfg["model"]["substep_minutes"], cfg["aoi"].get("tz", F.DEFAULT_TZ))


def simulate(cols: seb.Columns, f: F.Forcing, hours) -> np.ndarray:
    """Tile Ts (K) at local hours, shape (len(hours), ncol)."""
    return seb.integrate(cols, f, [f.hour_index(h) for h in hours])["ts"]


def winds(f: F.Forcing, ts_cell: np.ndarray, ta_ref: np.ndarray) -> list[tuple[float, float, bool]]:
    """Per-hour AOI wind (u, v) and stability flag (domain-mean surface cooler than the air => stable)."""
    uu, vv = f.hourly("uu"), f.hourly("vv")
    stable = (ts_cell - ta_ref).reshape(24, -1).mean(axis=1) < 0
    return [(float(uu[h]), float(vv[h]), bool(stable[h])) for h in range(24)]


def physics_day(cfg: dict, date: str, st: Static, prm: P.Params, surf: Surface | None = None,
                f: F.Forcing | None = None) -> dict:
    """Physics for all cells: tile Ts at 24 hours + overpass, cell Ts, excess A and Ta (all K, flat cells).
    `f` overrides the cached archive forcing (used by the forecast)."""
    surf = surf or st.surface()
    f = f or forcing_for(cfg, date, st)
    cols = build_columns(surf, prm)
    hrs = HOURS + [overpass_hour(cfg)]
    tile = simulate(cols, f, hrs)
    ts_cell = seb.mix_cells(cols, tile, st.n)                       # (25, n)
    ta_ref = np.stack([f.at(int(round(f.hour_index(h))))["ta"] for h in HOURS])   # (24, n)
    excess = prm.ta_gamma * seb.cell_sum(cols, coupling(cols)[None] * (tile[:24] - ta_ref[:, cols.cell]), st.n)
    w = winds(f, ts_cell[:24], ta_ref)
    ny, nx = st.grid.shape
    ta = airtemp.air_temperature(excess.reshape(24, ny, nx), ta_ref.reshape(24, ny, nx), w, prm.ta_sigma0, st.grid.cell)
    urban = airtemp.night_weight(f.hourly("sw"), prm.ta_night_sw)[:, None, None] * airtemp.urban_field(
        (surf.fr[0] + surf.fr[1]).reshape(ny, nx))[None]
    ta = ta + prm.ta_urban_beta * urban
    return {"tile": tile, "cols": cols, "ts": ts_cell[:24], "ts_overpass": ts_cell[24], "excess": excess,
            "ta_ref": ta_ref, "ta": ta.reshape(24, -1), "winds": w, "forcing": f, "urban": urban.reshape(24, -1)}


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=5).stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def params_path(cfg: dict) -> Path:
    return runs_dir(cfg) / "calibration" / "params.json"


@lru_cache(maxsize=4)
def _ml_cached(path: str, mtime: float):
    from ml.apply import load_ml
    return load_ml(Path(path))


def load_ml(cfg: dict):
    p = runs_dir(cfg) / "ml" / "model.json"
    if not p.exists():
        return None
    return _ml_cached(str(p), p.stat().st_mtime)


def day_surface(cfg: dict, date: str, st: Static) -> Surface:
    """Static surface with that day's observed state where the scene is clear — NDVI, NDWI, NDMI and water extent,
    exactly as calibration and the ML layer saw them (build_sceneset) — and the composites elsewhere."""
    from model.surface import apply_water
    surf = st.surface()
    scene = cache_dir(cfg) / "scenes" / f"{date}.tif"
    comp = cache_dir(cfg) / "static" / "water_frac.tif"
    water = None
    if scene.exists():
        arr, _ = read_layer(scene)
        b = arr.reshape(arr.shape[0], -1)
        clear = np.isfinite(b[0]) & (np.nan_to_num(b[1]) >= 0.5)
        for attr, band in (("ndvi", 2), ("ndwi", 3), ("ndmi", 5)):
            if b.shape[0] > band and getattr(surf, attr) is not None:
                setattr(surf, attr, np.where(clear & np.isfinite(b[band]), b[band], getattr(surf, attr)))
        water = b[6] if b.shape[0] > 6 else None
    if water is None and comp.exists():
        water = read_layer(comp)[0].reshape(-1)
    if water is not None:
        surf.fr = apply_water(surf.fr, water)
    return surf


def served_day(cfg: dict, date: str, st: Static, prm: P.Params) -> tuple[np.ndarray, np.ndarray, dict, str]:
    """The served product for one day: Ts (deg C, (24, n)) = physics + ML correction when shipped, physics Ts,
    the physics output and the ML note. run_date writes exactly this; the error map evaluates it."""
    surf = day_surface(cfg, date, st)
    out = physics_day(cfg, date, st, prm, surf)
    ts_phys = out["ts"] - 273.15
    ml = load_ml(cfg)
    if ml is not None and ml.shipped:
        from ml.apply import correction_by_hour
        return (ts_phys + correction_by_hour(ml, cfg, st, out, surf), ts_phys, out,
                "physics + ML residual correction (daylight hours, scaled by shortwave; none at night)")
    note = f"physics only — ML not shipped: {ml.reason}" if ml is not None else "physics only (no ML layer trained)"
    return ts_phys, ts_phys, out, note


def run_date(cfg: dict, date: str, st: Static, prm: P.Params) -> dict:
    t0 = time.perf_counter()
    ts, ts_phys, out, ml_note = served_day(cfg, date, st, prm)
    ml = load_ml(cfg)
    ny, nx = st.grid.shape
    d = runs_dir(cfg) / date
    src = data_source(cfg)
    meta = {"data_source": src, "date": date, "units": "degC", "bands": f"local hour 00..23 {cfg['aoi'].get('tz', F.DEFAULT_TZ)}"}
    names = [f"h{h:02d}" for h in HOURS]
    write_layer(d / "ts.tif", st.grid, ts.reshape(24, ny, nx), {**meta, "variable": "ts", "ml": ml_note}, names)
    write_layer(d / "ts_physics.tif", st.grid, ts_phys.reshape(24, ny, nx), {**meta, "variable": "ts_physics"}, names)
    write_layer(d / "ta.tif", st.grid, (out["ta"] - 273.15).reshape(24, ny, nx), {**meta, "variable": "ta"}, names)
    secs = round(time.perf_counter() - t0, 2)
    manifest = {
        "date": date, "data_source": src, "mode": cfg["mode"], "config_hash": config_hash(cfg),
        "data_versions": st.versions, "git_commit": git_commit(), "params": prm.to_dict(),
        "ml": ml_note, "ml_shipped": bool(ml is not None and ml.shipped), "seed": cfg["sample"]["seed"],
        "seconds": secs, "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    manifest["run_id"] = hashlib.sha256(json.dumps({k: manifest[k] for k in ("date", "config_hash", "data_versions",
                                                                            "params", "ml")}, sort_keys=True,
                                                   default=str).encode()).hexdigest()[:12]
    write_json(d / "manifest.json", manifest)
    log.info(kv(stage="model_run", date=date, run_id=manifest["run_id"], seconds=secs, data_source=src))
    return manifest


def run_dates(cfg: dict) -> list[dict]:
    idx = read_index(cfg)
    return idx["days"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["sample", "real"])
    ap.add_argument("--date", action="append", help="only these dates")
    a = ap.parse_args(argv)
    cfg = config_for(a.mode)
    st = load_static(cfg)
    prm = P.load(params_path(cfg))
    if prm.meta.get("source") == "defaults":
        log.info(kv(stage="model", note="no calibration found, using default parameters (run make calibrate)"))
    days = [d for d in run_dates(cfg) if not a.date or d["date"] in a.date]
    with stage("model", dates=len(days), mode=cfg["mode"]):
        manifests = [run_date(cfg, d["date"], st, prm) for d in days]
    write_json(runs_dir(cfg) / "latest.json", {"data_source": data_source(cfg), "days": days,
                                                "runs": {m["date"]: m["run_id"] for m in manifests}})


if __name__ == "__main__":
    main()
