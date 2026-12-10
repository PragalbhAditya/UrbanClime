"""Zones (1 km blocks, or wards from GeoJSON), hotspot ranking and the heat-risk score.

risk = 100 * t * sqrt(p)
  t = (zone mean Ts - min over zones) / (max - min)          normalised heat, 0..1
  p = E / max E,  E = population + w * vulnerable population  normalised exposure, 0..1 (w = 1 by default:
      under-5s and older residents count twice)
so risk lies in [0, 100]. Zones with less than 50 % land (mostly river) are excluded.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from core.grid import Grid

RISK_FORMULA = ("risk = 100 × t × √p, where t = (zone mean Ts − min) / (max − min) across zones and "
                "p = E / max E with exposed population E = residents + w × (under-5 + older residents: 60+ in HRSL open data, 65+ in WorldPop), w = {w}")


@dataclass
class Zones:
    labels: np.ndarray            # (ncell,) zone index, -1 = none
    ids: list[str]
    names: list[str]
    polygons: list[list]          # lon/lat rings
    centers: list[list[float]]    # [lat, lon]

    @property
    def n(self) -> int:
        return len(self.ids)


def block_zones(grid: Grid, block_cells: int = 10) -> Zones:
    rows = int(np.ceil(grid.ny / block_cells))
    cols = int(np.ceil(grid.nx / block_cells))
    r, c = np.meshgrid(np.arange(grid.ny) // block_cells, np.arange(grid.nx) // block_cells, indexing="ij")
    labels = (r * cols + c).ravel()
    ids, names, polys, centers = [], [], [], []
    lon, lat = grid.lonlat
    for zr in range(rows):
        for zc in range(cols):
            r0, c0 = zr * block_cells, zc * block_cells
            r1, c1 = min(r0 + block_cells, grid.ny), min(c0 + block_cells, grid.nx)
            ids.append(f"R{zr:02d}C{zc:02d}")
            names.append(f"Block R{zr:02d}-C{zc:02d}")
            polys.append(grid.cell_polygon_lonlat(r0, c0, r1, c1))
            centers.append([float(lat[r0:r1, c0:c1].mean()), float(lon[r0:r1, c0:c1].mean())])
    return Zones(labels, ids, names, polys, centers)


def ward_zones(grid: Grid, geojson_path: str) -> Zones:
    """Ward polygons (EPSG:4326 GeoJSON with a 'name' property) rasterised onto the grid."""
    import geopandas as gpd
    from rasterio.features import rasterize

    gdf = gpd.read_file(geojson_path).to_crs(grid.crs)
    shapes = [(geom, i) for i, geom in enumerate(gdf.geometry)]
    labels = rasterize(shapes, out_shape=grid.shape, transform=grid.transform, fill=-1, dtype="int32").ravel()
    g4326 = gdf.to_crs("EPSG:4326")
    polys = [[list(map(float, xy)) for xy in geom.exterior.coords] if geom.geom_type == "Polygon"
             else [list(map(float, xy)) for xy in max(geom.geoms, key=lambda g: g.area).exterior.coords]
             for geom in g4326.geometry]
    names = [str(n) for n in g4326.get("name", [f"Ward {i + 1}" for i in range(len(g4326))])]
    cents = [[float(p.y), float(p.x)] for p in g4326.geometry.representative_point()]
    return Zones(labels, [f"W{i + 1:03d}" for i in range(len(names))], names, polys, cents)


def zones_for(cfg: dict, grid: Grid) -> Zones:
    w = cfg["zones"].get("wards_geojson")
    if w:
        return ward_zones(grid, w)
    return block_zones(grid, int(cfg["zones"]["block_m"] // grid.cell))


def _group(labels, values, n, fn="mean"):
    ok = labels >= 0
    s = np.bincount(labels[ok], weights=values[ok], minlength=n)
    if fn == "sum":
        return s
    cnt = np.bincount(labels[ok], minlength=n)
    return s / np.maximum(cnt, 1)


def zone_table(z: Zones, ts: np.ndarray, ta: np.ndarray, pop: np.ndarray, vuln: np.ndarray, land: np.ndarray,
               min_land: float = 0.5, w_vuln: float = 1.0) -> list[dict]:
    """Per-zone stats for ONE hour (flat cell arrays, deg C). Mostly-water zones are dropped."""
    n = z.n
    lab = z.labels
    mean_ts, mean_ta = _group(lab, ts, n), _group(lab, ta, n)
    peak = np.full(n, -np.inf)
    np.maximum.at(peak, lab[lab >= 0], ts[lab >= 0])
    P, V = _group(lab, pop, n, "sum"), _group(lab, vuln, n, "sum")
    land_frac = _group(lab, land, n)
    keep = np.flatnonzero((land_frac >= min_land) & np.isfinite(mean_ts))
    if not len(keep):
        return []
    E = P + w_vuln * V
    t_lo, t_hi = mean_ts[keep].min(), mean_ts[keep].max()
    t = (mean_ts - t_lo) / (t_hi - t_lo) if t_hi > t_lo else np.zeros(n)
    emax = E[keep].max()
    p = E / emax if emax > 0 else np.zeros(n)
    risk = 100 * np.clip(t, 0, 1) * np.sqrt(np.clip(p, 0, 1))
    return [{"zone_id": z.ids[i], "name": z.names[i], "mean_ts": round(float(mean_ts[i]), 2),
             "peak_ts": round(float(peak[i]), 2), "mean_ta": round(float(mean_ta[i]), 2),
             "population": int(round(P[i])), "vulnerable": int(round(V[i])), "exposed": int(round(E[i])),
             "risk": round(float(risk[i]), 1), "land_fraction": round(float(land_frac[i]), 2),
             "polygon": z.polygons[i], "center": z.centers[i]} for i in keep]


def rank(rows: list[dict], by: str = "temperature", n: int | None = 20) -> list[dict]:
    key = "risk" if by == "risk" else "mean_ts"
    out = sorted(rows, key=lambda r: (-r[key], r["zone_id"]))
    out = [{"rank": i + 1, **r} for i, r in enumerate(out)]
    return out if n is None else out[:n]


def top_overlap(a: list[dict], b: list[dict]) -> float:
    sa, sb = {r["zone_id"] for r in a}, {r["zone_id"] for r in b}
    return len(sa & sb) / max(len(sa), 1)
