"""The failures the brief names: a missing real run, a corrupted cache file, an upstream that fails."""
import copy

import numpy as np
import pytest

from app import state as S
from core.grid import Grid
from core.io import verify, write_layer
from tests.test_api import API


def test_missing_real_run_is_503_never_synthetic(client, monkeypatch, tmp_path):
    real = copy.deepcopy(S.cfg()) | {"mode": "real"}
    real["paths"] = {**real["paths"], "data": str(tmp_path)}          # an empty data folder: nothing downloaded
    monkeypatch.setattr(S, "cfg", lambda: real)
    r = client.get(f"{API}/grid")
    assert r.status_code == 503 and "MODE=real" in r.json()["message"]
    assert "synthetic" not in r.text


def test_corrupted_cache_file_is_detected(tmp_path):
    g = Grid.from_center([85.14, 25.6], (4, 5))
    p = write_layer(tmp_path / "x.tif", g, np.ones((4, 5), np.float32), {"data_source": "synthetic", "source": "test"})
    assert verify(p) == "ok"
    p.write_bytes(p.read_bytes()[:-10])                                # truncated download or disk error
    assert verify(p) == "mismatch"


def test_download_retries_then_fails_loudly(monkeypatch):
    from pipeline import opendata as OD

    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"ok"

    replies = [OSError("connection reset"), Ok()]

    def flaky(*a, **k):
        r = replies.pop(0) if replies else OSError("still down")
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(OD.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(OD.time, "sleep", lambda s: None)
    assert OD.http("https://example.invalid/x", tries=3) == b"ok"      # one failure, then success
    with pytest.raises(RuntimeError, match="download failed after 3 tries"):
        OD.http("https://example.invalid/x", tries=3)


def test_raster_without_crs_is_rejected():
    from pipeline import opendata as OD
    g = Grid.from_center([85.14, 25.6], (4, 5))
    with pytest.raises(ValueError, match="no CRS"):
        OD.to_grid(np.ones((4, 5), np.float32), g.transform, None, g)
