import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app import weather
from app.models import Role
from app.routes import weather as routes
from tests.test_site import save


def power_answer(start="2024123100", hours=8784, **changes):
    """What NASA POWER sends, with a value that says which hour it belongs to."""
    first = datetime.strptime(start, "%Y%m%d%H")
    stamps = [(first + timedelta(hours=n)).strftime("%Y%m%d%H") for n in range(hours)]
    values = {
        "T2M": lambda n: n / 1000, "T2MDEW": lambda n: -1.5, "RH2M": lambda n: 60, "PS": lambda n: 100.5,
        "WS10M": lambda n: 2.5, "WD10M": lambda n: 90, "PRECTOTCORR": lambda n: 0.2,
        "CLOUD_AMT": lambda n: 40, "ALLSKY_SFC_SW_DWN": lambda n: 300, "ALLSKY_SFC_SW_DNI": lambda n: 200,
        "ALLSKY_SFC_SW_DIFF": lambda n: 100, "ALLSKY_SFC_LW_DWN": lambda n: 350, **changes,
    }  # fmt: skip
    table = {name: {s: f(n) for n, s in enumerate(stamps)} for name, f in values.items()}
    return {
        "geometry": {"coordinates": [85.2, 25.6, 59.4]},
        "properties": {"parameter": table},
        "header": {"api": {"version": "v2.10.6", "name": "POWER Hourly API"}},
    }


def year_of(text: str) -> list[str]:
    return text.splitlines()[8:]


def test_hours_from_nasa_land_on_the_nearest_whole_hour_clock():
    """India is 5½ hours ahead. The hours sent are whole hours of UTC, so the file uses UTC+5 and says so.
    Moving the data by half an hour, or calling it UTC+5½, would put the sun in the wrong place."""
    assert [weather.whole_hours(z) for z in (5.5, 5.75, 0, -3.5, 8)] == [5, 6, 0, -4, 8]
    text = weather.from_power(power_answer(hours=8808), 2025, 5)
    assert text.splitlines()[0].split(",")[6:] == ["25.6", "85.2", "5.0", "59.4"]
    rows = [line.split(",") for line in year_of(text)]
    assert len(rows) == 8760
    # Midnight on 1 January at UTC+5 is 19:00 UTC on 31 December, the 20th value sent.
    assert rows[0][:4] == ["2025", "1", "1", "1"] and float(rows[0][6]) == 0.019
    assert rows[-1][:4] == ["2025", "12", "31", "24"]
    assert float(rows[0][9]) == 100500  # pascals


def test_29_february_is_left_out():
    text = weather.from_power(power_answer("2023123100", 8832), 2024, 0)
    days = {(r.split(",")[1], r.split(",")[2]) for r in year_of(text)}
    assert len(year_of(text)) == 8760 and ("2", "29") not in days and ("2", "28") in days


def test_gaps_in_nasa_data_are_not_filled_in():
    with pytest.raises(weather.BadWeather, match="missing"):
        weather.from_power(power_answer(hours=8808, T2M=lambda n: -999 if n == 4000 else 20), 2025, 5)
    with pytest.raises(weather.BadWeather, match="missing"):
        weather.from_power(power_answer(hours=4000), 2025, 5)


def test_a_file_reads_back_as_it_was_written():
    read = weather.read_epw(weather.from_power(power_answer(hours=8808), 2025, 5))
    assert (read.latitude, read.longitude, read.zone_h, read.elevation_m) == (25.6, 85.2, 5, 59.4)
    assert len(read["dry_bulb_c"]) == 8760 and read["dry_bulb_c"][0] == 0.019
    assert read["direct_w_m2"][5] == 200 and read["diffuse_w_m2"][5] == 100
    middles = read.middles()
    assert middles[0] == datetime(2024, 12, 31, 19, 30, tzinfo=UTC)
    assert read.summary()["sunlight_kwh_m2"] == pytest.approx(300 * 8760 / 1000)


def test_files_that_cannot_drive_a_simulation_are_refused():
    good = weather.from_power(power_answer(hours=8808), 2025, 5).splitlines()

    def broken(change):
        lines = list(good)
        change(lines)
        with pytest.raises(weather.BadWeather) as caught:
            weather.read_epw("\n".join(lines))
        return str(caught.value)

    def value(column, new, row=100):
        def change(lines):
            cells = lines[row].split(",")
            cells[column] = new
            lines[row] = ",".join(cells)

        return change

    assert "8,760" in broken(lambda lines: lines.pop(500))
    assert "order" in broken(lambda lines: lines.insert(20, lines.pop(400)))
    assert "temperature" in broken(value(6, "99.9"))
    assert "temperature" in broken(value(6, "nan"))
    assert "direct sunlight" in broken(value(14, "9999"))
    assert "direct sunlight" in broken(value(14, "-5"))
    assert "read" in broken(value(6, "warm"))
    assert "location" in broken(value(6, "123", row=0))
    assert "each hour" in broken(lambda lines: lines.__setitem__(7, "DATA PERIODS,1,4,Data,Sunday,1/1,12/31"))


