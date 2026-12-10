"""Cell layers -> SEB columns (one per surface tile with fraction >= 0.1%).

Per-tile parameters come from the class table (model/params.py), modulated by cell data:
  * roof/paved roughness: z0m = m * 0.1 * building height (Grimmond & Oke 1999), default height 6 m
  * low vegetation EF:   EF0 + b_ndvi * (NDVI_veg - 0.45), NDVI_veg unmixed from the cell NDVI
  * low vegetation, bare soil EF: + b_ndmi * (NDMI - NDMI_class)   (moisture: Gao 1996 NDMI from NIR and SWIR1)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from model.params import (
    BARE,
    C_G,
    DEFAULT_BUILDING_HEIGHT_M,
    KB_INV,
    LOWVEG,
    PAVED,
    ROOF,
    TREE,
    WATER,
    Params,
)
from model.seb import Columns

NDVI_REF = np.array([0.08, 0.10, 0.68, 0.34, 0.13, -0.15])    # per class, for unmixing and what-if updates
NDWI_REF = np.array([-0.08, -0.05, -0.50, -0.38, -0.18, 0.35])
NDMI_REF = np.array([-0.10, -0.05, 0.30, 0.05, -0.15, 0.40])      # typical pre-monsoon values per class
MIN_FRAC = 1e-3


@dataclass
class Surface:
    """Per-cell layers for the n cells being solved."""
    fr: np.ndarray                  # (6, n) class fractions, sum to 1
    height: np.ndarray              # (n,) building height (m)
    ndvi: np.ndarray                # (n,)
    ndwi: np.ndarray                # (n,)
    paved_sw: np.ndarray = None     # (n,) shortwave multiplier on the paved tile (tree shade), default 1
    roof_alpha: np.ndarray = None   # (n,) override (cool roofs), NaN = class value
    roof_eps: np.ndarray = None
    lowveg_ef: np.ndarray = None    # (n,) override (irrigated park grass), NaN = from NDVI
    roof_ef: np.ndarray = None      # (n,) override (green roofs), NaN = class value
    ndmi: np.ndarray = None         # (n,) moisture index; None -> class-mix estimate
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        n = self.fr.shape[1]
        nan = np.full(n, np.nan)
        self.paved_sw = np.ones(n) if self.paved_sw is None else self.paved_sw
        self.roof_alpha = nan.copy() if self.roof_alpha is None else self.roof_alpha
        self.roof_eps = nan.copy() if self.roof_eps is None else self.roof_eps
        self.lowveg_ef = nan.copy() if self.lowveg_ef is None else self.lowveg_ef
        self.roof_ef = nan.copy() if self.roof_ef is None else self.roof_ef
        self.ndmi = np.tensordot(NDMI_REF, self.fr, 1) if self.ndmi is None else self.ndmi

    @property
    def n(self) -> int:
        return self.fr.shape[1]

    def take(self, idx) -> "Surface":
        return Surface(self.fr[:, idx], self.height[idx], self.ndvi[idx], self.ndwi[idx], self.paved_sw[idx],
                       self.roof_alpha[idx], self.roof_eps[idx], self.lowveg_ef[idx], self.roof_ef[idx], self.ndmi[idx],
                       dict(self.extra))

    def copy(self) -> "Surface":
        return self.take(np.arange(self.n))


def apply_water(fr: np.ndarray, water: np.ndarray | None) -> np.ndarray:
    """Replace the land-cover water fraction with the water observed on the day (NaN = keep). Water that has
    receded becomes bare ground (exposed sand/mud); new water is taken from bare ground, then low vegetation, then
    the remaining classes proportionally. Fractions still sum to 1."""
    if water is None:
        return fr
    fr = fr.copy()
    w_new = np.where(np.isfinite(water), np.clip(water, 0, 1), fr[WATER])
    d = w_new - fr[WATER]
    recede = np.clip(-d, 0, None)
    fr[BARE] += recede
    fr[WATER] -= recede
    need = np.clip(d, 0, None)
    for cls in (BARE, LOWVEG):
        take = np.minimum(need, fr[cls])
        fr[cls] -= take
        fr[WATER] += take
        need -= take
    others = [c for c in range(6) if c != WATER]
    avail = fr[others].sum(0)
    share = np.where(avail > 0, np.minimum(need, avail) / np.maximum(avail, 1e-12), 0)
    moved = fr[others] * share
    fr[others] -= moved
    fr[WATER] += moved.sum(0)
    return fr / np.maximum(fr.sum(0, keepdims=True), 1e-12)


def ndvi_veg(s: Surface) -> np.ndarray:
    """NDVI of the vegetated part of each cell (linear unmixing with class reference values)."""
    fveg = s.fr[TREE] + s.fr[LOWVEG]
    nonveg = sum(s.fr[c] * NDVI_REF[c] for c in (ROOF, PAVED, BARE, WATER))
    v = (s.ndvi - nonveg) / np.maximum(fveg, 1e-6)
    return np.where(fveg > 0.05, np.clip(v, 0.05, 0.9), 0.45)


def tile_ef(s: Surface, p: Params) -> np.ndarray:
    """(6, n) evaporative fraction per tile."""
    ef = np.repeat(p.ef0[:, None], s.n, axis=1).astype(float)
    moist = s.ndmi - np.tensordot(NDMI_REF, s.fr, 1)            # moisture anomaly vs the cell's class mix
    ef[LOWVEG] = p.ef0[LOWVEG] + p.b_ndvi * (ndvi_veg(s) - 0.45) + p.b_ndmi * moist
    ef[LOWVEG] = np.where(np.isnan(s.lowveg_ef), ef[LOWVEG], s.lowveg_ef)
    ef[BARE] = p.ef0[BARE] + p.b_ndmi * moist
    ef[ROOF] = np.where(np.isnan(s.roof_ef), ef[ROOF], s.roof_ef)
    return np.clip(ef, 0.0, 0.95)


def build_columns(s: Surface, p: Params) -> Columns:
    n = s.n
    h = np.where(s.height > 1.0, s.height, DEFAULT_BUILDING_HEIGHT_M)
    z0m = np.repeat(p.z0[:, None], n, axis=1).astype(float)
    for c in (ROOF, PAVED):
        z0m[c] = np.clip(p.z0[c] * 0.1 * h, 0.05, 3.0)
    alpha = np.repeat(p.alpha[:, None], n, axis=1).astype(float)
    eps = np.repeat(p.eps[:, None], n, axis=1).astype(float)
    alpha[ROOF] = np.where(np.isnan(s.roof_alpha), alpha[ROOF], s.roof_alpha)
    eps[ROOF] = np.where(np.isnan(s.roof_eps), eps[ROOF], s.roof_eps)
    swf = np.ones((6, n))
    swf[PAVED] = s.paved_sw
    ef = tile_ef(s, p)
    inertia = np.repeat(p.inertia[:, None], n, axis=1).astype(float)

    cls_idx, cell_idx = np.nonzero(s.fr >= MIN_FRAC)
    pick = (cls_idx, cell_idx)
    return Columns(cell=cell_idx, cls=cls_idx, frac=s.fr[pick], alpha=alpha[pick], eps=eps[pick], z0m=z0m[pick],
                   z0h=z0m[pick] * np.exp(-KB_INV[cls_idx]), inertia=inertia[pick], ef=ef[pick], cg=C_G[cls_idx],
                   sw_factor=swf[pick])


def coupling(c: Columns) -> np.ndarray:
    """2 m air-temperature coupling per column: c = ln(z/2) / ln(z/z0h) (neutral log-profile interpolation)."""
    return np.log(10.0 / 2.0) / np.log(10.0 / np.minimum(c.z0h, 1.0))
