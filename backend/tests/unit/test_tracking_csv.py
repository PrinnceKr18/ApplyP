"""The tracker's CSV must never carry a spreadsheet formula (CSV injection)."""

import csv
import io
import uuid
from datetime import UTC, datetime

from app.services.tracking import CSV_COLUMNS, Row, csv_lines, safe_cell


def test_cells_that_a_spreadsheet_would_run_are_quoted() -> None:
    for bad in ("=1+1", "+91 98765", "-2", "@SUM(A1)", "\t=x", "\r=x"):
        assert safe_cell(bad).startswith("'")
    assert safe_cell("Acme Labs") == "Acme Labs"
    assert safe_cell(None) == "" and safe_cell(3) == "3"


def test_csv_rows() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    row = Row(uuid.uuid4(), None, "SDE, Backend", '=HYPERLINK("x")', "Pune", "Added by you",
              "interview", now, "manual", now, None, 2)  # fmt: skip
    text = "".join(csv_lines([row], {row.id: "https://example.com/apply"}))
    assert text.startswith("\ufeff")
    header, line = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    assert header == CSV_COLUMNS
    assert line[:5] == ['\'=HYPERLINK("x")', "SDE, Backend", "Pune", "Added by you", "Interview"]
    assert line[5:8] == ["2026-12-01", "You", "2026-12-01"]
