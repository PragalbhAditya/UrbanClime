"""Decides whether an upload really is what its name says. Runs before anything is stored."""

import codecs
import json
import re
import unicodedata
from typing import BinaryIO

GEOJSON_TYPES = {
    "Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon",
    "GeometryCollection", "Feature", "FeatureCollection",
}  # fmt: skip

SIGNATURES = {
    "pdf": (b"%PDF-", "application/pdf"),
    "png": (b"\x89PNG\r\n\x1a\n", "image/png"),
    "jpg": (b"\xff\xd8\xff", "image/jpeg"),
    "jpeg": (b"\xff\xd8\xff", "image/jpeg"),
    "epw": (b"LOCATION,", "text/plain"),
}

ACCEPTED = "PDF, PNG, JPEG, CSV, GeoJSON or EPW"
MAX_NAME = 200


class FileRejected(Exception):
    """The message is safe to show to the user."""


def clean_filename(raw: str) -> str:
    name = re.split(r"[/\\]", raw)[-1]
    name = "".join(c for c in name if unicodedata.category(c) != "Cc").strip()
    stem, dot, extension = name.rpartition(".")
    if dot and len(name) > MAX_NAME:
        return stem[: MAX_NAME - len(extension) - 1] + dot + extension[:MAX_NAME]
    return name[:MAX_NAME]


def identify(name: str, file: BinaryIO) -> str:
    """Return the content type to store, or raise FileRejected. Leaves the file at its start."""
    extension = name.rpartition(".")[2].lower() if "." in name else ""
    try:
        file.seek(0)
        if extension in SIGNATURES:
            signature, content_type = SIGNATURES[extension]
            if file.read(len(signature)) != signature:
                raise FileRejected(f"This doesn't look like a real .{extension} file.")
            return content_type
        if extension == "csv":
            _check_csv(file)
            return "text/csv"
        if extension == "geojson":
            _check_geojson(file)
            return "application/geo+json"
        raise FileRejected(f"Upload a {ACCEPTED} file.")
    finally:
        file.seek(0)


def _check_csv(file: BinaryIO) -> None:
    decoder = codecs.getincrementaldecoder("utf-8")()
    empty = True
    try:
        while chunk := file.read(1 << 20):
            empty = False
            if b"\0" in chunk:
                raise FileRejected("This CSV contains binary data.")
            decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError as error:
        raise FileRejected("Save the CSV with UTF-8 encoding and try again.") from error
    if empty:
        raise FileRejected("This file is empty.")


def _check_geojson(file: BinaryIO) -> None:
    # ponytail: parses the whole file in memory, bounded by the upload limit. Stream it if that limit grows.
    try:
        data = json.load(file)
    except (ValueError, RecursionError) as error:
        raise FileRejected("This file isn't valid GeoJSON.") from error
    if not isinstance(data, dict) or data.get("type") not in GEOJSON_TYPES:
        raise FileRejected("This file isn't valid GeoJSON.")
