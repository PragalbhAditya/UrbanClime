"""Heat Vulnerability Index (HVI) per 100 m cell and per zone.

Framing: IPCC AR5 risk = f(hazard, exposure, vulnerability), with vulnerability split into sensitivity and lack of
adaptive capacity. Four components, each the mean of its indicators' percentile ranks over POPULATED LAND cells
(rank-normalisation: unit-free, robust to outliers; a score of 0.8 means "higher than 80 % of populated cells"):

  hazard      surface temperature Ts and 2 m air temperature Ta at the chosen hour (model output)
  exposure    residents per cell (Meta HRSL)
  sensitivity share of residents under 5 or 60+ (HRSL; the two groups are one summed layer in the cache)
  adaptive    LACK of adaptive capacity: low vegetation (tree + grass fraction), high impervious cover
              (roofs + paving), high building density (roof fraction)

HVI = sum_k w_k * C_k (weights sum to 1; default equal, `config.yaml: hvi.weights`).
Categories are quintiles of HVI over populated cells: RELATIVE to this city on this day. The HVI is a ranking
tool; it is not a probability of illness or death.
Not included (no reliable data for Patna): access to cooling (AC ownership, cooling centres), income, housing type,
health status. This is stated in every response.

Uncertainty: Monte Carlo (default 200 draws). Each draw perturbs the weights (Dirichlet around the configured
weights, concentration 20) and, when measured errors exist, the hazard inputs (Gaussian noise with the measured
held-out spatial-pattern RMSE for Ts and the held-out airport RMSE for Ta). Per cell/zone we report how often it
lands in the top quintile ("stability"), and the Spearman rank correlation of each draw with the central ranking.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from model.params import BARE, LOWVEG, PAVED, ROOF, TREE, WATER

COMPONENTS = ("hazard", "exposure", "sensitivity", "adaptive")
LABELS = {"hazard": "Heat hazard", "exposure": "Population exposure", "sensitivity": "Social sensitivity",
          "adaptive": "Low adaptive capacity"}
CATEGORIES = ["Very low", "Low", "Moderate", "High", "Very high"]
EXCLUDED = ["Access to cooling infrastructure (AC ownership, cooling centres): no reliable open data for Patna",
            "Income, housing quality, health status: not available at 100 m"]
MIN_POP = 1.0          # cells with fewer residents have no HVI (vulnerability of nobody is undefined)


def pct_rank(x: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Percentile rank in [0, 1] among valid cells (ties share the mean rank); NaN elsewhere."""
    out = np.full(x.shape, np.nan)
    v = x[valid]
    if v.size == 0:
        return out
    order = np.argsort(v, kind="mergesort")
    ranks = np.empty(v.size)
    ranks[order] = np.arange(v.size)
    sv = v[order]                                  # average ranks over ties
    _, first, counts = np.unique(sv, return_index=True, return_counts=True)
    avg = first + (counts - 1) / 2
    ranks[order] = np.repeat(avg, counts)
    out[valid] = ranks / max(v.size - 1, 1)
    return out


def _spearman(a: np.ndarray, b: np.ndarray) -> float:
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 3:
        return float("nan")
    ra, rb = pct_rank(a[ok], np.ones(ok.sum(), bool)), pct_rank(b[ok], np.ones(ok.sum(), bool))
    return float(np.corrcoef(ra, rb)[0, 1])


@dataclass
class Inputs:
    ts: np.ndarray      # (n,) deg C at the chosen hour
    ta: np.ndarray      # (n,) deg C at the chosen hour
    pop: np.ndarray     # (n,) residents per cell
    vuln: np.ndarray    # (n,) under-5 + 60+ residents per cell
    fr: np.ndarray      # (6, n) class fractions


def indicators(x: Inputs) -> tuple[dict[str, dict[str, np.ndarray]], np.ndarray]:
    """Raw indicator arrays grouped by component (higher = more vulnerable) and the valid-cell mask."""
    land = (1 - x.fr[WATER]) >= 0.5
    valid = land & (x.pop >= MIN_POP) & np.isfinite(x.ts) & np.isfinite(x.ta)
    share = np.where(x.pop > 0, x.vuln / np.maximum(x.pop, 1e-9), 0)
    raw = {
        "hazard": {"surface_temperature": x.ts, "air_temperature": x.ta},
        "exposure": {"population": x.pop},
        "sensitivity": {"under5_60plus_share": np.clip(share, 0, 1)},
        "adaptive": {"low_vegetation": -(x.fr[TREE] + x.fr[LOWVEG]),
                     "impervious": x.fr[ROOF] + x.fr[PAVED],
                     "building_density": x.fr[ROOF]},
    }
    return raw, valid


