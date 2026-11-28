"""TRD §10 physics sanity tests and solver unit tests."""
import numpy as np

from model import airtemp, seb
from model.params import BARE, PAVED, ROOF, TREE, WATER
from model.solar import cos_zenith
from model.surface import build_columns
from tests.conftest import HOT_DAY, pure_surface

H = np.arange(0, 24, 0.25)


def _run(prm, f, surf, hours=H, diag=False):
    cols = build_columns(surf, prm)
    return seb.integrate(cols, f, [f.hour_index(h) for h in hours], diagnostics=diag), cols


def test_energy_balance_closes_every_step(prm, make_forcing):
    res, _ = _run(prm, make_forcing(6), pure_surface(), [12.0], diag=True)
    assert res["residual"].max() < 1.0, f"max |Rn - H - LE - G| = {res['residual'].max():.3f} W/m2"
    fl = res["fluxes"]
    assert np.all(fl["rn"][0] > 300)                       # midday: plenty of net radiation for every class


def test_water_cooler_than_asphalt_at_midday(prm, make_forcing):
    res, _ = _run(prm, make_forcing(2), pure_surface([PAVED, WATER]), [12.0, 13.0])
    ts = res["ts"] - 273.15
    assert np.all(ts[:, 1] < ts[:, 0] - 5)


def test_higher_albedo_lowers_daytime_ts(prm, make_forcing):
    lo, hi = prm.copy(), prm.copy()
    hi.alpha[PAVED] = lo.alpha[PAVED] + 0.2
    f = make_forcing(1)
    a, _ = _run(lo, f, pure_surface([PAVED]), [10.0, 13.0, 15.0])
    b, _ = _run(hi, f, pure_surface([PAVED]), [10.0, 13.0, 15.0])
    assert np.all(b["ts"] < a["ts"] - 1.0)


def test_diurnal_cycle_peaks_early_afternoon_and_bottoms_out_at_dawn(prm, make_forcing):
    res, _ = _run(prm, make_forcing(6), pure_surface())
    peak = H[res["ts"].argmax(0)]
    low = H[res["ts"].argmin(0)]
    assert np.all((peak >= 12) & (peak <= 15)), peak
    # The surface keeps cooling until net radiation turns positive shortly after sunrise (~05:05 IST in May).
    sunrise = H[np.argmax(cos_zenith(np.datetime64("2025-05-19T18:30:00") + (H * 3600).astype("timedelta64[s]"),
                                     25.6, 85.14) > 0)]
    assert np.all((low >= 3) & (low <= 6) & (low <= sunrise + 0.75)), (low, sunrise)


def test_doubling_wind_cools_a_dry_cell(prm, make_forcing):
    f1 = make_forcing(1)
    f2 = make_forcing(1)
    f2.pts["u"] = f2.pts["u"] * 2
    a, _ = _run(prm, f1, pure_surface([BARE]), [10.0, 13.0, 15.0])
    b, _ = _run(prm, f2, pure_surface([BARE]), [10.0, 13.0, 15.0])
    assert np.all(b["ts"] <= a["ts"]) and np.all(a["ts"] - b["ts"] > 0.5)


def test_resistance_reduces_to_trd_neutral_formula_and_responds_to_stability():
    u, z0 = np.array([3.0]), np.array([0.05])
    t = np.array([300.0])
    neutral = seb.aero_resistance(u, z0, z0, t, t)
    assert np.allclose(neutral, seb.neutral_resistance(u, z0), rtol=1e-9)
    unstable = seb.aero_resistance(u, z0, z0, t + 10, t)
    stable = seb.aero_resistance(u, z0, z0, t - 5, t)
    assert unstable < neutral < stable
    assert np.all(np.isfinite(seb.aero_resistance(np.array([0.0]), np.array([2.0]), np.array([2e-3]), t + 25, t)))


