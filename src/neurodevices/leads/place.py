"""Placing a lead built in its own frame onto a reconstruction's four marker points.

A lead's frame (``SCHEMA.md``, "Frame and units") has the tip at ``z = 0`` and the axis along
``+z``. A reconstruction saves four points per lead: ``head`` and ``tail`` on the axis, ``x``
and ``y`` off it at ``head``'s height (``y`` on the marker side). The lead's own copies of those
points are its template anchors (:func:`template_anchors`).

:func:`fit_lead_transform` is the placement: ``head`` and ``tail`` on the markers, ``x``/``y``
by direction only, so the lead keeps its model's width. :func:`fit_four_point_affine` is Lead-DBS
3.2.1's fit, which takes ``x``/``y`` as they were saved. Both return a ``4x4`` matrix for
:func:`apply`; a mesh's triangles go through :func:`place_faces`, which keeps them outward when
the matrix mirrors (a reconstruction whose ``y`` lies on the other side of the axis).

:func:`resolve_contacts` is how Lead-DBS 3.2.1 turns saved markers into contact centres
(``ea_resolvecoords``): that four-point affine of the lead's stored anchors, applied to its stored
contact centres.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray

from neurodevices.leads.spec import Lead

__all__ = [
    "apply",
    "fit_four_point_affine",
    "fit_lead_transform",
    "mirrors",
    "place_faces",
    "place_lead",
    "reconstruction_anchors",
    "resolve_contacts",
    "resolve_lead_contacts",
    "template_anchors",
]

Array = NDArray[np.float64]


def _points(value: ArrayLike, rows: int, what: str) -> Array:
    array = np.asarray(value, dtype=np.float64)
    if array.shape != (rows, 3) or not np.isfinite(array).all():
        raise ValueError(f"{what} must be {rows} finite [x, y, z] rows, not shape {array.shape}")
    return array


def _point(value: ArrayLike, what: str) -> Array:
    row: Array = _points(np.reshape(np.asarray(value, dtype=np.float64), (1, -1)), 1, what)[0]
    return row


def reconstruction_anchors(template: ArrayLike, lead_diameter: float) -> Array:
    """``template``'s ``head/tail/x/y`` rows with ``x`` and ``y`` at ``lead_diameter / 2``.

    Every reconstruction saves its ``x``/``y`` markers that far from ``head`` (Lead-DBS 3.2.1
    and 4.0 alike), whatever the lead's template has; a template whose ``x``/``y`` sit elsewhere
    (the SmartFlow cannula's, at its tip radius) would otherwise widen the placed lead by the
    ratio. Each keeps its direction from ``head``.
    """
    anchors = _points(template, 4, "template").copy()
    head = anchors[0]
    for row in (2, 3):
        offset = anchors[row] - head
        anchors[row] = head + offset * (lead_diameter / 2.0 / np.linalg.norm(offset))
    return anchors


def template_anchors(lead: Lead) -> Array:
    """``lead``'s ``head/tail/x/y`` points as ``(4, 3)``, ``x``/``y`` at the lead radius."""
    t = lead.template
    rows = [t.head_position, t.tail_position, t.x_position, t.y_position]
    return reconstruction_anchors(rows, lead.lead_diameter)


def fit_four_point_affine(template: ArrayLike, patient: ArrayLike) -> Array:
    """The ``4x4`` affine taking the 4 ``template`` points onto the 4 ``patient`` points.

    Lead-DBS 3.2.1's fit (``ea_mapelmodel2reco.m``): ``A\\B`` over the four homogeneous points,
    transposed. A general affine through four points, it carries any stretch and shear a
    non-linear normalization left in the saved points into the lead, including its width.
    Rows are ``head``, ``tail``, ``x``, ``y``.
    """
    a = np.hstack([_points(template, 4, "template"), np.ones((4, 1))])
    b = np.hstack([_points(patient, 4, "patient"), np.ones((4, 1))])
    return np.asarray(np.linalg.solve(a, b).T, dtype=np.float64)


def _unit(vector: Array, what: str) -> Array:
    """``vector`` scaled to length 1; ``ValueError`` naming ``what`` when it has (almost) none."""
    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm) or norm < 1e-9:
        raise ValueError(f"marker {what} has no direction (degenerate head/tail/x/y)")
    return vector / norm


def fit_lead_transform(
    template: ArrayLike, head: ArrayLike, tail: ArrayLike, x: ArrayLike, y: ArrayLike
) -> Array:
    """The ``4x4`` affine placing a lead built on ``template``'s anchors onto saved markers.

    ``template`` is ``(4, 3)``: the lead's own ``head``, ``tail``, ``x``, ``y``
    (:func:`template_anchors`). The fit is :func:`fit_four_point_affine` onto the saved ``head``
    and ``tail`` and only the *directions* of the saved ``x`` and ``y``: ``x`` taken
    perpendicular to the axis, ``y`` perpendicular to both on the side of the axis the saved
    ``y`` is on (so the roll, and a mirrored frame, are kept), each at its distance from ``head``
    in ``template``. The lead keeps its model's width whatever distance its markers were saved
    at; along the axis it is stretched so ``head`` and ``tail`` land on the markers.

    ``template``'s ``x``/``y`` must sit perpendicular to its axis and to each other, as every
    lead's do. Raises ``ValueError`` when the saved ``tail`` coincides with ``head``, or the saved
    ``x`` or ``y`` lies on the axis (``y`` also when it lies on ``x``'s line).
    """
    anchors = _points(template, 4, "template")
    h, t, px, py = (
        _point(p, name) for p, name in ((head, "head"), (tail, "tail"), (x, "x"), (y, "y"))
    )
    axis = _unit(t - h, "head-to-tail axis")
    x_dir = _unit((px - h) - ((px - h) @ axis) * axis, "x")
    y_dir = np.cross(axis, x_dir)
    side = float((py - h) @ y_dir)
    if abs(side) < 1e-9:
        raise ValueError("marker y has no direction (degenerate head/tail/x/y)")
    if side < 0.0:
        y_dir = -y_dir
    t_head = anchors[0]
    x_radius = float(np.linalg.norm(anchors[2] - t_head))
    y_radius = float(np.linalg.norm(anchors[3] - t_head))
    patient = np.vstack([h, t, h + x_radius * x_dir, h + y_radius * y_dir])
    return fit_four_point_affine(anchors, patient)


