"""Model forcing from an ERA5-Land-format hourly table (real export or synthetic sample weather).

Conventions (ERA5-Land, verified):
  * t2m, d2m, u10, v10, sp, soil temperature: instantaneous at the timestamp -> linear in time.
  * sw, lw: means over the hour ENDING at the timestamp (the '_hourly' accumulations / 3600 s).
    LW is treated as the value at mid-hour and interpolated linearly. SW is disaggregated within each hour by
    cos(solar zenith), which conserves the hourly energy and keeps sunrise/sunset timing exact.
Spatial: values at the ERA5 lattice points are bilinearly interpolated to cells (TRD §5 rule 4), then 2 m
temperature gets a lapse-rate correction of -6.5 K/km relative to the AOI-mean elevation.
Time: UTC internally; outputs are local clock hours of the area (IST, UTC+5:30, for Patna).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.interpolate import RegularGridInterpolator

from model.solar import cos_zenith

LAPSE_RATE = -0.0065  # K m-1 (standard atmosphere)
DEFAULT_TZ = "Asia/Kolkata"


@dataclass
class Forcing:
    t: np.ndarray          # substep times, datetime64[s] UTC (n,)
    pts: dict              # variable -> (n, npts) values at lattice points
    W: np.ndarray          # (ncell, npts) bilinear weights for the cells being solved
    dT_lapse: np.ndarray   # (ncell,) K added to air temperature
    day0_utc: np.datetime64  # local midnight of the modelled day, in UTC

    @property
    def n(self) -> int:
        return len(self.t)

    def at(self, k: int) -> dict:
        """Forcing for every cell at substep k: sw, lw, ta (K), u (m/s), p (Pa), tdeep (K)."""
        out = {v: self.W @ self.pts[v][k] for v in ("sw", "lw", "ta", "u", "p", "tdeep", "tdeep_w", "uu", "vv")}
        out["ta"] = out["ta"] + self.dT_lapse
        return out

    def subset(self, cells: np.ndarray) -> "Forcing":
        return Forcing(self.t, self.pts, self.W[cells], self.dT_lapse[cells], self.day0_utc)

    def hour_index(self, hour_local: float) -> float:
        """Fractional substep index of a local hour (may be fractional, e.g. 10.33)."""
        t = self.day0_utc + np.timedelta64(int(round(hour_local * 3600)), "s")
        return float((t - self.t[0]).astype(float) / (self.t[1] - self.t[0]).astype(float))

    def hourly(self, var: str, hours=range(24)) -> np.ndarray:
        """AOI-mean (point-mean) value of `var` at local hours (for kernel wind, ML scaling)."""
        idx = [int(round(self.hour_index(h))) for h in hours]
        return np.array([self.pts[var][i].mean() for i in idx])


def local_midnight_utc(date: str, tz: str = DEFAULT_TZ) -> np.datetime64:
    t = dt.datetime.fromisoformat(date).replace(tzinfo=ZoneInfo(tz)).astimezone(dt.timezone.utc)
    return np.datetime64(t.replace(tzinfo=None), "s")


def _bilinear_weights(lon_pts, lat_pts, lon_cells, lat_cells) -> np.ndarray:
    lons, lats = np.unique(lon_pts), np.unique(lat_pts)
    npts = len(lon_pts)
    if npts == 1 or len(lons) < 2 or len(lats) < 2:
        return np.full((len(lon_cells), npts), 1.0 / npts)
    W = np.zeros((len(lon_cells), npts))
    q = np.column_stack([np.clip(lat_cells, lats[0], lats[-1]), np.clip(lon_cells, lons[0], lons[-1])])
    for k in range(npts):
        basis = np.zeros((len(lats), len(lons)))
        basis[np.searchsorted(lats, lat_pts[k]), np.searchsorted(lons, lon_pts[k])] = 1.0
        W[:, k] = RegularGridInterpolator((lats, lons), basis, method="linear")(q)
    return W


def load(path: Path, date: str, lon_cells, lat_cells, dem_cells, spinup_h: int = 48, substep_min: int = 10,
         tz: str = DEFAULT_TZ) -> Forcing:
    """Read the hourly table for `date` and build substep forcing for the given cells."""
    df = pd.read_csv(path)
    df["t"] = pd.to_datetime(df["time"]).dt.tz_localize(None).astype("datetime64[s]")
    pts = df.groupby(["lon", "lat"], sort=True).size().index.to_list()
    lon_pts = np.array([p[0] for p in pts])
    lat_pts = np.array([p[1] for p in pts])
    hours = np.array(sorted(df["t"].unique()), dtype="datetime64[s]")
    piv = {c: df.pivot_table(index="t", columns=["lon", "lat"], values=c).reindex(index=hours, columns=pts).to_numpy()
           for c in ("t2m_k", "d2m_k", "u10", "v10", "sp_pa", "sw_wm2", "lw_wm2", "tsoil3_k")}

    day0 = local_midnight_utc(date, tz)
    t0 = day0 - np.timedelta64(spinup_h * 3600, "s")
    n = int((spinup_h + 24) * 60 / substep_min) + 1
    t = t0 + np.arange(n) * np.timedelta64(substep_min * 60, "s")
    if t[0] < hours[0] or t[-1] > hours[-1]:
        raise ValueError(f"forcing table {path.name} does not cover the model window for {date}")
    th = (hours - hours[0]).astype(float)
    ts = (t - hours[0]).astype(float)

    def lin(a, tt=th):
        return np.stack([np.interp(ts, tt, a[:, j]) for j in range(a.shape[1])], axis=1)

    out = {"ta": lin(piv["t2m_k"]), "p": lin(piv["sp_pa"]), "tdeep": lin(piv["tsoil3_k"]),
           "uu": lin(piv["u10"]), "vv": lin(piv["v10"]), "lw": lin(piv["lw_wm2"], th - 1800.0)}
    out["u"] = np.hypot(out["uu"], out["vv"])
    # SW: hourly mean over (t_k - 1h, t_k] shaped by cos(zenith) within the hour (energy-conserving).
    lon_c, lat_c = float(np.mean(lon_cells)), float(np.mean(lat_cells))
    cz = cos_zenith(t, lat_c, lon_c)
    hour_of = np.searchsorted(hours, t, side="left")              # step t belongs to the hour ending at hours[k]
    fine = hours[:, None] + ((np.arange(12) + 0.5) / 12 * 3600 - 3600).astype("timedelta64[s]")[None, :]
    cz_mean = cos_zenith(fine.ravel(), lat_c, lon_c).reshape(fine.shape).mean(axis=1)
    k = np.clip(hour_of, 0, len(hours) - 1)
    shape = np.where(cz_mean[k] > 1e-3, cz / np.maximum(cz_mean[k], 1e-3), 0.0)
    out["sw"] = piv["sw_wm2"][k] * shape[:, None]
    # dewpoint is carried for the ML day-level humidity feature
    out["td"] = lin(piv["d2m_k"])
    # Water bodies restore towards an evaporative equilibrium temperature, not soil temperature: the mean of
    # air and wet-bulb temperature over the modelled day (wet bulb after Stull 2011). Constant per point.
    out["tdeep_w"] = np.repeat(water_equilibrium(out["ta"], out["td"], int(round((spinup_h * 60) / substep_min)))[None],
                               n, axis=0)

    W = _bilinear_weights(lon_pts, lat_pts, np.asarray(lon_cells, float), np.asarray(lat_cells, float))
    dem = np.asarray(dem_cells, float)
    dT = LAPSE_RATE * (dem - np.nanmean(dem)) if np.isfinite(dem).any() else np.zeros(len(dem))
    return Forcing(t=t, pts=out, W=W, dT_lapse=np.nan_to_num(dT), day0_utc=day0)


def wet_bulb_c(t_c, rh):
    """Stull (2011) wet-bulb temperature (deg C) from air temperature (deg C) and RH (%)."""
    return (t_c * np.arctan(0.151977 * np.sqrt(rh + 8.313659)) + np.arctan(t_c + rh) - np.arctan(rh - 1.676331)
            + 0.00391838 * rh ** 1.5 * np.arctan(0.023101 * rh) - 4.686035)


def rh_pct(t_c, td_c):
    es = 6.112 * np.exp(17.62 * t_c / (243.12 + t_c))
    e = 6.112 * np.exp(17.62 * td_c / (243.12 + td_c))
    return np.clip(100 * e / es, 1, 100)


def water_equilibrium(ta_k: np.ndarray, td_k: np.ndarray, i0: int) -> np.ndarray:
    """(npts,) K: mean over the modelled day of (Ta + T_wetbulb) / 2."""
    t = ta_k[i0:] - 273.15
    tw = wet_bulb_c(t, rh_pct(t, td_k[i0:] - 273.15))
    return ((t + tw) / 2).mean(axis=0) + 273.15


def day_summary(f: Forcing) -> dict:
    """Day-level weather summaries (ML features): mean wind and mean relative humidity over the local day."""
    i0 = int(round(f.hour_index(0)))
    ta = f.pts["ta"][i0:].mean(axis=1) - 273.15
    td = f.pts["td"][i0:].mean(axis=1) - 273.15
    return {"mean_wind": float(f.pts["u"][i0:].mean()), "mean_rh": float(np.mean(rh_pct(ta, td)))}
