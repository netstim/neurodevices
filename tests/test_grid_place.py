"""Placing a cortical array on measured contacts (``neurodevices.grids.place``): synthetic arrays
bent over spheres, moved, with noise, missing and permuted contacts."""

from __future__ import annotations

import numpy as np
import pytest

from _grids import (
    IDS,
    closed_and_outward,
    fixture,
    load,
    on_sphere,
    random_rotation,
    raw,
    signed_volume,
)
from neurodevices.grids.mesh import array_mesh
from neurodevices.grids.place import apply, conform_array, fit_array, neighbour_pairs

GRIDS = ["synthetic_grid_4x5", "synthetic_grid_2x8_columns", "synthetic_grid_staggered"]
STRIPS = ["synthetic_strip_1x6", "synthetic_strip_2sided"]


def _moved(points: np.ndarray, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``points`` turned and shifted by a seeded proper motion; the motion's rotation and
    offset."""
    rotation = random_rotation(seed)
    offset = np.random.default_rng(seed + 1).uniform(-50.0, 50.0, 3)
    return points @ rotation.T + offset, rotation, offset


# --- the rigid fit ----------------------------------------------------------------------------


@pytest.mark.parametrize("array_id", IDS)
def test_the_flat_array_is_found_where_it_was_put(array_id: str) -> None:
    array = fixture(array_id)
    flat = np.asarray(array.coords_mm)
    measured, rotation, offset = _moved(flat, 3)
    # Straight below the contacts' middle: on a strip it fixes the turn about the row exactly.
    middle = flat.mean(axis=0)
    toward = offset + rotation @ np.array([middle[0], middle[1], -60.0])
    fit = fit_array(array, measured, toward=toward)
    assert fit.rms_mm < 1e-9 and fit.residuals_mm.shape == (array.num_contacts,)
    assert np.allclose(fit.transform[:3, :3], rotation, atol=1e-9)
    assert np.allclose(fit.transform[:3, 3], offset, atol=1e-9)
    assert np.linalg.det(fit.transform[:3, :3]) == pytest.approx(1.0)
    assert np.allclose(fit.facing, rotation @ [0.0, 0.0, -1.0])
    assert fit.side == ("toward" if array.kind == "strip" else "measured")
    assert np.allclose(apply(fit.transform, flat), measured, atol=1e-9)


@pytest.mark.parametrize("array_id", GRIDS)
def test_a_subset_of_contacts_places_the_grid(array_id: str) -> None:
    array = fixture(array_id)
    flat = np.asarray(array.coords_mm)
    measured, rotation, offset = _moved(flat, 5)
    keep = [0, 2, 3, array.num_contacts - 1, array.num_contacts - 3]
    fit = fit_array(array, measured[keep], [k + 1 for k in keep])
    assert fit.contacts == tuple(k + 1 for k in keep)
    assert fit.side == "measured"
    assert np.allclose(fit.transform[:3, :3], rotation, atol=1e-9)
    assert np.allclose(apply(fit.transform, flat), measured, atol=1e-9)


def test_noise_shows_in_the_residuals() -> None:
    array = fixture("synthetic_grid_4x5")
    flat = np.asarray(array.coords_mm)
    noise = np.random.default_rng(7).normal(scale=0.3, size=flat.shape)
    measured, rotation, _ = _moved(flat + noise, 9)
    fit = fit_array(array, measured)
    assert 0.15 < fit.rms_mm < 0.6
    assert np.allclose(fit.transform[:3, :3], rotation, atol=0.05)


@pytest.mark.parametrize("radius", [60.0, 70.0, 80.0])
def test_a_bent_grid_fits_with_residuals_from_the_bend(radius: float) -> None:
    array = fixture("synthetic_grid_4x5")
    bent, centre = on_sphere(array, radius)
    measured, rotation, offset = _moved(bent, 11)
    fit = fit_array(array, measured, toward=rotation @ centre + offset)
    # The flat grid against a 40 x 24 mm patch of the sphere: sag of about (20^2 + 12^2) / 2R.
    assert 0.3 < fit.rms_mm < 4.0
    assert fit.facing @ (rotation @ [0.0, 0.0, -1.0]) > 0.99


def test_one_row_leaves_the_turn_to_toward() -> None:
    array = fixture("synthetic_grid_4x5")
    flat = np.asarray(array.coords_mm)
    measured, rotation, offset = _moved(flat, 13)
    row = [0, 1, 2, 3, 4]  # contacts 1..5, the first row
    below = offset + rotation @ np.array([20.0, 0.0, -50.0])  # straight below the row
    fit = fit_array(array, measured[row], [k + 1 for k in row], toward=below)
    assert fit.side == "toward"
    assert fit.rms_mm < 1e-9
    assert np.allclose(fit.transform[:3, :3], rotation, atol=1e-9)  # the row and the side fix it
    unknown = fit_array(array, measured[row], [k + 1 for k in row])
    assert unknown.side == "unknown" and unknown.rms_mm < 1e-9
    above = offset + rotation @ np.array([20.0, 0.0, 50.0])
    flipped = fit_array(array, measured[row], [k + 1 for k in row], toward=above)
    assert np.allclose(flipped.facing, -fit.facing)  # a row alone allows either side


def test_a_mirrored_grid_is_refused() -> None:
    """Measured contacts numbered mirror-wise (the grid seen from the wrong side) cannot be
    placed with the contacts facing ``toward``."""
    array = fixture("synthetic_grid_4x5")
    flat = np.asarray(array.coords_mm) * [1.0, -1.0, 1.0]
    measured, rotation, offset = _moved(flat, 17)
    toward = offset + rotation @ np.array([20.0, -12.0, -60.0])
    with pytest.raises(ValueError, match="numbered mirror-wise"):
        fit_array(array, measured, toward=toward)
    assert fit_array(array, measured).side == "measured"  # without `toward` it cannot tell


def test_permuted_contacts_are_refused() -> None:
    array = fixture("synthetic_grid_4x5")
    flat = np.asarray(array.coords_mm)
    measured, _, _ = _moved(flat, 19)
    permuted = measured[np.random.default_rng(1).permutation(len(measured))]
    fit = fit_array(array, permuted)
    assert fit.rms_mm > 5.0
    with pytest.raises(ValueError, match="do not match 'synthetic_grid_4x5'"):
        fit_array(array, permuted, max_rms_mm=1.0)
    with pytest.raises(ValueError, match="wrong order, or another model"):
        conform_array(array, permuted)


@pytest.mark.parametrize(
    ("measured", "contacts", "match"),
    [
        (np.zeros((20, 2)), None, r"finite \(k, 3\) positions"),
        (np.full((20, 3), np.nan), None, r"finite \(k, 3\) positions"),
        (np.zeros((5, 3)), None, "name the contacts"),
        (np.zeros((2, 3)), [1, 21], "contacts 1 to 20, not \\[21\\]"),
        (np.zeros((2, 3)), [3, 3], "measured twice"),
        (np.zeros((2, 3)), [1.0, 2.0], "one contact number per"),
        (np.zeros((1, 3)), [1], "at least two measured"),
        (np.zeros((2, 3)), [1, 2], "coincide"),
    ],
)
def test_malformed_measurements_are_refused(
    measured: np.ndarray, contacts: list[float] | None, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        fit_array(fixture("synthetic_grid_4x5"), measured, contacts)


@pytest.mark.parametrize("scale", [1e-3, 0.1, 10.0, 25.4])
def test_positions_in_other_units_are_refused(scale: float) -> None:
    """Metres, cm or inches for mm: before, the fit returned a placement with a large RMS and
    no error; with ``toward`` a grid in metres could even pass the side check."""
    array = fixture("synthetic_grid_4x5")
    measured, _, _ = _moved(np.asarray(array.coords_mm), 41)
    with pytest.raises(ValueError, match="are the positions in mm"):
        fit_array(array, measured * scale)
    with pytest.raises(ValueError, match="are the positions in mm"):
        fit_array(array, measured[:2] * scale, [1, 2])


def test_a_bent_strip_and_a_subset_still_pass_the_scale_check() -> None:
    array = fixture("synthetic_strip_1x6")
    points, centre = on_sphere(array, 25.0)  # a tight bend shortens the chord
    fit_array(array, points, toward=centre)


def test_measured_positions_on_a_line_for_a_grid_are_refused() -> None:
    """Contacts of two rows measured along one line: the side is not fixed; before, the fit
    claimed it was (``side == "measured"``) with an arbitrary turn."""
    array = fixture("synthetic_grid_4x5")
    keep = [0, 1, 2, 5, 6]  # contacts of rows 1 and 2
    flat = np.asarray(array.coords_mm)[keep]
    line = np.zeros_like(flat)
    line[:, 0] = np.linalg.norm(flat - flat[0], axis=1)
    with pytest.raises(ValueError, match="lie on one line, its contacts do not"):
        fit_array(array, line, [k + 1 for k in keep])


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"toward": [np.nan, 0.0, 0.0]}, "toward must be one finite point"),
        ({"toward": [0.0, 0.0]}, "toward must be one finite point"),
        ({"toward": np.zeros((2, 3))}, "toward must be one finite point"),
        ({"max_rms_mm": float("nan")}, "max_rms_mm must be a positive number"),
        ({"max_rms_mm": -1.0}, "max_rms_mm must be a positive number"),
    ],
)
def test_bad_toward_and_max_rms_are_refused(kwargs: dict[str, object], match: str) -> None:
    """Before, a NaN ``toward`` was ignored (``side`` fell back to ``"unknown"`` or the check
    was skipped), a ``(2, 3)`` one failed in numpy's reshape, and a NaN ``max_rms_mm`` never
    refused anything."""
    array = fixture("synthetic_grid_4x5")
    measured, _, _ = _moved(np.asarray(array.coords_mm), 43)
    with pytest.raises(ValueError, match=match):
        fit_array(array, measured, **kwargs)  # type: ignore[arg-type]


def test_apply_refuses_wrong_shapes() -> None:
    with pytest.raises(ValueError, match="4x4"):
        apply(np.eye(3), np.zeros((1, 3)))
    with pytest.raises(ValueError, match=r"\(N, 3\)"):
        apply(np.eye(4), np.zeros(3))


# --- the conformed drawing --------------------------------------------------------------------


@pytest.fixture(scope="module", params=[(g, r) for g in GRIDS for r in (60.0, 80.0)])
def bent_grid(request: pytest.FixtureRequest) -> tuple[str, float, np.ndarray, np.ndarray, object]:
    array_id, radius = request.param
    array = fixture(array_id)
    points, centre = on_sphere(array, radius)
    measured, rotation, offset = _moved(points, 23)
    sphere = rotation @ centre + offset
    return array_id, radius, measured, sphere, conform_array(array, measured, toward=sphere)


def test_each_measured_contact_is_drawn_at_its_position(bent_grid: tuple) -> None:  # type: ignore[type-arg]
    array_id, _, measured, sphere, result = bent_grid
    assert np.abs(result.coords_mm - measured).max() < 1e-9
    to_centre = sphere - result.coords_mm
    to_centre /= np.linalg.norm(to_centre, axis=1, keepdims=True)
    assert np.einsum("ij,ij->i", result.normals, to_centre).min() > 0.99, array_id
    assert np.abs(result.stretch).max() < 0.03


def test_the_sheet_follows_the_sphere(bent_grid: tuple) -> None:  # type: ignore[type-arg]
    """The sheet's contact side between the contacts (inside their convex hull) lies on the
    sphere the contacts were laid on, within a quarter of a millimetre (a spline through
    contacts 5 to 10 mm apart, against a sphere of 60 to 80 mm), its back the sheet's thickness
    further out."""
    array_id, radius, _, sphere, result = bent_grid
    array = fixture(array_id)
    flat = array_mesh(array, max_edge_mm=2.0)[-1]
    distance = np.linalg.norm(result.parts[-1].vertices - sphere, axis=1)
    between = _in_hull(flat.vertices[:, :2], np.asarray(array.coords_mm)[:, :2])
    front = between & (flat.vertices[:, 2] == 0.0)
    back = between & (flat.vertices[:, 2] == array.sheet.thickness)
    assert front.sum() > 100 and back.sum() > 100
    assert np.abs(distance[front] - radius).max() < 0.25
    assert np.abs(distance[back] - radius - array.sheet.thickness).max() < 0.25


def _in_hull(points: np.ndarray, corners: np.ndarray) -> np.ndarray:
    """Whether each point lies in the convex hull of ``corners`` (gift wrapping, then a side
    test against every hull edge)."""
    pts = sorted(map(tuple, corners))
    hull: list[tuple[float, float]] = []
    for sweep in (pts, pts[::-1]):
        start = len(hull)
        for p in sweep:
            while (
                len(hull) >= start + 2
                and (
                    (hull[-1][0] - hull[-2][0]) * (p[1] - hull[-2][1])
                    - (hull[-1][1] - hull[-2][1]) * (p[0] - hull[-2][0])
                )
                <= 0.0
            ):
                hull.pop()
            hull.append(p)
        hull.pop()
    inside = np.ones(len(points), dtype=bool)
    for a, b in zip(hull, hull[1:] + hull[:1], strict=True):
        cross = (b[0] - a[0]) * (points[:, 1] - a[1]) - (b[1] - a[1]) * (points[:, 0] - a[0])
        inside &= cross >= -1e-9
    return inside


def test_the_bent_parts_stay_closed_and_the_contacts_rigid(bent_grid: tuple) -> None:  # type: ignore[type-arg]
    array_id, _, _, _, result = bent_grid
    array = fixture(array_id)
    flat = array_mesh(array, max_edge_mm=2.0)
    assert [p.name for p in result.parts] == [p.name for p in flat]
    for bent, before in zip(result.parts, flat, strict=True):
        assert np.array_equal(bent.faces, before.faces) and bent.outer_count == before.outer_count
        assert closed_and_outward(bent.vertices, bent.faces) == [], bent.name
        if bent.kind == "contact":
            d0 = np.linalg.norm(before.vertices[:, None] - before.vertices[None], axis=2)
            d1 = np.linalg.norm(bent.vertices[:, None] - bent.vertices[None], axis=2)
            assert np.abs(d1 - d0).max() < 1e-9, bent.name
    volume = sum(signed_volume(p.vertices, p.faces) for p in result.parts)
    assert volume == pytest.approx(sum(signed_volume(p.vertices, p.faces) for p in flat), rel=0.03)


def test_missing_contacts_are_drawn_on_the_sheet() -> None:
    array = fixture("synthetic_grid_4x5")
    points, centre = on_sphere(array, 70.0)
    measured, rotation, offset = _moved(points, 29)
    sphere = rotation @ centre + offset
    missing = [6, 12, 13]  # 0-based: contacts 7, 13, 14, inside the grid
    keep = [k for k in range(array.num_contacts) if k not in missing]
    result = conform_array(array, measured[keep], [k + 1 for k in keep], toward=sphere)
    assert np.abs(result.coords_mm[keep] - measured[keep]).max() < 1e-9
    assert np.abs(result.coords_mm[missing] - measured[missing]).max() < 0.2


def test_the_sheet_unsplit_when_max_edge_mm_is_none() -> None:
    array = fixture("synthetic_grid_4x5")
    points, centre = on_sphere(array, 70.0)
    measured, rotation, offset = _moved(points, 31)
    result = conform_array(array, measured, toward=rotation @ centre + offset, max_edge_mm=None)
    flat = array_mesh(array)
    assert [len(p.faces) for p in result.parts] == [len(p.faces) for p in flat]
    assert np.abs(result.coords_mm - measured).max() < 1e-9


def test_noise_with_smoothing_keeps_the_contacts_near_their_positions() -> None:
    array = fixture("synthetic_grid_4x5")
    points, centre = on_sphere(array, 70.0)
    measured, rotation, offset = _moved(points, 31)
    noisy = measured + np.random.default_rng(3).normal(scale=0.2, size=measured.shape)
    sphere = rotation @ centre + offset
    exact = conform_array(array, noisy, toward=sphere)
    assert np.abs(exact.coords_mm - noisy).max() < 1e-9
    smooth = conform_array(array, noisy, toward=sphere, smoothing=1.0)
    error = np.linalg.norm(smooth.coords_mm - measured, axis=1)
    assert 0.0 < np.abs(smooth.coords_mm - noisy).max() < 1.0
    assert error.mean() < np.linalg.norm(noisy - measured, axis=1).mean()
    with pytest.raises(ValueError, match="smoothing"):
        conform_array(array, noisy, toward=sphere, smoothing=-1.0)


@pytest.mark.parametrize("array_id", STRIPS)
def test_a_strip_bends_along_its_row_with_its_contacts_facing_toward(array_id: str) -> None:
    array = fixture(array_id)
    points, centre = on_sphere(array, 65.0)
    measured, rotation, offset = _moved(points, 37)
    sphere = rotation @ centre + offset
    result = conform_array(array, measured, toward=sphere)
    assert result.fit.side == "toward"
    # A contact measured behind another one over-determines the surface there: the drawing
    # passes between the two, within a small part of the sheet's thickness.
    tolerance = 0.05 if array.layout.back else 1e-9
    assert np.abs(result.coords_mm - measured).max() < tolerance
    to_centre = sphere - result.coords_mm
    to_centre /= np.linalg.norm(to_centre, axis=1, keepdims=True)
    facing = np.einsum("ij,ij->i", result.normals, to_centre)
    for k in range(1, array.num_contacts + 1):
        # A back contact faces away from the brain.
        assert facing[k - 1] < -0.99 if array.faces_back(k) else facing[k - 1] > 0.99
    for part in result.parts:
        assert closed_and_outward(part.vertices, part.faces) == [], part.name
    with pytest.raises(ValueError, match="give `toward`"):
        conform_array(array, measured)


def test_neighbour_pairs() -> None:
    pairs = neighbour_pairs(fixture("synthetic_grid_4x5")).tolist()
    assert [1, 2] in pairs and [1, 10] in pairs and [1, 9] not in pairs
    assert len(pairs) == 4 * 4 + 5 * 3  # along the 4 rows and the 5 columns
    two = neighbour_pairs(fixture("synthetic_strip_2sided")).tolist()
    assert two == [[1, 2], [2, 3], [3, 4], [5, 6], [6, 7], [7, 8]]  # never across the sheet
    staggered = neighbour_pairs(fixture("synthetic_grid_staggered")).tolist()
    assert [1, 5] in staggered and [1, 2] in staggered and [1, 9] not in staggered


def _side_pairs(rows: int, cols: int) -> set[tuple[int, int]]:
    """The side neighbours of a ``rows`` x ``cols`` layout numbered along rows, written out
    from the cells, not from distances."""
    pairs = set()
    for r in range(rows):
        for c in range(cols):
            n = r * cols + c + 1
            if c + 1 < cols:
                pairs.add((n, n + 1))
            if r + 1 < rows:
                pairs.add((n, n + cols))
    return pairs


@pytest.mark.parametrize(("pitch", "row_pitch"), [(10.0, 10.0), (5.0, 10.0), (10.0, 5.0)])
def test_neighbour_pairs_are_the_side_neighbours_whatever_the_pitches(
    pitch: float, row_pitch: float
) -> None:
    """A square layout's diagonals are not neighbours (they were, at 1.5 times the nearest
    distance), and the longer pitch's neighbours are (they were not, at twice the other)."""
    data = raw("synthetic_grid_4x5")
    data["layout"].update(pitch=pitch, row_pitch=row_pitch, order="rows")
    data["sheet"]["size"] = [4 * pitch + 12.0, 3 * row_pitch + 12.0]
    data["sheet"]["centre"]["drawn"] = [2 * pitch, 1.5 * row_pitch]
    data["contact"]["exposed_diameter"] = 2.0
    data["contact"]["exposed_area"] = 3.14
    got = {tuple(p) for p in neighbour_pairs(load(data)).tolist()}
    assert got == _side_pairs(4, 5)


def test_a_square_packaged_grid_has_no_diagonal_neighbours() -> None:
    from neurodevices.grids import get_array

    assert {tuple(p) for p in neighbour_pairs(get_array("adtech_fg64c_sp10x")).tolist()} == (
        _side_pairs(8, 8)
    )
