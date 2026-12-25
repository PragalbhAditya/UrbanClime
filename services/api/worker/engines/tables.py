"""CSV files for people to open in a spreadsheet."""

import csv
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO


def _safe(cell: object) -> object:
    """Spreadsheets run text that starts like a formula. A quote in front makes them show it instead."""
    if isinstance(cell, str) and cell.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + cell
    return cell


def write(path: Path, header: Iterable[object], rows: Iterable[Iterable[object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        write_to(file, header, rows)


def write_to(file: TextIO, header: Iterable[object], rows: Iterable[Iterable[object]]) -> None:
    out = csv.writer(file)
    out.writerow([_safe(cell) for cell in header])
    out.writerows([_safe(cell) for cell in row] for row in rows)
