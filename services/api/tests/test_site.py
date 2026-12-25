import json
import math
import re

import httpx2 as httpx
import pytest
from pyproj import Geod
from redis.exceptions import RedisError

from app import external
from app.models import Role
from app.rate_limit import redis

WGS84 = Geod(ellps="WGS84")
# About 111 m x 100 m beside Gandhi Maidan, Patna.
PLOT = {
    "type": "Polygon",
    "coordinates": [
        [[85.143, 25.617], [85.144, 25.617], [85.144, 25.618], [85.143, 25.618], [85.143, 25.617]]
    ],
}
BOWTIE = {
    "type": "Polygon",
    "coordinates": [[[85, 25], [85.001, 25.001], [85.001, 25], [85, 25.001], [85, 25]]],
}


def ring(*points):
    return {"type": "Polygon", "coordinates": [[list(p) for p in points]]}


def save(person, project, boundary=PLOT, base=0, origin="drawn"):
    body = {"boundary": boundary, "origin": origin, "base_revision": base}
    return person.http.put(f"/api/v1/projects/{project['id']}/site", json=body)


def features(person, project):
    return person.http.get(f"/api/v1/projects/{project['id']}/site/features").json()["items"]


def test_a_plot_is_the_same_after_saving_and_reopening(person, project):
    """The Phase 2 acceptance criterion."""
    asha = person()
    campus = project(asha)
    assert asha.http.get(f"/api/v1/projects/{campus['id']}/site").json() is None
    assert save(asha, campus).status_code == 200
    reopened = asha.http.get(f"/api/v1/projects/{campus['id']}/site").json()
    assert reopened["boundary"] == PLOT
    assert (reopened["revision"], reopened["origin"], reopened["crs"]) == (1, "drawn", "EPSG:4326")


def test_area_and_perimeter_match_an_independent_geodesic_calculation(person):
    lons, lats = zip(*PLOT["coordinates"][0], strict=True)
    area, perimeter = WGS84.polygon_area_perimeter(lons, lats)
    measured = person().http.post("/api/v1/geo/measure", json={"boundary": PLOT}).json()
    assert measured["area_m2"] == pytest.approx(abs(area), rel=1e-6)
    assert measured["perimeter_m"] == pytest.approx(perimeter, rel=1e-6)
    assert len(measured["sides"]) == 4
    assert sum(s["length_m"] for s in measured["sides"]) == pytest.approx(perimeter, rel=1e-6)
    assert [round(s["bearing_deg"]) % 360 for s in measured["sides"]] == [90, 0, 270, 180]
    assert measured["utm_epsg"] == 32645  # Patna is in zone 45N


def test_a_hole_is_not_counted_as_land(person):
    asha = person()
    hole = [
        [85.1434, 25.6174],
        [85.1434, 25.6176],
        [85.1436, 25.6176],
        [85.1436, 25.6174],
        [85.1434, 25.6174],
    ]
    whole = asha.http.post("/api/v1/geo/measure", json={"boundary": PLOT}).json()["area_m2"]
    holed = {"type": "Polygon", "coordinates": [*PLOT["coordinates"], hole]}
    assert asha.http.post("/api/v1/geo/measure", json={"boundary": holed}).json()["area_m2"] < whole - 300


