"""What-if exactness, intervention behaviour, calibration recovery, zones and risk."""
import numpy as np
import pytest

from model import airtemp, seb
from model import forcing as F
from model.calibrate import SceneSet, fit, predict, stack_forcings
from model.params import LOWVEG, PAVED, WATER, defaults
from model.run import Static
from model.service import DayContext
from model.surface import build_columns, coupling
from model.whatif import WhatIfError, apply_edit, coverage, run
from model.zones import block_zones, rank, zone_table
from pipeline import sample as S
from tests.conftest import HOT_DAY


@pytest.fixture(scope="module")
def world(small_grid, forcing_csv):
    city = S.make_city(small_grid, 7)
    lon, lat = small_grid.lonlat
    flat = lambda a: a.reshape(a.shape[0], -1) if a.ndim == 3 else a.ravel()  # noqa: E731
    st = Static(small_grid, flat(city["fractions"]).astype(float), flat(city["height"]), flat(city["ndvi"]),
                flat(city["ndwi"]), flat(city["albedo"]), flat(city["dem"]), flat(city["pop"]), flat(city["vuln"]),
                lon.ravel(), lat.ravel(), {})
    f = F.load(forcing_csv, HOT_DAY["date"], st.lon, st.lat, st.dem)
    return st, f


def _full(st, f, prm, surf):
    cols = build_columns(surf, prm)
    tile = seb.integrate(cols, f, [f.hour_index(h) for h in range(24)])["ts"]
    ts = seb.mix_cells(cols, tile, st.n)
    ta_ref = np.stack([f.at(int(round(f.hour_index(h))))["ta"] for h in range(24)])
    exc = prm.ta_gamma * seb.cell_sum(cols, coupling(cols)[None] * (tile - ta_ref[:, cols.cell]), st.n)
    return ts, exc


def _ctx(st, f, prm, ts_c, winds):
    return DayContext({}, HOT_DAY["date"], st, prm, f, ts_c, ts_c, ts_c, winds, None, 10 + 1 / 3, {})


def _poly(grid, r0, c0, r1, c1):
    ring = grid.cell_polygon_lonlat(r0, c0, r1, c1)
    return {"type": "Polygon", "coordinates": [ring]}


def test_partial_rerun_equals_full_rerun(world):
    st, f = world
    prm = defaults()
    base_ts, base_exc = _full(st, f, prm, st.surface())
    ny, nx = st.grid.shape
    winds = [(3.0, 0.5, h < 6 or h > 18) for h in range(24)]
    ctx = _ctx(st, f, prm, (base_ts - 273.15).reshape(24, ny, nx), winds)
    poly = _poly(st.grid, 12, 15, 17, 21)
    res = run(ctx, {"date": HOT_DAY["date"], "type": "trees", "intensity": 0.6, "polygon": poly})
    # full-grid re-run with the same edit
    cov = coverage(st.grid, poly, 25)
    full_surf = st.surface()
    edited, _ = apply_edit(st.surface(cov.cells), cov.w, "trees", 0.6, prm)
    for name in ("fr", "ndvi", "ndwi", "ndmi", "paved_sw", "roof_alpha", "roof_eps", "lowveg_ef"):
        arr = getattr(full_surf, name)
        if arr.ndim == 2:
            arr[:, cov.cells] = getattr(edited, name)
        else:
            arr[cov.cells] = getattr(edited, name)
    new_ts, new_exc = _full(st, f, prm, full_surf)
    d_ts_full = (new_ts - base_ts).reshape(24, ny, nx)
    d_ta_full = airtemp.delta_air((new_exc - base_exc).reshape(24, ny, nx), winds, prm.ta_sigma0)
    w = res["window"]
    sl = (slice(None), slice(w["row0"], w["row0"] + w["nrows"]), slice(w["col0"], w["col0"] + w["ncols"]))
    assert np.allclose(res["delta_ts"], d_ts_full[sl], atol=1e-6)
    assert np.allclose(res["delta_ta"], d_ta_full[sl], atol=1e-6)
    outside = np.ones((ny, nx), bool)
    outside[sl[1], sl[2]] = False
    assert np.abs(d_ts_full[:, outside]).max() < 1e-9          # Ts changes only inside the edited cells


