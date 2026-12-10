"""UrbanClime 2.0 modules: HVI, comfort, error map, uncertainty, datasets, assistant, action plan, optimizer maths,
forecast inputs, scenario management. Sample mode (synthetic) — these test the software, not real accuracy."""
import re

import numpy as np

from tests.test_api import API, _poly, decode, tagged


def test_every_v2_response_carries_provenance(client, date):
    for path, params in (("/provenance", {"date": date}), ("/hvi", {"date": date}), ("/comfort", {"date": date}),
                         ("/uncertainty", {"date": date}), ("/validation/errormap", {}), ("/datasets", {}),
                         ("/actionplan", {}), ("/forecast", {}), ("/loggers", {})):
        body = tagged(client.get(API + path, params=params))
        p = body["provenance"]
        assert p["synthetic"] and p["data_mode"] == "sample" and p["grid_m"] == 100, path
        assert p["model"]["version"] and "native" in p["resolution_note"].lower(), path


def test_hvi_relative_index_and_weights(client, date, grid):
    b = tagged(client.get(f"{API}/hvi", params={"date": date}))
    assert abs(sum(b["weights"].values()) - 1) < 1e-6 and "not a probability" in b["note"]
    h, cat = decode(b["maps"]["hvi"]), decode(b["maps"]["category"])
    assert h.shape == tuple(grid["shape"]) and np.nanmin(h) >= 0 and np.nanmax(h) <= 1
    assert set(np.unique(cat[np.isfinite(cat)])) <= {0, 1, 2, 3, 4}
    assert np.array_equal(np.isfinite(h), np.isfinite(cat))                   # no HVI where nobody lives
    z = b["zones"]
    assert z == sorted(z, key=lambda r: -r["hvi"]) and all(0 <= r["confidence_top20"] <= 1 for r in z)
    assert 0 < b["sensitivity"]["spearman_median"] <= 1
    # hazard-only weights: HVI is exactly the hazard component
    hz = tagged(client.get(f"{API}/hvi", params={"date": date, "hazard": 1, "exposure": 0, "sensitivity": 0,
                                                 "adaptive": 0}))
    assert np.allclose(decode(hz["maps"]["hvi"]), decode(hz["maps"]["component_hazard"]), atol=2e-3, equal_nan=True)
    bad = client.get(f"{API}/hvi", params={"date": date, "hazard": 0, "exposure": 0, "sensitivity": 0, "adaptive": 0})
    assert bad.status_code == 400


def test_comfort_maps_classes_and_point(client, date, grid):
    b = tagged(client.get(f"{API}/comfort", params={"date": date, "hour": 14}))
    u = decode(b["maps"]["utci"])
    assert u.shape == tuple(grid["shape"]) and np.isfinite(u).mean() > 0.9
    assert sum(c["population"] for c in b["classes"]) <= sum(c["population"] for c in b["classes_daily_max"]) + 1
    shade = tagged(client.get(f"{API}/comfort", params={"date": date, "hour": 14, "shade": True}))
    assert np.nanmean(decode(shade["maps"]["tmrt"])) < np.nanmean(decode(b["maps"]["tmrt"]))   # shade removes beam
    lo, la = np.mean(grid["bounds_wgs84"][0::2]), np.mean(grid["bounds_wgs84"][1::2])
    p = tagged(client.get(f"{API}/comfort/point", params={"date": date, "lon": lo, "lat": la}))
    assert p["shade"]["tmrt_c"] < p["sun"]["tmrt_c"] and p["sun"]["pet_c"] > 0
    assert client.get(f"{API}/comfort/point", params={"date": date, "lon": 0, "lat": 0}).status_code == 400


def test_errormap_measures_the_served_product(client):
    b = tagged(client.get(f"{API}/validation/errormap"))
    assert b["available"] and "SYNTHETIC" in b["notice"]
    served = b["ablation"][-1]
    evaluated = next(a for a in b["ablation"] if "as evaluated" in a["stage"])
    assert abs(served["rmse"] - evaluated["rmse"]) < 0.1        # serving = what calibration/ML were scored on
    assert b["baselines"]["model"] < b["baselines"]["uniform"]
    assert set(b["split"]["train"]).isdisjoint(b["split"]["holdout"])
    assert sum(b["histogram"]["counts"]) > 0.98 * b["n_pixels"]


def test_uncertainty_separates_model_error_from_data_quality(client, date):
    b = tagged(client.get(f"{API}/uncertainty", params={"date": date}))
    dq = decode(b["maps"]["data_quality"])
    assert np.nanmin(dq) >= 0 and np.nanmax(dq) <= 100
    assert set(b["data_quality"]["definitions"]) == {"thermal", "optical"} and "population" in b["data_quality"]["not_scored"]
    assert b["ts_day"]["by_class_rmse"] and "Not validated" in b["ts_night"]["note"]
    assert 0 <= b["extrapolation"]["share"] <= 1


