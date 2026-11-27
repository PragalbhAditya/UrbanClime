import numpy as np
import pytest

from core.grid import Grid
from model import forcing as F
from model.params import defaults
from model.surface import NDVI_REF, NDWI_REF, Surface
from pipeline import sample as S

HOT_DAY = S.SAMPLE_DAYS[0]


@pytest.fixture(scope="session")
def forcing_csv(tmp_path_factory):
    p = tmp_path_factory.mktemp("forcing") / "hot.csv"
    S.synthetic_forcing(HOT_DAY, 85.14, 25.6).to_csv(p, index=False)
    return p


def pure_surface(classes=range(6), height=8.0) -> Surface:
    """One cell per class, each 100 % that class."""
    classes = list(classes)
    n = len(classes)
    fr = np.zeros((6, n))
    fr[classes, np.arange(n)] = 1.0
    return Surface(fr, np.full(n, height), NDVI_REF[classes].astype(float), NDWI_REF[classes].astype(float))


@pytest.fixture
def make_forcing(forcing_csv):
    def _make(n):
        return F.load(forcing_csv, HOT_DAY["date"], np.full(n, 85.14), np.full(n, 25.6), np.full(n, 52.0))
    return _make


@pytest.fixture
def prm():
    return defaults()


@pytest.fixture(scope="session")
def small_grid():
    return Grid.from_center([85.14, 25.6], (30, 40))
