"""Surface energy balance (SEB) solver — one independent column per (cell, surface tile), vectorised in numpy.

Energy balance (TRD §6):
    Rn = (1 - alpha) * SW_down * s_shade + eps * LW_down - eps * sigma * Ts^4   = H + LE + G

Closures (references in docs/METHOD.md):
    H  = rho * cp * (Ts - Ta) / r_a
    r_a = [ln(z/z0m) - psi_m(zeta)] * [ln(z/z0h) - psi_h(zeta)] / (kappa^2 * u)
          Monin-Obukhov similarity with Businger-Dyer / Paulson (1970) stability functions; reduces to the TRD's
          neutral ln^2(z/z0)/(kappa^2 u) when zeta = 0 and z0h = z0m. z is 10 m above the displacement height.
    LE = EF * (1 - c_G) * max(Rn, 0)
          EF = evaporative fraction of the available energy, (1 - c_G) * Rn estimates Rn - G. (The TRD's literal
          LE = EF * (Rn - G) with the prognostic G forces a fixed Bowen ratio LE = EF/(1-EF) * H, which forbids
          a water surface from evaporating while cooler than the air. See DECISIONS.md.)
    G  = Rn - H - LE   heat into the ground / urban fabric, stored by the force-restore equation:
    dTs/dt = C_T * G - omega * (Ts - T_deep),   C_T = 2 sqrt(pi) / (I sqrt(tau)),   omega = 2 pi / tau
          (Deardorff 1978; Noilhan & Planton 1989). I = thermal inertia. The TRD's 2 sqrt(pi)/I lacks the sqrt(tau)
          and is not dimensionally consistent.

Integration: linearised backward Euler (semi-implicit) with 10 min steps — unconditionally stable for the stiff,
low-inertia tree/grass tiles. r_a and the day/night LE branch are frozen within a step, so the fluxes reported at
the new state close against the storage flux up to the Ts^4 linearisation error (< 0.1 W m-2).
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

SIGMA = 5.670374e-8   # Stefan-Boltzmann (W m-2 K-4)
KAPPA = 0.41          # von Karman
CP = 1005.0           # specific heat of air (J kg-1 K-1)
RD = 287.05           # gas constant of dry air (J kg-1 K-1)
G0 = 9.81
TAU = 86400.0         # one day (s)
OMEGA = 2 * np.pi / TAU
Z_REF = 10.0          # forcing height above the displacement height (m)
U_MIN = 0.5           # m/s, floor for calm conditions
GUST_BETA = 1.2       # Beljaars (1995) free-convection gustiness, as in ECMWF IFS (the model behind ERA5)
Z_I = 1000.0          # m, convective boundary-layer depth in the gustiness term (IFS uses a fixed 1000 m)


@dataclass
class Columns:
    """One column per (cell, tile). `cell` indexes the cells handed to the forcing."""
    cell: np.ndarray
    cls: np.ndarray
    frac: np.ndarray
    alpha: np.ndarray
    eps: np.ndarray
    z0m: np.ndarray
    z0h: np.ndarray
    inertia: np.ndarray
    ef: np.ndarray
    cg: np.ndarray
    sw_factor: np.ndarray

    @property
    def n(self) -> int:
        return len(self.cell)

    def take(self, idx: np.ndarray) -> "Columns":
        return Columns(**{k: v[idx] for k, v in self.__dict__.items()})


def psi(zeta: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Integrated stability functions psi_m, psi_h. Unstable: Paulson (1970) with Businger-Dyer gamma = 16;
    stable: -5 zeta (Webb 1970; Dyer 1974)."""
    x = (1 - 16 * np.minimum(zeta, 0.0)) ** 0.25
    psi_m_u = 2 * np.log((1 + x) / 2) + np.log((1 + x * x) / 2) - 2 * np.arctan(x) + np.pi / 2
    psi_h_u = 2 * np.log((1 + x * x) / 2)
    stable = zeta > 0
    return np.where(stable, -5 * zeta, psi_m_u), np.where(stable, -5 * zeta, psi_h_u)


def aero_resistance(u, z0m, z0h, ts, ta, n_iter: int = 3) -> np.ndarray:
    """Aerodynamic resistance for heat (s m-1) with 3 vectorised Monin-Obukhov fixed-point iterations.
    Unstable air adds free-convection gustiness (Beljaars 1995): U = sqrt(u^2 + (beta w*)^2),
    w* = (g/T * <w'theta'> * z_i)^(1/3). Hot surfaces then shed heat even in calm air, and the
    wind matters less on convective afternoons. With GUST_BETA = 0 this is plain MOST."""
    u = np.maximum(u, U_MIN)
    lm, lh = np.log(Z_REF / z0m), np.log(Z_REF / z0h)
    zeta = np.zeros_like(ts)
    ueff = u
    for _ in range(n_iter):
        pm, ph = psi(zeta)
        bm, bh = np.maximum(lm - pm, 1.0), np.maximum(lh - ph, 1.0)
        ustar = KAPPA * ueff / bm
        thstar = KAPPA * (ta - ts) / bh                 # < 0 when the surface is warmer (unstable)
        zeta = np.clip(Z_REF * KAPPA * G0 * thstar / (ustar ** 2 * ta), -2.0, 0.5)
        wstar = np.cbrt(G0 / ta * np.maximum(-ustar * thstar, 0.0) * Z_I)
        ueff = np.sqrt(u ** 2 + (GUST_BETA * wstar) ** 2)
    pm, ph = psi(zeta)
    return np.maximum(lm - pm, 1.0) * np.maximum(lh - ph, 1.0) / (KAPPA ** 2 * ueff)


