"""Thermal comfort: mean radiant temperature (Tmrt), UTCI per cell and hour, PET for one point.

Inputs (all from the model run and its forcing, nothing assumed per cell):
  Ta    2 m air temperature of the cell (model)            RH   from cell Ta and the forcing dewpoint
  wind  10 m wind speed of the forcing (UTCI is defined with 10 m wind; calm winds set to 0.5 m/s, the lower
        limit of the UTCI regression — Bröde et al. 2012)
  SW↓   global shortwave of the forcing at that time       LW↓  longwave of the forcing
  Ts    cell surface temperature (model) -> L↑ = ε σ Ts⁴ + (1 − ε) L↓
  α, ε  fraction-weighted class albedo / emissivity (calibrated parameters)

Tmrt for a standing person in the open (no building or tree shade: the cell-scale "unshaded" case), after the
ERA5-HEAT formulation (Di Napoli et al. 2020, Int. J. Biometeorol. 64:1233–1245):
  Tmrt = [ (1/σ) ( f_a L↓ + f_a L↑ + (a_ir/ε_p) (f_a D + f_a α SW↓ + f_p I*) ) ]^¼ − 273.15
  f_a = 0.5, a_ir = 0.7, ε_p = 0.97, f_p = 0.308 cos(γ (0.998 − γ²/50000)) (γ solar elevation, degrees),
  I* = direct normal irradiance = (SW↓ − D) / cos θz,  D = diffuse from the Erbs et al. (1982) clearness-index split.
"shade" drops the direct beam (I* = 0): a person under a tree or awning.

UTCI and PET come from pythermalcomfort (reference implementations). Inputs outside the UTCI validity range are
returned as NaN, never extrapolated. PET uses a standing reference person (35 y, 75 kg, 1.75 m, met 1.37, clo 0.5)
and wind reduced from 10 m to 1.1 m with a log profile (z0 = 0.5 m, urban).

Limitations: no sky-view factor or building shade at 100 m, regional (not street) wind, and Tmrt has not been
measured in Patna. UTCI here is a cell-scale estimate for an unshaded open space, not a street-level value.
"""
from __future__ import annotations

import numpy as np

from model.forcing import rh_pct
from model.solar import SOLAR_CONSTANT, cos_zenith, earth_sun_factor

SIGMA = 5.670374419e-8
F_A, A_IR, EPS_P = 0.5, 0.7, 0.97
UTCI_CLASSES = [  # Bröde et al. (2012) UTCI assessment scale, heat side
    (46.0, "Extreme heat stress"), (38.0, "Very strong heat stress"), (32.0, "Strong heat stress"),
    (26.0, "Moderate heat stress"), (9.0, "No thermal stress"), (-999.0, "Cold stress"),
]
PET_PERSON = dict(met=1.37, clo=0.5, position="standing", age=35, weight=75, height=1.75)


def erbs_diffuse_fraction(kt: np.ndarray) -> np.ndarray:
    """Erbs, Klein & Duffie (1982) diffuse fraction from the clearness index."""
    kt = np.clip(kt, 0, 1)
    mid = 0.9511 - 0.1604 * kt + 4.388 * kt ** 2 - 16.638 * kt ** 3 + 12.336 * kt ** 4
    return np.where(kt <= 0.22, 1 - 0.09 * kt, np.where(kt <= 0.80, mid, 0.165))


def tmrt(sw, lw_dn, ts_c, albedo, eps, cosz, s0_horiz, shade: bool = False) -> np.ndarray:
    """Mean radiant temperature (deg C) for a standing person. Arrays broadcast; cosz/s0_horiz per time."""
    sw = np.maximum(np.asarray(sw, float), 0)
    day = cosz > 0.01
    kt = np.where(day, sw / np.maximum(s0_horiz, 1e-6), 0)
    diffuse = np.where(day, sw * erbs_diffuse_fraction(kt), sw)
    direct_h = np.maximum(sw - diffuse, 0)
    i_star = np.where(day & ~shade, direct_h / np.maximum(cosz, 0.05), 0)
    gamma = np.degrees(np.arcsin(np.clip(cosz, 0, 1)))
    fp = 0.308 * np.cos(np.radians(gamma * (0.998 - gamma ** 2 / 50000)))
    lw_up = eps * SIGMA * (np.asarray(ts_c) + 273.15) ** 4 + (1 - eps) * lw_dn
    s = F_A * lw_dn + F_A * lw_up + (A_IR / EPS_P) * (F_A * diffuse + F_A * albedo * sw + fp * i_star)
    return (s / SIGMA) ** 0.25 - 273.15


