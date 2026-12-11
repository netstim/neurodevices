"""Triangle meshes of a cortical array, built from its file, in the array frame.

The frame (``devices/grids/SCHEMA.md``): contact faces in the plane ``z = 0`` facing ``-z`` (the
brain), the sheet from ``z = 0`` to ``z = sheet.thickness``, contact 1 at the origin.
:func:`array_mesh` returns the array as :class:`Part` s, each a closed solid with outward-facing
triangles:

- one per contact, by number (``contact_<n>``): the metal. Its face at ``z = 0`` is the exposed
  disc (``exposed_diameter``). A disc wider than its opening (``diameter``, ``cover``) is drawn
  as the disc, ``contact.thickness`` thick, from ``z = cover`` up, under the sheet's rim, and the
  opening filled with metal from ``z = 0`` to ``cover``: the exposed face lies in ``z = 0``. No
  file states a recess of the face below the sheet's surface, so none is drawn. A contact
  without ``diameter`` is a cylinder of ``exposed_diameter``, ``contact.thickness`` thick.
- the sheet (``sheet``): the outline (``CorticalArray.outline``, a rounded corner in facets)
  extruded to ``sheet.thickness``, with each contact's metal cut out of it.

Each part lists the faces on the array's outer surface first (:attr:`Part.outer_count`): a
contact's exposed face; the sheet's top, sides and its face at ``z = 0`` around the openings.
The rest are the faces where the sheet and a contact touch; the two parts share those vertices,
with opposite winding. The outer faces of all parts together close the array's surface.

The sheet's two faces are cut into one cell per contact (the points nearer that contact than any
other, inside the outline), each triangulated from its boundary to the contact's circle. With
``max_edge_mm`` the cells' edges are split and rings added so no edge across the sheet is much
longer; :mod:`neurodevices.grids.place` bends that finer mesh. The output depends only on the
input, and is the same on every platform: the triangles are chosen by comparing angles that are
often equal on paper, so the angles, sines and cosines are correctly rounded
(:mod:`neurodevices._crmath`) and the distances plain arithmetic, not a platform's ``math`` or
BLAS.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from neurodevices import _crmath
from neurodevices.grids.spec import CorticalArray, Outline

__all__ = [
    "DEFAULT_RESOLUTION",
    "Part",
    "PartKind",
    "TaggedMesh",
    "array_mesh",
    "outline_polygon",
    "tagged_mesh",
]

PartKind = Literal["contact", "sheet"]
Key = object
Ring = list[tuple[Key, tuple[float, float]]]

#: Facets around a contact's circle; a rounded corner of the sheet gets a quarter of them.
DEFAULT_RESOLUTION = 48

_WELD = 1e-7  # mm: points closer than this are one vertex
_RING_ANGLES = 24  # the fewest angles a ring of the sheet's face is drawn at


@dataclass(frozen=True, eq=False)
class Part:
    """One closed solid of an array.

    ``faces[:outer_count]`` are the part's share of the array's outer surface; the rest lie
    against another part (a contact's sides and back against the sheet, and the sheet's faces
    against them).
    """

    kind: PartKind
    #: The contact's number; ``1`` for the sheet.
    index: int
    #: ``(N, 3)`` float64, mm, in the array frame.
    vertices: NDArray[np.float64]
    #: ``(M, 3)`` int64 indices into ``vertices``, counterclockwise seen from outside; the outer
    #: faces first.
    faces: NDArray[np.int64]
    #: How many of ``faces``, from the first, lie on the array's outer surface.
    outer_count: int
    #: The file's material for the part (``contact.material``, ``sheet.material``); ``None``
    #: when the file states none.
    material: str | None = None

    def __post_init__(self) -> None:
        if not 0 <= self.outer_count <= len(self.faces):
            raise ValueError(f"outer_count {self.outer_count} of {len(self.faces)} faces")

    @property
    def name(self) -> str:
        """``contact_<n>`` or ``sheet``."""
        return "sheet" if self.kind == "sheet" else f"contact_{self.index}"


def outline_polygon(outline: Outline, resolution: int = DEFAULT_RESOLUTION) -> NDArray[np.float64]:
    """The sheet's outline as ``(K, 2)`` points, counterclockwise seen from ``+z``: the polygon,
    or the rectangle with each rounded corner in ``ceil(resolution / 4)`` facets."""
    if outline.polygon is not None:
        return np.asarray(outline.polygon, dtype=np.float64)
    steps = max(1, math.ceil(resolution / 4))
    points: list[tuple[float, float]] = []
    for k, (cx, cy, r) in enumerate(outline.corners()):
        start = math.pi + k * math.pi / 2.0  # the (x0, y0) corner's arc runs from -x to -y
        if r <= 0.0:
            points.append((cx, cy))
            continue
        for s in range(steps + 1):
            a = start + (math.pi / 2.0) * s / steps
            points.append((cx + r * _crmath.cos(a), cy + r * _crmath.sin(a)))
    # A side of no length (two radii filling it) leaves two equal points: keep one.
    kept = [p for i, p in enumerate(points) if _dist(p, points[i - 1]) > _WELD]
    return np.asarray(kept, dtype=np.float64)


def _dist(
    p: tuple[float, float] | NDArray[np.float64], q: tuple[float, float] | NDArray[np.float64]
) -> float:
    """The distance between two points of the plane."""
    dx, dy = float(q[0]) - float(p[0]), float(q[1]) - float(p[1])
    return math.sqrt(dx * dx + dy * dy)


# --- the plane cut into cells -----------------------------------------------------------------


def _clip(
    poly: list[tuple[float, float]], n: tuple[float, float], d: float
) -> list[tuple[float, float]]:
    """The part of the convex polygon ``poly`` where ``n . p <= d``."""
    out: list[tuple[float, float]] = []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        sp = n[0] * p[0] + n[1] * p[1] - d
        sq = n[0] * q[0] + n[1] * q[1] - d
        if sp <= 0.0:
            out.append(p)
        if (sp < 0.0 < sq) or (sq < 0.0 < sp):
            t = sp / (sp - sq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def _cells(
    centres: NDArray[np.float64], outline: NDArray[np.float64]
) -> list[list[tuple[float, float]]]:
    """Each contact's cell: the points of the (convex) outline nearer its centre than any other
    centre, counterclockwise."""
    base = [(float(x), float(y)) for x, y in outline]
    cells = []
    for i, c in enumerate(centres):
        poly = base
        dx, dy = (centres - c).T
        others = np.argsort(dx * dx + dy * dy, kind="stable")
        for j in others:
            if j == i:
                continue
            o = centres[j]
            reach = max(_dist(p, (c[0], c[1])) for p in poly)
            if _dist((o[0], o[1]), (c[0], c[1])) / 2.0 > reach:
                break
            n = (float(o[0] - c[0]), float(o[1] - c[1]))
            d = (float(o[0] * o[0] + o[1] * o[1]) - float(c[0] * c[0] + c[1] * c[1])) / 2.0
            poly = _clip(poly, n, d)
        cells.append(poly)
    return cells


class _Plane:
    """The cells' corners welded into shared points, every cell edge split where another cell's
    corner lies on it, and split further so that each piece is at most ``max_edge`` long and
    subtends at most ``limits[i]`` radians from the centre of each cell ``i`` that has it; both
    cells that share an edge split it at the same points."""

    def __init__(
        self,
        cells: list[list[tuple[float, float]]],
        centres: NDArray[np.float64],
        max_edge: float | None,
    ) -> None:
        self.points: list[tuple[float, float]] = []
        loops: list[list[int]] = []
        for cell in cells:
            loop: list[int] = []
            for p in cell:
                k = self._weld(p)
                if not loop or loop[-1] != k:
                    loop.append(k)
            while len(loop) > 1 and loop[0] == loop[-1]:
                loop.pop()
            loops.append(loop)
        pts = np.asarray(self.points, dtype=np.float64)
        # A corner of one cell in the middle of another's edge (four cells meeting at a point
        # make such corners): split the edge there so both cells share every point.
        self.loops: list[list[int]] = []
        for loop in loops:
            out: list[int] = []
            for a, b in zip(loop, loop[1:] + loop[:1], strict=True):
                out.append(a)
                pa, pb = pts[a], pts[b]
                ab = pb - pa
                length2 = float(ab[0] * ab[0] + ab[1] * ab[1])
                t = ((pts[:, 0] - pa[0]) * ab[0] + (pts[:, 1] - pa[1]) * ab[1]) / length2
                off = np.abs((pts[:, 0] - pa[0]) * ab[1] - (pts[:, 1] - pa[1]) * ab[0])
                inside = (t > 1e-12) & (t < 1.0 - 1e-12) & (off < _WELD * math.sqrt(length2))
                for k in np.flatnonzero(inside)[np.argsort(t[inside], kind="stable")]:
                    out.append(int(k))
            self.loops.append(out)
        self.centres = centres
        self.max_edge = max_edge
        self.limits = [math.radians(30.0)] * len(cells)
        self.cells_of: dict[tuple[int, int], list[int]] = {}
        for i, loop in enumerate(self.loops):
            for a, b in zip(loop, loop[1:] + loop[:1], strict=True):
                self.cells_of.setdefault((min(a, b), max(a, b)), []).append(i)

    def _weld(self, p: tuple[float, float]) -> int:
        for k, q in enumerate(self.points):
            if abs(p[0] - q[0]) < _WELD and abs(p[1] - q[1]) < _WELD:
                return k
        self.points.append(p)
        return len(self.points) - 1

    def splits(self, lo: int, hi: int) -> int:
        p, q = np.asarray(self.points[lo]), np.asarray(self.points[hi])
        m = 1
        if self.max_edge is not None:
            m = max(1, math.ceil(_dist(p, q) / self.max_edge - 1e-9))
        for i in self.cells_of[(lo, hi)]:
            c = self.centres[i]
            while True:
                ends = p + (q - p) * (np.arange(m + 1)[:, None] / m) - c
                ang = np.array([_crmath.atan2(y, x) for x, y in ends.tolist()])
                step = np.abs((np.diff(ang) + math.pi) % (2.0 * math.pi) - math.pi)
                if step.max() <= self.limits[i]:
                    break
                m += 1
        return m

    def edge(self, a: int, b: int) -> list[tuple[Key, tuple[float, float]]]:
        """The points from ``a`` up to (not including) ``b``, each with its key: the corner, then
        the points that split the edge, computed from the lower-numbered end so both cells get
        the same numbers."""
        lo, hi = (a, b) if a < b else (b, a)
        m = self.splits(lo, hi)
        p, q = self.points[lo], self.points[hi]
        inner: list[tuple[Key, tuple[float, float]]] = [
            (("e", lo, hi, s), (p[0] + (q[0] - p[0]) * s / m, p[1] + (q[1] - p[1]) * s / m))
            for s in range(1, m)
        ]
        if a > b:
            inner.reverse()
        return [(("p", a), self.points[a]), *inner]

    def boundary(self, a: int, b: int) -> bool:
        """Whether the edge ``a``-``b`` lies on the outline (one cell has it)."""
        return len(self.cells_of[(min(a, b), max(a, b))]) == 1


# --- building the parts -----------------------------------------------------------------------


class _Builder:
    """Vertices by key, triangles marked as on the outer surface or inside."""

    def __init__(self) -> None:
        self.index: dict[object, int] = {}
        self.vertices: list[tuple[float, float, float]] = []
        #: The contact a vertex moves with when the array is bent; 0: with the sheet.
        self.tags: list[int] = []
        self.faces: list[tuple[int, int, int]] = []
        self.outer: list[bool] = []

    def vertex(self, key: object, xyz: tuple[float, float, float], tag: int = 0) -> int:
        k = self.index.get(key)
        if k is None:
            k = self.index[key] = len(self.vertices)
            self.vertices.append(xyz)
            self.tags.append(tag)
        return k

    def tri(self, a: int, b: int, c: int, outer: bool) -> None:
        self.faces.append((a, b, c))
        self.outer.append(outer)

    def arrays(self) -> tuple[NDArray[np.float64], NDArray[np.int64], int, NDArray[np.int64]]:
        faces = np.asarray(self.faces, dtype=np.int64).reshape(-1, 3)
        outer = np.asarray(self.outer, dtype=bool)
        faces = np.concatenate([faces[outer], faces[~outer]])
        used, inverse = np.unique(faces, return_inverse=True)
        vertices = np.asarray(self.vertices, dtype=np.float64).reshape(-1, 3)[used]
        tags = np.asarray(self.tags, dtype=np.int64)[used]
        return vertices, inverse.reshape(-1, 3).astype(np.int64), int(outer.sum()), tags


def _zip(outer: Ring, inner: Ring, centre: tuple[float, float]) -> list[tuple[Key, Key, Key]]:
    """Triangles, counterclockwise seen from ``+z``, between two closed counterclockwise loops
    around ``centre``, ``inner`` inside ``outer``: both walked by angle about the centre."""

    def angles(ring: Ring, start: float) -> list[float]:
        return [
            (_crmath.atan2(p[1] - centre[1], p[0] - centre[0]) - start) % (2.0 * math.pi)
            for _, p in ring
        ]

    a0 = _crmath.atan2(inner[0][1][1] - centre[1], inner[0][1][0] - centre[0])
    inner_a = angles(inner, a0)
    inner_a[0] = 0.0
    outer_a = angles(outer, a0)
    s = min(range(len(outer)), key=lambda i: outer_a[i])
    outer = outer[s:] + outer[:s]
    outer_a = outer_a[s:] + outer_a[:s]
    outer_seq = [*outer, outer[0]]
    outer_ang = [*outer_a, outer_a[0] + 2.0 * math.pi]
    inner_seq = [*inner, inner[0]]
    inner_ang = [*inner_a, 2.0 * math.pi]
    tris: list[tuple[Key, Key, Key]] = []
    i = j = 0
    while i < len(outer) or j < len(inner):
        if j == len(inner) or (i < len(outer) and outer_ang[i + 1] <= inner_ang[j + 1]):
            tris.append((outer_seq[i][0], outer_seq[i + 1][0], inner_seq[j][0]))
            i += 1
        else:
            tris.append((outer_seq[i][0], inner_seq[j + 1][0], inner_seq[j][0]))
            j += 1
    return tris


def _quads(outer: Ring, inner: Ring) -> list[tuple[Key, Key, Key]]:
    """Triangles between two loops of the same count, point ``k`` of one beside point ``k`` of
    the other, ``inner`` inside ``outer``, counterclockwise seen from ``+z``."""
    n = len(outer)
    tris = []
    for k in range(n):
        o0, o1 = outer[k][0], outer[(k + 1) % n][0]
        i0, i1 = inner[k][0], inner[(k + 1) % n][0]
        tris.append((o0, o1, i1))
        tris.append((o0, i1, i0))
    return tris


def _ray(
    loop: NDArray[np.float64], centre: NDArray[np.float64], angles: NDArray[np.float64]
) -> NDArray[np.float64]:
    """The distance from ``centre`` along each angle to the convex ``loop`` around it."""
    d = _unit_vectors(angles)
    a = loop - centre
    e = np.roll(a, -1, axis=0) - a
    # centre + t d = a + s e: solve for t per (angle, edge).
    den = d[:, None, 0] * e[None, :, 1] - d[:, None, 1] * e[None, :, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (a[None, :, 0] * e[None, :, 1] - a[None, :, 1] * e[None, :, 0]) / den
        s = (a[None, :, 0] * d[:, None, 1] - a[None, :, 1] * d[:, None, 0]) / den
    ok = (np.abs(den) > 1e-15) & (s >= -1e-12) & (s <= 1.0 + 1e-12) & (t > 0.0)
    return np.asarray(np.where(ok, t, np.inf).min(axis=1), dtype=np.float64)


def _unit_vectors(angles: NDArray[np.float64]) -> NDArray[np.float64]:
    """``(cos, sin)`` of each angle, ``(K, 2)``."""
    return np.array([(_crmath.cos(a), _crmath.sin(a)) for a in angles.tolist()], dtype=np.float64)


def _circle(centre: tuple[float, float], radius: float, n: int) -> list[tuple[float, float]]:
    return [
        (
            centre[0] + radius * _crmath.cos(2.0 * math.pi * k / n),
            centre[1] + radius * _crmath.sin(2.0 * math.pi * k / n),
        )
        for k in range(n)
    ]


@dataclass(frozen=True)
class TaggedMesh:
    """Parts and, per part, the contact each vertex moves with when bent (0: the sheet)."""

    parts: list[Part]
    tags: list[NDArray[np.int64]]


def tagged_mesh(array: CorticalArray, resolution: int, max_edge: float | None) -> TaggedMesh:
    """:func:`array_mesh` with each vertex's contact (:class:`TaggedMesh`), for placement."""
    if resolution < 3:
        raise ValueError(f"resolution must be at least 3, not {resolution}")
    if max_edge is not None and not max_edge > 0.0:
        raise ValueError(f"max_edge_mm must be positive, not {max_edge}")
    contact = array.contact
    thickness = array.sheet.thickness
    hole = contact.exposed_diameter / 2.0
    disc = contact.disc_diameter / 2.0
    cover = contact.cover or 0.0
    n = resolution
    outline = outline_polygon(array.outline, resolution)
    numbers = list(range(1, array.num_contacts + 1))
    front = [k for k in numbers if not array.faces_back(k)]
    back = [k for k in numbers if array.faces_back(k)]
    bottom = _Face(array, front, outline, hole, n, max_edge)
    top = _Face(array, back, outline, hole, n, max_edge) if back else bottom

    sheet = _Builder()

    def at(z: float, key: Key, p: tuple[float, float], tag: int = 0) -> int:
        return sheet.vertex((z, key), (p[0], p[1], z), tag)

    # The sheet's faces: z = 0 facing -z (reversed), z = thickness facing +z. A face without
    # contacts of its own (the back of a one-sided array) is the front's cells, holes filled.
    for face, z in ((bottom, 0.0), (top, thickness)):
        holes = z == 0.0 or bool(back)
        for number, _, flat, points in face.cells(filled=not holes):
            tag = number if holes else 0
            for tri in flat:
                order = (tri[0], tri[2], tri[1]) if z == 0.0 else tri
                t0, t1, t2 = (at(z, k, points[k], _rim(k, tag)) for k in order)
                sheet.tri(t0, t1, t2, True)
    # The sheet's side, zipped along each side of the outline between the two faces' points.
    for low, high in zip(bottom.sides(outline), top.sides(outline), strict=True):
        i = j = 0
        while i < len(low) - 1 or j < len(high) - 1:
            if j == len(high) - 1 or (i < len(low) - 1 and low[i + 1][2] <= high[j + 1][2]):
                corners = [(0.0, low[i]), (0.0, low[i + 1]), (thickness, high[j])]
                i += 1
            else:
                corners = [(0.0, low[i]), (thickness, high[j + 1]), (thickness, high[j])]
                j += 1
            t0, t1, t2 = (at(z, key, p) for z, (key, p, _) in corners)
            sheet.tri(t0, t1, t2, True)

    # The metal, and the sheet's faces against it (the same points, reversed). A contact on the
    # back is the same solid mirrored in z: every triangle's winding flips.
    rows = [(hole, 0.0), (hole, cover), (disc, cover), (disc, contact.depth)]
    if cover == 0.0:
        rows = [(hole, 0.0), (hole, contact.depth)]
    contacts: list[_Builder] = []
    for number, (cx, cy, _) in enumerate(array.coords_mm, start=1):
        c = (cx, cy)
        mirrored = array.faces_back(number)
        level = thickness if mirrored else 0.0

        def z_of(depth: float, mirrored: bool = mirrored) -> float:
            return thickness - depth if mirrored else depth

        metal = _Builder()
        circles = [_circle(c, r, n) for r, _ in rows]

        def mv(row: int, k: int) -> tuple[Key, tuple[float, float, float]]:
            p = circles[row][k]  # noqa: B023 - used before the loop moves on
            return ("m", row, k), (p[0], p[1], z_of(rows[row][1]))

        def both(key: Key, xyz: tuple[float, float, float]) -> tuple[int, int]:
            """The point in the metal and in the sheet; the rim on the face is the face's."""
            m = metal.vertex(key, xyz, number)  # noqa: B023
            if isinstance(key, tuple) and key[0] == "m" and key[1] == 0:
                return m, at(level, ("h", number, key[2]), (xyz[0], xyz[1]), number)  # noqa: B023
            return m, sheet.vertex((number, key), xyz, number)  # noqa: B023

        def add(corners: list[tuple[Key, tuple[float, float, float]]], outer: bool) -> None:
            if mirrored:  # noqa: B023
                corners = [corners[0], corners[2], corners[1]]
            ms, ss = zip(*(both(k, xyz) for k, xyz in corners), strict=True)
            metal.tri(ms[0], ms[1], ms[2], outer)  # noqa: B023
            if not outer:
                sheet.tri(ss[0], ss[2], ss[1], False)

        base = (("mb",), (c[0], c[1], level))
        lid = (("mt",), (c[0], c[1], z_of(rows[-1][1])))
        for k in range(n):
            k1 = (k + 1) % n
            add([base, mv(0, k1), mv(0, k)], True)  # the exposed face
            for row in range(len(rows) - 1):
                add([mv(row, k), mv(row, k1), mv(row + 1, k1)], False)
                add([mv(row, k), mv(row + 1, k1), mv(row + 1, k)], False)
            add([lid, mv(len(rows) - 1, k), mv(len(rows) - 1, k1)], False)
        contacts.append(metal)

    parts: list[Part] = []
    tags: list[NDArray[np.int64]] = []
    for number, metal in enumerate(contacts, start=1):
        v, f, outer, t = metal.arrays()
        parts.append(Part("contact", number, v, f, outer, contact.material))
        tags.append(t)
    v, f, outer, t = sheet.arrays()
    parts.append(Part("sheet", 1, v, f, outer, array.sheet.material))
    tags.append(t)
    return TaggedMesh(parts, tags)


