import numpy as np
import pytest
from sklearn.model_selection import GroupKFold

from core.config import config_for
from core.grid import Grid
from ml.features import spatial_blocks
from ml.train import nested_cv
from validation import airport, loggers
from validation.metrics import metrics, rank_correlation


def test_metrics_identical_and_hand_computed():
    m = metrics([1.0, 2.0, 3.0], [1.0, 2.0, 3.0])
    assert m["rmse"] == 0 and m["mae"] == 0 and m["bias"] == 0 and m["r2"] == 1 and m["n"] == 3
    m = metrics([2.0, 2.0, 4.0], [1.0, 2.0, 3.0])            # errors 1, 0, 1
    assert m["rmse"] == pytest.approx(np.sqrt(2 / 3))
    assert m["mae"] == pytest.approx(2 / 3) and m["bias"] == pytest.approx(2 / 3)
    assert m["r2"] == pytest.approx(1 - 2 / 2)
    assert metrics([np.nan, 1.0], [1.0, np.nan])["n"] == 0
    assert rank_correlation([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)


def test_spatial_folds_never_share_a_block():
    cells = np.arange(120 * 160)
    groups = spatial_blocks(cells, 160)
    assert len(np.unique(groups)) == 6 * 8
    for tr, te in GroupKFold(5).split(cells, cells, groups):
        assert not set(groups[tr]) & set(groups[te])


def test_nested_cv_learns_a_real_residual_and_reports_physics_baseline():
    rng = np.random.default_rng(0)
    n = 3000
    X = rng.random((n, 13))
    X[:, 8] = rng.integers(0, 6, n)                           # categorical land cover
    y = 3 * (X[:, 5] < 0.2) - 1.0 * X[:, 2] + rng.normal(0, 0.3, n)
    groups = rng.integers(0, 30, n)
    cv = nested_cv(X, y, groups, outer_k=3)
    assert cv["physics_ml"]["rmse"] < 0.6 * cv["physics"]["rmse"]


LOGGER_CSV = """# height_m=2.0
# shield=passive radiation shield
logger_id,lat,lon,timestamp,temp_c
L1,25.61,85.14,2025-05-20T14:00:00+05:30,41.2
L1,25.61,85.14,2025-05-20 15:00,40.8
L1,25.61,85.14,not-a-date,40.0
L2,25.59,85.16,2025-05-20T14:00:00Z,99
L2,25.59,85.16,2025-05-20T15:00:00Z,abc
L2,25.59,85.16,2025-05-20T15:00:00Z
L2,25.59,85.16,2025-05-20T16:00:00Z,38.5
"""


def test_logger_csv_line_numbers_and_metadata():
    p = loggers.parse(LOGGER_CSV)
    assert p.meta == {"height_m": "2.0", "shield": "passive radiation shield"}
    assert len(p.rows) == 3
    assert [r["line"] for r in p.rejected] == [6, 7, 8, 9]
    assert "timestamp" in p.rejected[0]["error"] and "-10..60" in p.rejected[1]["error"]
    # naive timestamps are IST: 15:00 IST = 09:30 UTC
    assert str(p.rows.time_utc.iloc[1]) == "2025-05-20 09:30:00+00:00"


def test_logger_csv_bad_header_and_all_bad():
    with pytest.raises(loggers.CSVError) as e:
        loggers.parse("id,when,temp\n1,2,3\n")
    assert e.value.line == 1
    with pytest.raises(loggers.CSVError) as e:
        loggers.parse("logger_id,lat,lon,timestamp,temp_c\nL1,x,85,2025-05-20T10:00:00,30\n")
    assert e.value.line == 2
    with pytest.raises(loggers.CSVError):
        loggers.read_upload(b"x" * (5 * 1024 * 1024 + 1))
    p = loggers.parse("timestamp,temp_c\n2025-05-20T10:00:00,30\n", defaults={"logger_id": "F1", "lat": 25.6, "lon": 85.1})
    assert p.rows.logger_id.iloc[0] == "F1"


def test_logger_outside_area_rejected():
    p = loggers.parse("logger_id,lat,lon,timestamp,temp_c\nL1,25.6,85.1,2025-05-20T10:00:00,30\n"
                      "L2,28.6,77.2,2025-05-20T10:00:00,30\n", bounds=(85.0, 25.5, 85.3, 25.7))
    assert len(p.rows) == 1 and p.rejected[0]["line"] == 3


def test_logger_compare_composite_and_date_matched():
    g = Grid.from_center([85.14, 25.6], (20, 20))
    ta = np.full((24, 20, 20), 30.0)
    ta[14] = 40.0
    p = loggers.parse("logger_id,lat,lon,timestamp,temp_c\nL1,25.6,85.14,2025-05-20T14:00:00,41.0\n"
                      "L1,25.6,85.14,2025-05-20T15:00:00,31.0\n")
    res = loggers.compare(p, g, {"2025-05-20": ta}, "2025-05-20")
    it = res["items"][0]
    assert it["mode"].startswith("date-matched") and it["metrics"]["bias"] == pytest.approx(-1.0)
    res2 = loggers.compare(p, g, {"2025-06-01": ta}, "2025-06-01")
    assert res2["items"][0]["mode"].startswith("composite")


def test_airport_never_used_in_sample_mode():
    out = airport.compare(config_for("sample"), Grid.from_center([85.14, 25.6], (5, 5)), {})
    assert out["available"] is False and "synthetic" in out["note"]
