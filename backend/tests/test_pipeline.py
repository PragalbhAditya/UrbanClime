import numpy as np
import pandas as pd

from core.grid import Grid
from model.params import WATER
from pipeline import airport, gee
from pipeline import sample as S


def _grid():
    return Grid.from_center([85.14, 25.6], (120, 160))


def test_sample_city_is_deterministic_and_consistent():
    a, b = S.make_city(_grid(), 42), S.make_city(_grid(), 42)
    assert np.array_equal(a["fractions"], b["fractions"])
    fr = a["fractions"]
    assert np.allclose(fr.sum(0), 1, atol=1e-5) and fr.min() >= 0
    # river along the north edge, a dense built core south of it, ~1.8 M people
    assert fr[WATER][:25].mean() > 0.3 and fr[WATER][60:].mean() < 0.05
    built = fr[0] + fr[1]
    assert built.max() > 0.8 and 0.15 < built.mean() < 0.4
    assert abs(a["pop"].sum() - 1.8e6) < 1e3 and 0.1 < a["vuln"].sum() / a["pop"].sum() < 0.2


def test_synthetic_forcing_follows_era5_conventions():
    day = S.SAMPLE_DAYS[0]
    f = S.synthetic_forcing(day, 85.14, 25.6)
    t = pd.to_datetime(f.time)
    assert (t.dt.minute == 0).all()                         # whole UTC hours, like ERA5
    assert len(f) == 48 + 24 + 13
    noon = f[t.dt.hour == 7]                                # 07 UTC = 12:30 IST, hour ending 12:30
    night = f[t.dt.hour == 20]                              # 01:30 IST
    assert (noon.sw_wm2 > 700).all() and (night.sw_wm2 == 0).all()
    assert 300 < f.lw_wm2.min() and f.lw_wm2.max() < 520
    assert abs(f.t2m_k.max() - 273.15 - day["tmax"]) < 0.3


def test_landsat_qa_mask_bits():
    qa = np.array([0b0, 0b1, 0b10, 0b100, 0b1000, 0b10000, 0b100000, 0b1000000, 0b10000000])
    #             clear  fill dilated cirrus cloud  shadow  snow     clear-bit  water
    assert gee.qa_clear(qa).tolist() == [True, False, False, False, False, False, True, True, True]


def test_scale_offset_read_from_metadata_not_hardcoded():
    props = {"TEMPERATURE_MULT_BAND_ST_B10": 0.00341802, "TEMPERATURE_ADD_BAND_ST_B10": 149.0,
             "REFLECTANCE_MULT_BAND_4": 2.75e-05, "REFLECTANCE_ADD_BAND_4": -0.2}
    m, a = gee.st_scale_offset(props)
    assert abs(30000 * m + a - 273.15 - (30000 * 0.00341802 + 149 - 273.15)) < 1e-9
    assert gee.sr_scale_offset(props, 4) == (2.75e-05, -0.2)
    props["TEMPERATURE_MULT_BAND_ST_B10"] = 0.004          # a changed value must be honoured
    assert gee.st_scale_offset(props)[0] == 0.004


def test_population_rescale_matches_source_total():
    pop = np.full((10, 10), 10.0)
    out, change = gee.rescale_to_total(pop, 1040.0)
    assert abs(out.sum() - 1040.0) < 1e-6 and abs(change - 4.0) < 1e-9


def test_grid_spec_is_exact():
    g = _grid()
    spec = gee.grid_spec(g)
    assert spec["dimensions"] == {"width": 160, "height": 120}
    assert spec["affineTransform"]["scaleY"] == -100 and spec["crsCode"] == "EPSG:32645"


def test_dry_run_plans_every_layer_without_credentials(tmp_path):
    from core.config import config_for
    from pipeline.gee import EE
    ee = EE(config_for("real"), _grid(), dry_run=True)
    for fn in (ee.worldcover, ee.buildings, ee.sentinel2, ee.dem, ee.population):
        fn(tmp_path / "x.tif")
    ee.landsat_dates()
    assert len(ee.planned) == 6


def test_airport_parsers():
    iem = "station,valid,tmpc\nVEPT,2025-05-20 06:00,38.0\nVEPT,2025-05-20 06:30,M\nVEPT,2025-05-20 07:00,39.0\n"
    df = airport.parse(iem)
    assert len(df) == 2 and df.temp_c.tolist() == [38.0, 39.0]
    assert str(df.time_utc.dt.tz) == "UTC"
    psv = "STATION|DATE|temperature\nINI0000VEPT|2025-05-20T06:00:00|38.4\n"
    assert airport.parse(psv).temp_c.tolist() == [38.4]
    assert "station=VEPT" in airport.iem_url("VEPT", "2025-05-01", "2025-05-02")


def test_airport_reports_match_local_whole_hours():
    """IST whole hours fall at :30 UTC; METARs at :00/:30 must be matched within +-20 min, not rounded away."""
    df = airport.parse("valid,tmpc\n2025-05-20 08:30,40\n2025-05-20 09:00,41\n2025-05-20 11:00,43\n")
    t = pd.to_datetime(["2025-05-20T08:30:00Z", "2025-05-20T09:30:00Z", "2025-05-20T10:00:00Z"], utc=True)
    out = airport.at_times(df, t)
    assert out[0] == 40                     # exact :30 report
    assert np.isnan(out[1])                 # 09:30: nearest reports are 30 min away -> no match
    assert np.isnan(out[2])