def neutral_resistance(u, z0):
    """The TRD's neutral form r_a = ln^2(z/z0) / (kappa^2 u), for testing."""
    return np.log(Z_REF / z0) ** 2 / (KAPPA ** 2 * np.maximum(u, U_MIN))


def fluxes(c: Columns, f: dict, ts: np.ndarray, ra: np.ndarray) -> dict:
    """Rn, H, LE (W m-2) for state ts and per-column forcing f, with r_a held fixed."""
    rho = f["p"] / (RD * f["ta"])
    kh = rho * CP / ra
    rn = (1 - c.alpha) * f["sw"] * c.sw_factor + c.eps * f["lw"] - c.eps * SIGMA * ts ** 4
    return {"rn": rn, "h": kh * (ts - f["ta"]), "kh": kh}


def integrate(c: Columns, forcing, snap_idx: np.ndarray, diagnostics: bool = False, deadline: float | None = None) -> dict:
    """Integrate all columns over the forcing window.

    snap_idx: fractional substep indices at which to record Ts (linear interpolation between steps).
    Returns {"ts": (nsnap, ncol) K} plus, if diagnostics, per-step max |closure residual| and flux snapshots.
    """
    snap_idx = np.asarray(snap_idx, dtype=float)
    dt_s = float((forcing.t[1] - forcing.t[0]).astype(float))
    ct = 2 * np.sqrt(np.pi) / (c.inertia * np.sqrt(TAU))
    ef_avail = c.ef * (1 - c.cg)

    is_water = c.cls == 5

    def col_forcing(k):
        fc = forcing.at(k)
        fk = {v: fc[v][c.cell] for v in ("sw", "lw", "ta", "u", "p", "tdeep")}
        fk["tdeep"] = np.where(is_water, fc["tdeep_w"][c.cell], fk["tdeep"])
        return fk

    f = col_forcing(0)
    ts = f["tdeep"].copy()                                   # start from the deep temperature (48 h spin-up)
    out = np.full((len(snap_idx), c.n), np.nan)
    if diagnostics:
        resid = np.zeros(forcing.n)
        flux_snaps = {k: np.full((len(snap_idx), c.n), np.nan) for k in ("rn", "h", "le", "g")}
    for i, s in enumerate(snap_idx):
        if s <= 0:
            out[i] = ts
    for k in range(1, forcing.n):
        if deadline is not None and k % 36 == 0 and time.monotonic() > deadline:
            raise TimeoutError("integration exceeded its deadline")
        f = col_forcing(k)                                   # forcing at the step end (backward Euler)
        ra = aero_resistance(f["u"], c.z0m, c.z0h, ts, f["ta"])
        fx = fluxes(c, f, ts, ra)
        day = fx["rn"] > 0                                   # LE branch frozen for the step
        le = ef_avail * fx["rn"] * day
        g = fx["rn"] - fx["h"] - le
        drn = -4 * c.eps * SIGMA * ts ** 3
        dg = drn * (1 - ef_avail * day) - fx["kh"]           # dG/dTs with r_a fixed
        tend = ct * g - OMEGA * (ts - f["tdeep"])
        dtend = ct * dg - OMEGA
        ts_new = ts + dt_s * tend / (1 - dt_s * dtend)
        if diagnostics:                                      # closure: fluxes at the new state vs storage
            fn = fluxes(c, f, ts_new, ra)
            le_n = ef_avail * fn["rn"] * day
            g_store = ((ts_new - ts) / dt_s + OMEGA * (ts_new - f["tdeep"])) / ct
            resid[k] = np.max(np.abs(fn["rn"] - fn["h"] - le_n - g_store))
        hit = (snap_idx > k - 1) & (snap_idx <= k)
        for i in np.flatnonzero(hit):
            w = snap_idx[i] - (k - 1)
            out[i] = ts + w * (ts_new - ts)
            if diagnostics:
                flux_snaps["rn"][i], flux_snaps["h"][i] = fn["rn"], fn["h"]
                flux_snaps["le"][i], flux_snaps["g"][i] = le_n, g_store
        ts = ts_new
    res = {"ts": out}
    if diagnostics:
        res["residual"] = resid
        res["fluxes"] = flux_snaps
    return res


def mix_cells(c: Columns, ts_cols: np.ndarray, ncell: int) -> np.ndarray:
    """Cell radiometric temperature: (sum f eps Ts^4 / sum f eps)^(1/4) — what a thermal sensor sees.
    ts_cols: (..., ncol) K. Returns (..., ncell) K."""
    w = c.frac * c.eps
    den = np.bincount(c.cell, weights=w, minlength=ncell)
    flat = ts_cols.reshape(-1, c.n)
    num = np.stack([np.bincount(c.cell, weights=w * row ** 4, minlength=ncell) for row in flat])
    return (num / np.maximum(den, 1e-12)).reshape(ts_cols.shape[:-1] + (ncell,)) ** 0.25


def cell_sum(c: Columns, values: np.ndarray, ncell: int) -> np.ndarray:
    """Fraction-weighted sum of column values per cell. values: (..., ncol)."""
    flat = values.reshape(-1, c.n)
    out = np.stack([np.bincount(c.cell, weights=c.frac * row, minlength=ncell) for row in flat])
    return out.reshape(values.shape[:-1] + (ncell,))
