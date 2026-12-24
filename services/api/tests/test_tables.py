import csv

import pytest

from worker.engines.tables import write


@pytest.mark.parametrize("name", ['=HYPERLINK("http://x")', "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", " =1"])
def test_names_from_customers_can_never_run_as_spreadsheet_formulas(tmp_path, name):
    write(tmp_path / "a.csv", ["room", name], [[name, -1.5]])
    with (tmp_path / "a.csv").open(newline="") as file:
        head, row = csv.reader(file)
    assert row == ["'" + name, "-1.5"]  # shown as typed, and real negative numbers stay numbers
    assert head[1] == "'" + name


def test_ordinary_names_are_left_alone(tmp_path):
    write(tmp_path / "a.csv", ["room"], [["Living room = kitchen"], ["बैठक"]])
    assert (tmp_path / "a.csv").read_text().splitlines() == ["room", "Living room = kitchen", "बैठक"]