def _mean_ranks(arrs: list[np.ndarray], valid: np.ndarray) -> np.ndarray:
    """Mean percentile rank; NaN outside the valid cells (no all-NaN warnings)."""
    out = np.full(valid.shape, np.nan)
    out[valid] = np.mean(np.stack([pct_rank(a, valid)[valid] for a in arrs]), axis=0)
    return out


def components(raw: dict, valid: np.ndarray) -> dict[str, np.ndarray]:
    return {k: _mean_ranks(list(raw[k].values()), valid) for k in COMPONENTS}


def combine(comp: dict[str, np.ndarray], w: dict[str, float]) -> np.ndarray:
    tot = sum(w[k] for k in COMPONENTS)
    return sum(w[k] / tot * comp[k] for k in COMPONENTS)


def categorise(hvi: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, list[float]]:
    """0..4 quintile category per cell (-1 = no HVI) and the four cut points."""
    cuts = list(np.nanquantile(hvi[valid], [0.2, 0.4, 0.6, 0.8])) if valid.any() else [0.2, 0.4, 0.6, 0.8]
    cat = np.where(valid, np.searchsorted(cuts, np.nan_to_num(hvi), side="right"), -1)
    return cat.astype(np.int8), [float(c) for c in cuts]


def recommend(fr: np.ndarray, dominant: str) -> str:
    """Rule-based first suggestion from the surface mix (documented in METHOD.md §12); modelled by the planner."""
    roof, paved, bare, tree = fr[ROOF], fr[PAVED], fr[BARE], fr[TREE]
    if roof >= 0.35:
        act = "cool roofs (or green roofs where structure allows) — roofs cover {:.0%}".format(roof)
    elif paved >= 0.25 and tree < 0.25:
        act = "street trees and depaving — paving covers {:.0%}, tree canopy {:.0%}".format(paved, tree)
    elif bare >= 0.2:
        act = "greening or a pocket park on bare ground ({:.0%})".format(bare)
    else:
        act = "tree planting to raise canopy above ~40 % (currently {:.0%})".format(tree)
    if dominant in ("exposure", "sensitivity"):
        act += "; plus people-centred measures (cooling centres, heat-health outreach to under-5 and 60+)"
    return act


def compute(x: Inputs, weights: dict[str, float], labels: np.ndarray | None = None, nzones: int = 0,
            noise: dict | None = None, draws: int = 200, seed: int = 0) -> dict:
    raw, valid = indicators(x)
    comp = components(raw, valid)
    hvi = np.where(valid, combine(comp, weights), np.nan)
    cat, cuts = categorise(hvi, valid)
    stack = np.stack([np.nan_to_num(comp[k]) * weights[k] for k in COMPONENTS])
    dom = np.where(valid, stack.argmax(0), -1).astype(np.int8)

    # ---- Monte Carlo: weights (Dirichlet) + measured hazard-input error
    rng = np.random.default_rng(seed)
    wv = np.array([weights[k] for k in COMPONENTS], float)
    wv = wv / wv.sum()
    top = np.zeros(x.pop.shape)
    rho = []
    zone_top = np.zeros(nzones)
    zhvi0 = zone_mean(hvi, x.pop, labels, nzones) if labels is not None else None
    sig_ts = (noise or {}).get("ts", 0.0)
    sig_ta = (noise or {}).get("ta", 0.0)
    for _ in range(draws):
        wd = dict(zip(COMPONENTS, rng.dirichlet(20 * wv + 1e-3)))
        cd = dict(comp)
        if sig_ts or sig_ta:
            ts = x.ts + rng.normal(0, sig_ts, x.ts.shape) if sig_ts else x.ts
            ta = x.ta + rng.normal(0, sig_ta, x.ta.shape) if sig_ta else x.ta
            cd["hazard"] = _mean_ranks([ts, ta], valid)
        h = np.where(valid, combine(cd, wd), np.nan)
        top += np.nan_to_num(h) >= np.nanquantile(h[valid], 0.8)
        rho.append(_spearman(hvi, h))
        if labels is not None and nzones:
            zh = zone_mean(h, x.pop, labels, nzones)
            ok = np.isfinite(zh)
            if ok.any():
                zone_top += ok & (np.nan_to_num(zh) >= np.nanquantile(zh[ok], 0.8))
    stability = np.where(valid, top / draws, np.nan)

    # ---- one-at-a-time: drop each component
    oat = []
    for k in COMPONENTS:
        wd = {**weights, k: 0.0}
        if sum(wd.values()) <= 0:
            continue
        h = np.where(valid, combine(comp, wd), np.nan)
        oat.append({"dropped": k, "spearman": round(_spearman(hvi, h), 3)})
    rho = np.array(rho)
    return {
        "hvi": hvi, "category": cat, "dominant": dom, "stability": stability, "components": comp, "cuts": cuts,
        "valid": valid, "raw": raw,
        "zone_hvi": zhvi0, "zone_top": zone_top / draws if nzones else None,
        "sensitivity": {"draws": draws, "spearman_median": round(float(np.nanmedian(rho)), 3),
                        "spearman_p05": round(float(np.nanpercentile(rho, 5)), 3), "one_at_a_time": oat,
                        "hazard_noise_c": {"ts": sig_ts, "ta": sig_ta}},
    }


