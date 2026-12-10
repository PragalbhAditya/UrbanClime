"""What-if interventions: edit the surface inside a polygon, re-run ONLY the edited cells, return the change.

Exactness: Ts columns are independent, so re-running just the edited cells (baseline and scenario, same forcing)
gives exactly the full-grid answer. The 2 m air temperature change spreads through the linear mixing kernel, so
it is computed on the edited bounding box plus the kernel radius (the "buffer"): delta_Ta = K (*) delta_A.

Interventions (intensity I in [0, 1], cell coverage w in [0, 1]):
  trees      +w*min(I, paved+lowveg+bare) tree canopy, taken proportionally from paved/low vegetation/bare;
             remaining paved tile gets shade: SW x (1 - k_shade * added canopy)          k_shade 0.5 (0.3-0.7)
  park       w*I of the non-tree, non-water area (roof, paved, lowveg, bare) becomes park:
             50 % trees + 50 % irrigated grass (EF 0.6 (0.5-0.7), NDVI 0.7)
  water      w*I of the non-water area becomes open water (EF 0.8 (0.7-0.9))
  cool_roof  roof albedo -> alpha + w*I*(0.65 (0.55-0.75) - alpha); roof emissivity -> max(current, 0.90)
  green_roof share s = w*I of roofs greened: roof EF -> blend towards 0.40 (0.25-0.55, irrigated extensive green
             roof, assumed), roof albedo/emissivity -> blend towards the calibrated grass values
  depave     w*I of the paving becomes (rain-fed) grass; greening: w*I of bare ground becomes (rain-fed) grass
Assumptions are returned with every result; low/high-effect assumption sets give a range.

Beyond temperature, every result carries (all from the same runs, nothing per-intervention assumed except costs):
  water      added evapotranspiration on the modelled day: sum_h dLE_h * 3600 s / lambda, x cell area (litres/day)
  benefit    residents of cells whose 2 m air temperature drops by >= 0.1 deg C at the hottest hour (and of edited
             cells whose surface drops by >= 1 deg C); person-degrees of air cooling
  cost       treated area x unit costs from config.yaml (interventions.unit_cost) — documented assumptions, with source
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import shape

from model import airtemp, seb
from model.params import BARE, LOWVEG, PAVED, ROOF, TREE, WATER, Params
from model.surface import NDMI_REF, NDVI_REF, NDWI_REF, Surface, build_columns, coupling, tile_ef

TYPES = ("trees", "park", "water", "cool_roof", "green_roof", "depave", "greening")
VARIANTS = {  # central, low-effect, high-effect assumption values
    "k_shade": (0.5, 0.3, 0.7), "irrigated_ef": (0.6, 0.5, 0.7), "water_ef": (0.8, 0.7, 0.9),
    "cool_albedo": (0.65, 0.55, 0.75), "green_roof_ef": (0.40, 0.25, 0.55),
}
LAMBDA_V = 2.45e6            # J/kg latent heat of vaporisation
AIR_BENEFIT_C = -0.1         # a resident "benefits" if 2 m air temperature drops by at least 0.1 deg C
SURFACE_BENEFIT_C = -1.0     # ... or (edited cells) surface temperature drops by at least 1 deg C
MAINTENANCE = {
    "trees": "Watering for the first 2-3 years, tree guards, pruning; survival monitoring.",
    "park": "Irrigation through the dry season, mowing, litter and path upkeep, security.",
    "water": "Inflow and water-quality management, desilting, mosquito control, edge safety.",
    "cool_roof": "Cleaning; reflectance falls as coatings soil and age, so recoat every few years.",
    "green_roof": "Irrigation in the dry season, weeding, drainage checks; needs roof load-bearing capacity.",
    "depave": "Mowing or shrub care; drainage; protecting the area from re-paving or parking.",
    "greening": "Establishment watering, mowing, protection from encroachment.",
}
LITERATURE = {
    "trees": "Urban trees: land SURFACE temperature 0-4 K (southern Europe) to 8-12 K (central Europe) below continuous "
             "urban fabric (Schwaab et al. 2021); AIR cooling is much smaller and strongest above ~40 % canopy "
             "(Ziter et al. 2019).",
    "park": "Parks are on average ~0.94 °C cooler in AIR temperature than surroundings (Bowler et al. 2010 meta-analysis).",
    "water": "Urban blue space cools AIR by ~2.5 K on average during the day (Völker et al. 2013); water can warm "
             "its surroundings at night.",
    "cool_roof": "Cool roofs: average urban AIR temperature drops ~0.1-0.33 K (mean ~0.2 K) per 0.1 rise in roof "
                 "albedo; city-wide albedo increases ~0.3 K average, ~0.9 K peak per 0.1 (Santamouris 2014).",
    "green_roof": "Green roofs mainly cool the ROOF SURFACE and the building below; their effect on street-level AIR "
                  "temperature is small unless many roofs are greened and irrigated (Santamouris 2014 review).",
    "depave": "Replacing paving with vegetation cools mainly through evapotranspiration, which needs soil moisture; "
              "canopy and impervious cover interact (Ziter et al. 2019). Rain-fed grass gives little cooling in the "
              "dry pre-monsoon season.",
    "greening": "Vegetating bare ground cools through evapotranspiration only when soil water is available; without "
                "irrigation the pre-monsoon effect is small (qualitative; no single published range applies).",
}


class WhatIfError(ValueError):
    def __init__(self, status: int, code: str, message: str, detail=None):
        super().__init__(message)
        self.status, self.code, self.detail = status, code, detail


@dataclass
class Coverage:
    cells: np.ndarray      # flat cell indices with w > 0
    w: np.ndarray          # coverage fraction per cell
    area_km2: float


def coverage(grid, polygon: dict, max_km2: float) -> Coverage:
    try:
        geom = shape(polygon)
    except Exception as e:  # noqa: BLE001
        raise WhatIfError(400, "bad_request", "malformed GeoJSON polygon", str(e)) from e
    if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty:
        raise WhatIfError(400, "bad_request", "geometry must be a Polygon")
    if not geom.is_valid:
        raise WhatIfError(400, "bad_request", "polygon is not valid (self-intersecting?)", shapely.is_valid_reason(geom))
    tr = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True)
    g = shapely.transform(geom, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
    area_km2 = g.area / 1e6
    if area_km2 > max_km2:
        raise WhatIfError(413, "too_large", f"polygon is {area_km2:.1f} km², the limit is {max_km2:g} km²")
    minx, miny, maxx, maxy = g.bounds
    c0, c1 = int(np.floor((minx - grid.x0) / grid.cell)), int(np.ceil((maxx - grid.x0) / grid.cell))
    r0, r1 = int(np.floor((grid.y_top - maxy) / grid.cell)), int(np.ceil((grid.y_top - miny) / grid.cell))
    c0, r0 = max(c0, 0), max(r0, 0)
    c1, r1 = min(c1, grid.nx), min(r1, grid.ny)
    if c1 <= c0 or r1 <= r0:
        raise WhatIfError(400, "bad_request", "polygon does not overlap the modelled area")
    rr, cc = np.meshgrid(np.arange(r0, r1), np.arange(c0, c1), indexing="ij")
    rr, cc = rr.ravel(), cc.ravel()
    xs = grid.x0 + cc * grid.cell
    ys = grid.y_top - rr * grid.cell
    boxes = shapely.box(xs, ys - grid.cell, xs + grid.cell, ys)
    w = shapely.area(shapely.intersection(boxes, g)) / grid.cell ** 2
    keep = w > 1e-3
    if not keep.any():
        raise WhatIfError(400, "bad_request", "polygon does not cover any 100 m cell")
    return Coverage(rr[keep] * grid.nx + cc[keep], w[keep], float(area_km2))


def _move(fr: np.ndarray, d: np.ndarray, sources: tuple, target: int) -> np.ndarray:
    """Move fraction d (per cell) from `sources` (proportionally to their share) into `target`."""
    avail = sum(fr[s] for s in sources)
    d = np.minimum(d, avail)
    share = np.where(avail > 0, d / np.maximum(avail, 1e-12), 0)
    moved = np.zeros_like(fr)
    for s in sources:
        moved[s] = fr[s] * share
    fr = fr - moved
    fr[target] = fr[target] + d
    return fr, moved


def apply_edit(surf: Surface, w: np.ndarray, kind: str, intensity: float, prm: Params, variant: int = 0):
    """Return (edited Surface, assumption strings). variant 0 = central, 1 = low-effect, 2 = high-effect."""
    if kind not in TYPES:
        raise WhatIfError(400, "bad_request", f"unknown intervention type {kind!r}; use one of {', '.join(TYPES)}")
    if not 0 <= intensity <= 1:
        raise WhatIfError(400, "bad_request", "intensity must be between 0 and 1")
    s = surf.copy()
    fr = s.fr.copy()
    old = fr.copy()
    notes = []
    irrigated = 0.0
    treated = np.zeros(s.n)
    if kind == "trees":
        k_shade = VARIANTS["k_shade"][variant]
        d = w * np.minimum(intensity, fr[PAVED] + fr[LOWVEG] + fr[BARE])
        fr, _ = _move(fr, d, (PAVED, LOWVEG, BARE), TREE)
        s.paved_sw = 1 - k_shade * d
        notes = [f"tree canopy fraction +{d.mean():.2f} on average, taken from paved, low vegetation and bare ground",
                 f"remaining paved surfaces shaded: shortwave × (1 − {k_shade} × added canopy)",
                 f"trees use the calibrated tree class (EF {prm.ef0[TREE]:.2f}, z0 {prm.z0[TREE]:.1f} m, "
                 f"albedo {prm.alpha[TREE]:.2f})"]
    elif kind == "park":
        ef_irr = VARIANTS["irrigated_ef"][variant]
        avail = fr[ROOF] + fr[PAVED] + fr[LOWVEG] + fr[BARE]
        d = w * intensity * avail
        ef_lv_old = tile_ef(surf, prm)[LOWVEG]
        fr, moved = _move(fr, d, (ROOF, PAVED, LOWVEG, BARE), TREE)
        fr[TREE] -= 0.5 * d
        fr[LOWVEG] += 0.5 * d
        irrigated = 0.5 * d
        kept_lv = old[LOWVEG] - moved[LOWVEG]
        s.lowveg_ef = np.where(fr[LOWVEG] > 0, (kept_lv * ef_lv_old + 0.5 * d * ef_irr) / np.maximum(fr[LOWVEG], 1e-9),
                               np.nan)
        notes = [f"{intensity:.0%} of the non-tree, non-water area becomes park (removes roofs and paving there)",
                 f"park = 50 % trees + 50 % irrigated grass (evaporative fraction {ef_irr}, NDVI 0.7)"]
    elif kind == "water":
        ef_w = VARIANTS["water_ef"][variant]
        d = w * intensity * (1 - fr[WATER])
        fr, _ = _move(fr, d, (ROOF, PAVED, TREE, LOWVEG, BARE), WATER)
        s.extra["water_ef"] = ef_w
        notes = [f"{intensity:.0%} of the land area becomes open water (taken from all surfaces proportionally)",
                 f"water: evaporative fraction {ef_w}, effective thermal inertia {prm.inertia[WATER]:.0f} TIU, "
                 "restores towards the evaporative equilibrium temperature"]
    elif kind == "cool_roof":
        a_cool = VARIANTS["cool_albedo"][variant]
        s.roof_alpha = prm.alpha[ROOF] + w * intensity * (a_cool - prm.alpha[ROOF])
        eps_cool = max(prm.eps[ROOF], 0.90)          # cool coatings are high-emissivity: never lower it
        s.roof_eps = prm.eps[ROOF] + w * intensity * (eps_cool - prm.eps[ROOF])
        notes = [f"roof albedo {prm.alpha[ROOF]:.2f} → up to {prm.alpha[ROOF] + intensity * (a_cool - prm.alpha[ROOF]):.2f} "
                 f"({intensity:.0%} of roofs coated with an aged cool coating, albedo {a_cool})",
                 f"roof emissivity → {max(prm.eps[ROOF], 0.90):.2f} (coatings are high-emissivity); roof fraction and "
                 "other surfaces unchanged"]
    elif kind == "green_roof":
        ef_g = VARIANTS["green_roof_ef"][variant]
        share = w * intensity
        s.roof_ef = prm.ef0[ROOF] + share * (ef_g - prm.ef0[ROOF])
        s.roof_alpha = prm.alpha[ROOF] + share * (prm.alpha[LOWVEG] - prm.alpha[ROOF])
        s.roof_eps = prm.eps[ROOF] + share * (max(prm.eps[LOWVEG], prm.eps[ROOF]) - prm.eps[ROOF])
        treated = share * fr[ROOF]
        notes = [f"{intensity:.0%} of roofs greened (irrigated extensive green roof, ASSUMED evaporative fraction "
                 f"{ef_g}); roof albedo and emissivity blend towards the calibrated grass values "
                 f"({prm.alpha[LOWVEG]:.2f}, {prm.eps[LOWVEG]:.2f})",
                 "roof thermal mass unchanged (substrate mass not modelled)"]
    elif kind in ("depave", "greening"):
        src = PAVED if kind == "depave" else BARE
        d = w * intensity * fr[src]
        fr, _ = _move(fr, d, (src,), LOWVEG)
        treated = d
        notes = [f"{intensity:.0%} of the {'paving' if kind == 'depave' else 'bare ground'} becomes rain-fed grass "
                 f"(low-vegetation class, evaporative fraction from its NDVI and moisture, not irrigated)"]
    if kind in ("trees", "park", "water"):
        treated = d
    elif kind == "cool_roof":
        treated = w * intensity * old[ROOF]
    s.extra["treated"] = treated
    dfr = fr - old
    s.fr = fr
    s.ndvi = s.ndvi + np.tensordot(NDVI_REF, dfr, 1) + (0.7 - NDVI_REF[LOWVEG]) * irrigated   # irrigated grass is greener
    s.ndwi = s.ndwi + np.tensordot(NDWI_REF, dfr, 1)
    s.ndmi = s.ndmi + np.tensordot(NDMI_REF, dfr, 1) + (0.30 - NDMI_REF[LOWVEG]) * irrigated
    assert np.allclose(s.fr.sum(0), 1, atol=1e-6), "fractions must still sum to 1"
    return s, notes


def _columns(surf: Surface, prm: Params) -> seb.Columns:
    p = prm
    if "water_ef" in surf.extra:
        p = prm.copy()
        p.ef0[WATER] = surf.extra["water_ef"]
    return build_columns(surf, p)


def costing(kind: str, treated_m2: float, cfg: dict | None = None) -> dict:
    """Capital and yearly maintenance from config.yaml unit costs (documented assumptions, returned with source)."""
    from core.config import load_config
    iv = (cfg or {}).get("interventions") or load_config().get("interventions") or {}
    u = (iv.get("unit_cost") or {}).get(kind)
    if not u:
        return {"available": False, "note": f"no unit cost configured for {kind} (config.yaml: interventions.unit_cost)",
                "treated_m2": round(treated_m2)}
    return {"available": True, "currency": iv.get("currency", "INR"), "treated_m2": round(treated_m2),
            "capital": round(treated_m2 * u["capital"]), "maintenance_per_year": round(treated_m2 * u["maintenance"]),
            "unit_capital": u["capital"], "unit_maintenance": u["maintenance"], "basis": u.get("basis", "m² treated"),
            "source": iv.get("cost_source", "not documented")}


def scenario_id(req: dict) -> str:
    key = {k: req.get(k) for k in ("date", "type", "intensity", "polygon")}
    return "s-" + hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:10]


def run(ctx, req: dict, max_km2: float = 25.0, deadline: float | None = None) -> dict:
    """ctx: a model.service.DayContext (static, params, forcing, baseline arrays, winds, ML)."""
    t0 = time.perf_counter()
    grid, prm = ctx.st.grid, ctx.prm
    cov = coverage(grid, req["polygon"], max_km2)
    kind, intensity = req["type"], float(req["intensity"])
    base = ctx.surface.take(cov.cells) if getattr(ctx, "surface", None) is not None else ctx.st.surface(cov.cells)
    edits = [apply_edit(base, cov.w, kind, intensity, prm, v) for v in (0, 1, 2)]
    surfaces = [base] + [e[0] for e in edits]
    f = ctx.forcing.subset(cov.cells)
    k = len(cov.cells)
    colsets = [_columns(s, prm) for s in surfaces]
    big = seb.Columns(**{a: np.concatenate([getattr(c, a) for c in colsets]) for a in colsets[0].__dict__})
    hrs = list(range(24)) + [ctx.overpass_hour]
    integ = seb.integrate(big, f, [f.hour_index(h) for h in hrs], diagnostics=True, deadline=deadline)
    tile_all, le_all = integ["ts"], integ["fluxes"]["le"]
    ta_ref = np.stack([f.at(int(round(f.hour_index(h))))["ta"] for h in range(24)])     # (24, k)
    ts_sets, a_sets, et_sets, start = [], [], [], 0
    for c in colsets:
        tile = tile_all[:, start:start + c.n]
        le = np.nan_to_num(le_all[:24, start:start + c.n])
        start += c.n
        ts_sets.append(seb.mix_cells(c, tile, k))                                   # (25, k) K
        a_sets.append(prm.ta_gamma * seb.cell_sum(c, coupling(c)[None] * (tile[:24] - ta_ref[:, c.cell]), k))
        et_sets.append(seb.cell_sum(c, le, k).sum(0) * 3600 / LAMBDA_V)             # (k,) mm/day = L/m2/day
    d_ts = [ts - ts_sets[0] for ts in ts_sets[1:]]                                   # central, low, high
    d_a = [a - a_sets[0] for a in a_sets[1:]]
    ml_flag, ml_note = False, None
    if ctx.ml is not None and ctx.ml.shipped:
        # The ML residual is held at its baseline value in edited cells: intervention effects come from the physics
        # alone. The residual model learned observational correlations (in Patna, bright = dry = hot), which run
        # the wrong way for causal edits: recomputing it made white cool roofs over fields WARM by ~0.2 deg C.
        # It is still evaluated to flag edits that move features outside the conditions seen in calibration.
        from ml.apply import whatif_correction
        corr = [whatif_correction(ctx, cov.cells, s, ts[24]) for s, ts in zip(surfaces, ts_sets)]
        # flag only features the EDIT pushes outside the training range (not cells that were already outside)
        from ml.features import FEATURES
        moved = np.zeros(len(FEATURES), bool)
        for c in corr[1:2]:
            moved |= (c[1] & ~corr[0][1]).any(axis=0)
        ml_flag = bool(moved.any())
        ml_feats = [FEATURES[i].replace("_", " ") for i in np.flatnonzero(moved)]
        ml_note = ("change computed by the physics model; the ML residual correction is held at its baseline "
                   "in edited cells (it reflects observed correlations, not causes)")
    # window = edited bbox + kernel radius; delta_Ta = K (*) delta_A (exact, linear)
    rows, cols = np.divmod(cov.cells, grid.nx)
    rad = airtemp.kernel_radius(ctx.winds, prm.ta_sigma0, grid.cell)
    if prm.ta_urban_beta > 0:
        rad = max(rad, airtemp.URBAN_RADIUS_CELLS)
    r0, r1 = max(rows.min() - rad, 0), min(rows.max() + rad + 1, grid.ny)
    c0, c1 = max(cols.min() - rad, 0), min(cols.max() + rad + 1, grid.nx)
    shape_w = (r1 - r0, c1 - c0)
    lr, lc = rows - r0, cols - c0

    def to_window(vals):                     # (24, k) -> (24, nr, nc)
        out = np.zeros((24,) + shape_w)
        out[:, lr, lc] = vals[:24]
        return out

    d_ta = [airtemp.delta_air(to_window(a), ctx.winds, prm.ta_sigma0, grid.cell) for a in d_a]
    if prm.ta_urban_beta > 0:                       # built-up change -> urban night term (linear)
        night = airtemp.night_weight(ctx.forcing.hourly("sw"), prm.ta_night_sw)[:, None, None]
        for i, s in enumerate(surfaces[1:]):
            db = np.zeros(shape_w)
            db[lr, lc] = (s.fr[0] + s.fr[1]) - (base.fr[0] + base.fr[1])
            d_ta[i] = d_ta[i] + prm.ta_urban_beta * night * airtemp.urban_field(db, mode="constant")[None]
    d_ts_win = to_window(d_ts[0])
    base_ts = ctx.ts_c.reshape(24, -1)[:, cov.cells]
    peak_hour = int(np.argmax((base_ts * cov.w).sum(1) / cov.w.sum()))
    wts = cov.w / cov.w.sum()

    def mean_at(d24, hour):
        return float((d24[hour] * wts).sum())

    ta_cells = [d[:, lr, lc] for d in d_ta]
    summary = {
        "mean_delta_c": {"ts": mean_at(d_ts[0], peak_hour), "ta": mean_at(ta_cells[0], peak_hour)},
        "peak_delta_c": {"ts": float(d_ts[0][:24].min()), "ta": float(ta_cells[0].min())},
        "range_c": {"ts": sorted([mean_at(d_ts[1], peak_hour), mean_at(d_ts[2], peak_hour)]),
                    "ta": sorted([mean_at(ta_cells[1], peak_hour), mean_at(ta_cells[2], peak_hour)])},
        "max_warming_c": {"ts": float(max(d_ts[0][:24].max(), 0)), "ta": float(max(ta_cells[0].max(), 0))},
        "mean_by_hour": {"ts": [round(mean_at(d_ts[0], h), 3) for h in range(24)],
                         "ta": [round(mean_at(ta_cells[0], h), 3) for h in range(24)]},
    }
    # ---- water, benefit, cost (from the same runs; costs are config assumptions)
    cell_m2 = grid.cell ** 2
    water = [float(((e - et_sets[0]) * cell_m2).sum()) for e in et_sets[1:]]     # litres/day: central, low, high
    pop_w = ctx.st.pop.reshape(grid.ny, grid.nx)[r0:r1, c0:c1]
    vul_w = ctx.st.vuln.reshape(grid.ny, grid.nx)[r0:r1, c0:c1]

    def benefit(d_air):
        hit = d_air[peak_hour] <= AIR_BENEFIT_C
        return int(round(float(pop_w[hit].sum()))), float((pop_w * np.clip(-d_air[peak_hour], 0, None)).sum())
    ben = [benefit(d) for d in d_ta]
    surf_hit = d_ts[0][peak_hour] <= SURFACE_BENEFIT_C
    treated_m2 = float((edits[0][0].extra["treated"] * cell_m2).sum())
    summary["water"] = {
        "added_et_litres_per_day": round(water[0]), "range": sorted([round(water[1]), round(water[2])]),
        "note": "Added evapotranspiration on the modelled day from the model's latent heat flux (≈ irrigation need "
                "in the dry pre-monsoon season; rainfall not counted). Negative = less evaporation than before."}
    summary["benefit"] = {
        "population_air_cooled": ben[0][0], "range": sorted([ben[1][0], ben[2][0]]),
        "vulnerable_air_cooled": int(round(float(vul_w[d_ta[0][peak_hour] <= AIR_BENEFIT_C].sum()))),
        "person_degc": round(ben[0][1], 1), "air_threshold_c": AIR_BENEFIT_C,
        "population_surface_cooled": int(round(float(ctx.st.pop[cov.cells][surf_hit].sum()))),
        "surface_threshold_c": SURFACE_BENEFIT_C, "hour": peak_hour,
        "note": "Residents of 100 m cells whose modelled 2 m air temperature drops by at least 0.1 °C at the hottest "
                "hour. A modelled estimate of who is affected, not a health outcome."}
    summary["cost"] = costing(kind, treated_m2, getattr(ctx, "cfg", None))
    summary["maintenance"] = MAINTENANCE[kind]
    reasons = []
    if cov.area_km2 > 4:
        reasons.append(f"large edit ({cov.area_km2:.1f} km² > 4 km²): neighbourhood feedbacks are not modelled")
    if intensity > 0.6:
        reasons.append(f"intense edit (intensity {intensity:.0%} > 60 %)")
    if ml_flag:
        reasons.append("the edit moves " + ", ".join(ml_feats) + " outside the conditions seen in Patna's calibration data")
    notes = edits[0][1] + ([ml_note] if ml_note else [])
    if summary["max_warming_c"]["ts"] > 0.2:
        notes.append(f"some hours warm by up to {summary['max_warming_c']['ts']:.1f} °C (e.g. water keeps heat at night) — "
                     "shown, not hidden")
    return {
        "scenario_id": scenario_id(req), "date": req["date"], "type": kind, "intensity": intensity,
        "area_km2": round(cov.area_km2, 3), "affected_cells": int(k), "peak_hour": peak_hour,
        "runtime_ms": int(round((time.perf_counter() - t0) * 1000)),
        "window": {"row0": int(r0), "col0": int(c0), "nrows": int(shape_w[0]), "ncols": int(shape_w[1])},
        "delta_ts": d_ts_win, "delta_ta": d_ta[0], **summary,
        "assumptions": notes, "low_confidence": {"flag": bool(reasons), "reasons": reasons},
        "uncertainty_note": ("Range = low/high-effect assumption sets (shade, irrigation, cool-roof albedo, water "
                             "evaporation). Model error itself is not included; treat results as neighbourhood-scale "
                             "estimates, not guarantees. Daytime air-temperature changes are likely underestimated: the "
                             "surface-to-air coupling was fitted at one open airport site, and street-level loggers are "
                             "needed to constrain it."),
        "literature_range": LITERATURE[kind],
    }