@pytest.mark.parametrize("kind", ["trees", "park", "water", "cool_roof"])
def test_every_intervention_cools_at_the_hottest_hour(world, kind):
    st, f = world
    prm = defaults()
    base_ts, _ = _full(st, f, prm, st.surface())
    ctx = _ctx(st, f, prm, (base_ts - 273.15).reshape(24, *st.grid.shape), [(3.0, 0.0, False)] * 24)
    res = run(ctx, {"date": HOT_DAY["date"], "type": kind, "intensity": 0.5, "polygon": _poly(st.grid, 10, 10, 16, 18)})
    assert res["mean_delta_c"]["ts"] < -0.2 and res["mean_delta_c"]["ta"] < 0
    assert res["peak_delta_c"]["ts"] <= res["mean_delta_c"]["ts"]
    lo, hi = res["range_c"]["ts"]
    assert lo <= hi and res["assumptions"] and res["literature_range"]


def test_stronger_intensity_cools_more(world):
    st, f = world
    prm = defaults()
    base_ts, _ = _full(st, f, prm, st.surface())
    ctx = _ctx(st, f, prm, (base_ts - 273.15).reshape(24, *st.grid.shape), [(3.0, 0.0, False)] * 24)
    poly = _poly(st.grid, 10, 10, 16, 18)
    weak = run(ctx, {"date": "d", "type": "trees", "intensity": 0.2, "polygon": poly})["mean_delta_c"]["ts"]
    strong = run(ctx, {"date": "d", "type": "trees", "intensity": 0.8, "polygon": poly})["mean_delta_c"]["ts"]
    assert strong < weak < 0


def test_edits_keep_fractions_summing_to_one(world):
    st, _ = world
    surf = st.surface(np.arange(50))
    for kind in ("trees", "park", "water", "cool_roof"):
        s, _ = apply_edit(surf, np.full(50, 0.7), kind, 0.9, defaults())
        assert np.allclose(s.fr.sum(0), 1) and s.fr.min() >= -1e-12


def test_polygon_validation(world):
    st, _ = world
    g = st.grid
    with pytest.raises(WhatIfError) as e:
        coverage(g, {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}, 25)
    assert e.value.status == 400
    big = _poly(g, 0, 0, g.ny, g.nx)
    with pytest.raises(WhatIfError) as e:
        coverage(g, big, 1.0)
    assert e.value.status == 413
    far = {"type": "Polygon", "coordinates": [[[86.5, 25.0], [86.51, 25.0], [86.51, 25.01], [86.5, 25.01], [86.5, 25.0]]]}
    with pytest.raises(WhatIfError) as e:
        coverage(g, far, 25)
    assert e.value.status == 400
    with pytest.raises(WhatIfError):
        apply_edit(st.surface(np.arange(3)), np.ones(3), "lava", 0.5, defaults())


