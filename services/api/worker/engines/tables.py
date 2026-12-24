"""CSV files for people to open in a spreadsheet."""

import csv
from collections.abc import Iterable
from pathlib import Path


def _safe(cell: object) -> object:
    """Spreadsheets run text that starts like a formula. A quote in front makes them show it instead."""
    if isinstance(cell, str) and cell.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + cell
    return cell


def write(path: Path, header: Iterable[object], rows: Iterable[Iterable[object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        out = csv.writer(file)
        out.writerow([_safe(cell) for cell in header])
        out.writerows([_safe(cell) for cell in row] for row in rows)
