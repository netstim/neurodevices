"""Exact solids of a cortical array (B-rep, build123d / OpenCascade) and its STEP file.

Needs the optional extra ``cad`` (``pip install "neurodevices[cad]"``); importing this module
does not import build123d, the first call does.

:func:`array_solids` builds what :func:`neurodevices.grids.mesh.array_mesh` draws, with exact
geometry: one body per contact (``contact_<n>``, the device's numbering), each the metal disc
(``contact.diameter``, ``contact.thickness`` thick, from ``z = cover``) and the metal filling
the opening above it (``exposed_diameter``, from the contact face to ``cover``), or one cylinder
of ``exposed_diameter`` when the disc is not wider; and one body ``sheet``: the outline (rounded
corners as circular arcs, a polygon as given) extruded to ``sheet.thickness``, the contacts cut
out of it. A contact on the back of a two-sided array is the same solid mirrored in ``z``. The
bodies do not overlap, together fill the sheet's extrusion, and share the faces where they touch
(glued, as a lead's are).

The frame is the array's (``devices/grids/SCHEMA.md``): mm, contact faces in ``z = 0`` facing
``-z``, the sheet to ``+z``, contact 1 at the origin.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from neurodevices._optional import b3d as _b3d
from neurodevices._solids import Body, SolidNotBuildable, glue, outer_areas, solids_step_bytes
from neurodevices.grids.export import ARRAY_MATERIALS
from neurodevices.grids.spec import CorticalArray

__all__ = ["Body", "SolidNotBuildable", "array_solids", "body_names", "step_bytes", "write_step"]

_EPS = 1e-9


def body_names(array: CorticalArray) -> list[str]:
    """The STEP bodies' names in order: ``contact_1`` .. ``contact_<n>``, then ``sheet``."""
    return [f"contact_{n}" for n in range(1, array.num_contacts + 1)] + ["sheet"]


def _outline_face(b3d: Any, array: CorticalArray) -> Any:
    """The sheet's outline at ``z = 0`` as a face: the polygon, or the rectangle with each
    rounded corner a circular arc."""
    outline = array.outline
    edges = []
    if outline.polygon is not None:
        pts = list(outline.polygon)
        for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
            edges.append(b3d.Edge.make_line((a[0], a[1], 0.0), (b[0], b[1], 0.0)))
        return b3d.Face(b3d.Wire(edges))
    # Each corner from its start to its end point, counterclockwise from (x0, y0); the sides
    # join one corner's end to the next corner's start.
    Point = tuple[float, float]
    corners: list[tuple[Point, Point | None, Point]] = []
    for k, (cx, cy, r) in enumerate(outline.corners()):
        start = math.pi + k * math.pi / 2.0
        if r <= _EPS:
            corners.append(((cx, cy), None, (cx, cy)))
            continue
        ends = [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in (start, start + math.pi / 4)]
        last = (cx + r * math.cos(start + math.pi / 2), cy + r * math.sin(start + math.pi / 2))
        corners.append((ends[0], ends[1], last))
    for k, (first, middle, last) in enumerate(corners):
        if middle is not None:
            edges.append(
                b3d.Edge.make_three_point_arc(
                    (first[0], first[1], 0.0), (middle[0], middle[1], 0.0), (last[0], last[1], 0.0)
                )
            )
        following = corners[(k + 1) % 4][0]
        if math.dist(last, following) > _EPS:
            edges.append(
                b3d.Edge.make_line((last[0], last[1], 0.0), (following[0], following[1], 0.0))
            )
    return b3d.Face(b3d.Wire(edges))


def _cylinder(b3d: Any, x: float, y: float, radius: float, z0: float, z1: float) -> Any:
    plane = b3d.Plane(origin=(x, y, z0), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, 1.0))
    return b3d.Solid.make_cylinder(radius, z1 - z0, plane)


def _single(shape: Any, what: str) -> Any:
    solids = list(shape.solids())
    if len(solids) != 1:
        raise SolidNotBuildable(f"{what} came out as {len(solids)} solids, not one")
    return solids[0]


def array_solids(array: CorticalArray) -> list[Body]:
    """``array`` as exact solids in its frame: the contacts by number, then the sheet.

    Raises ``ImportError`` without the ``cad`` extra and :class:`SolidNotBuildable` when
    OpenCascade fails on the array.
    """
    b3d = _b3d()
    contact = array.contact
    thickness = array.sheet.thickness
    hole = contact.exposed_diameter / 2.0
    disc = contact.disc_diameter / 2.0
    cover = contact.cover or 0.0
    rows = [(hole, 0.0, cover), (disc, cover, contact.depth)] if cover > 0.0 else []
    rows = rows or [(hole, 0.0, contact.depth)]
    metals = []
    for number, (x, y, _) in enumerate(array.coords_mm, start=1):
        back = array.faces_back(number)
        pieces = [
            _cylinder(b3d, x, y, r, thickness - z1, thickness - z0)
            if back
            else _cylinder(b3d, x, y, r, z0, z1)
            for r, z0, z1 in rows
        ]
        metal = pieces[0] if len(pieces) == 1 else pieces[0].fuse(*pieces[1:]).clean()
        metals.append(_single(metal, f"contact {number}"))
    slab = b3d.Solid.extrude(_outline_face(b3d, array), b3d.Vector(0.0, 0.0, thickness))
    sheet = _single(slab.cut(*metals), "the sheet")
    glued = glue([m.wrapped for m in metals] + [sheet.wrapped])
    areas = outer_areas(glued)
    bodies = []
    for n, (shape, area) in enumerate(zip(glued, areas, strict=True), start=1):
        kind = "sheet" if n > array.num_contacts else "contact"
        name = "sheet" if kind == "sheet" else f"contact_{n}"
        solid = b3d.Solid(shape)
        solid.label = name
        solid.color = b3d.Color(*ARRAY_MATERIALS[kind][0])
        bodies.append(Body(kind, 1 if kind == "sheet" else n, name, solid, area))
    return bodies


def step_bytes(array: CorticalArray) -> bytes:
    """The STEP file (AP214, mm) of :func:`array_solids`: an assembly named by the array's id
    with one named, coloured component per body, in that order; byte-identical from run to run
    (:func:`neurodevices._solids.solids_step_bytes`)."""
    return solids_step_bytes(array.id, array_solids(array), ARRAY_MATERIALS, "array")


def write_step(array: CorticalArray, path: str | Path) -> Path:
    """Write :func:`step_bytes` to ``path``; returns it."""
    out = Path(path)
    out.write_bytes(step_bytes(array))
    return out