def zone_mean(v: np.ndarray, pop: np.ndarray, labels: np.ndarray, n: int) -> np.ndarray:
    """Population-weighted zone mean (NaN where a zone has no valid populated cell)."""
    ok = (labels >= 0) & np.isfinite(v)
    num = np.bincount(labels[ok], weights=v[ok] * pop[ok], minlength=n)
    den = np.bincount(labels[ok], weights=pop[ok], minlength=n)
    return np.where(den > 0, num / np.maximum(den, 1e-9), np.nan)


def zone_rows(res: dict, x: Inputs, zones, weights: dict) -> list[dict]:
    """Per-zone summary for zones with an HVI, sorted by HVI (highest first)."""
    lab, n = zones.labels, zones.n
    zh = res["zone_hvi"]
    ok = np.isfinite(zh)
    if not ok.any():
        return []
    cuts = np.nanquantile(zh[ok], [0.2, 0.4, 0.6, 0.8])
    hi = res["category"] >= 3
    exposed = np.bincount(lab[lab >= 0], weights=(x.pop * hi)[lab >= 0], minlength=n)
    pop = np.bincount(lab[lab >= 0], weights=x.pop[lab >= 0], minlength=n)
    vul = np.bincount(lab[lab >= 0], weights=x.vuln[lab >= 0], minlength=n)
    vul_hi = np.bincount(lab[lab >= 0], weights=(x.vuln * hi)[lab >= 0], minlength=n)
    cmean = {k: zone_mean(res["components"][k], x.pop, lab, n) for k in COMPONENTS}
    fr = np.stack([np.bincount(lab[lab >= 0], weights=x.fr[c][lab >= 0], minlength=n) /
                   np.maximum(np.bincount(lab[lab >= 0], minlength=n), 1) for c in range(6)])
    ts = zone_mean(x.ts, x.pop, lab, n)
    rows = []
    for i in np.flatnonzero(ok):
        contrib = {k: float(np.nan_to_num(cmean[k][i]) * weights[k]) for k in COMPONENTS}
        dom = max(contrib, key=contrib.get)
        rows.append({
            "zone_id": zones.ids[i], "name": zones.names[i], "hvi": round(float(zh[i]), 3),
            "category": CATEGORIES[int(np.searchsorted(cuts, zh[i], side="right"))],
            "components": {k: round(float(np.nan_to_num(cmean[k][i])), 3) for k in COMPONENTS},
            "dominant": dom, "dominant_label": LABELS[dom],
            "population": int(round(pop[i])), "vulnerable": int(round(vul[i])),
            "exposed_high": int(round(exposed[i])), "vulnerable_high": int(round(vul_hi[i])),
            "mean_ts": round(float(ts[i]), 2),
            "confidence_top20": round(float(res["zone_top"][i]), 2) if res["zone_top"] is not None else None,
            "recommendation": recommend(fr[:, i], dom),
            "fractions": {c: round(float(fr[j, i]), 3) for j, c in enumerate(("roof", "paved", "tree", "lowveg", "bare", "water"))},
            "polygon": zones.polygons[i], "center": zones.centers[i],
        })
    rows.sort(key=lambda r: (-r["hvi"], r["zone_id"]))
    for k, r in enumerate(rows):
        r["rank"] = k + 1
    return rows


if __name__ == "__main__":       # self-check: a hotter, denser, older, greyer cell must rank higher
    n = 6
    fr = np.zeros((6, n))
    fr[ROOF] = [0.6, 0.5, 0.4, 0.2, 0.1, 0.05]
    fr[TREE] = [0.0, 0.1, 0.2, 0.3, 0.5, 0.6]
    fr[LOWVEG] = 1 - fr[ROOF] - fr[TREE]
    x = Inputs(ts=np.array([45, 44, 42, 40, 38, 36.]), ta=np.array([38, 37.5, 37, 36, 35, 34.]),
               pop=np.array([900, 700, 500, 300, 100, 50.]), vuln=np.array([200, 120, 80, 40, 10, 4.]), fr=fr)
    r = compute(x, dict.fromkeys(COMPONENTS, 0.25), draws=20)
    assert np.all(np.diff(r["hvi"]) < 0), r["hvi"]
    assert r["category"][0] == 4 and r["category"][-1] == 0
    print("hvi ok", np.round(r["hvi"], 2))
