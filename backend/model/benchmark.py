"""`make bench` — NFR-01 (full 24 h run < 5 min) and NFR-02 (1 km² what-if < 10 s) timings.

Times (1) a full 24 h run on a synthetic city the size of the real Patna AOI (~260 x 134 cells) and
(2) a 1 km² tree what-if on the sample-mode model day. Prints JSON; exits non-zero if a target is missed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from core.config import config_for
from core.grid import grid_for
from model import forcing as F
from model import seb
from model.params import defaults
from model.surface import Surface, build_columns
from pipeline import sample as S


def full_run_patna_size() -> dict:
    cfg = config_for("real")
    grid = grid_for(cfg)                                     # the real AOI grid, synthetic contents
    city = S.make_city(grid, 1)
    n = grid.size
    lon, lat = grid.lonlat
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "f.csv"
        S.synthetic_forcing(S.SAMPLE_DAYS[0], float(lon.mean()), float(lat.mean())).to_csv(p, index=False)
        t0 = time.perf_counter()
        f = F.load(p, S.SAMPLE_DAYS[0]["date"], lon.ravel(), lat.ravel(), city["dem"].ravel())
        surf = Surface(city["fractions"].reshape(6, n).astype(float), city["height"].ravel().astype(float),
                       city["ndvi"].ravel().astype(float), city["ndwi"].ravel().astype(float))
        cols = build_columns(surf, defaults())
        tile = seb.integrate(cols, f, [f.hour_index(h) for h in range(24)])["ts"]
        seb.mix_cells(cols, tile, n)
        secs = time.perf_counter() - t0
    return {"cells": n, "columns": int(cols.n), "seconds": round(secs, 2), "target_s": 300, "ok": secs < 300}


def whatif_1km2() -> dict:
    from model import whatif
    from model.service import day_context
    cfg = config_for("sample")
    from core.paths import read_index
    date = read_index(cfg)["days"][0]["date"]
    ctx = day_context("sample", date)
    g = ctx.st.grid
    r0, c0 = g.ny // 2 - 5, g.nx // 2 - 5
    poly = {"type": "Polygon", "coordinates": [g.cell_polygon_lonlat(r0, c0, r0 + 10, c0 + 10)]}
    t0 = time.perf_counter()
    res = whatif.run(ctx, {"date": date, "type": "trees", "intensity": 0.5, "polygon": poly})
    secs = time.perf_counter() - t0
    return {"area_km2": res["area_km2"], "cells": res["affected_cells"], "seconds": round(secs, 3), "target_s": 10,
            "ok": secs < 10, "mean_delta_ts": round(res["mean_delta_c"]["ts"], 2)}


def main():
    out = {"nfr01_full_run_patna_aoi": full_run_patna_size()}
    try:
        out["nfr02_whatif_1km2"] = whatif_1km2()
    except FileNotFoundError as e:
        out["nfr02_whatif_1km2"] = {"skipped": f"{e} (run `make data model` first)", "ok": True}
    print(json.dumps(out, indent=2))
    sys.exit(0 if all(v.get("ok") for v in out.values()) else 1)


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
