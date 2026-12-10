"""SAMPLE MODE: a deterministic synthetic Patna-like city and synthetic weather. NEVER real results.

The layout mimics Patna's structure: the Ganga (with sandbars) along the north edge, an elongated dense old
core on the south bank, a secondary built corridor, planned colonies, a large tree garden, a grass maidan,
small parks, ponds and dry pre-monsoon fields. Every file written here is tagged data_source="synthetic".
Synthetic "satellite" scenes are produced by `pipeline.scenes` (they need the physics model).
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter

from core.grid import Grid
from model.params import CLASSES
from model.solar import clear_sky_sw, hourly_mean

IST = dt.timedelta(hours=5, minutes=30)

# Display days (what the app shows) and scene days (synthetic "Landsat" acquisitions for calibration).
# Weather: tmin/tmax degC, rh range %, day/night wind m/s, wind-from direction deg, haze transmittance.
SAMPLE_DAYS = [
    dict(date="2025-05-20", label="Hot clear pre-monsoon day, westerly 'pachhua' wind (synthetic weather)",
         tmin=28.0, tmax=42.0, rh=(18, 45), wind=(3.2, 1.4), wdir=280, haze=0.86),
    dict(date="2025-05-28", label="Humid hazy day, easterly wind (synthetic weather)",
         tmin=29.0, tmax=37.0, rh=(50, 80), wind=(2.2, 1.2), wdir=90, haze=0.70),
    dict(date="2025-06-05", label="Calm heatwave day and night (synthetic weather)",
         tmin=31.0, tmax=43.5, rh=(22, 50), wind=(1.3, 0.6), wdir=300, haze=0.84),
]


def scene_days(seed: int, n: int = 8) -> list[dict]:
    rng = np.random.default_rng(seed + 7)
    base = dt.date(2024, 3, 25)
    days = []
    for k in range(n):
        d = base + dt.timedelta(days=int(k * 16 + (k // 4) * 300))      # 16-day revisit, two seasons
        tmax = float(rng.uniform(35, 43))
        days.append(dict(date=d.isoformat(), label=f"Synthetic scene S{k + 1}", tmin=tmax - float(rng.uniform(10, 14)),
                         tmax=tmax, rh=(float(rng.uniform(15, 35)), float(rng.uniform(45, 70))),
                         wind=(float(rng.uniform(1.8, 4.0)), float(rng.uniform(0.8, 1.6))),
                         wdir=float(rng.choice([90, 280, 300])), haze=float(rng.uniform(0.72, 0.9))))
    return days


def _noise(rng, shape, sigma, amp=1.0):
    z = gaussian_filter(rng.standard_normal(shape), sigma)
    return amp * z / (z.std() + 1e-9)


def _disc(ii, jj, ci, cj, r, soft=1.0):
    d = np.hypot(ii - ci, jj - cj)
    return np.clip((r - d) / soft + 0.5, 0, 1)


def make_city(grid: Grid, seed: int) -> dict[str, np.ndarray]:
    """Return layers on the grid: fractions (6, ny, nx) in CLASSES order, height, ndvi, ndwi, albedo, dem, pop, vuln."""
    rng = np.random.default_rng(seed)
    ny, nx = grid.shape
    ii, jj = np.meshgrid(np.arange(ny, dtype=float), np.arange(nx, dtype=float), indexing="ij")
    sy, sx = ny / 120.0, nx / 160.0     # layout is designed for 120 x 160 and scales with the grid

    # --- Ganga along the north edge (meandering, 1.2-1.8 km wide) with sandbars (diara) ---
    yc = (14 + 4 * np.sin(2 * np.pi * jj / (110 * sx) + 0.6) + 2 * np.sin(2 * np.pi * jj / (37 * sx))) * sy
    hw = (7 + 1.5 * np.sin(2 * np.pi * jj / (70 * sx))) * sy
    river = np.clip(hw - np.abs(ii - yc) + 0.5, 0, 1)
    south_bank = yc + hw
    sandbar = river * (_noise(rng, (ny, nx), 4) > 0.9) * (ii > yc)          # bare sand inside the channel
    water = river * (1 - sandbar)

    # --- ponds ---
    for _ in range(8):
        ci, cj = rng.uniform(south_bank.max() + 8, ny - 6), rng.uniform(6, nx - 6)
        water = np.maximum(water, _disc(ii, jj, ci, cj, rng.uniform(0.8, 2.2), 0.7))

    land = 1 - water - sandbar

    # --- built-up intensity B in [0, 1] ---
    core_i = south_bank + 14 * sy
    core = np.exp(-((jj - 98 * sx) / (52 * sx)) ** 2 - ((ii - core_i) / (16 * sy)) ** 2)
    fabric = 0.45 * np.exp(-((ii - core_i) / (40 * sy)) ** 2) * np.clip((jj - 8 * sx) / (12 * sx), 0, 1) \
        * np.clip((152 * sx - jj) / (12 * sx), 0, 1)                         # general urban fabric
    corridor = 0.6 * np.exp(-((ii - 78 * sy) / (5 * sy)) ** 2) * ((jj > 12 * sx) & (jj < 152 * sx))
    colony_se = 0.7 * np.exp(-((ii - 92 * sy) / (15 * sy)) ** 2 - ((jj - 122 * sx) / (20 * sx)) ** 2)
    colony_w = 0.6 * np.exp(-((ii - 52 * sy) / (13 * sy)) ** 2 - ((jj - 32 * sx) / (15 * sx)) ** 2)
    B = np.maximum.reduce([0.92 * core, fabric, corridor, colony_se, colony_w])
    B = np.clip(B + 0.08 * _noise(rng, (ny, nx), 2) * (B > 0.1), 0, 0.92)
    B = np.where(ii < south_bank, 0.0, B)                                   # north bank: fields only

    # --- parks: tree garden, grass maidan, small parks ---
    garden = _disc(ii, jj, core_i + 14 * sy, 70 * sx, 6.0 * sy, 1.0)
    maidan = _disc(ii, jj, south_bank + 4 * sy, 104 * sx, 4.5 * sy, 0.8)
    small = np.zeros_like(B)
    for _ in range(8):
        ci, cj = rng.uniform(core_i.min() - 4, 95 * sy), rng.uniform(20 * sx, 145 * sx)
        small = np.maximum(small, _disc(ii, jj, ci, cj, rng.uniform(1.2, 2.4), 0.7))
    park_tree = np.maximum(garden * 0.85, small * 0.5)
    park_grass = np.maximum(maidan * 0.85, small * 0.35)
    B = B * (1 - np.clip(garden + maidan + small, 0, 1))

    # --- fractions ---
    built = land * B
    roof_share = np.where(B > 0.6, 0.55, 0.45)
    roof = built * roof_share
    paved = built - roof
    rest = land - built
    tree_bg = np.clip(0.10 + 0.06 * _noise(rng, (ny, nx), 3), 0.02, 0.3)
    tree = rest * np.clip(tree_bg + park_tree, 0, 0.95)
    rest2 = rest - tree
    grass_park = np.minimum(rest2, rest * park_grass)
    dry = np.clip(0.42 + 0.22 * _noise(rng, (ny, nx), 5), 0.1, 0.85)          # pre-monsoon fallow share
    lowveg = grass_park + (rest2 - grass_park) * (1 - dry)
    bare = (rest2 - grass_park) * dry + sandbar
    fr = np.stack([roof, paved, tree, lowveg, bare, water]).clip(0, None)
    fr /= fr.sum(axis=0, keepdims=True)
    assert list(CLASSES) == ["roof", "paved", "tree", "lowveg", "bare", "water"]

    # --- building height (m) ---
    height = np.where(fr[0] > 0.01, 4 + 14 * B ** 1.6 + 1.5 * _noise(rng, (ny, nx), 1.5), 0.0).clip(0, 30)

    # --- spectral indices and albedo from the mix (+ noise) ---
    nd_c = np.array([0.08, 0.10, 0.68, 0.34, 0.13, -0.15])
    ndwi_c = np.array([-0.08, -0.05, -0.50, -0.38, -0.18, 0.35])
    alb_c = np.array([0.16, 0.13, 0.16, 0.20, 0.26, 0.07])
    ndvi = np.tensordot(nd_c, fr, 1) + 0.03 * _noise(rng, (ny, nx), 1)
    ndwi = np.tensordot(ndwi_c, fr, 1) + 0.02 * _noise(rng, (ny, nx), 1)
    albedo = np.tensordot(alb_c, fr, 1) + 0.01 * _noise(rng, (ny, nx), 1)
    ndmi_c = np.array([-0.10, -0.05, 0.30, 0.05, -0.15, 0.40])
    ndmi = np.tensordot(ndmi_c, fr, 1) + 0.05 * _noise(rng, (ny, nx), 3)

    # --- DEM: flat Gangetic plain, river channel lower ---
    dem = 52 + 0.015 * ii - 5 * river + 0.4 * _noise(rng, (ny, nx), 3)

    # --- population (~1.8 M scaled to grid area) and vulnerable groups (under-5 + older residents) ---
    dens = (fr[0] + fr[1]) ** 1.4 * (0.4 + B)
    pop = dens / dens.sum() * 1.8e6 * (ny * nx) / (120 * 160)
    vshare = np.clip(0.13 + 0.02 * _noise(rng, (ny, nx), 4) + 0.02 * core, 0.08, 0.2)
    return {"fractions": fr.astype(np.float32), "height": height.astype(np.float32), "ndvi": ndvi.astype(np.float32),
            "ndwi": ndwi.astype(np.float32), "albedo": albedo.astype(np.float32), "ndmi": ndmi.astype(np.float32), "dem": dem.astype(np.float32),
            "pop": pop.astype(np.float32), "vuln": (pop * vshare).astype(np.float32)}


def _ta_profile(h_local: np.ndarray, tmin: float, tmax: float) -> np.ndarray:
    """Air temperature: minimum ~05:30 IST, maximum ~15:00 IST, smooth cosine halves."""
    rise = (h_local >= 5.5) & (h_local <= 15.0)
    up = tmin + (tmax - tmin) * (1 - np.cos(np.pi * (h_local - 5.5) / 9.5)) / 2
    hh = np.where(h_local > 15.0, h_local, h_local + 24)
    down = tmin + (tmax - tmin) * (1 + np.cos(np.pi * (hh - 15.0) / 14.5)) / 2
    return np.where(rise, up, down)


def _dewpoint(t_c, rh):
    a, b = 17.62, 243.12
    g = np.log(np.clip(rh, 1, 100) / 100) + a * t_c / (b + t_c)
    return b * g / (a - g)


def synthetic_forcing(day: dict, lon: float, lat: float, spinup_h: int = 48) -> pd.DataFrame:
    """Hourly ERA5-Land-like table (same columns and conventions as the real export) for one synthetic day.

    Rows run from local midnight minus spin-up minus 6 h to the next local midnight plus 6 h (UTC timestamps).
    sw/lw are means over the hour ending at the timestamp, like ERA5 '_hourly' accumulations / 3600.
    """
    d0 = dt.datetime.fromisoformat(day["date"]) - IST                       # local midnight in UTC
    start = np.datetime64((d0 - dt.timedelta(hours=spinup_h + 6)).replace(minute=0), "s")  # whole UTC hours, like ERA5
    t = start + np.arange(spinup_h + 24 + 13).astype("timedelta64[h]")
    h_local = ((t - np.datetime64("1970-01-01T00:00:00")).astype("timedelta64[s]").astype(float) / 3600 + 5.5) % 24
    ta = _ta_profile(h_local, day["tmin"], day["tmax"])
    rh_lo, rh_hi = day["rh"]
    rh = rh_hi - (rh_hi - rh_lo) * (ta - day["tmin"]) / (day["tmax"] - day["tmin"])
    td = _dewpoint(ta, rh)
    wd, wn = day["wind"]
    speed = wn + (wd - wn) * np.clip(np.sin(np.pi * (h_local - 7) / 12), 0, None)
    wdir = np.radians(day["wdir"])
    sw = hourly_mean(lambda tt: clear_sky_sw(tt, lat, lon, day["haze"]), t)
    tk = ta + 273.15
    e_hpa = 6.112 * np.exp(17.62 * td / (243.12 + td))
    eps_a = np.minimum(1.24 * (e_hpa / tk) ** (1 / 7) + 0.15 * (1 - day["haze"]), 1.0)  # Brutsaert (1975) + haze
    lw = eps_a * 5.670374e-8 * tk ** 4
    return pd.DataFrame({
        "time": pd.to_datetime(t).strftime("%Y-%m-%dT%H:%M:%SZ"), "lon": lon, "lat": lat,
        "t2m_k": tk, "d2m_k": td + 273.15, "u10": -speed * np.sin(wdir), "v10": -speed * np.cos(wdir),
        "sp_pa": 100300.0, "sw_wm2": sw, "lw_wm2": lw, "tsoil3_k": float(np.mean(ta[-37:-13])) + 274.15,
    })
