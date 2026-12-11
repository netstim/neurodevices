"""The axial layout of a lead, computed from its design keys."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from neurodevices.leads._layout import contact_spans, levels_of
from neurodevices.leads.spec import Lead, LeadSpecError, TemplateGeometry

__all__ = [
    "SectionDiameters",
    "contact_spans",
    "derive_template_geometry",
    "design_lead",
    "levels_of",
    "section_diameters",
]


@dataclass(frozen=True)
class SectionDiameters:
    """The diameter of each section of a lead along its axis, in mm."""

    #: The tip, whether or not it is a contact.
    tip: float
    #: Every contact except a tip contact.
    contact: float
    #: The insulation between two contacts.
    gap: float
    #: The lead above its last contact.
    body: float


def section_diameters(lead: Lead) -> SectionDiameters:
    """Each section's diameter; an unset one is ``lead_diameter``."""
    body = lead.lead_diameter
    return SectionDiameters(
        tip=lead.tip_diameter or body,
        contact=lead.contact_diameter or body,
        gap=lead.gap_diameter or body,
        body=body,
    )


def derive_template_geometry(lead: Lead) -> TemplateGeometry:
    """The template points of a non-directional lead, laid out by :func:`contact_spans`.

    Contact ``i`` sits on the axis at its span's centre; ``head`` is contact 1, ``tail`` contact 4
    (the last contact on a shorter lead), and ``x``/``y`` sit ``lead_diameter / 2`` off the axis at
    ``head``'s height. A check on the stored points, never their source: it reproduces every
    stored non-directional lead with at least 2 contacts, apart from the marker points of three
    (``test_derived_template_geometry_reproduces_the_stored_points``).

    Raises :class:`~neurodevices.leads.LeadSpecError` for a directional or levelled lead, whose
    segmented contacts are chiral and cannot be derived, and for fewer than 2 contacts.
    """
    if lead.directional or lead.levels:
        raise LeadSpecError(
            f"{lead.id}: directional or levelled: a segmented lead's contact "
            "coordinates are stored, never derived"
        )
    if lead.num_contacts < 2:
        raise LeadSpecError(
            f"{lead.id}: {lead.num_contacts} contact(s); its template geometry "
            "cannot be derived from fewer than 2"
        )
    spacing = lead.contact_spacing
    if isinstance(spacing, tuple) and len(spacing) != lead.num_contacts - 1:
        raise LeadSpecError(
            f"{lead.id}: contact_spacing has {len(spacing)} gaps for {lead.num_contacts} contacts; "
            "a spacing vector needs one per adjacent pair"
        )
    coords = tuple((0.0, 0.0, round((z0 + z1) / 2.0, 9)) for z0, z1 in contact_spans(lead))
    head = coords[0]
    radius = lead.lead_diameter / 2.0
    return TemplateGeometry(
        coords_mm=coords,
        head_position=head,
        tail_position=coords[min(3, len(coords) - 1)],
        x_position=(radius, 0.0, head[2]),
        y_position=(0.0, radius, head[2]),
    )


def design_lead(
    lead_id: str,
    name: str,
    *,
    num_contacts: int,
    contact_spacing: float | Sequence[float],
    contact_length: float,
    lead_diameter: float,
    tip_length: float,
    contact_diameter: float | None = None,
    tip_diameter: float | None = None,
    gap_diameter: float | None = None,
    tip_is_contact: bool = False,
) -> Lead:
    """A non-directional lead that no device file holds, from its design keys alone: a model
    another tool defines (a case of Lead-DBS's ``ea_resolve_elspec.m``). Its template points are
    :func:`derive_template_geometry`'s; it has no vendor, group, source or note.

    Raises :class:`~neurodevices.leads.LeadSpecError` where :func:`derive_template_geometry`
    does: fewer than 2 contacts, or a spacing vector without one gap per adjacent pair.
    """
    spacing = (
        float(contact_spacing)
        if isinstance(contact_spacing, int | float)
        else tuple(float(gap) for gap in contact_spacing)
    )
    origin = (0.0, 0.0, 0.0)
    lead = Lead(
        id=lead_id,
        name=name,
        vendor="",
        group="",
        num_contacts=num_contacts,
        contact_spacing=spacing,
        contact_length=contact_length,
        lead_diameter=lead_diameter,
        tip_length=tip_length,
        template=TemplateGeometry((), origin, origin, origin, origin),
        contact_diameter=contact_diameter,
        tip_diameter=tip_diameter,
        gap_diameter=gap_diameter,
        tip_is_contact=tip_is_contact,
    )
    return replace(lead, template=derive_template_geometry(lead))
