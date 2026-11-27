"""ML features (TRD §7) for the residual model: LST - physics Ts.

NDVI, NDWI, NDMI (moisture), observed broadband albedo, built-up fraction (roof+paved), building density (roof
footprint fraction), building height proxy, distance to water, distance to green space, elevation, dominant land-cover
class, physics Ts, local hour of the observation, and day-level weather (mean wind, mean RH).
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import distance_transform_edt

from model.params import LOWVEG, PAVED, ROOF, TREE, WATER

FEATURES = ["ndvi", "ndwi", "ndmi", "albedo", "built_frac", "bld_density", "height", "dist_water_m", "dist_green_m", "elevation",
            "landcover", "physics_ts", "hour", "mean_wind", "mean_rh"]
CATEGORICAL = ["landcover"]


def distance_maps(fr: np.ndarray, shape: tuple[int, int], cell: float) -> tuple[np.ndarray, np.ndarray]:
    """Flat distance (m) to the nearest water cell (water > 0.5) and green cell (tree + low veg >= 0.6)."""
    water = fr[WATER].reshape(shape) > 0.5
    green = (fr[TREE] + fr[LOWVEG]).reshape(shape) >= 0.6
    dw = distance_transform_edt(~water) * cell if water.any() else np.full(shape, 5000.0)
    dg = distance_transform_edt(~green) * cell if green.any() else np.full(shape, 5000.0)
    return dw.ravel(), dg.ravel()


def build(surf, height, dem, dist_water, dist_green, physics_ts_c, hour, mean_wind, mean_rh, albedo) -> np.ndarray:
    """(n, len(FEATURES)) float matrix. surf: model.surface.Surface for the same n cells."""
    fr = surf.fr
    n = surf.n
    cols = {
        "ndvi": surf.ndvi, "ndwi": surf.ndwi, "ndmi": surf.ndmi, "albedo": albedo, "built_frac": fr[ROOF] + fr[PAVED], "bld_density": fr[ROOF],
        "height": height, "dist_water_m": np.where(fr[WATER] > 0.5, 0.0, dist_water),
        "dist_green_m": np.where(fr[TREE] + fr[LOWVEG] >= 0.6, 0.0, dist_green), "elevation": dem,
        "landcover": np.argmax(fr, axis=0).astype(float), "physics_ts": physics_ts_c,
        "hour": np.full(n, float(hour)) if np.isscalar(hour) else hour,
        "mean_wind": np.full(n, float(mean_wind)) if np.isscalar(mean_wind) else mean_wind,
        "mean_rh": np.full(n, float(mean_rh)) if np.isscalar(mean_rh) else mean_rh,
    }
    return np.column_stack([np.asarray(cols[f], float) for f in FEATURES])


def spatial_blocks(cells: np.ndarray, nx: int, block_cells: int = 20) -> np.ndarray:
    """2 km block id per cell (20 x 20 cells of 100 m), for spatial cross-validation."""
    r, c = np.divmod(np.asarray(cells), nx)
    nbx = int(np.ceil(nx / block_cells))
    return (r // block_cells) * nbx + c // block_cells