def utci(ta_c, tmrt_c, wind10, rh) -> np.ndarray:
    from pythermalcomfort.models import utci as _utci
    shape = np.shape(ta_c)
    v = np.clip(np.broadcast_to(wind10, shape), 0.5, None)        # calm -> 0.5 m/s (UTCI lower limit)
    r = _utci(tdb=np.ravel(ta_c), tr=np.ravel(np.broadcast_to(tmrt_c, shape)), v=np.ravel(v),
              rh=np.ravel(np.broadcast_to(rh, shape)), limit_inputs=True, round_output=False)
    return np.asarray(r.utci, float).reshape(shape)


def category(u: float) -> str:
    if not np.isfinite(u):
        return "Outside UTCI validity range"
    return next(name for lo, name in UTCI_CLASSES if u >= lo)


def pet(ta_c: float, tmrt_c: float, wind10: float, rh: float, p_hpa: float = 1013.25) -> float:
    from pythermalcomfort.models import pet_steady
    v_person = max(wind10 * np.log(1.1 / 0.5 + 1) / np.log(10 / 0.5 + 1), 0.1)   # 10 m -> 1.1 m, z0 0.5 m
    r = pet_steady(tdb=ta_c, tr=tmrt_c, v=v_person, rh=rh, p_atm=p_hpa, **PET_PERSON)
    return float(np.asarray(r.pet).ravel()[0])


def cell_optics(fr: np.ndarray, prm) -> tuple[np.ndarray, np.ndarray]:
    """Fraction-weighted albedo and emissivity of each cell (calibrated class values)."""
    return np.tensordot(prm.alpha, fr, 1), np.tensordot(prm.eps, fr, 1)


def day_inputs(ctx) -> dict:
    """Per-hour forcing for every cell at the 24 local hours: sw, lw, td (K), u, p, cosz, s0h."""
    f = ctx.forcing
    lon, lat = float(np.mean(ctx.st.lon)), float(np.mean(ctx.st.lat))
    out = {k: [] for k in ("sw", "lw", "td", "u", "p")}
    cz, s0 = [], []
    for h in range(24):
        k = int(round(f.hour_index(h)))
        a = f.at(k)
        for v in ("sw", "lw", "u", "p"):
            out[v].append(a[v])
        out["td"].append(f.W @ f.pts["td"][k])
        t = f.t[k:k + 1]
        cz.append(float(cos_zenith(t, lat, lon)[0]))
        s0.append(float(SOLAR_CONSTANT * earth_sun_factor(t)[0] * max(cz[-1], 0)))
    res = {k: np.stack(v) for k, v in out.items()}
    res["cosz"], res["s0h"] = np.array(cz)[:, None], np.array(s0)[:, None]
    return res


def day_comfort(ctx, shade: bool = False) -> dict:
    """(24, n) Tmrt and UTCI (deg C) for the day, plus RH and wind used."""
    x = day_inputs(ctx)
    fr = ctx.surface.fr if getattr(ctx, "surface", None) is not None else ctx.st.fr
    alb, eps = cell_optics(fr, ctx.prm)
    ts = ctx.ts_c.reshape(24, -1)
    ta = ctx.ta_c.reshape(24, -1)
    t_mrt = tmrt(x["sw"], x["lw"], ts, alb[None], eps[None], x["cosz"], x["s0h"], shade)
    rh = rh_pct(ta, np.minimum(x["td"] - 273.15, ta))
    u = utci(ta, t_mrt, x["u"], rh)
    return {"tmrt": t_mrt, "utci": u, "rh": rh, "wind10": x["u"], "p_hpa": x["p"] / 100}


if __name__ == "__main__":
    # Erbs: overcast sky is all diffuse; clear sky ~16.5 % diffuse
    assert abs(erbs_diffuse_fraction(np.array(0.1)) - 0.991) < 1e-3
    assert abs(erbs_diffuse_fraction(np.array(0.85)) - 0.165) < 1e-9
    # night, surface = air = sky-equivalent: Tmrt close to surface temperature
    t_night = tmrt(0.0, SIGMA * 300.0 ** 4, 300 - 273.15, 0.2, 1.0, np.array(0.0), np.array(0.0))
    assert abs(t_night - (300 - 273.15)) < 1e-6, t_night
    # sun raises Tmrt well above air temperature; shade removes most of it
    sun = tmrt(850.0, 420.0, 48.0, 0.18, 0.95, np.array(0.9), np.array(1200.0))
    shade = tmrt(850.0, 420.0, 48.0, 0.18, 0.95, np.array(0.9), np.array(1200.0), shade=True)
    assert sun > shade + 10, (sun, shade)
    u = utci(np.array([38.0]), np.array([sun]), np.array([2.0]), np.array([35.0]))
    assert 38 < u[0] < 50 and category(u[0]).endswith("heat stress"), u
    assert np.isnan(utci(np.array([38.0]), np.array([150.0]), np.array([2.0]), np.array([35.0]))[0])   # Tmrt-Ta > 70
    print("comfort ok: Tmrt sun %.1f shade %.1f, UTCI %.1f (%s), PET %.1f" % (
        sun, shade, u[0], category(u[0]), pet(38.0, sun, 2.0, 35.0)))