@pytest.mark.parametrize("bearing", [0, 30, 200.5])
def test_a_plot_can_be_made_from_its_dimensions(person, bearing):
    body = {"longitude": 85.1376, "latitude": 25.5941, "width_m": 40, "depth_m": 25, "bearing_deg": bearing}
    made = person().http.post("/api/v1/geo/rectangle", json=body).json()
    points = made["boundary"]["coordinates"][0]
    assert points[0] == points[-1]
    sides = [WGS84.inv(*a, *b)[2] for a, b in zip(points, points[1:], strict=False)]
    assert sorted(sides) == pytest.approx([25, 25, 40, 40], abs=0.001)
    assert made["measurements"]["area_m2"] == pytest.approx(1000, abs=0.05)
    facing = min(abs((s["bearing_deg"] - bearing + 180) % 360 - 180) for s in made["measurements"]["sides"])
    assert facing < 0.01


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (BOWTIE, "crosses itself"),
        ({"type": "Point", "coordinates": [85, 25]}, "Polygon"),
        (ring((85, 25), (85.001, 25), (85, 25)), "at least 4"),
        (ring((85, 25), (85.001, 25), (85.001, 25.001), (85, 25.001)), "isn't closed"),
        (
            ring((585000, 2830000), (585100, 2830000), (585100, 2830100), (585000, 2830000)),
            "longitude and latitude in degrees",
        ),
        (ring((85, 25), (86, 25), (86, 26), (85, 26), (85, 25)), "larger than 100 square kilometres"),
        (
            ring((85, 25), (85.0000001, 25), (85.0000001, 25.0000001), (85, 25)),
            "smaller than one square",
        ),
        (
            ring((179.9999, 0), (-179.9999, 0), (-179.9999, 0.001), (179.9999, 0.001), (179.9999, 0)),
            "180° meridian",
        ),
        ({"type": "Polygon", "coordinates": []}, "at least 1"),
        ({"type": "Polygon", "coordinates": [[[85, 25]] * 3000]}, "at most 2000"),
    ],
)
def test_impossible_plots_are_refused_with_the_right_reason(person, project, bad, reason):
    asha = person()
    response = save(asha, project(asha), bad)
    assert response.status_code == 422
    assert reason in str(response.json()["detail"])


def test_heights_in_coordinates_are_dropped(person, project):
    asha = person()
    with_height = ring(*[(x, y, 53.0) for x, y in PLOT["coordinates"][0]])
    assert save(asha, project(asha), with_height).json()["boundary"] == PLOT


def test_every_saved_plot_is_kept_and_nobody_overwrites_someone_elses(person, project):
    asha = person()
    campus = project(asha)
    bigger = ring((85.143, 25.617), (85.146, 25.617), (85.146, 25.618), (85.143, 25.618), (85.143, 25.617))
    assert save(asha, campus).json()["revision"] == 1
    assert save(asha, campus, bigger, base=1, origin="geojson").json()["revision"] == 2
    stale = save(asha, campus, PLOT, base=1)
    assert stale.status_code == 409
    assert asha.http.get(f"/api/v1/projects/{campus['id']}/site").json()["boundary"] == bigger
    history = asha.http.get(f"/api/v1/projects/{campus['id']}/site/revisions").json()["items"]
    assert [(h["revision"], h["origin"], h["saved_by"]) for h in history] == [
        (2, "geojson", "Asha"),
        (1, "drawn", "Asha"),
    ]


@pytest.mark.parametrize(
    ("role", "assigned", "read", "write"),
    [
        (Role.PROJECT_MANAGER, False, 200, 200),
        (Role.DESIGNER, True, 200, 200),
        (Role.DESIGNER, False, 404, 404),
        (Role.ANALYST, True, 200, 403),
        (Role.VIEWER, True, 200, 403),
    ],
)
def test_the_plot_follows_project_permissions(person, join, project, assign, role, assigned, read, write):
    asha = person("Asha")
    member = join(person("Ravi"), asha.organization_id, role)
    campus = project(asha)
    if assigned:
        assign(member, campus)
    base = f"/api/v1/projects/{campus['id']}/site"
    tree = {"kind": "tree", "geometry": {"type": "Point", "coordinates": [85.1435, 25.6175]}}
    assert member.http.get(base).status_code == read
    assert member.http.get(f"{base}/features").status_code == read
    assert save(member, campus).status_code == write
    assert member.http.post(f"{base}/features", json=tree).status_code == (201 if write == 200 else write)
    assert member.http.post(f"{base}/features/import", json={}).status_code in (
        {200, 409, 502} if write == 200 else {write}
    )


def test_strangers_and_archived_projects(person, project):
    asha, stranger = person("Asha"), person("Ravi")
    campus = project(asha)
    save(asha, campus)
    assert stranger.http.get(f"/api/v1/projects/{campus['id']}/site").status_code == 404
    assert save(stranger, campus).status_code == 404
    asha.http.post(f"/api/v1/projects/{campus['id']}/archive")
    assert save(asha, campus, base=1).status_code == 409
    assert asha.http.get(f"/api/v1/projects/{campus['id']}/site").status_code == 200


