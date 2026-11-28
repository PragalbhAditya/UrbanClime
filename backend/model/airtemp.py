"""2 m air temperature from the surface: local log-profile coupling + a downwind-displaced mixing kernel.

Local excess (per cell):  A = gamma * sum_i f_i * c_i * (Ts_i - Ta_ref),  c_i = ln(z/2) / ln(z/z0h_i)
  -- the neutral Monin-Obukhov profile between the surface (z0h) and the forcing height z interpolated to 2 m.
  Equivalently Ta_2m - Ta_ref = H * r(2 m -> z) / (rho cp): the excess is driven by the sensible heat flux.
Horizontal mixing (TRD §6): Ta = Ta_ref + K (*) A, K a normalised Gaussian displaced one sigma DOWNWIND, so a hot
  cell warms its downwind neighbours. sigma = sigma0 * sqrt(u / 2 m s-1) * (1.5 when stable), clipped 100-1000 m.
  gamma and sigma0 are calibrated against airport/logger Ta when such data exist; otherwise defaults are used.
Urban night term: + beta * N(h) * F, F = built-up fraction smoothed with a 500 m Gaussian, N(h) = 1 at night falling to
  0 once shortwave reaches a fitted threshold (default 300 W m-2). It stands in for heat the skin-temperature physics cannot release into the air
  (anthropogenic heat, canyon trapping, building storage): ERA5 has no city, and at Patna airport it runs ~2 K too cool
  at night but only ~0.3 K by day. beta is fitted only against real Ta (training dates) and is 0 otherwise.
This is a pragmatic footprint kernel, not a dispersion model.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.signal import fftconvolve

URBAN_SIGMA_CELLS = 5          # 500 m smoothing of the built-up fraction
URBAN_RADIUS_CELLS = 15        # 3 sigma


def night_weight(sw_hourly: np.ndarray, sw_off: float = 300.0) -> np.ndarray:
    """(24,) 1 at night, falling linearly to 0 once shortwave reaches `sw_off` W m-2 (fitted, default 300)."""
    return np.clip(1 - np.asarray(sw_hourly) / sw_off, 0, 1)


def urban_field(built: np.ndarray, mode: str = "nearest") -> np.ndarray:
    """Smoothed built-up fraction (ny, nx); mode 'constant' for what-if deltas (zero outside)."""
    return gaussian_filter(built.astype(float), URBAN_SIGMA_CELLS, mode=mode)


def kernel(u: float, v: float, stable: bool, sigma0: float, cell: float = 100.0) -> np.ndarray:
    """Normalised 2D kernel; array row offset = -northward, col offset = +eastward. (u, v): wind blowing TO east/north."""
    speed = float(np.hypot(u, v))
    sigma = float(np.clip(sigma0 * np.sqrt(max(speed, 0.5) / 2.0) * (1.5 if stable else 1.0), 100.0, 1000.0)) / cell
    shift = sigma
    dx = shift * u / max(speed, 1e-6)            # eastward displacement (cells)
    dy = -shift * v / max(speed, 1e-6)           # rows grow southward
    r = int(np.ceil(3 * sigma + shift))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    k = np.exp(-((xx - dx) ** 2 + (yy - dy) ** 2) / (2 * sigma ** 2))
    return k / k.sum()


def smooth(field: np.ndarray, k: np.ndarray, pad_mode: str = "edge") -> np.ndarray:
    """True convolution (output gathers from upwind sources); edges padded."""
    r = k.shape[0] // 2
    padded = np.pad(field, r, mode=pad_mode) if pad_mode != "zero" else np.pad(field, r)
    return fftconvolve(padded, k, mode="same")[r:-r, r:-r]


def air_temperature(excess: np.ndarray, ta_ref: np.ndarray, winds: list[tuple[float, float, bool]],
                    sigma0: float, cell: float = 100.0) -> np.ndarray:
    """excess, ta_ref: (24, ny, nx) K; winds: per hour (u, v, stable). Returns Ta (24, ny, nx) K."""
    out = np.empty_like(excess)
    for h, (u, v, stable) in enumerate(winds):
        out[h] = ta_ref[h] + smooth(excess[h], kernel(u, v, stable, sigma0, cell))
    return out


def delta_air(delta_excess: np.ndarray, winds, sigma0: float, cell: float = 100.0) -> np.ndarray:
    """What-if: convolve the (sparse) change in excess. Exact because the kernel is linear; zero padding."""
    out = np.empty_like(delta_excess)
    for h, (u, v, stable) in enumerate(winds):
        out[h] = smooth(delta_excess[h], kernel(u, v, stable, sigma0, cell), pad_mode="zero")
    return out


def kernel_radius(winds, sigma0: float, cell: float = 100.0) -> int:
    return max(kernel(u, v, s, sigma0, cell).shape[0] // 2 for u, v, s in winds)
