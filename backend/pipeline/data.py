"""`make data` — build the cached inputs for the configured mode.

sample: synthetic city + synthetic weather (+ synthetic satellite scenes) in data/cache/sample. No credentials.
real:   real Patna inputs into data/cache/real/<cache key>/. Default source "open": public no-login mirrors
        (Planetary Computer, Microsoft footprints, Meta HRSL, Open-Meteo ERA5/ERA5-Land, NASA POWER, IEM METAR).
        Source "gee": Earth Engine exports (needs EE_PROJECT + `earthengine authenticate`).
        Cached layers are reused; --force re-downloads; --dry-run prints the planned requests only.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import numpy as np

from core.config import config_for, data_source
from core.grid import grid_for
from core.io import read_layer, write_json, write_layer
from core.log import kv, log, stage
from core.paths import cache_dir
from model.params import CLASSES
from pipeline import sample as S
from pipeline.gee import EE, rescale_to_total, split_built

STATIC = ("fractions", "height", "ndvi", "ndwi", "albedo", "dem", "population")


def build_sample(cfg: dict, force: bool = False) -> Path:
    out = cache_dir(cfg)
    grid = grid_for(cfg)
    seed = cfg["sample"]["seed"]
    meta = {"data_source": "synthetic", "source": "UrbanClime synthetic city generator", "seed": seed,
            "warning": "SYNTHETIC - not Patna data"}
    with stage("sample_city", seed=seed):
        city = S.make_city(grid, seed)
        write_layer(out / "static/fractions.tif", grid, city["fractions"], meta, list(CLASSES))
        for k in ("height", "ndvi", "ndwi", "albedo", "ndmi", "dem"):
            write_layer(out / f"static/{k}.tif", grid, city[k], meta, [k])
        write_layer(out / "static/population.tif", grid, np.stack([city["pop"], city["vuln"]]), meta, ["pop", "vuln"])
    lon, lat = grid.center_lonlat
    days, scenes = S.SAMPLE_DAYS, S.scene_days(seed)
    with stage("sample_weather", days=len(days), scenes=len(scenes)):
        for d in days + scenes:
            p = out / f"forcing/{d['date']}.csv"
            p.parent.mkdir(parents=True, exist_ok=True)
            S.synthetic_forcing(d, lon, lat, cfg["model"]["spinup_hours"]).to_csv(p, index=False)
    index = {"data_source": "synthetic", "mode": "sample", "grid": grid.to_dict(), "static": list(STATIC),
             "days": [{"date": d["date"], "label": d["label"]} for d in days],
             "scene_days": scenes, "scenes": [], "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    write_json(out / "index.json", index)
    try:                                   # synthetic "Landsat" scenes need the physics model (Phase 3)
        from pipeline.scenes import make_synthetic_scenes
        make_synthetic_scenes(cfg, force=force)
    except ImportError:
        log.info(kv(stage="sample_scenes", status="skipped", reason="physics_model_not_built"))
    return out


def build_real(cfg: dict, dry_run: bool = False, force: bool = False, source: str | None = None) -> Path:
    out = cache_dir(cfg)
    grid = grid_for(cfg)
    if (source or cfg.get("real_source", "open")) == "open" and not dry_run:
        from pipeline import opendata
        return opendata.build(cfg, out, grid, force)
    ee = EE(cfg, grid, dry_run=dry_run)
    raw = out / "raw"

    def need(p: Path) -> bool:
        return force or not p.exists()

    with stage("gee_static"):
        for name, fn in (("worldcover", ee.worldcover), ("buildings", ee.buildings), ("sentinel2", ee.sentinel2),
                         ("dem", ee.dem), ("population", ee.population)):
            p = raw / f"{name}.tif"
            if dry_run or need(p):
                fn(p)
    with stage("gee_scenes"):
        scenes = ee.landsat_dates()
        for s in scenes:
            p = out / f"scenes/{s['date']}.tif"
            if dry_run or need(p):
                ee.landsat_scene(s["date"], p)
    run_dates = sorted({s["date"] for s in scenes} | set(cfg["dates"]["run_extra"]))
    with stage("gee_era5", dates=len(run_dates)):
        for d in run_dates:
            p = out / f"forcing/{d}.csv"
            if dry_run or need(p):
                ee.era5(d, cfg["model"]["spinup_hours"], p)
    if dry_run:
        print("\n".join(["Planned Earth Engine requests (dry run, nothing downloaded):"] + [f"  - {x}" for x in ee.planned]))
        return out

    with stage("assemble_static"):
        meta = {"data_source": "real"}
        wc, _ = read_layer(raw / "worldcover.tif")          # built, tree, lowveg, bare, water
        bld, bmeta = read_layer(raw / "buildings.tif")       # roof, height
        roof, paved = split_built(wc[0], np.nan_to_num(bld[0]))
        fr = np.stack([roof, paved, wc[1], wc[2], wc[3], wc[4]])
        fr = np.nan_to_num(fr).clip(0, None)
        fr /= np.maximum(fr.sum(0, keepdims=True), 1e-6)
        write_layer(out / "static/fractions.tif", grid, fr, {**meta, "source": "WorldCover v200 + Open Buildings"}, list(CLASSES))
        write_layer(out / "static/height.tif", grid, np.nan_to_num(bld[1]), {**meta, **bmeta}, ["height"])
        s2, smeta = read_layer(raw / "sentinel2.tif")
        for i, k in enumerate(("ndvi", "ndwi", "albedo")):
            write_layer(out / f"static/{k}.tif", grid, s2[i], {**meta, **smeta}, [k])
        dem, dmeta = read_layer(raw / "dem.tif")
        write_layer(out / "static/dem.tif", grid, dem[0], {**meta, **dmeta}, ["dem"])
        pop, pmeta = read_layer(raw / "population.tif")
        p, change = rescale_to_total(np.nan_to_num(pop[0]), float(pmeta.get("source_total") or 0))
        v = np.nan_to_num(pop[1]) * (p.sum() / max(np.nansum(pop[0]), 1e-9))
        log.info(kv(stage="worldpop_rescale", percent_change=round(change, 2)))
        write_layer(out / "static/population.tif", grid, np.stack([p, v]),
                    {**meta, **pmeta, "rescale_percent": change}, ["pop", "vuln"])
    index = {"data_source": "real", "mode": "real", "grid": grid.to_dict(), "static": list(STATIC),
             "days": [{"date": d, "label": f"{d} (ERA5-Land forcing)"} for d in run_dates], "scenes": scenes,
             "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    write_json(out / "index.json", index)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["sample", "real"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--source", choices=["open", "gee"], help="real-mode input source (default: config real_source)")
    a = ap.parse_args(argv)
    cfg = config_for(a.mode)
    log.info(kv(stage="data", mode=cfg["mode"], data_source=data_source(cfg)))
    out = build_sample(cfg, a.force) if cfg["mode"] == "sample" else build_real(cfg, a.dry_run, a.force, a.source)
    log.info(kv(stage="data", status="ok", out=out))


if __name__ == "__main__":
    main()
