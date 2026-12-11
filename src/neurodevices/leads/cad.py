"""Exact solids of a lead (B-rep, build123d / OpenCascade) and its STEP file.

Needs the optional extra ``cad`` (``pip install "neurodevices[cad]"``); importing this module
does not import build123d, the first call does.

:func:`lead_solids` builds the layout the meshes are drawn from
(:func:`neurodevices.leads.mesh.lead_sections`) with exact geometry: cylinders and cylinder
sectors, a spherical cap on a domed tip, planes. The result is one :class:`Body` per contact
(``contact_<n>``, the device's numbering), one per marker piece (``marker_<n>``, its place in
the file's ``marker`` list; none for a printed stripe, ``stripe = true``, whose place the
insulation fills) and one for all insulation (``insulation``; several solids where
the contacts split it, as a ring contact above an inactive tip does). The bodies do not
overlap and fill the lead's envelope from the tip to the shaft's top
(:func:`~neurodevices.leads.mesh.shaft_top`). Where two bodies touch, they share the same
faces (the bodies are glued, as OSS-DBS glues its contacts to the lead body), so a mesher
that fragments them gets a conforming interface without merging tolerances.

A contact is a full solid reaching the axis, not a surface shell, as OSS-DBS builds it. Use its
outer faces (:attr:`Body.outer_area`) as the electrode surface, or the solid as a conductor. A
shell would need a thickness no lead file gives.

The wall between a plane-tapered marker piece (``taper = "plane"``, SenSight) and the
insulation beside it is the cut plane itself; the mesh draws walls from the piece's edges to
the axis there, which no exact surface reproduces. The outer surfaces are the same, and so is
the total volume; the marker piece's own volume is a little smaller than the mesh's. A
``taper = "linear"`` piece (no packaged lead has one) is refused: its free edge is a helix.

The frame is the lead's own (``docs/formats.md``): mm, tip at ``z = 0``, axis ``+z``, ``+y``
towards the marker.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from neurodevices._optional import b3d as _b3d
from neurodevices._solids import (
    STEP_DIGITS,
    STEP_TIMESTAMP,
    Body,
    SolidNotBuildable,
    glue,
    outer_areas,
    solids_step_bytes,
)
from neurodevices.leads.export import GLB_MATERIALS
from neurodevices.leads.mesh import SHAFT_TOP_MM, PartKind, Section, dome, lead_sections
from neurodevices.leads.spec import Lead

__all__ = [
    "STEP_DIGITS",
    "STEP_TIMESTAMP",
    "Body",
    "SolidNotBuildable",
    "body_name",
    "lead_solids",
    "solid_markers",
    "solids_step_bytes",
    "step_bytes",
    "write_step",
]

_EPS = 1e-9


def solid_markers(lead: Lead) -> list[int]:
    """The places in ``lead.marker`` (from 1) of the pieces that are solid bodies: all but the
    printed stripes (``stripe = true``), which are ink on the insulation, not a body."""
    return [n for n, piece in enumerate(lead.marker, start=1) if not piece.stripe]


def body_name(kind: PartKind, index: int) -> str:
    """A body's name in the STEP file: ``contact_1``, ``marker_2``, ``insulation``."""
    return "insulation" if kind == "insulation" else f"{kind}_{index}"


def _cylinder(b3d: Any, radius: float, z0: float, z1: float, a0: float, a1: float) -> Any:
    """A cylinder (``a1 - a0 >= 360``) or a sector of one, from ``a0`` to ``a1`` degrees."""
    a = math.radians(a0)
    plane = b3d.Plane(origin=(0.0, 0.0, z0), x_dir=(math.cos(a), math.sin(a), 0.0), z_dir=(0, 0, 1))
    return b3d.Solid.make_cylinder(radius, z1 - z0, plane, angle=min(a1 - a0, 360.0))


def _domed(b3d: Any, radius: float, z1: float, a0: float, a1: float) -> Any:
    """A tip from ``z = 0`` to ``z1``, rounded by :func:`~neurodevices.leads.mesh.dome`'s
    spherical cap, revolved from ``a0`` to ``a1`` degrees."""
    height, sphere = dome(radius, z1)
    half = math.acos((sphere - height) / sphere) / 2.0
    edges = [
        b3d.Edge.make_three_point_arc(
            (0.0, 0.0, 0.0),
            (sphere * math.sin(half), 0.0, sphere - sphere * math.cos(half)),
            (radius, 0.0, height),
        )
    ]
    corner = (radius, 0.0, height)
    if z1 - height > _EPS:
        edges.append(b3d.Edge.make_line(corner, (radius, 0.0, z1)))
        corner = (radius, 0.0, z1)
    edges.append(b3d.Edge.make_line(corner, (0.0, 0.0, z1)))
    edges.append(b3d.Edge.make_line((0.0, 0.0, z1), (0.0, 0.0, 0.0)))
    face = b3d.Face(b3d.Wire(edges))
    solid = b3d.Solid.revolve(face, min(a1 - a0, 360.0), b3d.Axis.Z)
    return solid.rotate(b3d.Axis.Z, a0) if a0 else solid


