"""SAMPLE MODE ONLY: synthetic "Landsat" LST scenes so calibration and the ML layer can be exercised end to end.

Truth = the physics model with hidden "true" parameters (perturbed from the defaults)
        + a structured term the physics does not contain (canyon/anthropogenic warming over dense tall roofs,
          a river-breeze cooling near the Ganga) so the ML residual layer has something real to learn
        + sensor-like white noise and spatially correlated noise, and random cloud blobs (masked).
Metrics against these scenes only test the PIPELINE. They say nothing about real accuracy.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter

from core.config import config_for
from core.io import write_json, write_layer
from core.log import stage
from core.paths import cache_dir, read_index
from model import params as P
from model.params import LOWVEG, ROOF, TREE, WATER

# Hidden "true" parameters for the synthetic world (calibration should move towards these).
TRUTH = {("alpha", "paved"): 0.11, ("alpha", "roof"): 0.19, ("ef0", "lowveg"): 0.30, ("ef0", "bare"): 0.05,
         ("inertia", "paved"): 1800.0, ("ef0", "tree"): 0.76, ("inertia", "water"): 14000.0, ("alpha", "bare"): 0.28,
         ("b_ndvi", None): 0.8, ("b_ndmi", None): 1.4}


def truth_params() -> P.Params:
    p = P.defaults()
    for (name, cls), v in TRUTH.items():
        P.set_value(p, name, None if cls is None else P.CLASSES.index(cls), v)
    p.meta = {"source": "synthetic truth (sample mode)"}
    return p


def structured_error(st, rng) -> np.ndarray:
    """K, flat cells: what the synthetic 'satellite' sees that the physics does not model."""
    ny, nx = st.grid.shape
    water = st.fr[WATER].reshape(ny, nx) > 0.5
    dist = distance_transform_edt(~water) * st.grid.cell
    canyon = 1.6 * st.fr[ROOF] * np.clip(st.height / 10.0, 0, 2)
    breeze = -1.8 * np.exp(-dist.ravel() / 300.0) * (~water.ravel())
    corr = gaussian_filter(rng.standard_normal((ny, nx)), 3)
    corr = 0.45 * corr / corr.std()
    return canyon + breeze + corr.ravel() + rng.normal(0, 0.6, st.n)


def make_synthetic_scenes(cfg: dict, force: bool = False) -> list[dict]:
    from model.run import forcing_for, load_static  # needs the static layers written first
    from model.seb import integrate, mix_cells
    from model.surface import build_columns

    assert cfg["mode"] == "sample", "synthetic scenes exist only in sample mode"
    out_dir = cache_dir(cfg)
    index = read_index(cfg)
    st = load_static(cfg)
    truth = truth_params()
    rng = np.random.default_rng(cfg["sample"]["seed"] + 101)
    ny, nx = st.grid.shape
    h_ov = 10 + 20 / 60
    scenes = []
    with stage("sample_scenes", n=len(index["scene_days"])):
        for day in index["scene_days"]:
            green = rng.uniform(-0.06, 0.06)                     # seasonal greenness of crops/grass
            ndvi = st.ndvi + green * st.fr[LOWVEG] + 0.5 * green * st.fr[TREE]
            surf = st.surface(ndvi=ndvi)
            f = forcing_for(cfg, day["date"], st)
            cols = build_columns(surf, truth)
            tile = integrate(cols, f, [f.hour_index(h_ov)])["ts"]
            lst = mix_cells(cols, tile, st.n)[0] - 273.15 + structured_error(st, rng)
            clouds = gaussian_filter(rng.standard_normal((ny, nx)), 6)
            thr = np.quantile(clouds, 1 - rng.uniform(0.03, 0.22))      # 3-22 % of the scene under cloud
            valid = (clouds < thr).ravel().astype(np.float32)
            lst = np.where(valid > 0, lst, np.nan)
            ndmi = st.ndmi if st.ndmi is not None else surf.ndmi
            bands = np.stack([lst, valid, ndvi, st.ndwi, st.albedo, ndmi]).reshape(6, ny, nx)
            write_layer(out_dir / f"scenes/{day['date']}.tif", st.grid, bands,
                        {"data_source": "synthetic", "source": "synthetic Landsat-like scene (physics truth + "
                         "structured error + noise)", "date": day["date"]}, ["lst_c", "valid", "ndvi", "ndwi", "albedo", "ndmi"])
            t_utc = dt.datetime.fromisoformat(day["date"]) + dt.timedelta(hours=h_ov) - dt.timedelta(hours=5, minutes=30)
            scenes.append({"date": day["date"], "time_utc": t_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "valid_fraction": round(float(valid.mean()), 3), "synthetic": True})
    index["scenes"] = scenes
    index["truth"] = truth.to_dict()
    write_json(out_dir / "index.json", index)
    return scenes


if __name__ == "__main__":
    make_synthetic_scenes(config_for("sample"))
