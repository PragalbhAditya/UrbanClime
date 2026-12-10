"""Budget-constrained cooling portfolios: which zones should get which intervention.

1. Response tables (per model day, cached): every intervention type is applied at its configured intensity to
   EVERY cell, and the full grid is re-run with the same forcing (central, low- and high-effect assumption sets).
   Because each surface column is independent, the change in Ts and in the local air excess A of any cell does not
   depend on which other cells were edited: per-cell responses can be summed over any selection.
2. Zone scores. The 2 m air-temperature change is K ⊛ ΔA (+ the urban night term β N(h) G ⊛ Δbuilt), linear in ΔA.
   For any field w (population, or population × HVI), the weighted cooling of a selection equals
   Σ_cells ΔA · (Kᵀ ⊛ w) — one adjoint convolution per hour scores every zone exactly (Kᵀ = flipped kernel;
   G is symmetric). So a zone's score is additive and the integer programme below is exact *with respect to the model*.
3. Integer programme (scipy.optimize.milp / HiGHS): x[z, t] ∈ {0, 1}, at most one intervention per zone,
   Σ capital ≤ budget, optional caps on water, treated area, tree canopy, maintenance and number of zones; only
   preferred types and target zones allowed.
4. Alternatives (ε-constraint and re-weighting): max air cooling (person-°C); equity (cooling weighted by HVI);
   cost-effective (cheapest plan reaching 80 % of the max-cooling benefit); water-wise (max cooling with ≤ 30 % of the
   max-cooling plan's added water use). Each plan reports every metric, so the trade-offs are visible.

Costs are config assumptions (see whatif.costing). Benefits are modelled at one hour of one day, not observed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.signal import fftconvolve

from model import airtemp, seb
from model.params import PAVED, ROOF
from model.surface import coupling
from model.whatif import AIR_BENEFIT_C, SURFACE_BENEFIT_C, TYPES, VARIANTS, _columns, apply_edit

LAMBDA_V = 2.45e6
VARIANT_TYPES = {"trees", "park", "water", "cool_roof", "green_roof"}      # types whose assumptions have a range
PLAN_LABELS = {
    "max_cooling": "Maximum cooling — most person-degrees of air cooling for the budget",
    "equity": "Equity first — cooling weighted by each resident's heat vulnerability (HVI)",
    "cost_effective": "Cost-effective — cheapest plan reaching 80 % of the maximum-cooling benefit",
    "water_wise": "Water-wise — most cooling with at most 30 % of the maximum-cooling plan's added water use",
}


# ------------------------------------------------------------------------------------------------ response tables

def _run(ctx, surf, prm, hour: int) -> dict:
    """Full-grid physics for one surface: cell Ts and local excess A at `hour`, daily ET (mm), built fraction."""
    f = ctx.forcing
    cols = _columns(surf, prm)
    tile = seb.integrate(cols, f, [f.hour_index(h) for h in range(24)])["ts"]          # (24, ncol) K
    n = ctx.st.n
    ts = seb.mix_cells(cols, tile[hour:hour + 1], n)[0]
    ta_ref = f.at(int(round(f.hour_index(hour))))["ta"]
    exc = prm.ta_gamma * seb.cell_sum(cols, coupling(cols)[None] * (tile[hour:hour + 1] - ta_ref[cols.cell]), n)[0]
    le = np.zeros_like(tile)                       # LE from the snapshot state (same closure as the solver)
    for h in range(24):
        a = f.at(int(round(f.hour_index(h))))
        rn = ((1 - cols.alpha) * a["sw"][cols.cell] * cols.sw_factor + cols.eps * a["lw"][cols.cell]
              - cols.eps * seb.SIGMA * tile[h] ** 4)
        le[h] = cols.ef * (1 - cols.cg) * np.maximum(rn, 0)
    et = seb.cell_sum(cols, le, n).sum(0) * 3600 / LAMBDA_V
    return {"ts": ts, "exc": exc, "et": et, "built": surf.fr[ROOF] + surf.fr[PAVED]}


def table_key(ctx, intensities: dict, hour: int) -> str:
    payload = {"run": ctx.manifest.get("run_id"), "date": ctx.date, "i": intensities, "h": hour, "v": VARIANTS, "ver": 2}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


def response_tables(ctx, intensities: dict, hour: int, cache: Path | None = None, progress=None) -> dict:
    """{type: {"d_ts", "d_exc", "d_et": (3, n) central/low/high, "d_built", "treated": (n,)}} (cached .npz)."""
    if cache and cache.exists():
        z = np.load(cache)
        return {t: {k.split("|")[1]: z[k] for k in z.files if k.startswith(t + "|")} for t in TYPES}
    prm, base_surf = ctx.prm, ctx.surface if getattr(ctx, "surface", None) is not None else ctx.st.surface()
    n = ctx.st.n
    jobs = [(t, v) for t in TYPES for v in ((0, 1, 2) if t in VARIANT_TYPES else (0,))]
    if progress:
        progress(f"baseline run (1/{len(jobs) + 1})")
    base = _run(ctx, base_surf, prm, hour)
    out = {t: {"d_ts": np.zeros((3, n)), "d_exc": np.zeros((3, n)), "d_et": np.zeros((3, n))} for t in TYPES}
    for i, (t, v) in enumerate(jobs, 2):
        if progress:
            progress(f"{t.replace('_', ' ')} {('central', 'low-effect', 'high-effect')[v]} ({i}/{len(jobs) + 1})")
        surf, _ = apply_edit(base_surf, np.ones(n), t, float(intensities[t]), prm, v)
        r = _run(ctx, surf, prm, hour)
        for k, key in (("ts", "d_ts"), ("exc", "d_exc"), ("et", "d_et")):
            out[t][key][v] = r[k] - base[k]
        if v == 0:
            out[t]["d_built"] = r["built"] - base["built"]
            out[t]["treated"] = surf.extra["treated"]
    for t in TYPES:
        if t not in VARIANT_TYPES:                          # no assumption range: low = high = central
            for key in ("d_ts", "d_exc", "d_et"):
                out[t][key][1:] = out[t][key][0]
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, **{f"{t}|{k}": v for t in TYPES for k, v in out[t].items()})
    return out


# ------------------------------------------------------------------------------------------------ zone scores

def _adjoint(field2d: np.ndarray, k: np.ndarray) -> np.ndarray:
    """Kᵀ ⊛ w for the zero-padded 'same' convolution used by airtemp.delta_air."""
    return fftconvolve(field2d, k[::-1, ::-1], mode="same")


def zone_scores(ctx, resp: dict, zones, pop: np.ndarray, hvi: np.ndarray, hour: int, cell_m2: float,
                unit_cost: dict) -> dict:
    """Per (zone, type, variant) linear scores. Arrays shaped (Z, T) or (Z, T, 3)."""
    ny, nx = ctx.st.grid.shape
    prm = ctx.prm
    u, v, stable = ctx.winds[hour]
    k = airtemp.kernel(u, v, stable, prm.ta_sigma0, ctx.st.grid.cell)
    night = float(airtemp.night_weight(ctx.forcing.hourly("sw"), prm.ta_night_sw)[hour]) if prm.ta_urban_beta > 0 else 0.0
    w_pop = pop.reshape(ny, nx)
    w_eq = (pop * np.nan_to_num(hvi)).reshape(ny, nx)
    adj = {name: _adjoint(w, k).ravel() for name, w in (("pop", w_pop), ("eq", w_eq))}
    adj_u = {name: gaussian_filter(w, airtemp.URBAN_SIGMA_CELLS, mode="constant").ravel()
             for name, w in (("pop", w_pop), ("eq", w_eq))}
    lab = zones.labels
    ok = lab >= 0
    Z, T = zones.n, len(TYPES)

    def zsum(vals):
        return np.bincount(lab[ok], weights=vals[ok], minlength=Z)

    air = np.zeros((Z, T, 3))
    eq = np.zeros((Z, T, 3))
    surf = np.zeros((Z, T, 3))
    water = np.zeros((Z, T, 3))
    area = np.zeros((Z, T))
    for j, t in enumerate(TYPES):
        r = resp[t]
        urban = prm.ta_urban_beta * night * r["d_built"]
        area[:, j] = zsum(r["treated"] * cell_m2)
        for var in range(3):
            # cooling is positive: −ΔTa weighted
            air[:, j, var] = -zsum(r["d_exc"][var] * adj["pop"] + urban * adj_u["pop"])
            eq[:, j, var] = -zsum(r["d_exc"][var] * adj["eq"] + urban * adj_u["eq"])
            surf[:, j, var] = -zsum(r["d_ts"][var] * pop)
            water[:, j, var] = zsum(r["d_et"][var] * cell_m2)
    cap = np.array([unit_cost.get(t, {}).get("capital", np.nan) for t in TYPES])
    mnt = np.array([unit_cost.get(t, {}).get("maintenance", np.nan) for t in TYPES])
    return {"air": air, "eq": eq, "surface": surf, "water": water, "area": area,
            "capital": area * cap[None], "maintenance": area * mnt[None], "kernel": k, "night": night}


# ------------------------------------------------------------------------------------------------ integer programme

def solve(value: np.ndarray, allowed: np.ndarray, rows: list[tuple[np.ndarray, float, float]],
          minimise: bool = False) -> np.ndarray | None:
    """0-1 programme over x (Z, T). rows: (coefficients (Z, T), lower, upper). Returns x or None if infeasible."""
    Z, T = value.shape
    c = (value if minimise else -value).ravel()
    A = [np.kron(np.eye(Z), np.ones((1, T)))]                  # one intervention per zone
    lo, hi = [np.zeros(Z)], [np.ones(Z)]
    for coef, a, b in rows:
        A.append(coef.ravel()[None])
        lo.append([a])
        hi.append([b])
    ub = allowed.ravel().astype(float)
    res = milp(c, constraints=LinearConstraint(np.vstack(A), np.concatenate(lo), np.concatenate(hi)),
               integrality=np.ones(Z * T), bounds=Bounds(np.zeros(Z * T), ub),
               options={"time_limit": 20, "mip_rel_gap": 1e-4})
    if res.x is None:
        return None
    return (res.x > 0.5).reshape(Z, T)


def plans(sc: dict, allowed: np.ndarray, budget: float, caps: dict) -> dict:
    """Alternative portfolios. caps: optional water_lpd, area_m2, canopy_m2, maintenance, max_zones."""
    cost = np.nan_to_num(sc["capital"], nan=np.inf)
    allowed = allowed & np.isfinite(cost) & (sc["area"] > 0) & (sc["air"][..., 0] > 0)
    cost = np.where(allowed, cost, 0)
    base_rows = [(cost, -np.inf, budget)]
    if caps.get("water_lpd") is not None:
        base_rows.append((sc["water"][..., 0], -np.inf, caps["water_lpd"]))
    if caps.get("area_m2") is not None:
        base_rows.append((sc["area"], -np.inf, caps["area_m2"]))
    if caps.get("canopy_m2") is not None:
        coef = np.zeros_like(sc["area"])
        coef[:, TYPES.index("trees")] = sc["area"][:, TYPES.index("trees")]
        base_rows.append((coef, -np.inf, caps["canopy_m2"]))
    if caps.get("maintenance") is not None:
        base_rows.append((np.nan_to_num(sc["maintenance"]), -np.inf, caps["maintenance"]))
    if caps.get("max_zones") is not None:
        base_rows.append((np.ones_like(cost), -np.inf, caps["max_zones"]))
    air = sc["air"][..., 0]
    out = {}
    x = solve(air, allowed, base_rows)
    if x is None or not x.any():
        return out
    out["max_cooling"] = x
    best = float((air * x).sum())
    xe = solve(sc["eq"][..., 0], allowed, base_rows)
    if xe is not None and xe.any():
        out["equity"] = xe
    xc = solve(cost, allowed, base_rows + [(air, 0.8 * best, np.inf)], minimise=True)
    if xc is not None and xc.any():
        out["cost_effective"] = xc
    w_best = float((sc["water"][..., 0] * x).sum())
    if w_best > 0:
        xw = solve(air, allowed, base_rows + [(sc["water"][..., 0], -np.inf, 0.3 * w_best)])
        if xw is not None and xw.any():
            out["water_wise"] = xw
    return out


def plan_fields(ctx, resp: dict, zones, x: np.ndarray, sc: dict, var: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Full-grid ΔTa and ΔTs (deg C) at the scoring hour for a selection x (Z, T)."""
    ny, nx = ctx.st.grid.shape
    lab = zones.labels
    d_exc = np.zeros(ny * nx)
    d_built = np.zeros(ny * nx)
    d_ts = np.zeros(ny * nx)
    for j, t in enumerate(TYPES):
        sel = np.isin(lab, np.flatnonzero(x[:, j])) & (lab >= 0)
        d_exc += np.where(sel, resp[t]["d_exc"][var], 0)
        d_ts += np.where(sel, resp[t]["d_ts"][var], 0)
        d_built += np.where(sel, resp[t]["d_built"], 0)
    d_ta = airtemp.smooth(d_exc.reshape(ny, nx), sc["kernel"], pad_mode="zero")
    if ctx.prm.ta_urban_beta > 0 and sc["night"] > 0:
        d_ta = d_ta + ctx.prm.ta_urban_beta * sc["night"] * airtemp.urban_field(d_built.reshape(ny, nx), mode="constant")
    return d_ta.ravel(), d_ts