def _plane_taper(b3d: Any, s: Section) -> Any:
    """A plane-tapered marker piece over the section: the band's cylinder on the piece's side
    of its straight edge and of the plane that cuts its free edge."""
    assert s.taper is not None
    piece = s.taper.piece
    assert piece.edge is not None and s.taper.centre_deg is not None
    r = s.band.radius
    psi = math.radians(s.taper.centre_deg + piece.edge)
    u = (math.cos(psi), math.sin(psi), 0.0)
    v = (-math.sin(psi), math.cos(psi), 0.0)
    slab = _cylinder(b3d, r, s.z0, s.z1, 0.0, 360.0)
    # The piece spans edge - width .. edge when edge > 0 (v . p <= 0), else edge .. edge + width.
    side = (-v[0], -v[1], 0.0) if piece.edge > 0.0 else v
    half = slab.split(b3d.Plane(origin=(0, 0, 0), z_dir=side), keep=b3d.Keep.TOP)
    # Its free edge is at width w from the straight edge: u . p = r cos w, with 1 - cos w
    # linear in z (SCHEMA.md), so u . p = r (1 - c(z)) is a plane; the piece is where u . p is
    # larger.
    c0, c1 = (1.0 - math.cos(math.radians(piece.arc_at(z))) for z in (s.z0, s.z1))
    slope = r * (c1 - c0) / (s.z1 - s.z0)
    normal = (u[0], u[1], slope)
    origin = (r * (1.0 - c0) * u[0], r * (1.0 - c0) * u[1], s.z0)
    return half.split(b3d.Plane(origin=origin, z_dir=normal), keep=b3d.Keep.TOP)


def _section_solid(b3d: Any, s: Section) -> Any:
    band = s.band
    if s.taper is not None:
        if s.taper.piece.taper != "plane":
            raise SolidNotBuildable(
                f"marker piece {s.index}: a taper = {s.taper.piece.taper!r} piece has a helical "
                "edge; only taper = 'plane' is built as a solid"
            )
        marker = _plane_taper(b3d, s)
        if s.kind == "marker":
            return marker
        return _cylinder(b3d, band.radius, s.z0, s.z1, 0.0, 360.0).cut(marker)
    if band.domed:
        return _domed(b3d, band.radius, s.z1, s.a0, s.a1)
    return _cylinder(b3d, band.radius, s.z0, s.z1, s.a0, s.a1)


def _fuse(solids: Sequence[Any]) -> list[Any]:
    """``solids`` fused, with the faces that became one surface merged; one solid per
    connected region."""
    if len(solids) == 1:
        return [solids[0]]
    return list(solids[0].fuse(*solids[1:]).clean().solids())


def lead_solids(lead: Lead, shaft_top_mm: float = SHAFT_TOP_MM) -> list[Body]:
    """``lead`` as exact solids in its own frame: contacts by number, marker pieces in file
    order (but printed stripes, :func:`solid_markers`), then the insulation.

    ``shaft_top_mm`` is where the shaft ends unless a contact or the marker reaches higher
    (:func:`~neurodevices.leads.mesh.shaft_top`), as for the meshes.

    Raises ``ImportError`` without the ``cad`` extra, :class:`SolidNotBuildable` for a
    ``taper = "linear"`` marker piece or when OpenCascade fails on a lead, and ``ValueError``
    where :func:`~neurodevices.leads.mesh.lead_sections` does.
    """
    b3d = _b3d()
    groups: dict[tuple[PartKind, int], list[Any]] = {}
    for s in lead_sections(lead, shaft_top_mm):
        key: tuple[PartKind, int] = (s.kind, 1 if s.kind == "insulation" else s.index)
        if s.kind == "marker" and lead.marker[s.index - 1].stripe:
            key = ("insulation", 1)  # printed ink: the insulation fills its place
        groups.setdefault(key, []).append(_section_solid(b3d, s))
    order: dict[PartKind, int] = {"contact": 0, "marker": 1, "insulation": 2}
    keys = sorted(groups, key=lambda k: (order[k[0]], k[1]))
    owners: list[int] = []
    pieces: list[Any] = []
    for n, key in enumerate(keys):
        for solid in _fuse(groups[key]):
            owners.append(n)
            pieces.append(solid.wrapped)
    glued = glue(pieces)
    areas = outer_areas(glued)
    bodies = []
    for n, (kind, index) in enumerate(keys):
        mine = [b3d.Solid(g) for g, o in zip(glued, owners, strict=True) if o == n]
        shape = mine[0] if len(mine) == 1 else b3d.Compound(mine)
        name = body_name(kind, index)
        colour = GLB_MATERIALS[kind][0]
        shape.label = name
        shape.color = b3d.Color(*colour)
        area = sum(a for a, o in zip(areas, owners, strict=True) if o == n)
        bodies.append(Body(kind, index, name, shape, area))
    return bodies


def step_bytes(lead: Lead, *, shaft_top_mm: float = SHAFT_TOP_MM) -> bytes:
    """The STEP file (AP214, mm) of :func:`lead_solids`: an assembly named by the lead's id
    with one named, coloured component per body, in :func:`lead_solids` order; the same lead
    gives the same bytes (:func:`neurodevices._solids.solids_step_bytes`)."""
    return solids_step_bytes(lead.id, lead_solids(lead, shaft_top_mm), GLB_MATERIALS, "lead")


def write_step(lead: Lead, path: str | Path, *, shaft_top_mm: float = SHAFT_TOP_MM) -> Path:
    """Write :func:`step_bytes` to ``path``; returns it."""
    out = Path(path)
    out.write_bytes(step_bytes(lead, shaft_top_mm=shaft_top_mm))
    return out
