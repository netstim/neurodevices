"""The schematic drawing of a TMS coil as triangle meshes, in the coil frame. numpy only.

A schematic, not a field model: it shows where a manufacturer's document puts the casing and
the windings, as the coil file's ``[drawing]`` table says (``devices/coils/SCHEMA.md``,
"Drawing"). The turns, the conductor and the field are not drawn; a field model is what the
file's ``[[field_models]]`` point to.

The frame (``SCHEMA.md``, "Frame"): ``z`` into the head, the casing's head-side surface in
``z = 0`` and the casing behind it (``z < 0``). :func:`coil_mesh` returns :class:`Part` s, each
a closed solid with outward-facing triangles:

- one per wing (``winding_<n>``): the winding as a ring (an annulus of the stated inner and
  outer diameter, the stated winding height thick), its mid-plane ``Geometry.depth`` behind the
  head-side surface, in the wing's frame (:meth:`neurodevices.coils.Wing.to_coil`).
- the casing (``casing``): a box of the stated length (along ``x``), width and thickness, or a
  disc per wing (``casing_<n>``).

The parts overlap: the rings lie inside the casing. A ring's faces are not on the coil's outer
surface (:attr:`Part.outer_count` 0) unless there is no casing; the casing's all are. Circles
are drawn as regular polygons of :data:`DEFAULT_RESOLUTION` corners, one corner on the wing's
``+x`` axis. The output depends only on the input.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from neurodevices.coils.spec import Coil, Geometry, Wing

__all__ = ["DEFAULT_RESOLUTION", "Part", "PartKind", "coil_mesh"]

PartKind = Literal["winding", "casing"]

#: Corners of each drawn circle.
DEFAULT_RESOLUTION = 96


@dataclass(frozen=True, eq=False)
class Part:
    """One closed solid of a coil's drawing."""

    kind: PartKind
    #: The wing's number; ``1`` for a box casing.
    index: int
    #: ``(N, 3)`` float64, mm, in the coil frame.
    vertices: NDArray[np.float64]
    #: ``(M, 3)`` int64 indices into ``vertices``, counterclockwise seen from outside.
    faces: NDArray[np.int64]
    #: How many of ``faces``, from the first, lie on the coil's outer surface: all of the
    #: casing's, none of a ring's inside a casing.
    outer_count: int
    #: Whether the part has one per wing (``winding_1``, ``casing_1``) or is the only one of its
    #: kind (``casing``).
    per_wing: bool = True


def _circle(radius: float, n: int) -> NDArray[np.float64]:
    angles = 2.0 * np.pi * np.arange(n) / n
    return np.stack([radius * np.cos(angles), radius * np.sin(angles)], axis=1)


def _annulus(
    inner: float, outer: float, z0: float, z1: float, n: int
) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
    """A ring from ``z0`` to ``z1`` (``z0 < z1``) about the ``z`` axis."""
    o, i = _circle(outer, n), _circle(inner, n)
    vertices = np.concatenate(
        [
            np.column_stack([o, np.full(n, z0)]),  # outer, back: 0 .. n-1
            np.column_stack([o, np.full(n, z1)]),  # outer, front: n .. 2n-1
            np.column_stack([i, np.full(n, z0)]),  # inner, back: 2n ..
            np.column_stack([i, np.full(n, z1)]),  # inner, front: 3n ..
        ]
    )
    k = np.arange(n)
    k1 = (k + 1) % n
    ob, of, ib, if_ = k, n + k, 2 * n + k, 3 * n + k
    ob1, of1, ib1, if1 = k1, n + k1, 2 * n + k1, 3 * n + k1
    faces = np.concatenate(
        [
            np.stack([ob, ob1, of1], axis=1),
            np.stack([ob, of1, of], axis=1),
            np.stack([ib, if1, ib1], axis=1),
            np.stack([ib, if_, if1], axis=1),
            np.stack([of, of1, if1], axis=1),
            np.stack([of, if1, if_], axis=1),
            np.stack([ob, ib1, ob1], axis=1),
            np.stack([ob, ib, ib1], axis=1),
        ]
    )
    return vertices, faces.astype(np.int64)