Cell = tuple[int, Ring, list[tuple[Key, Key, Key]], dict[Key, tuple[float, float]]]


class _Face:
    """One face of the sheet cut into a cell per contact on it (the points nearer that contact
    than any other on the face, inside the outline), each triangulated from its boundary in to
    the contact's hole: counterclockwise seen from +z."""

    def __init__(
        self,
        array: CorticalArray,
        numbers: list[int],
        outline: NDArray[np.float64],
        hole: float,
        n: int,
        max_edge: float | None,
    ) -> None:
        self.numbers = numbers
        self.centres = np.asarray([array.coords_mm[k - 1][:2] for k in numbers], dtype=np.float64)
        self.hole, self.n, self.max_edge = hole, n, max_edge
        self.angles = np.array([2.0 * math.pi * k / n for k in range(n)])
        self.plane = _Plane(_cells(self.centres, outline), self.centres, max_edge)
        # Split the cells' edges finer where a far corner would fan across the hole the wrong
        # way.
        for _ in range(12):
            self.cut = [self._cell(i) for i in range(len(numbers))]
            bad = [i for i, (*_, flat, pts) in enumerate(self.cut) if _min_area(flat, pts) <= 0.0]
            if not bad:
                break
            for i in bad:
                self.plane.limits[i] /= 2.0
        else:  # pragma: no cover - a cell whose triangles never come out right
            raise ValueError(
                f"array {array.id!r}: cannot triangulate the sheet around contacts "
                f"{[numbers[i] for i in bad]}"
            )

    def _cell(self, i: int) -> Cell:
        number, n, hole = self.numbers[i], self.n, self.hole
        c = (float(self.centres[i, 0]), float(self.centres[i, 1]))
        ids = self.plane.loops[i]
        loop: Ring = [
            pt for a, b in zip(ids, ids[1:] + ids[:1], strict=True) for pt in self.plane.edge(a, b)
        ]
        hole_ring: Ring = [(("h", number, k), p) for k, p in enumerate(_circle(c, hole, n))]
        # Rings from the hole out to the cell's edge, at the hole's angles.
        boundary = np.asarray([p for _, p in loop])
        centre = np.asarray(c)
        reach = _ray(boundary, centre, self.angles)
        rings = 1
        if self.max_edge is not None:
            rings = max(1, math.ceil(float((reach - hole).max()) / self.max_edge - 1e-9))
        chain = [loop]
        ring_angles = self.angles
        if rings > 1 and n < _RING_ANGLES:  # a few angles leave rings too coarse to nest
            ring_angles = np.array([2.0 * math.pi * k / _RING_ANGLES for k in range(_RING_ANGLES)])
            reach = _ray(boundary, centre, ring_angles)
        for r in range(rings - 1, 0, -1):
            angles = ring_angles
            radius = hole + (reach - hole) * r / rings
            if self.max_edge is not None:
                # Far out, the hole's angles leave long edges: add angles where they do.
                xy = centre + radius[:, None] * _unit_vectors(angles)
                step = np.roll(xy, -1, axis=0) - xy
                gaps = np.sqrt(step[:, 0] * step[:, 0] + step[:, 1] * step[:, 1])
                steps = np.maximum(1, np.ceil(gaps / self.max_edge - 1e-9)).astype(int)
                if steps.max() > 1:
                    ends = np.append(angles[1:], 2.0 * math.pi)
                    angles = np.concatenate(
                        [
                            a + (b - a) * np.arange(m) / m
                            for a, b, m in zip(angles, ends, steps, strict=True)
                        ]
                    )
                    far = _ray(boundary, centre, angles)
                    radius = hole + (far - hole) * r / rings
            chain.append(
                [
                    (
                        ("r", number, r, k),
                        (c[0] + radius[k] * _crmath.cos(a), c[1] + radius[k] * _crmath.sin(a)),
                    )
                    for k, a in enumerate(angles)
                ]
            )
        chain.append(hole_ring)
        flat = []
        for outer_ring, inner_ring in zip(chain, chain[1:], strict=False):
            flat.extend(_zip(outer_ring, inner_ring, c))
        return number, loop, flat, {key: p for ring in chain for key, p in ring}

    def cells(self, filled: bool) -> list[Cell]:
        """Each cell's number, boundary, triangles and points; ``filled``: each hole closed
        too (rings in to the contact's centre)."""
        if not filled:
            return self.cut
        out: list[Cell] = []
        n, hole = self.n, self.hole
        for (number, loop, flat, points), (cx, cy) in zip(self.cut, self.centres, strict=True):
            c = (float(cx), float(cy))
            inside = 1 if self.max_edge is None else max(1, math.ceil(hole / self.max_edge - 1e-9))
            cap: list[Ring] = [[(("h", number, k), points[("h", number, k)]) for k in range(n)]]
            for r in range(inside - 1, 0, -1):
                cap.append(
                    [
                        (("c", number, r, k), p)
                        for k, p in enumerate(_circle(c, hole * r / inside, n))
                    ]
                )
            more = list(flat)
            for outer_ring, inner_ring in zip(cap, cap[1:], strict=False):
                more.extend(_quads(outer_ring, inner_ring))
            filled_points = dict(points)
            filled_points.update((k, p) for ring in cap for k, p in ring)
            filled_points[("o", number)] = c
            ring = cap[-1]
            more.extend((ring[k][0], ring[(k + 1) % n][0], ("o", number)) for k in range(n))
            out.append((number, loop, more, filled_points))
        return out

    def sides(
        self, outline: NDArray[np.float64]
    ) -> list[list[tuple[Key, tuple[float, float], float]]]:
        """The face's points along the outline, one list per side of the outline polygon, from
        corner to corner (both included), each with its distance from the side's start."""
        following: dict[Key, tuple[Key, tuple[float, float]]] = {}
        where: dict[Key, tuple[float, float]] = {}
        for _, loop, _, _ in self.cut:
            for (ka, pa), (kb, pb) in zip(loop, loop[1:] + loop[:1], strict=True):
                if _side(ka, kb, self.plane):
                    following[ka] = (kb, pb)
                    where[ka] = pa
        corners = [(float(x), float(y)) for x, y in outline]

        def key_at(p: tuple[float, float]) -> Key:
            for key, q in where.items():
                if abs(p[0] - q[0]) < _WELD and abs(p[1] - q[1]) < _WELD:
                    return key
            raise AssertionError(f"no point of the face at the outline's corner {p}")

        out = []
        for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
            key, end = key_at(a), key_at(b)
            run = [(key, where[key], 0.0)]
            while key != end:
                key, p = following[key]
                run.append((key, p, _dist(a, p)))
            out.append(run)
        return out


