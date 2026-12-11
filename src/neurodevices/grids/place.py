"""Placing a cortical array onto measured contact positions.

An array file describes the flat array (``devices/grids/SCHEMA.md``, "Frame and units"): contact
faces in ``z = 0`` facing ``-z``, the sheet towards ``+z``. On the brain it bends. Two
placements:

- :func:`fit_array`: the flat array moved rigidly (a proper rotation and a translation, no
  scaling, no mirroring) so its contacts lie as close as they can, in the least-squares sense,
  to the measured positions of any two or more of them. It reports each contact's residual.
- :func:`conform_array`: the array drawn bent through the measured positions: each measured
  contact's centre exactly at its measured position, the sheet a smooth surface between and
  around them, each contact rigid.

Which side the contacts face. Measured centres of contacts in two or more rows fix it: the
numbering is chiral (``layout.next_row``), and a proper rotation cannot mirror it. Centres along
one line (a strip, or one row of a grid) leave the array free to turn about that line; the
caller names a point the contacts face (``toward``, a point inside the brain), or the fit says
it could not tell (:attr:`ArrayFit.side` ``"unknown"``). When the measured centres fix the side
and it is not the side of ``toward``, the measured contacts are numbered mirror-wise against
the file (a wrong model, or the numbers read from the wrong side) and both functions refuse.

The bent drawing (:func:`conform_array`) maps the flat frame onto a surface ``F(x, y)``: a thin
plate spline (``r**2 log r``, plus an affine part) through the measured contacts, fitted in the
frame of the rigid fit; for contacts measured along one line, a cubic spline along it and the
sheet's width straight across, square to the line and to the side the contacts face. A sheet
point ``(x, y, z)`` goes to ``F(x, y) + z n(x, y)``, ``n`` the surface's unit normal away from
the contact side. Each contact, and the sheet's faces against it, moves rigidly with the
surface's frame at its centre (the nearest rotation to the surface's derivatives there), so the
metal keeps its shape and the parts still fit together.

Limits: a thin plate spline bends as little as it can and does not keep lengths, so the drawn
sheet stretches or shrinks where the measured contacts ask for it (:attr:`ConformedArray.stretch`
reports it between neighbouring contacts; a real sheet hardly stretches). Between contacts it
interpolates: a grid with a 10 mm pitch laid on a sphere of 60 mm radius is drawn within about
0.2 mm of the sphere inside the measured contacts' hull. Beyond them the surface continues
nearly flat (its affine part): unmeasured edge rows and the sheet's margin are drawn by
extrapolation, not measurement. Measurement noise becomes bumps unless ``smoothing`` is set, and
then the contacts sit near, not at, their measured positions. The thickness is laid off along the
normal, which holds while the bend's radius is much larger than the sheet's thickness. On a
two-sided array a back contact's position is taken down to the contact side along the normal;
a contact measured behind another one over-determines the surface there, and the drawing passes
between the two.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray

from neurodevices.grids.mesh import DEFAULT_RESOLUTION, Part, outline_polygon, tagged_mesh
from neurodevices.grids.spec import CorticalArray

__all__ = [
    "ArrayFit",
    "ConformedArray",
    "Side",
    "apply",
    "conform_array",
    "fit_array",
    "neighbour_pairs",
]

Array = NDArray[np.float64]
_BACK_ROUNDS = 6  # refits that bring a back contact's position onto the contact side
#: How the side the contacts face was settled: by the measured positions themselves, by the
#: caller's ``toward`` point, or not at all.
Side = Literal["measured", "toward", "unknown"]


@dataclass(frozen=True, eq=False)
class ArrayFit:
    """A rigid placement of the flat array onto measured contact positions."""

    #: ``4x4``: array frame -> measurement space; its ``3x3`` part a proper rotation.
    transform: Array
    #: The measured contacts' numbers, in the order the positions were given.
    contacts: tuple[int, ...]
    #: Distance of each measured position from its contact's placed centre, mm.
    residuals_mm: Array
    #: Root mean square of ``residuals_mm``.
    rms_mm: float
    #: How the side the contacts face was settled (``"unknown"``: the turn about the measured
    #: line is arbitrary).
    side: Side

    @property
    def facing(self) -> Array:
        """The unit direction the contact faces face (the frame's ``-z``) in measurement
        space."""
        return np.asarray(-self.transform[:3, 2], dtype=np.float64)


@dataclass(frozen=True, eq=False)
class ConformedArray:
    """The array drawn bent through measured contact positions, in measurement space."""

    #: The parts as :func:`~neurodevices.grids.mesh.array_mesh` gives them (same faces, same
    #: order), their vertices moved.
    parts: list[Part]
    #: ``(n, 3)``: every contact's centre as drawn, contact 1 first.
    coords_mm: Array
    #: ``(n, 3)``: the unit direction each contact's face faces.
    normals: Array
    #: The rigid fit the bending starts from.
    fit: ArrayFit
    #: ``(m, 2)`` neighbouring contacts (:func:`neighbour_pairs`) and, per pair, how much longer
    #: (positive) or shorter the straight distance between their drawn centres is than on the
    #: flat array, as a fraction.
    pairs: NDArray[np.int64]
    stretch: Array


def apply(transform: ArrayLike, points: ArrayLike) -> Array:
    """``(N, 3)`` ``points`` mapped by a ``4x4`` affine."""
    matrix = np.asarray(transform, dtype=np.float64)
    if matrix.shape != (4, 4):
        raise ValueError(f"transform must be 4x4, not shape {matrix.shape}")
    pts = np.asarray(points, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3:
        raise ValueError(f"points must be (N, 3), not shape {pts.shape}")
    return _affine(matrix[:3, :3], matrix[:3, 3], pts)


def _affine(rotation: Array, offset: Array, pts: Array) -> Array:
    """``pts @ rotation.T + offset``, written out per coordinate so equal points map to equal
    points whatever array they sit in (a matrix product may sum in another order)."""
    out = np.empty_like(pts)
    for row in range(3):
        out[:, row] = (
            pts[:, 0] * rotation[row, 0]
            + pts[:, 1] * rotation[row, 1]
            + pts[:, 2] * rotation[row, 2]
            + offset[row]
        )
    return out


def neighbour_pairs(array: CorticalArray) -> NDArray[np.int64]:
    """``(m, 2)`` 1-based contact pairs on the same face, lower number first: the side
    neighbours, along rows and columns, never across a cell's diagonal, whatever the two
    pitches. A pair is one when no third contact of the face is nearer to both of them than
    they are to each other (the relative neighbourhood graph): on a regular layout exactly
    the next contact along its row and along its column, on a staggered one the three
    directions of the triangles. "Nearer" means by more than 2 %, so a nearly equilateral
    triangle (a staggered layout's rounded row pitch) keeps its three sides."""
    pts = np.asarray(array.coords_mm, dtype=np.float64)[:, :2]
    back = np.array([array.faces_back(k) for k in range(1, len(pts) + 1)])
    d = np.linalg.norm(pts[:, None] - pts[None], axis=2)
    same = back[:, None] == back[None]
    other = ~np.eye(len(pts), dtype=bool) & same
    # blocked[i, j]: some k on the face with max(d[i, k], d[j, k]) clearly below d[i, j].
    far = np.maximum(d[:, None, :], d[None, :, :])
    far = np.where(other[:, None, :] & other[None, :, :], far, np.inf)
    blocked = (far < d[:, :, None] * 0.98).any(axis=2)
    i, j = np.nonzero(np.triu(other & ~blocked, k=1))
    return np.stack([i + 1, j + 1], axis=1).astype(np.int64)


def _measured(
    array: CorticalArray, measured: ArrayLike, contacts: ArrayLike | None
) -> tuple[Array, Array, tuple[int, ...]]:
    pts = np.asarray(measured, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3 or not np.isfinite(pts).all():
        raise ValueError(f"measured must be finite (k, 3) positions, not shape {pts.shape}")
    n = array.num_contacts
    if contacts is None:
        if len(pts) != n:
            raise ValueError(
                f"{len(pts)} measured positions for the {n} contacts of {array.id!r}: name the "
                "contacts they belong to"
            )
        numbers = tuple(range(1, n + 1))
    else:
        raw = np.asarray(contacts)
        if raw.ndim != 1 or len(raw) != len(pts) or not np.issubdtype(raw.dtype, np.integer):
            raise ValueError("contacts must be one contact number per measured position")
        numbers = tuple(int(k) for k in raw)
        if bad := [k for k in numbers if not 1 <= k <= n]:
            raise ValueError(f"{array.id!r} has contacts 1 to {n}, not {bad}")
        if len(set(numbers)) != len(numbers):
            raise ValueError("a contact is measured twice")
    if len(pts) < 2:
        raise ValueError("a placement needs at least two measured contacts")
    flat = np.asarray(array.coords_mm, dtype=np.float64)[np.asarray(numbers) - 1]
    return flat, pts, numbers


def _unit(v: Array) -> Array:
    return np.asarray(v / np.linalg.norm(v), dtype=np.float64)


def _collinear(flat: Array) -> bool:
    centred = flat[:, :2] - flat[:, :2].mean(axis=0)
    s = np.linalg.svd(centred, compute_uv=False)
    return bool(len(s) < 2 or s[1] <= 1e-9 * max(s[0], 1.0))


def fit_array(
    array: CorticalArray,
    measured: ArrayLike,
    contacts: ArrayLike | None = None,
    *,
    toward: ArrayLike | None = None,
    max_rms_mm: float | None = None,
) -> ArrayFit:
    """The rigid placement of the flat ``array`` that brings its contacts closest (least
    squares) to ``measured``.

    ``measured`` is ``(k, 3)``, one position per contact in ``contacts`` (1-based numbers,
    default: every contact, in order); ``k`` is at least 2. ``toward`` is a point the contact
    faces face (inside the brain). The rotation is proper: the array is never mirrored.

    Raises ``ValueError`` for malformed input; when the measured positions lie less than half
    or more than twice as far apart as their contacts on the array (not mm, or another model);
    when they lie on one line while their contacts do not; when the measured contacts fix the
    side the contacts face and ``toward`` lies on the other side (the measured numbering is
    mirrored against the file); and when ``max_rms_mm`` is given and the fit's RMS residual
    exceeds it (contacts in the wrong order, or another model).
    """
    flat, pts, numbers = _measured(array, measured, contacts)
    if max_rms_mm is not None and not (math.isfinite(max_rms_mm) and max_rms_mm > 0.0):
        raise ValueError(f"max_rms_mm must be a positive number, not {max_rms_mm}")
    target = None
    if toward is not None:
        target = np.asarray(toward, dtype=np.float64)
        if target.shape != (3,) or not np.isfinite(target).all():
            raise ValueError(f"toward must be one finite point (3,), not {toward!r}")
    a0, b0 = flat.mean(axis=0), pts.mean(axis=0)
    a, b = flat - a0, pts - b0
    spread_flat = float(np.sqrt((a**2).sum()))
    spread = float(np.sqrt((b**2).sum()))
    if spread <= 1e-12 * max(1.0, float(np.abs(pts).max())):
        raise ValueError("the measured positions coincide: they give no direction")
    if not 0.5 <= spread / spread_flat <= 2.0:
        raise ValueError(
            f"the measured contacts of {array.id!r} lie {spread / spread_flat:.3g} times as far "
            "apart as on the array: are the positions in mm, and of this model?"
        )
    side: Side
    if not _collinear(flat):
        u, s, vt = np.linalg.svd(a.T @ b)
        if s[1] <= 1e-9 * s[0]:
            raise ValueError(
                f"the measured positions of {array.id!r} lie on one line, its contacts do not: "
                "the placement is not fixed (positions mixed up?)"
            )
        d = 1.0 if np.linalg.det(vt.T @ u.T) > 0.0 else -1.0
        rotation = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
        side = "measured"
        if target is not None and float(-rotation[:, 2] @ (target - b0)) < 0.0:
            raise ValueError(
                f"the measured contacts of {array.id!r} are numbered mirror-wise: placed as "
                "numbered, the contacts face away from `toward` (another model, or the "
                "numbers read from the other side?)"
            )
    else:
        along_flat = _unit(np.linalg.svd(a, full_matrices=False)[2][0])
        along = (a @ along_flat) @ b
        if np.linalg.norm(along) < 1e-12:
            raise ValueError("the measured positions coincide: they give no direction")
        along = _unit(along)
        across_flat = np.cross([0.0, 0.0, 1.0], along_flat)
        away = None
        if target is not None:
            facing = (target - b0) - ((target - b0) @ along) * along
            if np.linalg.norm(facing) > 1e-9 * max(1.0, float(np.linalg.norm(target - b0))):
                away = -_unit(facing)
        if away is None:
            # Any normal to the line will do; take the one nearest +z, else +x, deterministically.
            for guess in ([0.0, 0.0, 1.0], [1.0, 0.0, 0.0]):
                g = np.asarray(guess) - (np.asarray(guess) @ along) * along
                if np.linalg.norm(g) > 1e-6:
                    away = _unit(g)
                    break
            side = "unknown"
        else:
            side = "toward"
        assert away is not None
        across = np.cross(away, along)
        source = np.stack([along_flat, across_flat, [0.0, 0.0, 1.0]], axis=1)
        dest = np.stack([along, across, away], axis=1)
        rotation = dest @ source.T
    transform = np.eye(4)
    transform[:3, :3] = rotation
    transform[:3, 3] = b0 - rotation @ a0
    residuals = np.linalg.norm(_affine(rotation, transform[:3, 3], flat) - pts, axis=1)
    rms = float(np.sqrt(np.mean(residuals**2)))
    if max_rms_mm is not None and rms > max_rms_mm:
        raise ValueError(
            f"the measured positions do not match {array.id!r}: RMS residual {rms:.3g} mm "
            f"exceeds {max_rms_mm} mm (contacts in the wrong order, or another model?)"
        )
    return ArrayFit(transform, numbers, residuals, rms, side)


# --- the bent surface -------------------------------------------------------------------------


class _Plate:
    """A thin plate spline from the flat frame's ``(x, y)`` to 3-D points."""

    def __init__(self, xy: Array, values: Array, smoothing: float) -> None:
        k = len(xy)
        self.xy = xy
        kernel = self._u(np.sum((xy[:, None] - xy[None]) ** 2, axis=2))
        poly = np.column_stack([np.ones(k), xy])
        system = np.zeros((k + 3, k + 3))
        system[:k, :k] = kernel + smoothing * np.eye(k)
        system[:k, k:] = poly
        system[k:, :k] = poly.T
        rhs = np.vstack([values, np.zeros((3, 3))])
        solution = np.linalg.solve(system, rhs)
        self.w, self.affine = solution[:k], solution[k:]

    @staticmethod
    def _u(r2: Array) -> Array:
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(r2 > 0.0, 0.5 * r2 * np.log(r2), 0.0)

    def at(self, xy: Array) -> tuple[Array, Array, Array]:
        """``F``, ``dF/dx`` and ``dF/dy`` at each ``(x, y)``."""
        diff = xy[:, None] - self.xy[None]
        r2 = np.sum(diff**2, axis=2)
        with np.errstate(divide="ignore", invalid="ignore"):
            slope = np.where(r2 > 0.0, np.log(r2) + 1.0, 0.0)
        value = self.affine[0] + xy @ self.affine[1:] + self._u(r2) @ self.w
        dx = self.affine[1] + (slope * diff[:, :, 0]) @ self.w
        dy = self.affine[2] + (slope * diff[:, :, 1]) @ self.w
        return value, dx, dy


class _Curve:
    """Contacts measured along one line of the flat frame: a cubic spline along it (``|s|**3``
    plus a linear part) and the sheet straight across, square to the curve and to ``+z`` of the
    rigid fit (the side away from the contacts)."""

    def __init__(self, xy: Array, values: Array, smoothing: float) -> None:
        centred = xy - xy.mean(axis=0)
        u = np.linalg.svd(centred, full_matrices=False)[2][0]
        if u @ (xy[-1] - xy[0]) < 0.0:
            u = -u
        self.origin, self.u, self.w = xy.mean(axis=0), u, np.array([-u[1], u[0]])
        s = (xy - self.origin) @ u
        self.s = s
        k = len(s)
        system = np.zeros((k + 2, k + 2))
        system[:k, :k] = np.abs(s[:, None] - s[None]) ** 3 + smoothing * np.eye(k)
        poly = np.column_stack([np.ones(k), s])
        system[:k, k:] = poly
        system[k:, :k] = poly.T
        solution = np.linalg.solve(system, np.vstack([values, np.zeros((2, 3))]))
        self.c, self.linear = solution[:k], solution[k:]

    def at(self, xy: Array) -> tuple[Array, Array, Array]:
        rel = xy - self.origin
        s, v = rel @ self.u, rel @ self.w
        diff = s[:, None] - self.s[None]
        curve = self.linear[0] + s[:, None] * self.linear[1] + np.abs(diff) ** 3 @ self.c
        tangent = self.linear[1] + (3.0 * diff * np.abs(diff)) @ self.c
        across = np.cross([0.0, 0.0, 1.0], tangent)
        across /= np.linalg.norm(across, axis=1, keepdims=True)
        value = curve + v[:, None] * across
        dx = tangent * self.u[0] + across * self.w[0]
        dy = tangent * self.u[1] + across * self.w[1]
        return value, dx, dy


def _normal(dx: Array, dy: Array) -> Array:
    n = np.cross(dx, dy)
    return np.asarray(n / np.linalg.norm(n, axis=1, keepdims=True), dtype=np.float64)


def conform_array(
    array: CorticalArray,
    measured: ArrayLike,
    contacts: ArrayLike | None = None,
    *,
    toward: ArrayLike | None = None,
    resolution: int = DEFAULT_RESOLUTION,
    max_edge_mm: float | None = 2.0,
    smoothing: float = 0.0,
    max_stretch: float = 0.25,
) -> ConformedArray:
    """``array`` drawn bent through ``measured`` contact positions (see the module's text for
    the method and its limits).

    ``measured``, ``contacts`` and ``toward`` are as for :func:`fit_array`. ``resolution`` and
    ``max_edge_mm`` are :func:`~neurodevices.grids.mesh.array_mesh`'s: the sheet is split so the
    bend shows; ``None`` keeps the flat mesh's few triangles, which then cut across the bend.
    ``smoothing`` (mm^2, 0: through every measured position) lets the surface pass near rather
    than through noisy positions.

    Raises ``ValueError`` where :func:`fit_array` does; when two measured neighbours
    (:func:`neighbour_pairs`) are further apart or closer together than on the flat array by
    more than ``max_stretch`` (contacts in the wrong order, or another model); when the side
    the contacts face is unknown (contacts measured along one line and no ``toward``); and when
    the measured positions fold the sheet over.
    """
    if smoothing < 0.0 or not math.isfinite(smoothing):
        raise ValueError(f"smoothing must be a finite number >= 0, not {smoothing}")
    fit = fit_array(array, measured, contacts, toward=toward)
    flat, pts, numbers = _measured(array, measured, contacts)
    if fit.side == "unknown":
        raise ValueError(
            f"the measured contacts of {array.id!r} lie on one line: give `toward`, a point the "
            "contacts face, to tell which way the sheet turns about it"
        )
    pairs = neighbour_pairs(array)
    where = {k: i for i, k in enumerate(numbers)}
    for a, b in pairs:
        if a in where and b in where:
            d0 = float(np.linalg.norm(flat[where[a]] - flat[where[b]]))
            d1 = float(np.linalg.norm(pts[where[a]] - pts[where[b]]))
            if abs(d1 / d0 - 1.0) > max_stretch:
                raise ValueError(
                    f"contacts {a} and {b} of {array.id!r} are measured {d1:.3g} mm apart, "
                    f"{d0:.3g} mm on the array (contacts in the wrong order, or another model?)"
                )
    rotation, offset = fit.transform[:3, :3], fit.transform[:3, 3]
    # The measured positions in the rigid fit's frame. A back contact's is moved down onto the
    # contact side along the surface's normal (found by refitting: first the frame's z), and a
    # contact behind another one counts once, at their mean.
    local = (pts - offset) @ rotation
    xy, at = np.unique(flat[:, :2], axis=0, return_inverse=True)
    at = at.ravel()
    count = np.bincount(at, minlength=len(xy))[:, None]
    normal_at = np.tile([0.0, 0.0, 1.0], (len(pts), 1))
    collinear = _collinear(flat)
    for _ in range(_BACK_ROUNDS if flat[:, 2].any() else 1):
        target = np.zeros((len(xy), 3))
        np.add.at(target, at, local - flat[:, 2:3] * normal_at)
        target /= count
        surface: _Plate | _Curve = (
            _Curve(xy, target, smoothing) if collinear else _Plate(xy, target, smoothing)
        )
        normal_at = _normal(*surface.at(flat[:, :2])[1:])

    centres = np.asarray(array.coords_mm, dtype=np.float64)
    value, dx, dy = surface.at(centres[:, :2])
    normal = _normal(dx, dy)
    value += centres[:, 2:3] * normal  # a back contact's face, the sheet's thickness above
    check = np.vstack([centres[:, :2], outline_polygon(array.outline, resolution)])
    if (_normal(*surface.at(check)[1:])[:, 2] <= 0.0).any():
        raise ValueError(f"the measured positions fold {array.id!r} over")
    frames = []
    for i in range(len(centres)):
        u, _, vt = np.linalg.svd(np.stack([dx[i], dy[i], normal[i]], axis=1))
        frames.append(u @ vt)

    mesh = tagged_mesh(array, resolution, max_edge_mm)
    parts = []
    for part, tags in zip(mesh.parts, mesh.tags, strict=True):
        v = part.vertices
        out = np.empty_like(v)
        smooth = tags == 0
        if smooth.any():
            f, fx, fy = surface.at(v[smooth, :2])
            out[smooth] = f + v[smooth, 2:3] * _normal(fx, fy)
        for k in np.unique(tags[~smooth]):
            sel = tags == k
            out[sel] = _affine(frames[k - 1], value[k - 1] - frames[k - 1] @ centres[k - 1], v[sel])
        placed = _affine(rotation, offset, out)
        parts.append(
            Part(part.kind, part.index, placed, part.faces.copy(), part.outer_count, part.material)
        )
    drawn = _affine(rotation, offset, value)
    back = np.array([array.faces_back(k) for k in range(1, len(centres) + 1)])
    facing = np.where(back[:, None], normal, -normal) @ rotation.T
    d0 = np.linalg.norm(centres[pairs[:, 0] - 1] - centres[pairs[:, 1] - 1], axis=1)
    d1 = np.linalg.norm(drawn[pairs[:, 0] - 1] - drawn[pairs[:, 1] - 1], axis=1)
    return ConformedArray(parts, drawn, facing, fit, pairs, d1 / d0 - 1.0)