def _disc(
    radius: float, z0: float, z1: float, n: int
) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
    """A cylinder from ``z0`` to ``z1`` about the ``z`` axis."""
    rim = _circle(radius, n)
    vertices = np.concatenate(
        [
            np.column_stack([rim, np.full(n, z0)]),
            np.column_stack([rim, np.full(n, z1)]),
            [[0.0, 0.0, z0], [0.0, 0.0, z1]],
        ]
    )
    k = np.arange(n)
    k1 = (k + 1) % n
    back, front = np.full(n, 2 * n), np.full(n, 2 * n + 1)
    faces = np.concatenate(
        [
            np.stack([k, k1, n + k1], axis=1),
            np.stack([k, n + k1, n + k], axis=1),
            np.stack([front, n + k, n + k1], axis=1),
            np.stack([back, k1, k], axis=1),
        ]
    )
    return vertices, faces.astype(np.int64)


def _box(
    length: float, width: float, z0: float, z1: float
) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
    x, y = length / 2.0, width / 2.0
    vertices = np.array(
        [[sx * x, sy * y, z] for z in (z0, z1) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))],
        dtype=np.float64,
    )
    faces = np.array(
        [
            [0, 2, 1], [0, 3, 2],  # back (-z)
            [4, 5, 6], [4, 6, 7],  # front (+z)
            [0, 1, 5], [0, 5, 4],  # -y
            [1, 2, 6], [1, 6, 5],  # +x
            [2, 3, 7], [2, 7, 6],  # +y
            [3, 0, 4], [3, 4, 7],  # -x
        ],
        dtype=np.int64,
    )  # fmt: skip
    return vertices, faces


def _in_wing(wing: Wing, vertices: NDArray[np.float64]) -> NDArray[np.float64]:
    """``vertices`` given in the wing's frame, in the coil frame (:meth:`Wing.to_coil`)."""
    a = math.radians(wing.tilt) * (1.0 if wing.offset >= 0.0 else -1.0)
    c, s = math.cos(a), math.sin(a)
    px = vertices[:, 0] + wing.offset
    out = np.column_stack(
        [c * px - s * vertices[:, 2], vertices[:, 1], s * px + c * vertices[:, 2]]
    )
    return np.ascontiguousarray(out, dtype=np.float64)


def coil_mesh(coil: Coil, *, resolution: int = DEFAULT_RESOLUTION) -> list[Part]:
    """The drawing of ``coil``: its rings by wing, then its casing.

    Raises ``ValueError`` for a coil without a drawing (:attr:`Coil.no_geometry`, its
    :attr:`Coil.drawing_reason` says why).
    """
    if coil.geometry is None:
        raise ValueError(f"{coil.id}: no geometry: {coil.drawing_reason}")
    if resolution < 8:
        raise ValueError("resolution must be at least 8")
    return _parts(coil.geometry, resolution)


def _parts(g: Geometry, n: int) -> list[Part]:
    parts: list[Part] = []
    c = g.casing
    if g.has_rings:
        inner, outer = float(g.inner_diameter or 0.0), float(g.outer_diameter or 0.0)
        height, depth = float(g.height or 0.0), float(g.depth or 0.0)
        z0, z1 = -depth - height / 2.0, -depth + height / 2.0
        for wing in g.wings:
            v, f = _annulus(inner / 2.0, outer / 2.0, z0, z1, n)
            parts.append(Part("winding", wing.index, _in_wing(wing, v), f, 0 if c else len(f)))
    if c is not None and c.form == "box":
        v, f = _box(float(c.length or 0.0), float(c.width or 0.0), -c.thickness, 0.0)
        parts.append(Part("casing", 1, v, f, len(f), per_wing=False))
    elif c is not None:
        for wing in g.wings:
            v, f = _disc(float(c.diameter or 0.0) / 2.0, -c.thickness, 0.0, n)
            parts.append(Part("casing", wing.index, _in_wing(wing, v), f, len(f), len(g.wings) > 1))
    return parts