def test_datasets_integrity_and_safe_download(client, date):
    b = tagged(client.get(f"{API}/datasets", params={"verify_hashes": True}))
    assert all(f["integrity"] in ("ok", "unrecorded") for f in b["files"]), [f for f in b["files"] if f["integrity"] == "mismatch"]
    from core.config import config_for
    from core.io import verify
    from core.paths import runs_dir
    assert verify(runs_dir(config_for("sample")) / date / "ts.tif") == "ok"         # written with a sha256
    r = client.get(f"{API}/datasets/download", params={"layer": f"run/{date}/ta"})
    assert r.status_code == 200 and r.content[:2] in (b"II", b"MM")                  # a TIFF
    for bad in ("../../etc/passwd", "static/../../x", "run/2025-01-01/ts;rm"):
        assert client.get(f"{API}/datasets/download", params={"layer": bad}).status_code == 400


def test_assistant_rule_based_is_grounded(client, date, monkeypatch):
    monkeypatch.setenv("URBANCLIME_ASSISTANT", "rules")      # never call the API from tests, even if signed in
    b = tagged(client.post(f"{API}/assistant", json={"question": "Which zones are the hottest?", "date": date}))
    assert b["engine"] == "rules" and b["citations"] == [b["run_id"]] and not b["unverified_citations"]
    hs = tagged(client.get(f"{API}/hotspots", params={"date": date, "hour": 14, "n": 10}))["items"]
    facts_numbers = {f"{z[k]}" for z in hs for k in ("mean_ts", "mean_ta")}
    quoted = set(re.findall(r"T[sa] (\d+\.\d+) °C", b["answer"]))
    assert quoted and quoted <= facts_numbers                                       # no invented numbers
    help_ = tagged(client.post(f"{API}/assistant", json={"question": "tell me a joke"}))["answer"]
    assert "I can answer" in help_
    assert client.post(f"{API}/assistant", json={"question": ""}).status_code == 400


def test_actionplan_has_fourteen_grounded_sections_for_city_or_zone(client):
    b = tagged(client.get(f"{API}/actionplan"))
    assert [s["id"] for s in b["sections"]][:1] == ["summary"] and len({s["id"] for s in b["sections"]}) == 14
    assert [s["title"].split(".")[0] for s in b["sections"]] == [str(i) for i in range(1, 15)]
    text = " ".join(s["text"] for s in b["sections"])
    assert "not a probability" in text.lower() and "not official government orders" in text
    z = b["zones"][0]
    a = tagged(client.get(f"{API}/actionplan", params={"zone_id": z["zone_id"]}))
    assert a["title"].endswith(z["name"]) and "This report focuses on " + z["name"] in a["sections"][0]["text"]
    lc = next(s for s in a["sections"] if s["id"] == "landcover")
    assert abs(sum(float(r[1].rstrip(" %")) for r in lc["table"]["rows"]) - 100) <= 3     # shares, rounded
    assert client.get(f"{API}/actionplan", params={"zone_id": "nope"}).status_code == 404


def test_forecast_refuses_synthetic_and_optimizer_needs_tables(client, date):
    assert client.post(f"{API}/jobs/forecast").status_code == 400                     # no silent fallback
    f = tagged(client.get(f"{API}/forecast"))
    assert f["available"] is False and "NOT an official" in f["disclaimer"]
    r = client.post(f"{API}/optimizer", json={"date": date, "hour": 3, "budget": 1e6})
    assert r.status_code == 409 and r.json()["code"] == "needs_precompute"


def test_optimizer_adjoint_scoring_is_exact():
    """Σ (K ⊛ ΔA) · w == Σ ΔA · (Kᵀ ⊛ w): zone scores from one adjoint convolution equal the forward model."""
    from analysis.optimize import _adjoint, solve
    from model import airtemp
    rng = np.random.default_rng(1)
    k = airtemp.kernel(2.0, -1.0, False, 300.0, 100.0)
    da, w = rng.normal(size=(40, 50)), rng.random((40, 50))
    fwd = float((airtemp.smooth(da, k, pad_mode="zero") * w).sum())
    adj = float((da * _adjoint(w, k)).sum())
    assert abs(fwd - adj) < 1e-8 * max(1.0, abs(fwd))
    val, cost = np.array([[5.0, 4.0], [3.0, 6.0], [2.0, 1.0]]), np.array([[4.0, 2.0], [3.0, 5.0], [1.0, 1.0]])
    x = solve(val, np.ones_like(val, bool), [(cost, -np.inf, 7.0)])
    assert (val * x).sum() == 10 and x.sum(1).max() <= 1


