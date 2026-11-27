"""Solar geometry (NOAA / Spencer 1971 series) and a clear-sky shortwave model.

cos(zenith) is used to (a) generate synthetic clear-sky shortwave in sample mode and (b) shape ERA5-Land
hourly-mean shortwave within each hour while conserving the hourly energy.
"""
from __future__ import annotations

import numpy as np

SOLAR_CONSTANT = 1361.0  # W m-2 (Kopp & Lean 2011)


def _gamma_and_hours(t_utc: np.ndarray):
    t = np.asarray(t_utc, dtype="datetime64[s]")
    doy = (t.astype("datetime64[D]") - t.astype("datetime64[Y]")).astype(int) + 1
    hours = (t - t.astype("datetime64[D]")).astype(float) / 3600.0
    gamma = 2 * np.pi / 365.0 * (doy - 1 + (hours - 12) / 24.0)
    return gamma, hours


def cos_zenith(t_utc, lat_deg: float, lon_deg: float) -> np.ndarray:
    """cos(solar zenith angle), clipped at 0 (sun below horizon)."""
    g, hours = _gamma_and_hours(t_utc)
    eqtime = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g)
                       - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))          # minutes
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))  # radians
    true_solar_min = hours * 60 + eqtime + 4 * lon_deg
    hour_angle = np.radians(true_solar_min / 4 - 180)
    lat = np.radians(lat_deg)
    cz = np.sin(lat) * np.sin(decl) + np.cos(lat) * np.cos(decl) * np.cos(hour_angle)
    return np.clip(cz, 0.0, 1.0)


def earth_sun_factor(t_utc) -> np.ndarray:
    g, _ = _gamma_and_hours(t_utc)
    return 1.000110 + 0.034221 * np.cos(g) + 0.001280 * np.sin(g) + 0.000719 * np.cos(2 * g) + 0.000077 * np.sin(2 * g)


def clear_sky_sw(t_utc, lat_deg, lon_deg, transmittance: float = 1.0) -> np.ndarray:
    """Instantaneous clear-sky global shortwave (Meinel & Meinel 1976 air-mass form) x haze transmittance."""
    cz = cos_zenith(t_utc, lat_deg, lon_deg)
    am = 1.0 / np.maximum(cz, 0.03)
    sw = SOLAR_CONSTANT * earth_sun_factor(t_utc) * cz * 0.7 ** (am ** 0.678)
    return np.where(cz > 0, sw * transmittance, 0.0)


def hourly_mean(fn, t_end_utc, n: int = 12) -> np.ndarray:
    """Mean of fn(t) over (t_end - 1 h, t_end], the ERA5 accumulation convention."""
    t_end = np.asarray(t_end_utc, dtype="datetime64[s]")
    offs = ((np.arange(n) + 0.5) / n * 3600 - 3600).astype("timedelta64[s]")
    samples = np.stack([fn(t_end + o) for o in offs])
    return samples.mean(axis=0)
