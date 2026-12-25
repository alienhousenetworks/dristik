"""CSV writing for customer exports."""
from __future__ import annotations

import csv
from typing import Any


class SafeCsvWriter:
    """csv.writer that neutralises spreadsheet formulas.

    Titles, headings and URLs come from the audited site; a cell such as ``=HYPERLINK(...)`` would run
    when the customer opens the export in Excel or Sheets.
    """

    def __init__(self, stream: Any):
        self._writer = csv.writer(stream, quoting=csv.QUOTE_MINIMAL)

    @staticmethod
    def _cell(value: Any) -> Any:
        if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
            try:
                float(value)
            except ValueError:
                return "'" + value
        return value

    def writerow(self, row: Any) -> None:
        self._writer.writerow([self._cell(v) for v in row])
