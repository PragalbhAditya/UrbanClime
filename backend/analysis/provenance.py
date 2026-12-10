"""Provenance block carried by every API response: where a number came from and how to reproduce it.

data_mode   sample | real | place (a map view modelled with Patna's parameters)
data_source synthetic | real
run_id      model run of the day (or a hash over all days)
model       UrbanClime version + git commit of the run
aoi         name, bbox (WGS84), CRS;  grid_m = computational cell size (NOT the native resolution of the inputs)
processed   UTC time the run was produced
sources     what was used for that day, with acquisition dates (Landsat item + overpass time, weather date, layers)
"""
from __future__ import annotations

import json
from functools import lru_cache

from core.config import data_source
from core.datasets import SAMPLE_DATASET, catalogue
from core.paths import cache_dir, read_index, runs_dir

MODEL_VERSION = "2.0.0"


def _manifest(cfg: dict, date: str) -> dict:
    p = runs_dir(cfg) / date / "manifest.json"
    return json.loads(p.read_text()) if p.exists() else {}


@lru_cache(maxsize=64)
def _cached(mode: str, place: str | None, date: str | None, key: str) -> str:
    from core.config import config_for
    cfg = config_for(mode)
    return json.dumps(build(cfg, date))


def block(cfg: dict, date: str | None = None) -> dict:
    """Provenance for one day (or the whole run set). Cached per (mode, place, date, run set)."""
    try:
        key = (runs_dir(cfg) / "latest.json").stat().st_mtime_ns
    except FileNotFoundError:
        key = 0
    return json.loads(_cached(cfg["mode"], cfg.get("place"), date, str(key)))


def build(cfg: dict, date: str | None = None) -> dict:
    src = data_source(cfg)
    latest = runs_dir(cfg) / "latest.json"
    runs = json.loads(latest.read_text())["runs"] if latest.exists() else {}
    man = _manifest(cfg, date) if date else {}
    if not man and runs:
        man = _manifest(cfg, sorted(runs)[-1])
    mode = "place" if cfg.get("place") else cfg["mode"]
    out = {
        "data_mode": mode, "data_source": src, "synthetic": src == "synthetic",
        "run_id": runs.get(date) if date else None,
        "model": {"version": MODEL_VERSION, "git_commit": man.get("git_commit"), "config_hash": man.get("config_hash"),
                  "ml": man.get("ml")},
        "aoi": {"name": cfg["aoi"]["name"], "bbox": cfg["aoi"]["bbox"], "crs": cfg["aoi"]["crs"]},
        "grid_m": cfg["aoi"]["cell_size_m"],
        "resolution_note": "100 m is the computational grid. Native input resolution differs: Landsat thermal ~100 m, "
                           "weather ~9-28 km, land cover 10 m, population ~30 m.",
        "processed": man.get("created"),
    }
    if src == "synthetic":
        out["sources"] = [{"name": SAMPLE_DATASET["name"], "acquired": f"generated, seed {cfg['sample']['seed']}"}]
        return out
    sources = []
    try:
        idx = read_index(cfg)
    except FileNotFoundError:
        idx = {}
    scene = next((s for s in idx.get("scenes", []) if s.get("date") == date), None) if date else None
    if scene:
        sources.append({"name": "Landsat 8/9 C2 L2", "item": scene.get("item"), "acquired": scene.get("time_utc")})
    if date:
        sources.append({"name": "ERA5-Land / ERA5 (Open-Meteo) + NASA POWER LW", "acquired": f"{date} (+48 h spin-up)"})
    cat = catalogue(cfg)
    static = cache_dir(cfg) / "static"
    for layer, ds in (("fractions", "worldcover"), ("height", "heights"), ("population", "population")):
        if ds in cat:
            side = static / f"{layer}.tif.json"
            downloaded = json.loads(side.read_text()).get("created") if side.exists() else None
            sources.append({"name": cat[ds]["name"], "acquired": cat[ds]["date"], "downloaded": downloaded})
    out["sources"] = sources
    return out