def test_forecast_table_from_open_meteo_payload():
    from analysis.forecast import forecast_table
    n = 24 * 4

    def fake(url):
        assert "past_days=3" in url and "forecast_days=2" in url
        pts = len(re.search(r"latitude=([^&]+)", url).group(1).split("%2C"))
        h = {"time": [f"2026-05-{1 + i // 24:02d}T{i % 24:02d}:00" for i in range(n)],
             "temperature_2m": [35.0] * n, "dew_point_2m": [15.0] * n, "wind_speed_10m": [3.0] * n,
             "wind_direction_10m": [270.0] * n, "surface_pressure": [1000.0] * n, "shortwave_radiation": [500.0] * n,
             "soil_temperature_54cm": [30.0] * n, "cloud_cover": [0.0] * n}
        return [{"hourly": h, "elevation": 53.0}] * pts
    df, meta = forecast_table([85.05, 25.55, 85.15, 25.65], 1, 3, fake)
    assert {"t2m_k", "d2m_k", "u10", "v10", "sp_pa", "sw_wm2", "lw_wm2", "tsoil3_k"} <= set(df.columns)
    assert np.allclose(df["u10"], 3.0, atol=1e-9)                                     # westerly wind blows to +x
    assert 300 < df["lw_wm2"].mean() < 480 and meta["lattice_points"] == 9                # 0.1° lattice covering the bbox


def test_scenario_rename_compare_export(client, grid, date):
    ids = []
    for t in ("trees", "cool_roof"):
        r = tagged(client.post(f"{API}/whatif", json={"date": date, "type": t, "intensity": 0.4, "polygon": _poly(grid),
                                                       "save": True, "name": t}))
        assert r["cost"]["available"] and "placeholder" in r["cost"]["source"].lower()
        ids.append(r["scenario_id"])
    assert tagged(client.patch(f"{API}/scenarios/{ids[0]}", json={"name": "Shade street"}))["name"] == "Shade street"
    assert client.patch(f"{API}/scenarios/nope", json={"name": "x"}).status_code == 404
    cmp_ = tagged(client.get(f"{API}/scenario-comparison", params={"ids": ",".join(ids)}))["items"]
    assert [c["type"] for c in cmp_] == ["trees", "cool_roof"] and cmp_[0]["name"] == "Shade street"
    assert cmp_[0]["water"]["added_et_litres_per_day"] > cmp_[1]["water"]["added_et_litres_per_day"]   # trees transpire
    ex = client.get(f"{API}/scenarios/{ids[1]}/export")
    assert ex.status_code == 200 and ex.json()["request"]["type"] == "cool_roof" and "attachment" in ex.headers["content-disposition"]
    for sid in ids:
        client.delete(f"{API}/scenarios/{sid}")


def test_ml_has_no_day_identifying_features():
    from ml.features import FEATURES
    assert not {"hour", "mean_wind", "mean_rh"} & set(FEATURES)


def test_weather_scenario_job_then_endpoint(client, date):
    from app import routes_v2 as R
    from app import state as S
    d, cached = date, R._weather_path(S.cfg(), date, 2.0)
    cached.unlink(missing_ok=True)                                                        # start from scratch
    assert client.get(f"{API}/weather-scenario?date={d}&dta=2").status_code == 409      # not computed yet
    import time
    r = client.post(f"{API}/jobs/weather", json={"date": d, "dta": 2})
    assert r.status_code == 202
    for _ in range(600):
        j = client.get(f"{API}/jobs/weather").json()
        if j["status"] != "running":
            break
        time.sleep(0.5)
    assert j["status"] == "done", j
    w = client.get(f"{API}/weather-scenario?date={d}&dta=2").json()
    assert w["dta"] == 2.0 and w["data_source"] == "synthetic" and len(w["assumptions"]) >= 3
    assert w["scenario"]["max_ta_c"] > w["base"]["max_ta_c"]                              # a warmer day is warmer
    total = client.get(f"{API}/comfort", params={"date": d}).json()["classes"]
    total = sum(c["population"] for c in total)
    for k in ("base", "scenario"):                          # classes are disjoint: nobody is counted twice
        assert sum(v["population"] for v in w[k]["categories"].values()) <= total + 4, (k, w[k]["categories"])
    ext = lambda k: w[k]["categories"]["Extreme heat stress"]["population"]
    assert ext("scenario") >= ext("base")                                                # more people in extreme stress
    assert client.post(f"{API}/jobs/weather", json={"date": d, "dta": 2}).json()["status"] == "done"   # cached
    assert client.get(f"{API}/weather-scenario?date={d}&dta=9").status_code == 422
