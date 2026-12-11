"""Placement of a lead onto a reconstruction's markers (``neurodevices.leads.place``)."""

from __future__ import annotations

import numpy as np
import pytest

from neurodevices.leads import get_lead
from neurodevices.leads.place import (
    apply,
    fit_four_point_affine,
    fit_lead_transform,
    place_lead,
    reconstruction_anchors,
    resolve_contacts,
    resolve_lead_contacts,
    template_anchors,
)

#: An arbitrary turn for a placed lead (rows orthonormal, determinant +1).
TURN = np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])
SHIFT = np.array([12.0, -5.0, 3.0])


def placed_markers(
    lead_id: str,
    distance: float,
    *,
    x_lift: float = 0.0,
    y_lean: float = 0.0,
    mirror: bool = False,
) -> dict[str, np.ndarray]:
    """The lead's anchors turned, moved and stretched 1.1x along the axis, ``x`` and ``y`` saved
    ``distance`` from ``head``. ``x_lift`` tilts ``x`` towards ``tail`` and ``y_lean`` tips ``y``
    towards ``x`` (in mm), as a non-linear warp leaves them; ``mirror`` puts ``y`` on the other
    side of the axis."""
    anchors = template_anchors(get_lead(lead_id))
    head = anchors[0]
    tail = head + 1.1 * (anchors[1] - head)
    x = head + distance * np.array([1.0, 0.0, 0.0]) + x_lift * np.array([0.0, 0.0, 1.0])
    y = head + distance * np.array([y_lean, -1.0 if mirror else 1.0, 0.0])
    points = {"head": head, "tail": tail, "x": x, "y": y}
    return {k: TURN @ v + SHIFT for k, v in points.items()}


def radial(points: np.ndarray, m: dict[str, np.ndarray]) -> np.ndarray:
    axis = (m["tail"] - m["head"]) / np.linalg.norm(m["tail"] - m["head"])
    offsets = points - m["head"]
    return np.asarray(np.linalg.norm(offsets - np.outer(offsets @ axis, axis), axis=1))


def azimuth(points: np.ndarray, m: dict[str, np.ndarray]) -> np.ndarray:
    """Each point's angle about the markers' axis from their ``x``, towards their ``y``."""
    axis = (m["tail"] - m["head"]) / np.linalg.norm(m["tail"] - m["head"])
    ex = m["x"] - m["head"]
    ex -= (ex @ axis) * axis
    ex /= np.linalg.norm(ex)
    ey = np.cross(axis, ex)
    offsets = points - m["head"]
    return np.asarray(np.arctan2(offsets @ ey, offsets @ ex))


def test_the_template_anchors_place_a_lead_where_it_is() -> None:
    for lead_id in ("medtronic_3389", "boston_vercise_cartesia_x", "aleva_directstim_directed"):
        anchors = template_anchors(get_lead(lead_id))
        transform = fit_lead_transform(anchors, *anchors)
        np.testing.assert_allclose(transform, np.eye(4), atol=1e-12)


def test_the_smartflow_anchors_move_out_to_the_lead_radius() -> None:
    """Its stored x/y sit at the 0.2 mm tip's radius; a reconstruction's at the body's."""
    lead = get_lead("smartflow_ngs_nc_06")
    anchors = template_anchors(lead)
    head = anchors[0]
    np.testing.assert_allclose(np.linalg.norm(anchors[2:] - head, axis=1), 0.825, rtol=1e-12)
    np.testing.assert_array_equal(
        anchors[:2], [lead.template.head_position, lead.template.tail_position]
    )
    np.testing.assert_allclose(
        reconstruction_anchors(anchors, 1.0)[2], head + [0.5, 0.0, 0.0], atol=1e-15
    )