def place_lead(lead: Lead, head: ArrayLike, tail: ArrayLike, x: ArrayLike, y: ArrayLike) -> Array:
    """:func:`fit_lead_transform` of ``lead``'s :func:`template_anchors` onto saved markers."""
    return fit_lead_transform(template_anchors(lead), head, tail, x, y)


def _rows(value: ArrayLike, rows: int | None, what: str) -> Array:
    array = np.asarray(value, dtype=np.float64)
    if array.ndim != 2 or array.shape[1] != 3 or (rows is not None and array.shape[0] != rows):
        count = rows if rows is not None else "N"
        raise ValueError(f"{what} must be {count} [x, y, z] rows, not shape {array.shape}")
    return array


def resolve_contacts(anchors: ArrayLike, contacts: ArrayLike, patient: ArrayLike) -> Array:
    """Contact centres from saved markers, as Lead-DBS 3.2.1's ``ea_resolvecoords``.

    ``anchors`` is ``(4, 3)``: the lead's stored ``head``, ``tail``, ``x``, ``y``
    (``head_position``, ...), *not* :func:`template_anchors`. ``contacts`` is the lead's stored
    contact centres ``(N, 3)``, ``patient`` the saved ``head``, ``tail``, ``x``, ``y``. Solves
    ``E @ X = M`` over the four homogeneous rows and returns ``(X.T @ [contacts, 1].T)[:3].T``,
    the same arithmetic in the same order as ``ea_resolvecoords``. A general affine: unlike
    :func:`fit_lead_transform` it takes ``x``/``y`` at their saved distance. A non-finite saved
    point gives non-finite contacts, as in 3.2.1; callers that must not store those check first.
    """
    e = np.hstack([_rows(anchors, 4, "anchors"), np.ones((4, 1))])
    m = np.hstack([_rows(patient, 4, "patient"), np.ones((4, 1))])
    x = np.linalg.solve(e, m)
    points = _rows(contacts, None, "contacts")
    homogeneous = np.column_stack([points, np.ones(points.shape[0])])
    return np.asarray((x.T @ homogeneous.T)[:3].T, dtype=np.float64)


def resolve_lead_contacts(
    lead: Lead, head: ArrayLike, tail: ArrayLike, x: ArrayLike, y: ArrayLike
) -> Array:
    """:func:`resolve_contacts` of ``lead``'s stored anchors and contact centres."""
    t = lead.template
    anchors = [t.head_position, t.tail_position, t.x_position, t.y_position]
    patient = np.vstack([np.ravel(np.asarray(p, dtype=np.float64)) for p in (head, tail, x, y)])
    return resolve_contacts(anchors, t.coords_mm, patient)


def apply(transform: ArrayLike, points: ArrayLike) -> Array:
    """``(N, 3)`` ``points`` mapped by a ``4x4`` affine."""
    matrix = np.asarray(transform, dtype=np.float64)
    if matrix.shape != (4, 4):
        raise ValueError(f"transform must be 4x4, not shape {matrix.shape}")
    array = np.asarray(points, dtype=np.float64)
    if array.ndim != 2 or array.shape[1] != 3:
        raise ValueError(f"points must be (N, 3), not shape {array.shape}")
    return np.asarray(array @ matrix[:3, :3].T + matrix[:3, 3], dtype=np.float64)


def mirrors(transform: ArrayLike) -> bool:
    """Whether the ``4x4`` affine ``transform`` mirrors: its ``3x3`` part has a negative
    determinant."""
    matrix = np.asarray(transform, dtype=np.float64)
    if matrix.shape != (4, 4):
        raise ValueError(f"transform must be 4x4, not shape {matrix.shape}")
    return bool(np.linalg.det(matrix[:3, :3]) < 0.0)


def place_faces(transform: ArrayLike, faces: ArrayLike) -> NDArray[np.int64]:
    """``(M, 3)`` triangle ``faces`` for vertices placed by ``transform`` (:func:`apply`).

    A mirroring placement (:func:`mirrors`) turns every triangle inside out; its winding is then
    reversed (the second and third corner swapped), so triangles that ran counterclockwise seen
    from outside still do. Otherwise ``faces`` come back as they are.
    """
    array = np.asarray(faces, dtype=np.int64)
    if array.ndim != 2 or array.shape[1] != 3:
        raise ValueError(f"faces must be (M, 3), not shape {array.shape}")
    return array[:, [0, 2, 1]] if mirrors(transform) else array.copy()
