"""The station's software against the real API. On the board it runs under MicroPython, here under Python."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.test_monitoring import station  # noqa: F401 -- a fixture

FIRMWARE = Path(__file__).parents[3] / "firmware" / "station"


@pytest.mark.parametrize("name", ["test_station.py", "test_main.py"])
def test_the_station_passes_its_own_checks(name, tmp_path):
    for file in FIRMWARE.glob("*.py"):
        (tmp_path / file.name).write_bytes(file.read_bytes())
    done = subprocess.run([sys.executable, name], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0 and done.stdout.endswith("ok\n"), done.stderr


def test_the_api_takes_what_the_station_sends(station, browser, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.syspath_prepend(FIRMWARE)
    import station as firmware

    http = browser()
    http.headers.pop("Origin")

    def post(body):
        headers = {"Authorization": f"Bearer {station.key}", "Content-Type": "application/json"}
        return http.post("/api/v1/readings", content=body, headers=headers).status_code

    queue = firmware.Queue(str(tmp_path / "queue"))
    at = firmware.iso(datetime.now(UTC).timetuple())
    queue.add({"at": at, "values": {"air_temperature": 25.0, "relative_humidity": 50.0}})
    status = {"firmware": firmware.VERSION, "sensor_errors": 0, "uptime_s": 7, "signal_dbm": -61}
    assert queue.send(post, status) is True
    now = station.now()
    assert now["firmware"] == firmware.VERSION and now["state"] == "online"
    assert {r["variable"]: r["value"] for r in now["latest"]} == {
        "air_temperature": 25.0,
        "relative_humidity": 50.0,
    }
