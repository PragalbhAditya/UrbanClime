import io
import json

import pytest

from app.file_types import FileRejected, clean_filename, identify

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
POINT = json.dumps({"type": "Point", "coordinates": [85.12, 25.6]}).encode()


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [
        ("plan.pdf", b"%PDF-1.7\n", "application/pdf"),
        ("site.PNG", PNG, "image/png"),
        ("site.jpeg", b"\xff\xd8\xff\xe0", "image/jpeg"),
        ("log.csv", "time,°C\n1,30\n".encode(), "text/csv"),
        ("plot.geojson", POINT, "application/geo+json"),
        ("patna.epw", b"LOCATION,Patna,BR,IND\n", "text/plain"),
    ],
)
def test_accepts_supported_files(name, content, expected):
    assert identify(name, io.BytesIO(content)) == expected


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("page.html", b"<script>alert(1)</script>"),
        ("no-extension", PNG),
        ("fake.png", b"<svg onload=alert(1)>"),
        ("fake.pdf", PNG),
        ("binary.csv", b"a,b\n\x00\xff\xfe"),
        ("latin1.csv", "caf\xe9".encode("latin-1")),
        ("broken.geojson", b"{"),
        ("other.geojson", b'{"type": "Banana"}'),
        ("list.geojson", b"[]"),
        ("deep.geojson", b"[" * 200_000),
        ("weather.epw", b"not a weather file"),
        ("empty.csv", b""),
    ],
)
def test_rejects_unsupported_or_mislabelled_files(name, content):
    with pytest.raises(FileRejected):
        identify(name, io.BytesIO(content))


def test_leaves_the_file_rewound_so_all_of_it_is_stored():
    handle = io.BytesIO(PNG)
    identify("a.png", handle)
    assert handle.tell() == 0


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("../../etc/passwd.csv", "passwd.csv"),
        ("C:\\Users\\me\\plan.pdf", "plan.pdf"),
        ("a\r\nSet-Cookie: x.csv", "aSet-Cookie: x.csv"),
        ("नक्शा.pdf", "नक्शा.pdf"),
        ("x" * 300 + ".pdf", "x" * 196 + ".pdf"),
    ],
)
def test_cleans_filenames(raw, clean):
    assert clean_filename(raw) == clean