def describe(ctx, resp, zones, x: np.ndarray, sc: dict, pop, vuln, hvi_cat, zone_hvi: dict, currency: str) -> dict:
    """Metrics of one plan (central value + low/high range) and its allocation table."""
    metrics = {}
    for var in range(3):
        d_ta, d_ts = plan_fields(ctx, resp, zones, x, sc, var)
        hit = d_ta <= AIR_BENEFIT_C
        degc = pop * np.clip(-d_ta, 0, None)                  # person-°C of air cooling per cell
        metrics[var] = {"pop": float(pop[hit].sum()), "vuln": float(vuln[hit].sum()),
                        "pop_surface": float(pop[d_ts <= SURFACE_BENEFIT_C].sum()),
                        "person_degc": float(degc.sum()), "high_hvi_degc": float(degc[hvi_cat >= 3].sum()),
                        "max_cooling_ta": float(-d_ta.min()), "max_cooling_ts": float(-d_ts.min())}
    rng = lambda k: sorted([round(metrics[1][k]), round(metrics[2][k])])   # noqa: E731
    alloc = []
    for z, j in zip(*np.nonzero(x)):
        alloc.append({"zone_id": zones.ids[z], "name": zones.names[z], "type": TYPES[j],
                      "treated_m2": round(float(sc["area"][z, j])), "capital": round(float(sc["capital"][z, j])),
                      "maintenance_per_year": round(float(sc["maintenance"][z, j])),
                      "water_lpd": round(float(sc["water"][z, j, 0])),
                      "person_degc": round(float(sc["air"][z, j, 0]), 1),
                      "hvi": zone_hvi.get(zones.ids[z]), "polygon": zones.polygons[z], "center": zones.centers[z]})
    alloc.sort(key=lambda a: -a["person_degc"])
    cap = float((np.nan_to_num(sc["capital"]) * x).sum())
    by_type = {}
    for a in alloc:
        b = by_type.setdefault(a["type"], {"zones": 0, "treated_m2": 0, "capital": 0})
        b["zones"] += 1
        b["treated_m2"] += a["treated_m2"]
        b["capital"] += a["capital"]
    m = metrics[0]
    return {
        "currency": currency, "capital": round(cap),
        "maintenance_per_year": round(float((np.nan_to_num(sc["maintenance"]) * x).sum())),
        "water_lpd": round(float((sc["water"][..., 0] * x).sum())),
        "water_lpd_range": sorted([round(float((sc["water"][..., v] * x).sum())) for v in (1, 2)]),
        "treated_m2": round(float((sc["area"] * x).sum())), "zones": int(x.sum()), "by_type": by_type,
        "population_benefited": round(m["pop"]), "population_benefited_range": rng("pop"),
        "vulnerable_benefited": round(m["vuln"]),
        # surface benefit: residents of treated cells whose surface cools >= 1 °C (radiant load, roofs, pavements)
        "population_surface_cooled": round(m["pop_surface"]), "population_surface_cooled_range": rng("pop_surface"),
        "thresholds_c": {"air": AIR_BENEFIT_C, "surface": SURFACE_BENEFIT_C},
        "person_degc": round(m["person_degc"], 1), "person_degc_range": rng("person_degc"),
        # share of the plan's air cooling (person-°C) that falls in High / Very high HVI cells; None if no cooling
        "high_hvi_share": round(m["high_hvi_degc"] / m["person_degc"], 3) if m["person_degc"] > 0 else None,
        "max_cooling_c": {"ta": round(m["max_cooling_ta"], 2), "ts": round(m["max_cooling_ts"], 2)},
        "cost_per_person_benefited": round(cap / m["pop"]) if m["pop"] > 0 else None,
        "allocation": alloc,
    }


if __name__ == "__main__":     # self-check of the 0-1 programme: knapsack with one choice per zone
    val = np.array([[5.0, 4.0], [3.0, 6.0], [2.0, 1.0]])
    cost = np.array([[4.0, 2.0], [3.0, 5.0], [1.0, 1.0]])
    x = solve(val, np.ones_like(val, bool), [(cost, -np.inf, 7.0)])
    assert x.sum(1).max() <= 1 and (cost * x).sum() <= 7
    assert (val * x).sum() == 10.0, x            # optimum: zone0-B (4, cost 2) + zone1-B (6, cost 5), budget 7
    print("milp ok", x.astype(int).tolist())