def _min_area(flat: list[tuple[Key, Key, Key]], points: dict[Key, tuple[float, float]]) -> float:
    """The smallest signed area (positive: counterclockwise) among ``flat``'s triangles."""
    tri = np.asarray([[points[k] for k in t] for t in flat], dtype=np.float64)
    u, v = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    return float((u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]).min()) / 2.0


def _side(a: Key, b: Key, plane: _Plane) -> bool:
    """Whether the boundary piece from ``a`` to ``b`` lies on the sheet's outline."""
    for key in (a, b):
        if isinstance(key, tuple) and key[0] == "e":
            return plane.boundary(key[1], key[2])
    assert isinstance(a, tuple) and isinstance(b, tuple)
    return plane.boundary(a[1], b[1])


def _rim(key: Key, number: int) -> int:
    """The contact a point of the sheet's face moves with: ``number`` for a hole's rim (``0`` on
    a face whose holes are filled), else none."""
    return number if isinstance(key, tuple) and key[0] == "h" else 0


def array_mesh(
    array: CorticalArray,
    *,
    resolution: int = DEFAULT_RESOLUTION,
    max_edge_mm: float | None = None,
) -> list[Part]:
    """``array`` as closed triangle meshes in the array frame: the contacts by number, then the
    sheet.

    ``resolution`` is the number of facets around a contact's circle (a rounded corner of the
    sheet gets a quarter of them). ``max_edge_mm`` splits the sheet's two faces into triangles
    whose edges are about that long (none more than 2.5 times; the holes' circles keep
    ``resolution``), so a bent drawing follows the bend; ``None`` draws the sheet with as few
    triangles as its outline and circles need.

    Raises ``ValueError`` for a ``resolution`` below 3 or a ``max_edge_mm`` not positive.
    """
    return tagged_mesh(array, resolution, max_edge_mm).parts