def test_free_convection_gustiness_matters_in_calm_air_only(monkeypatch):
    """Beljaars (1995): a hot surface in calm air still sheds heat; strong wind barely notices the term."""
    z0, t = np.array([0.5]), np.array([300.0])
    def ra(u, beta):
        monkeypatch.setattr(seb, "GUST_BETA", beta)
        return float(seb.aero_resistance(np.array([u]), z0, z0 * np.exp(-7), t + 20, t)[0])
    assert ra(0.5, 1.2) < 0.6 * ra(0.5, 0.0)          # calm: much more efficient exchange
    assert ra(8.0, 1.2) > 0.8 * ra(8.0, 0.0)          # windy: small effect
    assert ra(0.5, 1.2) / ra(5.0, 1.2) < ra(0.5, 0.0) / ra(5.0, 0.0)   # weaker wind dependence
    monkeypatch.setattr(seb, "GUST_BETA", 1.2)
    stable = seb.aero_resistance(np.array([0.5]), z0, z0, t - 5, t)   # no gust at night (no upward heat flux)
    monkeypatch.setattr(seb, "GUST_BETA", 0.0)
    assert np.allclose(stable, seb.aero_resistance(np.array([0.5]), z0, z0, t - 5, t))


def test_force_restore_coefficient_is_dimensionally_consistent():
    # C_T = 2 sqrt(pi) / (I sqrt(tau)) is 1 / (effective heat capacity, J m-2 K-1). For I = 2000 TIU that is
    # ~1.66e5 J m-2 K-1 (about 8 cm of concrete), so a 100 W m-2 imbalance heats ~2.2 K per hour.
    ct = 2 * np.sqrt(np.pi) / (2000 * np.sqrt(seb.TAU))
    assert abs(1 / ct - 2000 * np.sqrt(seb.TAU) / (2 * np.sqrt(np.pi))) < 1e-6
    assert 1.5 < ct * 100 * 3600 < 3.0


def test_air_temperature_range_narrower_than_surface(prm, make_forcing):
    res, cols = _run(prm, make_forcing(6), pure_surface(), list(range(24)))
    f = make_forcing(6)
    ta_ref = np.stack([f.at(int(round(f.hour_index(h))))["ta"] for h in range(24)])
    from model.surface import coupling
    excess = seb.cell_sum(cols, coupling(cols)[None] * (res["ts"] - ta_ref[:, cols.cell]), 6)
    ta = ta_ref + excess
    assert (ta.max() - ta.min()) < (res["ts"].max() - res["ts"].min())


def test_hot_cell_warms_its_downwind_neighbours():
    field = np.zeros((31, 31))
    field[15, 15] = 10.0
    out = airtemp.smooth(field, airtemp.kernel(u=3.0, v=0.0, stable=False, sigma0=200), pad_mode="zero")
    assert out[15, 18] > out[15, 12] * 5          # wind from the west -> warming to the east
    k = airtemp.kernel(0.0, 2.0, False, 200)       # wind towards the north
    out2 = airtemp.smooth(field, k, pad_mode="zero")
    assert out2[12, 15] > out2[18, 15] * 5
    assert abs(out.sum() - 10.0) < 1e-6          # mixing conserves the excess


def test_mixing_uses_emissivity_weighted_radiometric_mean(prm, make_forcing):
    surf = pure_surface([ROOF])
    surf.fr = np.array([[0.5], [0], [0.5], [0], [0], [0]])
    cols = build_columns(surf, prm)
    tile = np.array([[320.0, 300.0]])
    cell = seb.mix_cells(cols, tile, 1)[0, 0]
    w = cols.frac * cols.eps
    assert abs(cell - ((w * tile[0] ** 4).sum() / w.sum()) ** 0.25) < 1e-9
    assert 300 < cell < 320 and cell > 310            # T^4 weighting leans towards the hotter tile


def test_tree_tile_is_cooler_than_paved_by_day(prm, make_forcing):
    res, _ = _run(prm, make_forcing(2), pure_surface([PAVED, TREE]), [10.33, 13.0])
    assert np.all(res["ts"][:, 1] < res["ts"][:, 0] - 4)
    assert HOT_DAY["tmax"] > 40
