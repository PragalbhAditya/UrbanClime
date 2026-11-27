import numpy as np

from core.config import config_for, data_source, load_config
from core.grid import Grid, grid_for
from core.io import read_layer, write_layer


def test_config_loads_with_sample_default():
    cfg = load_config()
    assert cfg["aoi"]["crs"] == "EPSG:32645"
    assert data_source(config_for("sample")) == "synthetic"
    assert data_source(config_for("real")) == "real"


def test_grid_reproducible_from_config():
    a, b = grid_for(config_for("real")), grid_for(config_for("real"))
    assert a == b
    assert a.cell == 100 and a.x0 % 100 == 0 and a.y_top % 100 == 0
    assert 250 < a.nx < 275 and 125 < a.ny < 145      # ~26 km x 13 km Patna AOI


def test_second_city_is_a_config_change():
    g = Grid.from_bbox([84.95, 24.74, 85.05, 24.82])      # Gaya, same UTM zone
    assert g.nx > 90 and g.ny > 80


def test_sample_grid_shape_and_location():
    g = grid_for(config_for("sample"))
    assert g.shape == (120, 160)
    lon, lat = g.center_lonlat
    assert abs(lon - 85.14) < 0.01 and abs(lat - 25.60) < 0.01


def test_display_index_maps_click_to_the_right_cell():
    g = grid_for(config_for("sample"))
    d = g.display_index()
    idx = d["index"]
    assert idx.shape == (d["height"], d["width"])
    ids = idx[idx >= 0]
    assert len(np.unique(ids)) == g.size              # every cell is drawn
    # the display pixel nearest a cell's centre holds that cell's id
    lon, lat = g.lonlat
    r, c = 37, 101
    (lat0, lon0), (lat1, lon1) = d["bounds"]
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    mx0, my0 = t.transform(lon0, lat0)
    mx1, my1 = t.transform(lon1, lat1)
    mx, my = t.transform(lon[r, c], lat[r, c])
    px = int((mx - mx0) / (mx1 - mx0) * d["width"])
    py = int((my1 - my) / (my1 - my0) * d["height"])
    assert idx[py, px] == r * g.nx + c


def test_cog_roundtrip_with_sidecar(tmp_path):
    g = Grid.from_center([85.14, 25.6], (4, 5))
    arr = np.arange(20, dtype=np.float32).reshape(4, 5)
    p = write_layer(tmp_path / "x.tif", g, arr, {"data_source": "synthetic", "source": "test"})
    back, side = read_layer(p)
    assert np.array_equal(back[0], arr)
    assert side["data_source"] == "synthetic" and side["grid"]["nx"] == 5
