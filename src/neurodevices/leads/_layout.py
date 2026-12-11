"""The layout of a lead: its levels, their spans along the axis, the segments' azimuths and
where the drawn shaft ends.

Kept apart from :mod:`neurodevices.leads.geometry` so the loader (:mod:`neurodevices.leads.spec`)
can check a file against it without importing the module that imports the loader;
:mod:`~neurodevices.leads.geometry`, :mod:`~neurodevices.leads.spec` and
:mod:`~neurodevices.leads.mesh` re-export these functions. Standard library only.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neurodevices.leads.spec import Lead, Vec3

__all__ = [
    "SHAFT_PAST_MM",
    "SHAFT_TOP_MM",
    "azimuth_deg",
    "contact_spans",
    "levels_of",
    "segment_azimuths",
    "shaft_top",
]

#: Where the drawn shaft ends, in mm from the tip: the median length of Lead-DBS 3.2.1's meshes.
SHAFT_TOP_MM = 70.0
#: How far the shaft runs past the highest contact or marker end when that is above
#: :data:`SHAFT_TOP_MM`.
SHAFT_PAST_MM = 5.0


def azimuth_deg(point: Vec3) -> float:
    """``point``'s angle about the lead's axis in degrees, from ``+x`` towards ``+y``."""
    return math.degrees(math.atan2(point[1], point[0]))


def levels_of(lead: Lead) -> list[list[int]]:
    """Contacts grouped into levels, defaulting to one per level."""
    if lead.levels:
        return [list(level) for level in lead.levels]
    return [[i] for i in range(1, lead.num_contacts + 1)]


def _gap_after(lead: Lead, contact: int) -> float:
    """The axial gap after ``contact``. A spacing vector has one gap per adjacent contact pair;
    no packaged lead is both vector-spaced and levelled. A vector too short for a lead built
    without the loader (one gap per level, say) reuses its last entry, an empty one gives 0."""
    spacing = lead.contact_spacing
    if not isinstance(spacing, tuple):
        return spacing
    if not spacing:
        return 0.0
    return spacing[min(contact - 1, len(spacing) - 1)]


def contact_spans(lead: Lead) -> list[tuple[float, float]]:
    """The ``(z0, z1)`` span of each level along the lead, distal tip at ``z = 0``.

    An inactive tip pushes the first contact up to ``tip_length``; a tip that is a contact spans
    ``0..tip_length`` itself. Every later level is ``contact_length`` long and starts after the
    gap for its pair (:func:`_gap_after`).
    """
    spans: list[tuple[float, float]] = []
    z = 0.0 if lead.tip_is_contact else lead.tip_length
    previous_last: int | None = None
    for level in levels_of(lead):
        if previous_last is not None:
            z += _gap_after(lead, previous_last)
        tip_contact = previous_last is None and lead.tip_is_contact
        height = lead.tip_length if tip_contact else lead.contact_length
        spans.append((z, z + height))
        z += height
        previous_last = level[-1]
    return spans


def segment_azimuths(lead: Lead) -> dict[int, float]:
    """The azimuth in degrees of each segmented contact (a contact sharing its level), by number,
    read from ``coords_mm``."""
    coords = lead.template.coords_mm
    return {
        k: azimuth_deg(coords[k - 1]) for level in levels_of(lead) if len(level) > 1 for k in level
    }


def shaft_top(lead: Lead, shaft_top_mm: float = SHAFT_TOP_MM) -> float:
    """Where the drawn shaft ends: ``shaft_top_mm``, or :data:`SHAFT_PAST_MM` past the highest
    contact or finite marker end (an open-ended piece's start) when that is higher."""
    top = contact_spans(lead)[-1][1]
    for piece in lead.marker:
        top = max(top, piece.z1 if math.isfinite(piece.z1) else piece.z0)
    return max(shaft_top_mm, top + SHAFT_PAST_MM)