@pytest.mark.parametrize("mirror", [False, True])
def test_skewed_markers_give_an_orthonormal_frame_at_the_lead_radius(mirror: bool) -> None:
    """``x`` tilted towards ``tail`` and ``y`` leaning towards ``x`` (a non-linear warp's shear)
    are made perpendicular, ``x`` first; ``y`` keeps the side of the axis it was saved on, so a
    mirrored frame stays mirrored."""
    lead = get_lead("medtronic_b33005")
    radius = lead.lead_diameter / 2
    template = template_anchors(lead)
    m = placed_markers(lead.id, 0.9, x_lift=0.4, y_lean=0.5, mirror=mirror)

    transform = fit_lead_transform(template, m["head"], m["tail"], m["x"], m["y"])
    linear = transform[:3, :3]
    np.testing.assert_allclose(linear[:, :2].T @ linear[:, :2], np.eye(2), atol=1e-12)
    np.testing.assert_allclose(linear[:, :2].T @ linear[:, 2], 0.0, atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(linear[:, 2]), 1.1, rtol=1e-12)
    assert (np.linalg.det(linear) < 0) == mirror
    placed = apply(transform, template)
    np.testing.assert_allclose(placed[0], m["head"], atol=1e-12)
    np.testing.assert_allclose(placed[1], m["tail"], atol=1e-12)
    assert azimuth(placed[2:3], m)[0] == pytest.approx(0.0, abs=1e-12)
    assert np.sign(azimuth(m["y"][None], m)[0]) == (-1.0 if mirror else 1.0)
    assert azimuth(placed[3:4], m)[0] == pytest.approx(-np.pi / 2 if mirror else np.pi / 2)
    np.testing.assert_allclose(radial(placed[2:], m), radius, atol=1e-12)
    straight = placed_markers(lead.id, radius, mirror=mirror)
    np.testing.assert_allclose(transform, place_lead(lead, *straight.values()), rtol=0, atol=1e-12)


@pytest.mark.parametrize(
    "lead_id", ["aleva_directstim_directed", "numed_minilead", "medtronic_b33005", "medtronic_3389"]
)
@pytest.mark.parametrize("factor", [0.5, 1.0, 3.0])
def test_a_lead_keeps_its_width_whatever_distance_its_markers_were_saved_at(
    lead_id: str, factor: float
) -> None:
    """Only the directions of ``x``/``y`` place it: a lead saved before its model's diameter
    was corrected is drawn as one saved at the lead radius. Lead-DBS 3.2.1's four-point fit
    draws it at the saved distance."""
    lead = get_lead(lead_id)
    radius = lead.lead_diameter / 2
    reference = place_lead(lead, *placed_markers(lead_id, radius).values())
    m = placed_markers(lead_id, factor * radius)
    transform = place_lead(lead, *m.values())
    np.testing.assert_allclose(transform, reference, rtol=0, atol=1e-9)
    coords = np.asarray(lead.template.coords_mm)
    off_axis = np.hypot(coords[:, 0], coords[:, 1]) > 0
    np.testing.assert_allclose(radial(apply(transform, coords), m)[off_axis], radius, atol=1e-9)
    affine = fit_four_point_affine(template_anchors(lead), np.vstack(list(m.values())))
    np.testing.assert_allclose(
        radial(apply(affine, coords), m)[off_axis], factor * radius, atol=1e-9
    )


def test_the_four_point_affine_maps_the_four_points_exactly() -> None:
    template = template_anchors(get_lead("boston_vercise_directed"))
    rng = np.random.default_rng(3)
    patient = template @ rng.normal(size=(3, 3)).T + rng.normal(size=3)
    affine = fit_four_point_affine(template, patient)
    np.testing.assert_allclose(apply(affine, template), patient, atol=1e-10)
    np.testing.assert_array_equal(affine[3], [0.0, 0.0, 0.0, 1.0])


@pytest.mark.parametrize(
    ("x", "y"),
    [
        ([0.0, 0.0, 0.5], [0.0, 1.0, 0.0]),
        ([1.0, 0.0, 0.0], [2.0, 0.0, 0.3]),
        ([1.0, 0.0, 0.0], [0.0, 0.0, 3.0]),
    ],
    ids=["x on the axis", "y on x's line", "y on the axis"],
)
def test_a_marker_without_an_x_or_y_direction_is_refused(x: list[float], y: list[float]) -> None:
    template = np.array([[0, 0, 1.0], [0, 0, 7.0], [0.6, 0, 1.0], [0, 0.6, 1.0]])
    with pytest.raises(ValueError, match="no direction"):
        fit_lead_transform(template, [0.0, 0.0, 0.0], [0.0, 0.0, 6.0], x, y)


def test_a_marker_whose_tail_is_its_head_is_refused() -> None:
    template = np.array([[0, 0, 1.0], [0, 0, 7.0], [0.6, 0, 1.0], [0, 0.6, 1.0]])
    with pytest.raises(ValueError, match="head-to-tail axis has no direction"):
        fit_lead_transform(template, [1.0, 2, 3], [1.0, 2, 3], [2.0, 2, 3], [1.0, 3, 3])