def test_surroundings_can_be_added_changed_and_removed_by_hand(person, project):
    asha, ravi = person("Asha"), person("Ravi")
    campus, other = project(asha), project(ravi)
    base = f"/api/v1/projects/{campus['id']}/site/features"
    body = {"kind": "building", "geometry": PLOT, "name": "Block A", "height_m": 12.5}
    made = asha.http.post(base, json=body).json()
    assert (made["origin"], made["height_source"], made["source"]) == ("user", "user", "Added by Asha")
    changed = asha.http.patch(f"{base}/{made['id']}", json={"height_m": 15}).json()
    assert changed["height_m"] == 15
    elsewhere = f"/api/v1/projects/{other['id']}/site/features/{made['id']}"
    assert ravi.http.patch(elsewhere, json={"height_m": 1}).status_code == 404
    assert ravi.http.delete(elsewhere).status_code == 404
    assert asha.http.delete(f"{base}/{made['id']}").status_code == 204
    assert features(asha, campus) == []


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "castle", "geometry": PLOT},
        {"kind": "tree", "geometry": PLOT},
        {"kind": "building", "geometry": {"type": "Point", "coordinates": [85, 25]}},
        {"kind": "building", "geometry": BOWTIE},
        {"kind": "building", "geometry": PLOT, "height_m": -3},
        {"kind": "building", "geometry": PLOT, "height_m": 5000},
    ],
)
def test_impossible_surroundings_are_refused(person, project, bad):
    asha = person()
    url = f"/api/v1/projects/{project(asha)['id']}/site/features"
    assert asha.http.post(url, json=bad).status_code == 422


def square(x, y, size=0.0002):
    corners = [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]
    return [{"lon": a, "lat": b} for a, b in corners]


def way(id, geometry, **tags):
    return {"type": "way", "id": id, "tags": tags, "geometry": geometry}


def part(role, geometry):
    return {"type": "way", "role": role, "geometry": geometry}


OSM = {
    "osm3s": {"timestamp_osm_base": "2026-12-24T13:01:05Z"},
    "elements": [
        way(1, square(85.141, 25.617), building="yes", height="12.5 m", name="Hall"),
        way(2, square(85.142, 25.617), building="yes", **{"building:levels": "4"}),
        way(3, square(85.145, 25.617), building="yes"),
        way(4, square(85.141, 25.616)[:2], highway="residential", width="6"),
        way(5, square(85.141, 25.615)[:2], highway="footway"),
        {"type": "node", "id": 6, "tags": {"natural": "tree"}, "lat": 25.6172, "lon": 85.1446},
        way(7, square(85.147, 25.617), natural="water"),
        way(8, square(85.148, 25.617), building="yes", height="tall"),
        {
            "type": "relation",
            "id": 9,
            "tags": {"building": "yes", "type": "multipolygon"},
            "members": [
                part("outer", square(85.149, 25.617)[:3]),
                part("outer", square(85.149, 25.617)[2:]),
                part("inner", square(85.14905, 25.61705, 0.0001)),
            ],
        },
        way(10, square(85.141, 25.619)[:2], building="yes"),  # broken: two points can't make a building
    ],
}


@pytest.fixture
def outside(monkeypatch):
    """Stands in for the internet. Records what we send, so tests can check it."""
    sent: list[httpx.Request] = []
    replies = {
        "overpass": lambda r: httpx.Response(200, json=OSM),
        "terrain": lambda r: httpx.Response(200, content=tile()),
    }

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        name = (
            "overpass"
            if "interpreter" in str(request.url)
            else "terrain"
            if ".png" in str(request.url)
            else "search"
        )
        return replies[name](request)

    monkeypatch.setattr(external, "client", httpx.Client(transport=httpx.MockTransport(answer)))
    return sent, replies