@pytest.fixture
def nasa(monkeypatch):
    asked = []

    def answer(latitude, longitude, year):
        asked.append((latitude, longitude, year))
        return power_answer(f"{year - 1}123100", 8808)

    monkeypatch.setattr(routes, "power_year", answer)
    return asked


def url(project, rest=""):
    return f"/api/v1/projects/{project['id']}/weather{rest}"


def test_a_year_of_weather_can_be_fetched_for_the_site(person, project, nasa):
    asha = person()
    campus = project(asha)
    assert (
        asha.http.post(url(campus), json={"source": "nasa_power", "year": 2025}).status_code == 409
    )  # no plot
    save(asha, campus)
    made = asha.http.post(url(campus), json={"source": "nasa_power", "year": 2025})
    assert made.status_code == 201, made.text
    got = made.json()
    # NASA asks to be credited with its version and the day the data was fetched.
    assert f"Hourly v2.10.6, obtained {datetime.now(UTC):%Y/%m/%d}" in got["source"]
    assert "Langley Research Center" in got["licence"]
    assert got["origin"] == "modelled" and got["utc_offset_h"] == 5
    assert got["summary"]["hours"] == 8760 and got["distance_km"] < 60
    assert any("not measured" in n for n in got["notes"])
    # The place sent to NASA is rounded to about 10 km.
    ((latitude, longitude, _),) = nasa
    assert (latitude, longitude) == (round(latitude, 1), round(longitude, 1))
    again = asha.http.post(url(campus), json={"source": "nasa_power", "year": 2025})
    assert again.json()["id"] == got["id"]  # the same data isn't kept twice
    assert asha.http.get(url(campus)).json()["total"] == 1
    assert asha.http.post(url(campus), json={"source": "nasa_power", "year": 2100}).status_code == 422


def test_an_uploaded_weather_file_can_be_used(person, project):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    files = f"/api/v1/projects/{campus['id']}/files"
    text = weather.from_power(power_answer(hours=8808), 2025, 5)
    sent = asha.http.post(files, files={"file": ("patna.epw", text.encode(), "text/plain")}).json()
    got = asha.http.post(url(campus), json={"source": "file", "file_id": sent["id"]})
    assert got.status_code == 201, got.text
    assert got.json()["origin"] == "user_supplied" and got.json()["name"] == "patna.epw"
    bad = asha.http.post(files, files={"file": ("bad.epw", b"LOCATION,x,y", "text/plain")}).json()
    refused = asha.http.post(url(campus), json={"source": "file", "file_id": bad["id"]})
    assert refused.status_code == 422 and "weather" in refused.json()["detail"].lower()
    # Weather from far away can be used, but nobody should miss that it is.
    assert got.json()["distance_km"] < 60 and got.json()["notes"] == []
    delhi = text.replace(",25.6,85.2,", ",28.6,77.2,").encode()
    sent_far = asha.http.post(files, files={"file": ("delhi.epw", delhi, "text/plain")}).json()
    far = asha.http.post(url(campus), json={"source": "file", "file_id": sent_far["id"]}).json()
    assert 800 < far["distance_km"] < 900 and "from the plot" in far["notes"][0]
    # Deleting the uploaded file doesn't take the weather away from simulations.
    asha.http.delete(f"{files}/{sent['id']}")
    assert asha.http.get(url(campus)).json()["total"] == 2


def test_weather_follows_project_permissions(person, project, join, assign, nasa):
    asha, stranger, viewer = person(), person("Zoya"), person("Vik")
    campus = project(asha)
    save(asha, campus)
    asked = {"source": "nasa_power", "year": 2025}
    assert stranger.http.get(url(campus)).status_code == 404
    assert stranger.http.post(url(campus), json=asked).status_code == 404
    mine = project(stranger)
    save(stranger, mine)
    theirs = asha.http.post(f"/api/v1/projects/{campus['id']}/files",
                            files={"file": ("a.epw", b"LOCATION,x", "text/plain")}).json()  # fmt: skip
    taken = stranger.http.post(url(mine), json={"source": "file", "file_id": theirs["id"]})
    assert taken.status_code == 404
    join(viewer, asha.organization_id, Role.VIEWER)
    assign(viewer, campus)
    assert viewer.http.get(url(campus)).status_code == 200
    assert viewer.http.post(url(campus), json=asked).status_code == 403
    asha.http.post(f"/api/v1/projects/{campus['id']}/archive")
    assert asha.http.post(url(campus), json=asked).status_code == 409


def test_sunlight_and_clock_agree_in_the_real_nasa_sample():
    """A real answer for Patna, 21 June 2025: cloud-free sunlight must be centred on solar noon."""
    from pathlib import Path

    sample = json.loads((Path(__file__).parent / "data/nasa_power_day.json").read_text())
    light = np.array(sample["clear_sky_w_m2"])
    centre = (np.arange(24) + 0.5) @ light / light.sum()  # UTC, taking each value as the hour that follows
    solar_noon_utc = 12 - 85.15 / 15 + 1.8 / 60  # the equation of time on this day is -1.8 minutes
    assert centre == pytest.approx(solar_noon_utc, abs=0.15)
