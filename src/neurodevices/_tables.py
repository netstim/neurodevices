"""Rows of any family as CSV and JSON tables (``docs/formats.md``, "Tables"). Standard library
only."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Sequence
from typing import Any

from neurodevices import __version__

TABLE_FORMAT_VERSION = 1


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        sep = "; " if value and isinstance(value[0], float) else " | "
        return sep.join(_cell(v) for v in value)
    return str(value)


def table_csv(rows: Sequence[dict[str, Any]], columns: Sequence[tuple[str, str]]) -> bytes:
    """``rows`` as CSV: a header line of column names, then one line per row in column order;
    RFC 4180 quoting where needed, ``\\n`` line ends, UTF-8. ``true``/``false`` for flags, an
    empty cell for no value, lists joined (numbers by ``; ``, text by `` | ``)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    names = [name for name, _ in columns]
    writer.writerow(names)
    for row in rows:
        writer.writerow([_cell(row[name]) for name in names])
    return buffer.getvalue().encode("utf-8")


def table_json(
    name: str, rows: Sequence[dict[str, Any]], columns: Sequence[tuple[str, str]]
) -> bytes:
    """``rows`` as JSON: ``{"format": "neurodevices.table", "format_version", "table",
    "neurodevices_version", "columns": [{"name", "meaning"}], "rows": [{column: value}]}``,
    lists kept as lists, no value as ``null``, an open marker end as the string ``"inf"``."""

    def value(v: Any) -> Any:
        if isinstance(v, float) and math.isinf(v):
            return "inf"
        return v

    document = {
        "format": "neurodevices.table",
        "format_version": TABLE_FORMAT_VERSION,
        "table": name,
        "neurodevices_version": __version__,
        "columns": [{"name": n, "meaning": m} for n, m in columns],
        "rows": [{n: value(row[n]) for n, _ in columns} for row in rows],
    }
    return (json.dumps(document, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