def tile(elevation=53.5):
    import io

    from PIL import Image

    value = elevation + 32768
    image = Image.new("RGB", (256, 256), (int(value // 256), int(value % 256), int(value % 1 * 256)))
    image.save(buffer := io.BytesIO(), "PNG")
    return buffer.getvalue()


def bring_in(person, project, **body):
    return person.http.post(f"/api/v1/projects/{project['id']}/site/features/import", json=body)


def test_surroundings_come_in_with_their_source_and_without_invented_heights(person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    result = bring_in(asha, campus)
    assert result.status_code == 200, result.text
    assert result.json() == {"added": 9, "elevations": 5, "skipped": 1, "problems": []}
    found = {f["external_id"]: f for f in features(asha, campus) if f["origin"] == "openstreetmap"}
    heights = {k: (f["height_m"], f["height_source"]) for k, f in found.items() if f["kind"] == "building"}
    assert heights == {
        "way/1": (12.5, "tagged"),
        "way/2": (12.0, "estimated_from_levels"),
        "way/3": (None, None),
        "way/8": (None, None),
        "relation/9": (None, None),
    }
    assert {f["kind"] for f in found.values()} == {"building", "road", "footpath", "tree", "water"}
    assert len(found["relation/9"]["geometry"]["coordinates"]) == 2  # stitched outline plus its courtyard
    hall = found["way/1"]
    assert "OpenStreetMap" in hall["source"] and "ODbL" in hall["licence"]
    assert hall["acquired_at"] and hall["data_date"].startswith("2026-12-24") and hall["crs"] == "EPSG:4326"
    ground = [f for f in features(asha, campus) if f["kind"] == "elevation"]
    assert {f["elevation_m"] for f in ground} == {53.5}
    assert all(f["resolution_m"] == 30 and f["origin"] == "terrain_tiles" for f in ground)


def test_the_plot_outline_is_never_sent_out(person, project, outside):
    asha = person()
    campus = project(asha)
    exact = ring(
        (85.1431234, 25.6171234), (85.1441234, 25.6171234), (85.1441234, 25.6181234), (85.1431234, 25.6171234)
    )
    save(asha, campus, exact)
    bring_in(asha, campus)
    sent, _ = outside
    text = " ".join(f"{r.url} {r.content.decode()} {dict(r.headers)}" for r in sent)
    assert "1234" not in text and asha.email not in text and campus["name"] not in text
    box = [
        float(n)
        for n in re.search(r"%28([\d.%C-]+)%29", next(r for r in sent if r.content).content.decode())[
            1
        ].split("%2C")
    ]
    assert all(n == round(n, 3) for n in box), box
    south, west, north, east = box
    assert south < 25.6171234 and west < 85.1431234 and north > 25.6181234 and east > 85.1441234
    assert all(round(n, 3) == n for n in box)


def test_importing_again_keeps_what_people_corrected(person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    bring_in(asha, campus)
    base = f"/api/v1/projects/{campus['id']}/site/features"
    unknown = next(f for f in features(asha, campus) if f["external_id"] == "way/3")
    asha.http.patch(f"{base}/{unknown['id']}", json={"height_m": 9})
    asha.http.post(
        base, json={"kind": "tree", "geometry": {"type": "Point", "coordinates": [85.1435, 25.6175]}}
    )
    before = len(features(asha, campus))
    external.cache.flushdb()
    bring_in(asha, campus)
    after = {f["external_id"]: f for f in features(asha, campus)}
    assert len(features(asha, campus)) == before
    assert (after["way/3"]["height_m"], after["way/3"]["height_source"]) == (9, "user")


def test_the_same_area_is_only_fetched_once(person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    bring_in(asha, campus)
    asked = len(outside[0])
    bring_in(asha, campus)
    assert len(outside[0]) == asked


def test_a_failing_source_is_reported_and_loses_nothing(person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    bring_in(asha, campus)
    before = features(asha, campus)
    external.cache.flushdb()
    outside[1]["overpass"] = lambda r: httpx.Response(504)
    outside[1]["terrain"] = lambda r: httpx.Response(200, content=b"not an image")
    response = bring_in(asha, campus)
    assert response.status_code == 502
    assert "OpenStreetMap" in response.json()["detail"]
    assert {f["id"] for f in features(asha, campus)} == {f["id"] for f in before}

    outside[1]["overpass"] = lambda r: httpx.Response(200, json=OSM)
    partly = bring_in(asha, campus).json()
    assert partly["added"] == 9 and partly["elevations"] == 0 and len(partly["problems"]) == 1


def test_surroundings_need_a_plot_first(person, project, outside):
    asha = person()
    assert bring_in(asha, project(asha)).status_code == 409


def test_place_search(person, browser, outside):
    outside[1]["search"] = lambda r: httpx.Response(
        200,
        json={"features": [
            {"geometry": {"type": "Point", "coordinates": [85.145, 25.617]},
             "properties": {"name": "Gandhi Maidan", "city": "Patna", "state": "Bihar", "country": "India"}},
            {"geometry": {"type": "Point", "coordinates": ["x", None]}, "properties": {}},
        ]},
    )  # fmt: skip
    asha = person()
    found = asha.http.get("/api/v1/geo/search", params={"q": "gandhi maidan"}).json()
    assert found["items"] == [
        {
            "name": "Gandhi Maidan",
            "detail": "Patna, Bihar, India",
            "longitude": 85.145,
            "latitude": 25.617,
            "box": None,
        }
    ]
    assert browser().get("/api/v1/geo/search", params={"q": "patna"}).status_code == 401
    assert asha.http.get("/api/v1/geo/search", params={"q": " "}).status_code == 422
    outside[1]["search"] = lambda r: httpx.Response(500)
    assert asha.http.get("/api/v1/geo/search", params={"q": "somewhere else"}).status_code == 502


def test_utm_zone_of_the_southern_hemisphere(person):
    sydney = ring((151.2, -33.87), (151.201, -33.87), (151.201, -33.869), (151.2, -33.87))
    measured = person().http.post("/api/v1/geo/measure", json={"boundary": sydney}).json()
    assert measured["utm_epsg"] == 32756
    assert math.isclose(measured["center"][1], -33.8697, abs_tol=0.001)
    assert json.dumps(measured)


def test_searches_are_not_written_to_the_logs(person, outside, caplog):
    outside[1]["search"] = lambda r: httpx.Response(200, json={"features": []})
    asha = person()
    with caplog.at_level("INFO"):
        assert asha.http.get("/api/v1/geo/search", params={"q": "secret riverside plot"}).status_code == 200
    assert "riverside" not in caplog.text


def test_an_endless_answer_is_cut_off_early(outside, monkeypatch):
    sent = 0

    def endless():
        nonlocal sent
        for _ in range(1000):
            sent += 1
            yield b"x" * 65536

    monkeypatch.setattr(external, "MAX_ANSWER", 1024 * 1024)
    outside[1]["search"] = lambda r: httpx.Response(200, content=endless())
    with pytest.raises(external.SourceUnavailable):
        external.search_places("anywhere")
    assert sent < 30


def test_a_slow_answer_is_given_up_on(outside, monkeypatch):
    monkeypatch.setattr(external, "DEADLINE_S", 0)
    outside[1]["search"] = lambda r: httpx.Response(200, content=iter([b"{", b"}"]))
    with pytest.raises(external.SourceUnavailable):
        external.search_places("anywhere")


def test_cached_map_data_stays_away_from_the_sign_in_limits(person, project, outside, monkeypatch):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    bring_in(asha, campus)
    assert not [k for k in redis.scan_iter("*") if b"outside" in k]
    assert external.cache.dbsize() > 0

    class Down:
        def get(self, *_):
            raise RedisError("cache is down")

        def set(self, *_, **__):
            raise RedisError("cache is down")

    monkeypatch.setattr(external, "cache", Down())
    assert bring_in(asha, campus).status_code == 200


def test_the_database_is_free_while_waiting_for_outside_services(app, person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    busy = []

    def watch(request):
        busy.append(app.state.session.in_transaction())
        return httpx.Response(200, json=OSM)

    outside[1]["overpass"] = watch
    assert bring_in(asha, campus).status_code == 200
    assert busy == [False]


def test_access_is_checked_again_after_waiting(person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)

    def archived_meanwhile(request):
        asha.http.post(f"/api/v1/projects/{campus['id']}/archive")
        return httpx.Response(200, json=OSM)

    outside[1]["overpass"] = archived_meanwhile
    assert bring_in(asha, campus).status_code == 409
    assert features(asha, campus) == []


def test_one_import_at_a_time(person, project, outside):
    asha = person()
    campus = project(asha)
    save(asha, campus)
    second = []

    def meanwhile(request):
        second.append(bring_in(asha, campus).status_code)
        return httpx.Response(200, json=OSM)

    outside[1]["overpass"] = meanwhile
    assert bring_in(asha, campus).status_code == 200
    assert second == [409]
    assert bring_in(asha, campus).status_code == 200  # and the way is clear again afterwards
