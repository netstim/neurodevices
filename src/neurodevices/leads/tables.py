"""Flat tables of every lead and every contact, as CSV and JSON (``docs/formats.md``).

One row per lead (:data:`LEAD_COLUMNS`) and one per contact (:data:`CONTACT_COLUMNS`), in a fixed
column order. Every value is read from the lead file or computed from it; numbers are written
with Python's ``repr``, so each reads back to the identical double. Standard library only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from neurodevices._tables import TABLE_FORMAT_VERSION, table_csv, table_json
from neurodevices.leads._layout import contact_spans, levels_of
from neurodevices.leads.geometry import section_diameters
from neurodevices.leads.spec import Lead, azimuth_deg

__all__ = [
    "CONTACT_COLUMNS",
    "LEAD_COLUMNS",
    "TABLE_FORMAT_VERSION",
    "contact_rows",
    "lead_rows",
    "table_csv",
    "table_json",
]

#: ``tables/leads.csv``: name and meaning of each column, in order.
LEAD_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "the lead file's id"),
    ("name", "display name"),
    ("vendor", "manufacturer"),
    ("group", "finer group within the vendor"),
    ("num_contacts", "contacts on the lead"),
    ("num_levels", "levels along the axis (a ring is a level of one)"),
    ("directional", "true: segmented contacts"),
    ("tip_is_contact", "true: the tip is contact 1"),
    ("lead_diameter", "body diameter, mm"),
    ("contact_diameter", "contact diameter, mm (lead_diameter unless stepped)"),
    ("tip_diameter", "tip diameter, mm (lead_diameter unless stepped)"),
    ("gap_diameter", "diameter between contacts, mm (lead_diameter unless stepped)"),
    ("contact_length", "axial length of one contact, mm"),
    ("tip_length", "axial length of the tip, mm (contact 1 when tip_is_contact)"),
    ("contact_spacing", "edge-to-edge gap, mm; a list (';'-separated) has one per adjacent pair"),
    ("array_start", "distal edge of the first level, mm from the tip"),
    ("array_end", "proximal edge of the last level, mm from the tip"),
    ("array_span", "array_end - array_start, mm"),
    ("segment_arc", "angular width of a segment, degrees; empty when not directional"),
    ("marker_position", "tip to orientation marker, mm; empty when not directional"),
    ("marker_start", "distal end of the marker's first piece, mm; empty without a marker"),
    ("marker_end", "proximal end of its last piece, mm; inf: runs up the shaft"),
    ("source", "the lead file's sources, ' | '-separated"),
    ("note", "the lead file's note"),
)

#: ``tables/contacts.csv``: name and meaning of each column, in order.
CONTACT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("lead_id", "the lead file's id"),
    ("contact", "contact number as the device numbers it, from 1"),
    ("level", "level from the tip, from 1"),
    ("kind", "tip (the tip is this contact), ring, or segment"),
    ("x", "centre in the lead's frame (coords_mm), mm"),
    ("y", "centre in the lead's frame (coords_mm), mm"),
    ("z", "centre in the lead's frame (coords_mm), mm"),
    ("z0", "distal edge, mm from the tip"),
    ("z1", "proximal edge, mm from the tip"),
    ("length", "z1 - z0, mm"),
    ("diameter", "outer diameter, mm"),
    ("azimuth", "centre angle from +x towards +y, degrees; empty for a ring or tip"),
    ("arc", "angular width, degrees (360 for a ring or tip)"),
    (
        "area",
        "outer surface as drawn from the lead file, mm^2: side, domed tip, and steps not covered"
        " by a neighbour; not a manufacturer-stated area",
    ),
)


def _sections(lead: Lead) -> list[tuple[float, float, float]]:
    """``(z0, z1, radius)`` of each axial section from the tip up, the shaft last (its top is
    not needed)."""
    d = section_diameters(lead)
    spans = contact_spans(lead)
    out: list[tuple[float, float, float]] = []
    if not lead.tip_is_contact and lead.tip_length > 0.0:
        out.append((0.0, lead.tip_length, d.tip / 2.0))
    for i, (z0, z1) in enumerate(spans):
        tip_contact = i == 0 and lead.tip_is_contact
        out.append((z0, z1, (d.tip if tip_contact else d.contact) / 2.0))
        if i + 1 < len(spans) and spans[i + 1][0] > z1:
            out.append((z1, spans[i + 1][0], d.gap / 2.0))
    out.append((spans[-1][1], math.inf, d.body / 2.0))
    return out


def _contact_area(lead: Lead, level: int, arc: float) -> float:
    """The outer surface in mm² of one contact on level ``level`` (0-based) covering ``arc``
    degrees: its side, a domed tip as :func:`~neurodevices.leads.mesh.lead_mesh` draws it
    (a spherical cap of height ``min(radius, length)``, then a cylinder), and each end's
    annulus where the section across it is narrower."""
    sections = _sections(lead)
    z0, z1 = contact_spans(lead)[level]
    at = next(i for i, s in enumerate(sections) if s[0] == z0 and s[1] == z1)
    radius = sections[at][2]
    length = z1 - z0
    fraction = arc / 360.0
    domed = at == 0 and z0 == 0.0 and len(levels_of(lead)[level]) == 1
    if domed and length > 0.0:
        height = min(radius, length)
        sphere = (radius**2 + height**2) / (2.0 * height)
        side = 2.0 * math.pi * sphere * height + 2.0 * math.pi * radius * (length - height)
    else:
        side = 2.0 * math.pi * radius * length
    steps = 0.0
    for neighbour in (at - 1, at + 1):
        across = sections[neighbour][2] if 0 <= neighbour < len(sections) else 0.0
        if neighbour < 0 and domed:
            continue  # the dome closes the tip
        if across < radius:
            steps += math.pi * (radius**2 - across**2)
    return fraction * (side + steps)


def lead_rows(leads: Sequence[Lead]) -> list[dict[str, Any]]:
    """One row per lead, keyed by :data:`LEAD_COLUMNS`."""
    rows = []
    for lead in leads:
        d = section_diameters(lead)
        spans = contact_spans(lead)
        spacing = lead.contact_spacing
        rows.append(
            {
                "id": lead.id,
                "name": lead.name,
                "vendor": lead.vendor,
                "group": lead.group,
                "num_contacts": lead.num_contacts,
                "num_levels": len(spans),
                "directional": lead.directional,
                "tip_is_contact": lead.tip_is_contact,
                "lead_diameter": d.body,
                "contact_diameter": d.contact,
                "tip_diameter": d.tip,
                "gap_diameter": d.gap,
                "contact_length": lead.contact_length,
                "tip_length": lead.tip_length,
                "contact_spacing": list(spacing) if isinstance(spacing, tuple) else spacing,
                "array_start": spans[0][0],
                "array_end": spans[-1][1],
                "array_span": spans[-1][1] - spans[0][0],
                "segment_arc": lead.segment_arc,
                "marker_position": lead.marker_position,
                "marker_start": lead.marker[0].z0 if lead.marker else None,
                "marker_end": lead.marker[-1].z1 if lead.marker else None,
                "source": list(lead.source),
                "note": lead.note,
            }
        )
    return rows


def contact_rows(leads: Sequence[Lead]) -> list[dict[str, Any]]:
    """One row per contact of every lead, keyed by :data:`CONTACT_COLUMNS`; by lead, then by
    contact number."""
    rows = []
    for lead in leads:
        d = section_diameters(lead)
        spans = contact_spans(lead)
        by_contact: dict[int, dict[str, Any]] = {}
        for level_index, level in enumerate(levels_of(lead)):
            z0, z1 = spans[level_index]
            tip = level_index == 0 and lead.tip_is_contact
            for k in level:
                x, y, z = lead.template.coords_mm[k - 1]
                segment = len(level) > 1
                assert not segment or lead.segment_arc is not None
                arc = lead.segment_arc if segment and lead.segment_arc is not None else 360.0
                by_contact[k] = {
                    "lead_id": lead.id,
                    "contact": k,
                    "level": level_index + 1,
                    "kind": "segment" if segment else ("tip" if tip else "ring"),
                    "x": x,
                    "y": y,
                    "z": z,
                    "z0": z0,
                    "z1": z1,
                    "length": z1 - z0,
                    "diameter": d.tip if tip else d.contact,
                    "azimuth": azimuth_deg((x, y, z)) if segment else None,
                    "arc": arc,
                    "area": _contact_area(lead, level_index, arc),
                }
        rows += [by_contact[k] for k in sorted(by_contact)]
    return rows
