"""Surface classes and their parameters: first guesses, calibration bounds and sources.

Model surfaces (tiles) per 100 m cell:
  roof   = building footprints (Open Buildings)          paved = other built-up (roads, yards)
  tree   = tree cover                                    lowveg = grass, crops, shrubs, wetland
  bare   = bare / sparse ground, sandbars                water  = permanent water

Sources for first guesses:
  albedo, emissivity:   Oke (1987) Boundary Layer Climates, Table 1.1; Oke et al. (2017) Urban Climates.
  thermal inertia I:    Oke (1987) Table 2.1 (I = sqrt(k*C)): concrete ~1700-2000, asphalt ~1200,
                        dry clay soil ~600, wet ~2200, still water 1545 J m-2 s-1/2 K-1.  Water bodies use
                        an *effective* inertia (mixing makes their heat store far larger than molecular).
  roughness z0m:        Grimmond & Oke (1999): urban z0 ~ 0.1 h (h = mean building height); class tables.
  kB^-1 = ln(z0m/z0h):  ~2 for natural surfaces (Garratt & Hicks 1973); larger (~7) for urban (Kanda et al. 2007).
  EF:                   evaporative fraction, EF = a + b*NDVI form after Nishida et al. (2003), plus a moisture term in
                        NDMI = (NIR - SWIR1) / (NIR + SWIR1) (Gao 1996), which tracks soil/canopy water far better than
                        NDWI over Patna's pre-monsoon fields (corr. with observed LST about -0.7).
  c_G:                  daytime G/Rn ratio, used only to estimate the energy available for evaporation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

CLASSES = ("roof", "paved", "tree", "lowveg", "bare", "water")
ROOF, PAVED, TREE, LOWVEG, BARE, WATER = range(6)
BUILT = (ROOF, PAVED)

# (default, lo, hi) per class. For roof/paved, "z0" is a multiplier m on z0 = 0.1 * building height.
TABLE = {
    #          alpha              eps                z0                    inertia                ef0
    "roof":   ((0.15, 0.08, 0.40), (0.92, 0.85, 0.96), (1.0, 0.3, 3.0),     (1200, 600, 2200),     (0.02, 0.0, 0.10)),
    "paved":  ((0.13, 0.06, 0.30), (0.95, 0.90, 0.97), (1.0, 0.3, 3.0),     (1500, 1000, 2500),    (0.03, 0.0, 0.15)),
    "tree":   ((0.16, 0.10, 0.22), (0.98, 0.96, 0.99), (1.0, 0.4, 2.5),     (800, 300, 1600),      (0.70, 0.40, 0.90)),
    "lowveg": ((0.20, 0.14, 0.28), (0.97, 0.94, 0.99), (0.05, 0.01, 0.25),  (1200, 600, 2200),     (0.40, 0.05, 0.80)),
    "bare":   ((0.25, 0.15, 0.40), (0.93, 0.88, 0.97), (0.01, 0.001, 0.05), (800, 500, 1600),      (0.08, 0.0, 0.30)),
    "water":  ((0.07, 0.04, 0.12), (0.98, 0.97, 0.99), (5e-4, 1e-4, 2e-3),  (12000, 6000, 40000),  (0.80, 0.60, 0.95)),
}
PARAM_NAMES = ("alpha", "eps", "z0", "inertia", "ef0")
GLOBALS = {"b_ndvi": (0.6, 0.0, 4.0), "b_ndmi": (1.0, 0.0, 4.0)}

KB_INV = np.array([7.0, 7.0, 2.3, 2.3, 2.0, 2.0])     # fixed, not calibrated
C_G = np.array([0.35, 0.35, 0.10, 0.15, 0.30, 0.50])  # fixed daytime G/Rn for available energy
DEFAULT_BUILDING_HEIGHT_M = 6.0


@dataclass
class Params:
    alpha: np.ndarray
    eps: np.ndarray
    z0: np.ndarray
    inertia: np.ndarray
    ef0: np.ndarray
    b_ndvi: float
    b_ndmi: float
    ta_gamma: float = 1.0       # 2 m air-temperature coupling multiplier (calibrated only against real Ta)
    ta_sigma0: float = 200.0    # mixing-kernel width at 2 m/s (m)
    ta_urban_beta: float = 0.0  # K per unit (smoothed) built fraction at night; fitted only against real Ta
    ta_night_sw: float = 300.0  # W m-2 of shortwave at which the urban night term has faded to zero (fitted)
    meta: dict = field(default_factory=dict)

    def copy(self) -> "Params":
        return Params(**{k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in self.__dict__.items()})

    def to_dict(self) -> dict:
        d = {n: {c: float(getattr(self, n)[i]) for i, c in enumerate(CLASSES)} for n in PARAM_NAMES}
        d.update(b_ndvi=self.b_ndvi, b_ndmi=self.b_ndmi, ta_gamma=self.ta_gamma, ta_sigma0=self.ta_sigma0,
                 ta_urban_beta=self.ta_urban_beta, ta_night_sw=self.ta_night_sw, meta=self.meta)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Params":
        arrs = {n: np.array([d[n][c] for c in CLASSES], dtype=float) for n in PARAM_NAMES}
        return cls(**arrs, b_ndvi=d["b_ndvi"], b_ndmi=d.get("b_ndmi", GLOBALS["b_ndmi"][0]), ta_gamma=d.get("ta_gamma", 1.0),
                   ta_urban_beta=d.get("ta_urban_beta", 0.0), ta_night_sw=d.get("ta_night_sw", 300.0),
                   ta_sigma0=d.get("ta_sigma0", 200.0), meta=d.get("meta", {}))


def defaults() -> Params:
    arrs = {n: np.array([TABLE[c][k][0] for c in CLASSES], dtype=float) for k, n in enumerate(PARAM_NAMES)}
    return Params(**arrs, b_ndvi=GLOBALS["b_ndvi"][0], b_ndmi=GLOBALS["b_ndmi"][0], meta={"source": "defaults"})


def calibration_space() -> list[tuple[str, int | None, float, float, float]]:
    """(param, class index or None, default, lo, hi) for every calibrated scalar."""
    out = []
    for ci, c in enumerate(CLASSES):
        for k, n in enumerate(PARAM_NAMES):
            d, lo, hi = TABLE[c][k]
            out.append((n, ci, d, lo, hi))
    for n, (d, lo, hi) in GLOBALS.items():
        out.append((n, None, d, lo, hi))
    return out


def set_value(p: Params, name: str, ci: int | None, value: float) -> None:
    if ci is None:
        setattr(p, name, float(value))
    else:
        getattr(p, name)[ci] = value


def get_value(p: Params, name: str, ci: int | None) -> float:
    return float(getattr(p, name) if ci is None else getattr(p, name)[ci])


def load(path: Path | None) -> Params:
    """Calibrated parameters if `path` exists, else the defaults (and say so in meta)."""
    if path is not None and Path(path).exists():
        return Params.from_dict(json.loads(Path(path).read_text()))
    return defaults()
