"""Flat tables of every cortical array and every array contact, as CSV and JSON
(``docs/formats.md``).

One row per array (:data:`ARRAY_COLUMNS`) and one per contact (:data:`ARRAY_CONTACT_COLUMNS`),
written by the build's table writers. Every value is read from the array file or
computed from it; a value the file gives as drawn, not stated, is listed in the row's ``drawn``
column. Standard library only.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from neurodevices.grids.spec import CorticalArray, grid_cells

__all__ = ["ARRAY_COLUMNS", "ARRAY_CONTACT_COLUMNS", "array_rows", "contact_rows"]

#: ``arrays.csv``: name and meaning of each column, in order.
ARRAY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "the array file's id"),
    ("name", "display name"),
    ("vendor", "manufacturer"),
    ("kind", "strip (one row) or grid"),
    ("models", "the manufacturer's model numbers, ' | '-separated"),
    ("num_contacts", "contacts on the array, both faces"),
    ("num_back", "contacts on the sheet's back (two-sided arrays), else 0"),
    ("rows", "rows of contacts, a row along x (per face)"),
    ("cols", "places per row"),
    ("pitch", "centre-to-centre distance along a row, mm"),
    ("row_pitch", "centre-to-centre distance between rows, mm; empty on a strip"),
    ("order", "how the numbers run (SCHEMA.md); empty when the file lists positions"),
    ("next_row", "+y or -y: the side of contact 1's row the next row lies on; empty otherwise"),
    ("exposed_diameter", "diameter of the exposed metal, mm"),
    ("disc_diameter", "diameter of the metal disc, mm (exposed_diameter when none is stated)"),
    ("exposed_area", "exposed metal area per contact, mm^2: stated, else a disc's"),
    ("exposed_area_stated", "true: exposed_area is the manufacturer's value"),
    ("contact_thickness", "thickness of the metal disc, mm"),
    ("cover", "sheet over the disc's rim, mm; empty when the disc is not wider"),
    ("contact_material", "as stated"),
    ("sheet_thickness", "mm"),
    ("sheet_material", "as stated; empty when not stated"),
    ("width", "the outline's extent along x, mm"),
    ("length", "the outline's extent along y, mm"),
    ("outline_area", "the outline's area, mm^2"),
    ("corner_radius", "the outline's corner radii, mm, '; '-separated from the (-x, -y) corner"),
    ("drawn", "the file's values that are drawn, not stated, ' | '-separated"),
    ("source", "every source the file cites, ' | '-separated"),
    ("note", "the array file's note"),
)

#: ``array_contacts.csv``: name and meaning of each column, in order.
ARRAY_CONTACT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("array_id", "the array file's id"),
    ("contact", "contact number as the device numbers it, from 1"),
    ("x", "centre in the array's frame, mm"),
    ("y", "centre in the array's frame, mm"),
    ("z", "centre in the array's frame, mm: 0 on the front, sheet_thickness on the back"),
    ("face", "front (faces -z, the brain) or back (faces +z)"),
    ("row", "row from contact 1's, from 1; empty when the file lists positions"),
    ("col", "place in the row from x = 0, from 1; empty when the file lists positions"),
    ("tail", "the tail (from 1, in the file's order) that carries it; empty when not stated"),
)


def _sources(array: CorticalArray) -> list[str]:
    return list(dict.fromkeys(item for items in array.sources.values() for item in items))


def array_rows(arrays: Sequence[CorticalArray]) -> list[dict[str, Any]]:
    """One row per array, keyed by :data:`ARRAY_COLUMNS`."""
    rows = []
    for a in arrays:
        x0, x1, y0, y1 = a.outline.bounds
        rows.append(
            {
                "id": a.id,
                "name": a.name,
                "vendor": a.vendor,
                "kind": a.kind,
                "models": list(a.models),
                "num_contacts": a.num_contacts,
                "num_back": len(a.layout.back),
                "rows": a.layout.rows,
                "cols": a.layout.cols,
                "pitch": a.layout.pitch,
                "row_pitch": a.layout.row_pitch,
                "order": a.layout.order,
                "next_row": a.layout.next_row,
                "exposed_diameter": a.contact.exposed_diameter,
                "disc_diameter": a.contact.disc_diameter,
                "exposed_area": a.contact.exposed_area_mm2,
                "exposed_area_stated": a.contact.exposed_area is not None,
                "contact_thickness": a.contact.thickness,
                "cover": a.contact.cover,
                "contact_material": a.contact.material,
                "sheet_thickness": a.sheet.thickness,
                "sheet_material": a.sheet.material,
                "width": x1 - x0,
                "length": y1 - y0,
                "outline_area": a.outline.area_mm2,
                "corner_radius": list(a.outline.corner_radii),
                "drawn": list(a.drawn),
                "source": _sources(a),
                "note": a.note,
            }
        )
    return rows


def contact_rows(arrays: Sequence[CorticalArray]) -> list[dict[str, Any]]:
    """One row per contact of every array, keyed by :data:`ARRAY_CONTACT_COLUMNS`; by array,
    then by contact number."""
    rows = []
    for a in arrays:
        layout = a.layout
        cells = None
        if layout.order is not None:
            cells = grid_cells(layout.rows, layout.cols, layout.order)
        tail_of = {n: i for i, t in enumerate(a.tails, start=1) for n in t.contacts or ()}
        for n, (x, y, z) in enumerate(a.coords_mm, start=1):
            rows.append(
                {
                    "array_id": a.id,
                    "contact": n,
                    "x": x,
                    "y": y,
                    "z": z,
                    "face": "back" if a.faces_back(n) else "front",
                    "row": None if cells is None else cells[n - 1][0] + 1,
                    "col": None if cells is None else cells[n - 1][1] + 1,
                    "tail": tail_of.get(n),
                }
            )
    return rows
