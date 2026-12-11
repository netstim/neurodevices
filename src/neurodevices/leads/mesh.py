"""Triangle meshes of a lead, built from its file, in the lead's own frame.

The frame is the one the lead's coordinates are stored in (``SCHEMA.md``): the tip at ``z = 0``,
the axis along ``+z``, ``+y`` towards the orientation marker. :func:`lead_mesh` returns the lead
as :class:`Part` s, each a closed solid with outward-facing triangles:

- one per contact, in the device's numbering: a ring, or a segment ``segment_arc`` wide centred
  on its contact's azimuth in ``coords_mm``; a tip that is a contact is domed;
- one per marker piece (``marker`` in the file), centred on its ``facing`` contact's azimuth,
  or, for a tapered piece, with its straight edge at ``edge`` from that azimuth;
- the insulation: the tip (domed, when it is not a contact), the gaps between levels, the gaps
  between the segments of a level, the shaft and the shaft beside the marker.

Each part lists the faces on the lead's outer surface first (:attr:`Part.outer_count`), so a
viewer can draw the lead's skin without the walls and caps between parts.

At every height the parts cover the whole circumference once. Contacts follow the axial layout of
:func:`~neurodevices.leads.contact_spans` and the radii of
:func:`~neurodevices.leads.section_diameters`; the shaft runs to :data:`SHAFT_TOP_MM`, or further
when a contact or the marker reaches higher. :func:`lead_sections` is that layout without the
triangles; :mod:`neurodevices.leads.cad` builds its exact solids from it. Place the parts with
:mod:`neurodevices.leads.place`. Colours are the consumer's: a part only has a ``kind``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from neurodevices.leads._layout import SHAFT_PAST_MM, SHAFT_TOP_MM, segment_azimuths, shaft_top
from neurodevices.leads.geometry import contact_spans, levels_of, section_diameters
from neurodevices.leads.spec import Lead, MarkerPiece

__all__ = [
    "DEFAULT_RESOLUTION",
    "SHAFT_PAST_MM",
    "SHAFT_TOP_MM",
    "Band",
    "MarkerArc",
    "Part",
    "PartKind",
    "Section",
    "dome",
    "lead_bands",
    "lead_mesh",
    "lead_sections",
    "marker_arcs",
    "segment_azimuths",
    "shaft_top",
]

PartKind = Literal["contact", "marker", "insulation"]

#: Facets around a full circle; an arc gets its share, at least one.
DEFAULT_RESOLUTION = 72

_EPS = 1e-9


@dataclass(frozen=True, eq=False)
class Part:
    """One closed solid of a lead (or, for a marker piece crossing a change of radius, several).

    ``index`` is 1-based within ``kind``: a contact's is its number on the device, a marker
    piece's its place in the file's ``marker`` list, an insulation piece's its place from the
    tip up.

    ``faces[:outer_count]`` are the part's share of the lead's outer surface: its side, the step
    where it is wider than the part across a cap (an annulus), and a cap nothing lies across
    (the shaft's top). The rest lie inside the lead: caps against a part as wide or wider, the
    inner disc of a step, and the walls from a segment's or marker piece's edges to the axis.
    The outer faces of all parts together close the lead's surface.
    """

    kind: PartKind
    index: int
    #: ``(N, 3)`` float64, mm, in the lead's frame.
    vertices: NDArray[np.float64]
    #: ``(M, 3)`` int64 indices into ``vertices``, counterclockwise seen from outside; the outer
    #: faces first.
    faces: NDArray[np.int64]
    #: How many of ``faces``, from the first, lie on the lead's outer surface.
    outer_count: int
    #: A marker piece printed on the insulation (``stripe = true``): ink, not metal.
    stripe: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.outer_count <= len(self.faces):
            raise ValueError(f"outer_count {self.outer_count} of {len(self.faces)} faces")


@dataclass(frozen=True)
class MarkerArc:
    """A marker piece as drawn: finite ``z1`` and its angles resolved."""

    piece: MarkerPiece
    z0: float
    #: ``piece.z1``, or the shaft's top for an open-ended piece.
    z1: float
    #: The azimuth of the contact the piece faces, in degrees; ``None`` for a full ring.
    centre_deg: float | None

    def span_at(self, z: float) -> tuple[float, float]:
        """The ``(start, end)`` azimuths in degrees the piece covers at height ``z``."""
        if self.centre_deg is None:
            return 0.0, 360.0
        return self.piece.span_at(self.centre_deg, z)

    def centre_at(self, z: float) -> float | None:
        """The middle of the piece's span at height ``z``: ``centre_deg`` unless it tapers."""
        if self.centre_deg is None or self.piece.edge is None:
            return self.centre_deg
        start, end = self.span_at(z)
        return (start + end) / 2.0


def marker_arcs(lead: Lead, shaft_top_mm: float = SHAFT_TOP_MM) -> list[MarkerArc]:
    """``lead``'s marker pieces as drawn, in file order."""
    top = shaft_top(lead, shaft_top_mm)
    azimuths = segment_azimuths(lead)
    return [
        MarkerArc(
            piece=p,
            z0=p.z0,
            z1=min(p.z1, top),
            centre_deg=None if p.facing is None else azimuths[p.facing],
        )
        for p in lead.marker
    ]


# --- solids ----------------------------------------------------------------------------------


class _Builder:
    """Collects solids of revolution, each closed, into one vertex and face list, each face
    marked as on the lead's outer surface or inside the lead."""

    def __init__(self) -> None:
        self.vertices: list[tuple[float, float, float]] = []
        self.faces: list[tuple[int, int, int]] = []
        self.outer: list[bool] = []

    def _add(self, x: float, y: float, z: float) -> int:
        self.vertices.append((x, y, z))
        return len(self.vertices) - 1

    def _tri(self, a: int, b: int, c: int, outer: bool = False) -> None:
        if a != b and b != c and a != c:
            self.faces.append((a, b, c))
            self.outer.append(outer)

    def _ring(self, radius: float, z: float, angles: Sequence[float]) -> list[int]:
        return [self._add(radius * math.cos(a), radius * math.sin(a), z) for a in angles]

    def solid(
        self,
        profile: Sequence[tuple[float, float]],
        spans: Sequence[tuple[float, float]],
        facets: int,
        *,
        below: float = 0.0,
        above: float = 0.0,
    ) -> None:
        """Revolve ``profile`` (``(r, z)`` rows, ``z`` increasing) about the axis, row ``i`` from
        ``spans[i][0]`` to ``spans[i][1]`` degrees in ``facets`` steps, and close it: caps at
        both ends (a row at ``r = 0`` or of no width closes itself) and, for less than a full
        turn, a wall from each edge to the axis.

        ``below`` and ``above`` are the radius of the lead across the bottom and the top cap
        (``0``: nothing there). The side is outer surface; so is a cap's ring outside that
        radius, which is split off as an annulus; the rest of a cap and the walls are inside the
        lead.
        """
        full = all(end - start >= 360.0 - _EPS for start, end in spans)
        columns = facets if full else facets + 1
        axis = [self._add(0.0, 0.0, z) for _, z in profile]
        grid: list[list[int]] = []
        angles_of: list[list[float]] = []
        for i, ((r, z), (start, end)) in enumerate(zip(profile, spans, strict=True)):
            angles = [math.radians(start + (end - start) * j / facets) for j in range(columns)]
            angles_of.append(angles)
            if r == 0.0:
                grid.append([axis[i]] * columns)
            elif end - start <= _EPS:  # the point of a tapered piece
                grid.append(self._ring(r, z, angles[:1]) * columns)
            else:
                grid.append(self._ring(r, z, angles))

        def nxt(j: int) -> int:
            return (j + 1) % columns if full else j + 1

        for i in range(len(profile) - 1):
            low, high = grid[i], grid[i + 1]
            for j in range(facets):
                self._tri(low[j], low[nxt(j)], high[nxt(j)], True)
                self._tri(low[j], high[nxt(j)], high[j], True)

        def step(row: int, across: float) -> list[int] | None:
            """The inner ring of row ``row``'s cap where the lead across it is narrower, but not
            absent: the cap is then an outer annulus and an inner disc."""
            r, z = profile[row]
            start, end = spans[row]
            if not _EPS < across < r - _EPS or end - start <= _EPS:
                return None
            return self._ring(across, z, angles_of[row])

        bottom = step(0, below) if profile[0][0] > 0.0 else None
        top = step(-1, above) if profile[-1][0] > 0.0 else None
        if profile[0][0] > 0.0:
            rim, open_cap = grid[0], below <= _EPS
            for j in range(facets):
                if bottom is None:
                    self._tri(axis[0], rim[nxt(j)], rim[j], open_cap)
                    continue
                self._tri(bottom[j], rim[nxt(j)], rim[j], True)
                self._tri(bottom[j], bottom[nxt(j)], rim[nxt(j)], True)
                self._tri(axis[0], bottom[nxt(j)], bottom[j])
        if profile[-1][0] > 0.0:
            rim, open_cap = grid[-1], above <= _EPS
            for j in range(facets):
                if top is None:
                    self._tri(axis[-1], rim[j], rim[nxt(j)], open_cap)
                    continue
                self._tri(top[j], rim[j], rim[nxt(j)], True)
                self._tri(top[j], rim[nxt(j)], top[nxt(j)], True)
                self._tri(axis[-1], top[j], top[nxt(j)])
        if not full:
            if bottom is not None:  # the walls' bottom edges run through the step's ring
                self._tri(axis[0], bottom[0], grid[0][0])
                self._tri(axis[0], grid[0][facets], bottom[facets])
            if top is not None:
                self._tri(axis[-1], grid[-1][0], top[0])
                self._tri(axis[-1], top[facets], grid[-1][facets])
            for i in range(len(profile) - 1):
                if grid[i + 1][0] == grid[i + 1][facets] != axis[i + 1] or (
                    spans[i + 1][1] - spans[i + 1][0] >= 360.0 - _EPS
                ):
                    # The row above is a tapered piece's point, where both walls meet: split
                    # each wall along the other diagonal, or the two would share a triangle.
                    # The insulation beside it closes to a full turn there and splits its walls
                    # the same way, so the two meet on the same (twisted) wall.
                    self._tri(axis[i], grid[i][0], axis[i + 1])
                    self._tri(grid[i][0], grid[i + 1][0], axis[i + 1])
                    self._tri(axis[i], axis[i + 1], grid[i][facets])
                    self._tri(axis[i + 1], grid[i + 1][facets], grid[i][facets])
                    continue
                self._tri(axis[i], grid[i][0], grid[i + 1][0])
                self._tri(axis[i], grid[i + 1][0], axis[i + 1])
                self._tri(axis[i], grid[i + 1][facets], grid[i][facets])
                self._tri(axis[i], axis[i + 1], grid[i + 1][facets])

    def arrays(self) -> tuple[NDArray[np.float64], NDArray[np.int64], int]:
        """The vertices the faces use, the faces renumbered to them with the outer faces first
        (otherwise in the order they were added), and how many faces are outer."""
        faces = np.asarray(self.faces, dtype=np.int64).reshape(-1, 3)
        outer = np.asarray(self.outer, dtype=bool)
        faces = np.concatenate([faces[outer], faces[~outer]])
        used, inverse = np.unique(faces, return_inverse=True)
        vertices = np.asarray(self.vertices, dtype=np.float64).reshape(-1, 3)[used]
        return vertices, inverse.reshape(-1, 3).astype(np.int64), int(outer.sum())


def _facets(arc: float, resolution: int) -> int:
    return max(1, math.ceil(arc / 360.0 * resolution - _EPS))


def dome(radius: float, z1: float) -> tuple[float, float]:
    """A domed tip of ``radius`` from ``z = 0`` to ``z1``: the height of its spherical cap,
    ``min(radius, z1)`` (a hemisphere when the tip is at least as long as its radius), and the
    sphere's radius. The sphere's centre is on the axis at ``z`` = its radius; above the cap the
    tip is a cylinder up to ``z1``."""
    height = min(radius, z1)
    return height, (radius**2 + height**2) / (2.0 * height)


def _dome(radius: float, z1: float, rings: int) -> list[tuple[float, float]]:
    """The profile of a tip from ``z = 0`` to ``z1`` (:func:`dome`), ``rings`` rows on the cap."""
    height, sphere = dome(radius, z1)
    top_angle = math.acos((sphere - height) / sphere)
    profile = [(0.0, 0.0)]
    for i in range(1, rings + 1):
        angle = top_angle * i / rings
        profile.append((sphere * math.sin(angle), sphere - sphere * math.cos(angle)))
    profile[-1] = (radius, height)  # exact, whatever the rounding
    if z1 - height > _EPS:
        profile.append((radius, z1))
    return profile


def _complement(arcs: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """The parts of the circle no ``(start, end)`` arc in degrees covers, as ``(start, end)``."""
    if not arcs:
        return [(0.0, 360.0)]
    ordered = sorted((start % 360.0, start % 360.0 + (end - start)) for start, end in arcs)
    gaps: list[tuple[float, float]] = []
    for (_, end), (start, _) in zip(
        ordered, [*ordered[1:], (ordered[0][0] + 360.0, 0.0)], strict=True
    ):
        if start - end > _EPS:
            gaps.append((end, start))
    return gaps


@dataclass(frozen=True)
class Band:
    """An axial section of a lead at one radius: a level of contacts, or insulation."""

    z0: float
    z1: float
    radius: float
    #: The level's contacts for a contact band; empty for insulation.
    level: tuple[int, ...]
    #: The band starts at the tip and is rounded there (:func:`dome`).
    domed: bool


def lead_bands(lead: Lead, shaft_top_mm: float = SHAFT_TOP_MM) -> list[Band]:
    """The lead's axial sections from the tip to :func:`shaft_top`, each at one radius: the
    inactive tip, each level, the gap after it, and the shaft."""
    top = shaft_top(lead, shaft_top_mm)
    d = section_diameters(lead)
    spans = contact_spans(lead)
    bands: list[Band] = []
    if not lead.tip_is_contact and lead.tip_length > _EPS:
        bands.append(Band(0.0, lead.tip_length, d.tip / 2.0, (), True))
    levels = levels_of(lead)
    for i, (level, (z0, z1)) in enumerate(zip(levels, spans, strict=True)):
        tip_contact = i == 0 and lead.tip_is_contact
        radius = (d.tip if tip_contact else d.contact) / 2.0
        domed = not bands and z0 < _EPS and len(level) == 1
        bands.append(Band(z0, z1, radius, tuple(level), domed))
        if i + 1 < len(spans) and spans[i + 1][0] - z1 > _EPS:
            bands.append(Band(z1, spans[i + 1][0], d.gap / 2.0, (), False))
    bands.append(Band(spans[-1][1], top, d.body / 2.0, (), False))
    return bands


@dataclass(frozen=True)
class Section:
    """One piece of the layout: part of a band between two heights and two azimuths.

    A contact is one section; a marker piece is one per band it crosses; insulation is one per
    angular gap of each band (between segments, beside a marker piece) and one per band it
    fills. A tapered marker piece's section and the insulation beside it carry the piece
    (``taper``); their azimuths change with height (:meth:`span_at`).
    """

    kind: PartKind
    #: The contact's number, the marker piece's place in the file, or the insulation section's
    #: place from the tip up (as :attr:`Part.index`).
    index: int
    band: Band
    z0: float
    z1: float
    #: ``(start, end)`` azimuths in degrees, ``start < end``; at ``z0`` for a tapered piece.
    a0: float
    a1: float
    #: The tapered marker piece this section is, or is the insulation beside; else ``None``.
    taper: MarkerArc | None = None

    def span_at(self, z: float) -> tuple[float, float]:
        """The ``(start, end)`` azimuths in degrees the section covers at height ``z``."""
        if self.taper is None:
            return self.a0, self.a1
        start, end = self.taper.span_at(z)
        return (start, end) if self.kind == "marker" else (end, start + 360.0)


def lead_sections(lead: Lead, shaft_top_mm: float = SHAFT_TOP_MM) -> list[Section]:
    """``lead`` cut into :class:`Section` s, from the tip up, that cover each height's whole
    circumference once: the layout :func:`lead_mesh` draws and :mod:`neurodevices.leads.cad`
    builds.

    Raises ``ValueError`` for a lead the loader would refuse (one built with
    ``dataclasses.replace``, say): a segmented level without a ``segment_arc``, or marker
    pieces on a lead that is not directional.
    """
    if lead.marker and not lead.directional:
        raise ValueError(f"{lead.id}: marker pieces on a lead that is not directional")
    azimuths = segment_azimuths(lead)
    if azimuths and lead.segment_arc is None:
        raise ValueError(f"{lead.id}: segmented contacts but no segment_arc")
    markers = marker_arcs(lead, shaft_top_mm)
    sections: list[Section] = []
    insulation = 0

    def fill(band: Band, z0: float, z1: float, gaps: Sequence[tuple[float, float]]) -> None:
        nonlocal insulation
        for a0, a1 in gaps:
            insulation += 1
            sections.append(Section("insulation", insulation, band, z0, z1, a0, a1))

    for band in lead_bands(lead, shaft_top_mm):
        if len(band.level) == 1:
            sections.append(Section("contact", band.level[0], band, band.z0, band.z1, 0.0, 360.0))
            continue
        if band.level:
            assert lead.segment_arc is not None
            half = lead.segment_arc / 2.0
            arcs = []
            for k in band.level:
                a0, a1 = azimuths[k] - half, azimuths[k] + half
                sections.append(Section("contact", k, band, band.z0, band.z1, a0, a1))
                arcs.append((a0, a1))
            fill(band, band.z0, band.z1, _complement(arcs))
            continue
        cuts = sorted(
            {band.z0, band.z1}
            | {z for m in markers for z in (m.z0, m.z1) if band.z0 + _EPS < z < band.z1 - _EPS}
        )
        for z0, z1 in zip(cuts, cuts[1:], strict=False):
            covered: list[tuple[float, float]] = []
            for i, m in enumerate(markers, start=1):
                if m.z0 > z0 + _EPS or m.z1 < z1 - _EPS:
                    continue
                a0, a1 = m.span_at(z0)
                if m.piece.edge is not None:  # pieces never overlap in z: it is alone here
                    sections.append(Section("marker", i, band, z0, z1, a0, a1, m))
                    insulation += 1
                    sections.append(
                        Section("insulation", insulation, band, z0, z1, a1, a0 + 360.0, m)
                    )
                    break
                sections.append(Section("marker", i, band, z0, z1, a0, a1))
                covered.append((a0, a1))
            else:
                fill(band, z0, z1, _complement(covered))
    return sections


def lead_mesh(
    lead: Lead,
    *,
    resolution: int = DEFAULT_RESOLUTION,
    shaft_top_mm: float = SHAFT_TOP_MM,
) -> list[Part]:
    """``lead`` as closed triangle meshes in its own frame: contacts by number, then marker
    pieces, then insulation from the tip up; one solid per :func:`lead_sections` section.

    ``resolution`` is the number of facets around a full circle; an arc gets its share and at
    least one. ``shaft_top_mm`` is where the shaft ends unless a contact or the marker reaches
    higher (:func:`shaft_top`).

    Raises ``ValueError`` for a ``resolution`` below 3, and where :func:`lead_sections` does.
    """
    if resolution < 3:
        raise ValueError(f"resolution must be at least 3, not {resolution}")
    sections = lead_sections(lead, shaft_top_mm)
    rings = max(2, resolution // 12)
    bands = lead_bands(lead, shaft_top_mm)
    neighbours = {
        band: (
            bands[b - 1].radius if b > 0 else 0.0,
            bands[b + 1].radius if b + 1 < len(bands) else 0.0,
        )
        for b, band in enumerate(bands)
    }

    def across(band: Band, z0: float, z1: float) -> dict[str, float]:
        """The lead's radius across the caps of ``band``'s piece over ``z0..z1``: the band's
        own inside it, a neighbour's at its ends, 0 past the tip and the shaft's top."""
        below, above = neighbours[band]
        return {
            "below": below if z0 <= band.z0 + _EPS else band.radius,
            "above": above if z1 >= band.z1 - _EPS else band.radius,
        }

    def tapered(builder: _Builder, s: Section) -> None:
        """A tapered marker piece, or the insulation beside it, in rows close enough that the
        width changes by at most one facet from one row to the next."""
        assert s.taper is not None
        piece = s.taper.piece
        w0, w1 = piece.arc_at(s.z0), piece.arc_at(s.z1)
        rows = max(1, math.ceil(abs(w1 - w0) / 360.0 * resolution - _EPS))
        if piece.taper == "plane":  # rows at even steps of width, as a linear taper has
            inner = [piece.z_at(w0 + (w1 - w0) * k / rows) for k in range(1, rows)]
            zs = [s.z0, *inner, s.z1]
        else:
            zs = [s.z0 + (s.z1 - s.z0) * k / rows for k in range(rows)] + [s.z1]
        profile = [(s.band.radius, z) for z in zs]
        spans = [s.span_at(z) for z in zs]
        facets = _facets(max(e - a for a, e in spans), resolution)
        builder.solid(profile, spans, facets, **across(s.band, s.z0, s.z1))

    builders: dict[tuple[PartKind, int], _Builder] = {}
    for s in sections:
        builder = builders.setdefault((s.kind, s.index), _Builder())
        if s.taper is not None:
            tapered(builder, s)
            continue
        band = s.band
        profile = (
            _dome(band.radius, s.z1, rings)
            if band.domed
            else [(band.radius, s.z0), (band.radius, s.z1)]
        )
        builder.solid(
            profile,
            [(s.a0, s.a1)] * len(profile),
            _facets(s.a1 - s.a0, resolution),
            **across(band, s.z0, s.z1),
        )

    order: dict[PartKind, int] = {"contact": 0, "marker": 1, "insulation": 2}
    parts: list[Part] = []
    for (kind, index), builder in sorted(
        builders.items(), key=lambda kv: (order[kv[0][0]], kv[0][1])
    ):
        vertices, faces, outer_count = builder.arrays()
        stripe = kind == "marker" and lead.marker[index - 1].stripe
        parts.append(Part(kind, index, vertices, faces, outer_count, stripe))
    return parts