@pytest.mark.parametrize(
    ("args", "match"),
    [
        ((np.zeros((3, 3)), [0, 0, 0], [0, 0, 1], [1, 0, 0], [0, 1, 0]), "template must be 4"),
        ((np.eye(4)[:, :3], [0, 0], [0, 0, 1], [1, 0, 0], [0, 1, 0]), "head must be 1"),
        ((np.eye(4)[:, :3], [0, 0, np.nan], [0, 0, 1], [1, 0, 0], [0, 1, 0]), "head must be 1"),
    ],
)
def test_malformed_points_are_refused(args: tuple[object, ...], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        fit_lead_transform(*args)  # type: ignore[arg-type]


def test_apply_refuses_a_wrong_shape() -> None:
    with pytest.raises(ValueError, match="4x4"):
        apply(np.eye(3), np.zeros((1, 3)))
    with pytest.raises(ValueError, match=r"\(N, 3\)"):
        apply(np.eye(4), np.zeros(3))


def _ea_resolvecoords(markers: dict[str, np.ndarray], lead_id: str) -> np.ndarray:
    """Lead-DBS 3.2.1's ``ea_resolvecoords`` (and Lead-DBS 4.0's ``resolve_coords``) written out:
    ``X = E \\ M`` over the homogeneous anchor rows, contacts ``(X' * [c, 1]')'``."""
    t = get_lead(lead_id).template
    m = np.array([np.append(markers[k], 1.0) for k in ("head", "tail", "x", "y")])
    e = np.array(
        [
            np.append(t.head_position, 1.0),
            np.append(t.tail_position, 1.0),
            np.append(t.x_position, 1.0),
            np.append(t.y_position, 1.0),
        ]
    )
    x = np.linalg.solve(e, m)
    contacts = np.asarray(t.coords_mm, dtype=np.float64)
    return np.asarray((x.T @ np.column_stack([contacts, np.ones(len(contacts))]).T)[:3].T)


@pytest.mark.parametrize(
    "lead_id",
    [
        "medtronic_3389",
        "boston_vercise_cartesia_x",
        "aleva_directstim_directed",
        "smartflow_ngs_nc_06",
    ],
)
def test_resolve_contacts_is_ea_resolvecoords_to_the_bit(lead_id: str) -> None:
    m = placed_markers(lead_id, 0.9, x_lift=0.2, y_lean=0.15)
    got = resolve_lead_contacts(get_lead(lead_id), m["head"], m["tail"], m["x"], m["y"])
    want = _ea_resolvecoords(m, lead_id)
    assert got.shape == want.shape and np.array_equal(got, want)


def test_resolving_the_stored_anchors_gives_the_stored_contacts() -> None:
    lead = get_lead("boston_vercise_cartesia_hx")
    t = lead.template
    got = resolve_lead_contacts(lead, t.head_position, t.tail_position, t.x_position, t.y_position)
    np.testing.assert_allclose(got, np.array(t.coords_mm), rtol=0, atol=1e-12)


def test_resolve_contacts_keeps_the_saved_width_unlike_the_placement() -> None:
    """A general affine: x/y saved twice as far out spread the segments twice as far."""
    lead_id = "boston_vercise_directed"
    lead = get_lead(lead_id)
    m = placed_markers(lead_id, lead.lead_diameter)  # x/y at the diameter, not the radius
    resolved = resolve_lead_contacts(lead, m["head"], m["tail"], m["x"], m["y"])
    placed = apply(place_lead(lead, m["head"], m["tail"], m["x"], m["y"]), lead.template.coords_mm)
    segment = 1  # contact 2, a segment
    assert radial(resolved[[segment]], m)[0] == pytest.approx(2 * radial(placed[[segment]], m)[0])


def test_resolve_contacts_passes_a_non_finite_marker_through() -> None:
    lead = get_lead("medtronic_3389")
    t = lead.template
    got = resolve_lead_contacts(lead, [np.nan, 0, 0], t.tail_position, t.x_position, t.y_position)
    assert not np.isfinite(got).all()


@pytest.mark.parametrize(
    ("anchors", "contacts", "patient", "match"),
    [
        (np.zeros((3, 3)), np.zeros((2, 3)), np.zeros((4, 3)), "anchors must be 4"),
        (np.eye(4, 3), np.zeros((2, 2)), np.zeros((4, 3)), "contacts must be N"),
        (np.eye(4, 3), np.zeros((2, 3)), np.zeros((4, 2)), "patient must be 4"),
    ],
)
def test_resolve_contacts_refuses_wrong_shapes(
    anchors: np.ndarray, contacts: np.ndarray, patient: np.ndarray, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        resolve_contacts(anchors, contacts, patient)