def test_calibration_recovers_known_parameters(forcing_csv):
    """Integration test (TRD §10): calibration reproduces known parameters from synthetic truth. Cells are
    paved/low-vegetation mixes so both parameters are identifiable from one overpass."""
    from model.surface import NDVI_REF, NDWI_REF, Surface
    rng = np.random.default_rng(0)
    n = 300
    fr = np.zeros((6, n))
    fr[PAVED] = rng.uniform(0.2, 0.8, n)
    fr[LOWVEG] = 1 - fr[PAVED]
    surf = Surface(fr, np.full(n, 6.0), NDVI_REF @ fr, NDWI_REF @ fr)
    f = F.load(forcing_csv, HOT_DAY["date"], np.full(n, 85.14), np.full(n, 25.6), np.full(n, 52.0))
    truth = defaults()
    truth.alpha[PAVED], truth.ef0[LOWVEG] = 0.20, 0.25
    ss = SceneSet(["d"], np.zeros(n, int), np.arange(n), np.zeros(n), surf, stack_forcings([f]),
                  np.array([f.hour_index(10 + 1 / 3)]), np.argmax(fr, 0), np.array([3.0]), np.array([30.0]))
    ss.lst = predict(ss, truth)[0]
    space = [("alpha", PAVED, 0.13, 0.06, 0.30), ("ef0", LOWVEG, 0.40, 0.05, 0.80)]
    fitted, info = fit(ss, max_iter=20, space=space)
    assert abs(fitted.alpha[PAVED] - 0.20) < 0.015
    assert abs(fitted.ef0[LOWVEG] - 0.25) < 0.03
    assert info["loss_curve"][-1] < 0.1 * info["loss_curve"][0]


def test_zone_ranking_and_risk(small_grid):
    z = block_zones(small_grid, 10)
    n = small_grid.size
    rng = np.random.default_rng(1)
    ts = 30 + 10 * rng.random(n)
    pop = rng.random(n) * 100
    land = np.ones(n)
    rows_r = small_grid.ny
    land.reshape(rows_r, -1)[:10, :10] = 0.1                 # zone R00C00 is mostly river
    rows = zone_table(z, ts, ts - 5, pop, pop * 0.1, land)
    ids = {r["zone_id"] for r in rows}
    assert "R00C00" not in ids and len(rows) == z.n - 1
    assert all(0 <= r["risk"] <= 100 for r in rows)
    assert max(r["risk"] for r in rows) > 0
    by_t = rank(rows, "temperature", 5)
    assert [r["rank"] for r in by_t] == [1, 2, 3, 4, 5]
    assert all(a["mean_ts"] >= b["mean_ts"] for a, b in zip(by_t, by_t[1:]))
    by_r = rank(rows, "risk", None)
    assert all(a["risk"] >= b["risk"] for a, b in zip(by_r, by_r[1:]))
    flat = zone_table(z, np.full(n, 35.0), np.full(n, 33.0), pop, pop * 0, land)   # all zones equal: no NaN
    assert all(r["risk"] == 0 for r in flat)
    assert WATER == 5


def test_cool_roofs_never_warm_the_surface(world):
    """Regression: intervention deltas come from physics, so a reflective coating cannot warm the edited cells."""
    st, f = world
    prm = defaults()
    base_ts, _ = _full(st, f, prm, st.surface())
    ctx = _ctx(st, f, prm, (base_ts - 273.15).reshape(24, *st.grid.shape), [(3.0, 0.0, False)] * 24)
    res = run(ctx, {"date": HOT_DAY["date"], "type": "cool_roof", "intensity": 0.8, "polygon": _poly(st.grid, 18, 0, 30, 40)})
    assert res["delta_ts"].max() <= 1e-9


def test_observed_water_extent_replaces_mapped_water():
    """Pre-monsoon: mapped river water that has receded becomes bare sand; new water takes bare/low veg first."""
    from model.params import BARE
    from model.surface import apply_water
    fr = np.array([[0.0, 0.1], [0.0, 0.2], [0.0, 0.1], [0.1, 0.3], [0.1, 0.3], [0.8, 0.0]])
    out = apply_water(fr, np.array([0.3, 0.2]))
    assert np.allclose(out.sum(0), 1)
    assert out[WATER, 0] == pytest.approx(0.3) and out[BARE, 0] == pytest.approx(0.6)     # 0.5 receded -> sand
    assert out[WATER, 1] == pytest.approx(0.2) and out[BARE, 1] == pytest.approx(0.1)     # new water from bare first
    assert np.allclose(apply_water(fr, np.array([np.nan, np.nan])), fr)                   # NaN keeps the map
