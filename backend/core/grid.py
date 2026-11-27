"""The 100 m model grid (EPSG:32645 by default) and its web-map display index.

The UTM grid is rotated ~0.8 deg against Web Mercator at 85 E (grid convergence), so drawing it as an
axis-aligned image would skew edges by up to ~180 m. `display_index()` resamples cell ids onto a grid that is
linear in EPSG:3857 (what Leaflet uses), so the browser can draw exactly and map clicks to cells.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from pyproj import Transformer
from rasterio.transform import Affine


@dataclass(frozen=True)
class Grid:
    crs: str
    x0: float        # west edge (m)
    y_top: float     # north edge (m)
    cell: float      # cell size (m)
    ny: int
    nx: int

    @classmethod
    def from_bbox(cls, bbox, crs="EPSG:32645", cell=100.0) -> "Grid":
        """Snap a lon/lat bbox outward to whole cells in `crs` (edges densified before projecting)."""
        lon0, lat0, lon1, lat1 = bbox
        t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        s = np.linspace(0, 1, 21)
        lons = np.concatenate([lon0 + (lon1 - lon0) * s, np.full(21, lon1), lon1 - (lon1 - lon0) * s, np.full(21, lon0)])
        lats = np.concatenate([np.full(21, lat0), lat0 + (lat1 - lat0) * s, np.full(21, lat1), lat1 - (lat1 - lat0) * s])
        xs, ys = t.transform(lons, lats)
        x0 = math.floor(min(xs) / cell) * cell
        x1 = math.ceil(max(xs) / cell) * cell
        y0 = math.floor(min(ys) / cell) * cell
        y1 = math.ceil(max(ys) / cell) * cell
        return cls(crs, x0, y1, cell, int(round((y1 - y0) / cell)), int(round((x1 - x0) / cell)))

    @classmethod
    def from_center(cls, center_lonlat, shape, crs="EPSG:32645", cell=100.0) -> "Grid":
        t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        cx, cy = t.transform(*center_lonlat)
        ny, nx = shape
        x0 = round((cx - nx * cell / 2) / cell) * cell
        y_top = round((cy + ny * cell / 2) / cell) * cell
        return cls(crs, x0, y_top, cell, ny, nx)

    @property
    def shape(self) -> tuple[int, int]:
        return (self.ny, self.nx)

    @property
    def transform(self) -> Affine:
        return Affine(self.cell, 0, self.x0, 0, -self.cell, self.y_top)

    @property
    def size(self) -> int:
        return self.ny * self.nx

    def centers(self) -> tuple[np.ndarray, np.ndarray]:
        """Cell-centre coordinates (x, y), each shape (ny, nx)."""
        x = self.x0 + (np.arange(self.nx) + 0.5) * self.cell
        y = self.y_top - (np.arange(self.ny) + 0.5) * self.cell
        return np.meshgrid(x, y)

    @cached_property
    def lonlat(self) -> tuple[np.ndarray, np.ndarray]:
        x, y = self.centers()
        lon, lat = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True).transform(x, y)
        return np.asarray(lon), np.asarray(lat)

    @property
    def center_lonlat(self) -> tuple[float, float]:
        lon, lat = self.lonlat
        return float(lon.mean()), float(lat.mean())

    def bounds_lonlat(self) -> tuple[float, float, float, float]:
        """(lon_min, lat_min, lon_max, lat_max) of the grid outline."""
        s = np.linspace(0, 1, 41)
        x1, y0 = self.x0 + self.nx * self.cell, self.y_top - self.ny * self.cell
        xs = np.concatenate([self.x0 + (x1 - self.x0) * s, np.full(41, x1), x1 - (x1 - self.x0) * s, np.full(41, self.x0)])
        ys = np.concatenate([np.full(41, y0), y0 + (self.y_top - y0) * s, np.full(41, self.y_top), self.y_top - (self.y_top - y0) * s])
        lon, lat = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True).transform(xs, ys)
        return float(min(lon)), float(min(lat)), float(max(lon)), float(max(lat))

    def cell_polygon_lonlat(self, r0, c0, r1, c1) -> list[list[float]]:
        """Closed lon/lat ring of the cell block rows r0..r1-1, cols c0..c1-1."""
        xa, xb = self.x0 + c0 * self.cell, self.x0 + c1 * self.cell
        ya, yb = self.y_top - r0 * self.cell, self.y_top - r1 * self.cell
        t = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)
        ring = [(xa, ya), (xb, ya), (xb, yb), (xa, yb), (xa, ya)]
        return [[round(v, 6) for v in t.transform(x, y)] for x, y in ring]

    def rowcol(self, x, y):
        """Grid row/col of projected coordinates (may fall outside the grid)."""
        col = np.floor((np.asarray(x) - self.x0) / self.cell).astype(int)
        row = np.floor((self.y_top - np.asarray(y)) / self.cell).astype(int)
        return row, col

    def rowcol_lonlat(self, lon, lat):
        x, y = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True).transform(lon, lat)
        return self.rowcol(x, y)

    def display_index(self, oversample: int = 2) -> dict:
        """Cell id (row*nx+col) for each pixel of an EPSG:3857-linear display grid; -1 outside the grid."""
        lon0, lat0, lon1, lat1 = self.bounds_lonlat()
        to_m = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
        mx0, my0 = to_m.transform(lon0, lat0)
        mx1, my1 = to_m.transform(lon1, lat1)
        # 100 m on the ground is cell/cos(lat) Mercator metres.
        px = self.cell / math.cos(math.radians((lat0 + lat1) / 2)) / oversample
        w = int(math.ceil((mx1 - mx0) / px))
        h = int(math.ceil((my1 - my0) / px))
        mx = mx0 + (np.arange(w) + 0.5) * (mx1 - mx0) / w
        my = my1 - (np.arange(h) + 0.5) * (my1 - my0) / h
        MX, MY = np.meshgrid(mx, my)
        x, y = Transformer.from_crs("EPSG:3857", self.crs, always_xy=True).transform(MX, MY)
        row, col = self.rowcol(x, y)
        inside = (row >= 0) & (row < self.ny) & (col >= 0) & (col < self.nx)
        idx = np.where(inside, row * self.nx + col, -1).astype(np.int32)
        return {"bounds": [[lat0, lon0], [lat1, lon1]], "width": w, "height": h, "index": idx}

    def to_dict(self) -> dict:
        return {"crs": self.crs, "x0": self.x0, "y_top": self.y_top, "cell": self.cell, "ny": self.ny, "nx": self.nx}


def grid_for(cfg: dict) -> Grid:
    if cfg["mode"] == "sample":
        s = cfg["sample"]
        return Grid.from_center(s["center"], s["shape"], cfg["aoi"]["crs"], cfg["aoi"]["cell_size_m"])
    a = cfg["aoi"]
    return Grid.from_bbox(a["bbox"], a["crs"], a["cell_size_m"])
