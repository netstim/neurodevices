"""The generated lead meshes (``neurodevices.leads.mesh``)."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import replace

import numpy as np
import pytest

from neurodevices.leads import Lead, contact_spans, get_lead, leads, levels_of, section_diameters
from neurodevices.leads.mesh import (
    DEFAULT_RESOLUTION,
    SHAFT_PAST_MM,
    SHAFT_TOP_MM,
    Part,
    lead_mesh,
    marker_arcs,
    segment_azimuths,
    shaft_top,
)

LEADS = leads()
DIRECTIONAL = [lead for lead in LEADS if lead.directional]


@pytest.fixture(scope="module")
def meshes() -> dict[str, list[Part]]:
    return {lead.id: lead_mesh(lead) for lead in LEADS}


def _wrap(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def _arc(vertices: np.ndarray) -> tuple[float, float] | None:
    """The (centre, width) in degrees of a piece's outer vertices; ``None`` for a ring."""
    radial = np.hypot(vertices[:, 0], vertices[:, 1])
    outer = vertices[radial >= 0.99 * radial.max()]
    angles = np.sort(np.degrees(np.arctan2(outer[:, 1], outer[:, 0])))
    gaps = np.diff(np.append(angles, angles[0] + 360.0))
    widest = int(np.argmax(gaps))
    if gaps[widest] < 30.0:
        return None
    width = 360.0 - float(gaps[widest])
    return _wrap(float(angles[(widest + 1) % len(angles)]) + width / 2.0), width


# --- validity ----------------------------------------------------------------------------------


@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_every_part_is_a_closed_outward_solid(lead: Lead, meshes: dict[str, list[Part]]) -> None:
    """Finite vertices, faces in range, no degenerate triangle, every edge shared by exactly two
    triangles that run it in opposite directions (closed, consistently wound), and a positive
    volume (normals out)."""
    for part in meshes[lead.id]:
        v, f = part.vertices, part.faces
        where = f"{lead.id} {part.kind} {part.index}"
        assert v.dtype == np.float64 and f.dtype == np.int64, where
        assert v.ndim == 2 and v.shape[1] == 3 and f.ndim == 2 and f.shape[1] == 3, where
        assert np.isfinite(v).all() and f.min() >= 0 and f.max() < len(v), where
        assert len(np.unique(f)) == len(v), f"{where}: unused vertices"
        tri = v[f]
        areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
        assert areas.min() > 1e-12, f"{where}: degenerate triangle"
        edges = Counter(
            (int(a), int(b)) for face in f for a, b in zip(face, np.roll(face, -1), strict=True)
        )
        assert all(n == 1 and edges[(b, a)] == 1 for (a, b), n in edges.items()), where
        volume = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0
        assert volume > 0.0, f"{where}: inward normals"


# --- structure ---------------------------------------------------------------------------------


@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_parts_come_as_contacts_then_markers_then_insulation(
    lead: Lead, meshes: dict[str, list[Part]]
) -> None:
    parts = meshes[lead.id]
    kinds = [p.kind for p in parts]
    assert kinds == sorted(kinds, key=["contact", "marker", "insulation"].index)
    for kind, count in (("contact", lead.num_contacts), ("marker", len(lead.marker))):
        assert [p.index for p in parts if p.kind == kind] == list(range(1, count + 1))
    insulation = [p.index for p in parts if p.kind == "insulation"]
    assert insulation == list(range(1, len(insulation) + 1)) and insulation


#: Leads whose contact centres are not their stored ``coords_mm``, in mm along the axis: the
#: drawn contacts follow the design keys (``contact_spans``), the stored centres 3.2.1's
#: template.
OFF_COORDS = {
    # 3.2.1 puts every contact 0.03 mm below the tip + contact layout.
    "aleva_directstim_directed": 0.03,
    # One-contact rodent templates centre the contact on the tip's top, not its middle.
    "elaine_rat_electrode": 0.05625,
    "fhc_wu_rat_electrode": 0.125,
}


@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_contacts_are_centred_on_their_stored_coordinates(
    lead: Lead, meshes: dict[str, list[Part]]
) -> None:
    """Along the axis at the stored centre (but :data:`OFF_COORDS`); a segment centred on its
    stored azimuth and ``segment_arc`` wide; each at its section's radius."""
    contacts = {p.index: p.vertices for p in meshes[lead.id] if p.kind == "contact"}
    d = section_diameters(lead)
    segmented = segment_azimuths(lead)
    offsets = []
    for level_index, level in enumerate(levels_of(lead)):
        tip = level_index == 0 and lead.tip_is_contact
        for k in level:
            v = contacts[k]
            x, y, z = lead.template.coords_mm[k - 1]
            offsets.append((v[:, 2].min() + v[:, 2].max()) / 2.0 - z)
            radius = np.hypot(v[:, 0], v[:, 1]).max()
            assert radius == pytest.approx((d.tip if tip else d.contact) / 2.0, abs=1e-12), k
            arc = _arc(v)
            if k in segmented:
                assert arc is not None and lead.segment_arc is not None
                assert _wrap(arc[0] - math.degrees(math.atan2(y, x))) == pytest.approx(0, abs=1e-6)
                assert arc[1] == pytest.approx(lead.segment_arc, abs=1e-6)
            else:
                assert arc is None, k
    worst = max(abs(o) for o in offsets)
    assert worst == pytest.approx(OFF_COORDS.get(lead.id, 0.0), abs=1e-6)


@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_contacts_follow_the_axial_layout(lead: Lead, meshes: dict[str, list[Part]]) -> None:
    contacts = {p.index: p.vertices for p in meshes[lead.id] if p.kind == "contact"}
    for level, (z0, z1) in zip(levels_of(lead), contact_spans(lead), strict=True):
        for k in level:
            assert contacts[k][:, 2].min() == pytest.approx(z0, abs=1e-12)
            assert contacts[k][:, 2].max() == pytest.approx(z1, abs=1e-12)


@pytest.mark.parametrize("lead", DIRECTIONAL, ids=lambda lead: lead.id)
def test_each_marker_piece_is_at_its_facing_contacts_azimuth(
    lead: Lead, meshes: dict[str, list[Part]]
) -> None:
    markers = [p.vertices for p in meshes[lead.id] if p.kind == "marker"]
    assert len(markers) == len(lead.marker)
    top = shaft_top(lead)
    for vertices, piece in zip(markers, lead.marker, strict=True):
        assert vertices[:, 2].min() == pytest.approx(piece.z0, abs=1e-12)
        assert vertices[:, 2].max() == pytest.approx(min(piece.z1, top), abs=1e-12)
        assert np.hypot(vertices[:, 0], vertices[:, 1]).max() == pytest.approx(
            section_diameters(lead).body / 2.0, abs=1e-12
        )
        arc = _arc(vertices)
        if piece.facing is None:
            assert arc is None
            continue
        assert arc is not None
        x, y, _ = lead.template.coords_mm[piece.facing - 1]
        facing = math.degrees(math.atan2(y, x))
        if piece.edge is None:
            assert _wrap(arc[0] - facing) == pytest.approx(0.0, abs=1e-6)
            assert arc[1] == pytest.approx(piece.arc, abs=1e-6)
            continue
        assert isinstance(piece.arc, tuple)
        for z in (piece.z0, piece.z_at(sum(piece.arc) / 2.0), piece.z1):  # rows of the mesh
            start, end = piece.span_at(facing, z)
            assert _span_from(vertices, z, start) == pytest.approx((0.0, end - start), abs=1e-6)


def _span_from(vertices: np.ndarray, z: float, start: float) -> tuple[float, float]:
    """The first and last angle, in degrees counterclockwise from ``start``, of the outer
    vertices in the row at height ``z``."""
    row = vertices[np.abs(vertices[:, 2] - z) < 1e-9]
    radial = np.hypot(row[:, 0], row[:, 1])
    angles = np.degrees(np.arctan2(row[:, 1], row[:, 0]))[radial >= 0.99 * radial.max()]
    from_start = (angles - start + 1e-9) % 360.0 - 1e-9
    return float(from_start.min()), float(from_start.max())


def _rolled(lead: Lead, degrees: float) -> Lead:
    """``lead`` with every contact turned ``degrees`` about the axis."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    coords = tuple((c * x - s * y, s * x + c * y, z) for x, y, z in lead.template.coords_mm)
    return replace(lead, template=replace(lead.template, coords_mm=coords))


@pytest.mark.parametrize("lead", DIRECTIONAL, ids=lambda lead: lead.id)
def test_the_marker_and_the_segments_roll_with_the_contacts(lead: Lead) -> None:
    before = {(p.kind, p.index): _arc(p.vertices) for p in lead_mesh(lead)}
    after = {(p.kind, p.index): _arc(p.vertices) for p in lead_mesh(_rolled(lead, 40.0))}
    turned = 0
    for key, arc in before.items():
        if key[0] == "insulation" or arc is None:
            continue
        rolled = after[key]
        assert rolled is not None
        assert _wrap(rolled[0] - arc[0]) == pytest.approx(40.0, abs=1e-6), key
        turned += 1
    assert turned == len(segment_azimuths(lead)) + sum(p.facing is not None for p in lead.marker)


def test_the_aleva_stripe_runs_to_the_end_of_the_shaft(meshes: dict[str, list[Part]]) -> None:
    lead = get_lead("aleva_directstim_directed")
    (stripe,) = [p for p in meshes[lead.id] if p.kind == "marker"]
    assert stripe.vertices[:, 2].max() == shaft_top(lead) == SHAFT_TOP_MM
    (arc,) = marker_arcs(lead)
    assert arc.piece.stripe and arc.z1 == SHAFT_TOP_MM and arc.centre_deg == pytest.approx(90.0)


def test_the_shaft_runs_to_70_mm_or_past_the_highest_contact() -> None:
    assert shaft_top(get_lead("medtronic_3389")) == SHAFT_TOP_MM
    long = get_lead("pmt_2102_16_142")
    assert shaft_top(long) == pytest.approx(contact_spans(long)[-1][1] + SHAFT_PAST_MM)
    cartesia = get_lead("boston_vercise_cartesia_hx")
    assert shaft_top(cartesia, 15.0) == pytest.approx(24.5 + SHAFT_PAST_MM)
    parts = lead_mesh(cartesia, shaft_top_mm=15.0)
    assert max(p.vertices[:, 2].max() for p in parts) == pytest.approx(29.5)


@pytest.mark.parametrize(
    "lead_id",
    [
        "boston_vercise_directed",
        "medtronic_3389",
        "elaine_rat_electrode",
        "aleva_directstim_directed",
    ],
)
def test_the_tip_is_domed(lead_id: str, meshes: dict[str, list[Part]]) -> None:
    """A spherical cap of height min(radius, tip length), on the axis at z = 0; a contact when
    the tip is one."""
    lead = get_lead(lead_id)
    tip = min(
        (p for p in meshes[lead_id] if p.kind != "marker"), key=lambda p: p.vertices[:, 2].min()
    )
    assert tip.kind == ("contact" if lead.tip_is_contact else "insulation")
    radius = section_diameters(lead).tip / 2.0
    height = min(radius, lead.tip_length)
    at_tip = tip.vertices[tip.vertices[:, 2] < 1e-12]
    np.testing.assert_allclose(at_tip, [[0.0, 0.0, 0.0]], atol=1e-15)
    sphere = (radius**2 + height**2) / (2.0 * height)
    v = tip.vertices
    on_axis = np.hypot(v[:, 0], v[:, 1]) == 0.0
    cap = v[(v[:, 2] <= height + 1e-12) & (~on_axis | (v[:, 2] == 0.0))]  # not the top cap's centre
    distance = np.linalg.norm(cap - [0.0, 0.0, sphere], axis=1)
    np.testing.assert_allclose(distance, sphere, atol=1e-12)


def test_a_lead_the_loader_would_refuse_is_not_drawn() -> None:
    lead = get_lead("boston_vercise_directed")
    with pytest.raises(ValueError, match="^boston_vercise_directed: marker pieces on a lead"):
        lead_mesh(replace(lead, directional=False))
    with pytest.raises(ValueError, match="^boston_vercise_directed: segmented contacts but no"):
        lead_mesh(replace(lead, segment_arc=None))


def test_the_resolution_sets_the_facets() -> None:
    lead = get_lead("boston_vercise_directed")
    coarse, fine = lead_mesh(lead, resolution=24), lead_mesh(lead, resolution=144)
    ring = [len(p.faces) for p in (coarse[-1], fine[-1])]
    assert ring[1] == 6 * ring[0]
    with pytest.raises(ValueError, match="at least 3"):
        lead_mesh(lead, resolution=2)


# --- coverage: every height and direction inside exactly one part ------------------------------


def _crossings(part: Part, origin: np.ndarray, direction: np.ndarray) -> int:
    """How often a ray crosses ``part``'s surface (Moller-Trumbore)."""
    tri = part.vertices[part.faces]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-15
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    t = origin - tri[:, 0]
    u = np.einsum("ij,ij->i", t, p) * inv
    q = np.cross(t, e1)
    v = (q @ direction) * inv
    dist = np.einsum("ij,ij->i", e2, q) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (dist > 0)
    return int(np.count_nonzero(hit))


@pytest.mark.parametrize(
    "lead_id",
    [lead.id for lead in DIRECTIONAL]
    + ["medtronic_3389", "microprobes_snex_100", "smartflow_ngs_nc_06", "dixi_d08_15cm"],
)
def test_every_direction_at_every_height_is_inside_exactly_one_part(lead_id: str) -> None:
    """A ray from just off the axis, outwards, starts inside exactly one part: the parts tile
    the lead without gap or overlap. Sampled between every two heights a vertex sits at (part
    boundaries and the rows of a tapered piece), in 36 directions placed off any boundary
    angle."""
    lead = get_lead(lead_id)
    parts = lead_mesh(lead, resolution=36)
    bounds = sorted({round(float(z), 9) for p in parts for z in p.vertices[:, 2]})
    heights = [(a + b) / 2.0 for a, b in zip(bounds, bounds[1:], strict=False)]
    ranges = [(p, p.vertices[:, 2].min(), p.vertices[:, 2].max()) for p in parts]
    for z in heights:
        here = [p for p, z0, z1 in ranges if z0 < z < z1]
        for k in range(36):
            angle = math.radians(10.0 * k + 3.7)
            direction = np.array([math.cos(angle), math.sin(angle), 0.0])
            origin = np.array([0.0, 0.0, z]) + 1e-6 * direction
            inside = [p for p in here if _crossings(p, origin, direction) % 2 == 1]
            assert len(inside) == 1, (z, 10.0 * k + 3.7, [(p.kind, p.index) for p in inside])


# --- the outer surface -------------------------------------------------------------------------


def _outer(parts: list[Part]) -> tuple[np.ndarray, np.ndarray]:
    """The outer faces of all parts as one mesh, coincident vertices merged."""
    vertices = np.concatenate([p.vertices for p in parts])
    offsets = np.cumsum([0] + [len(p.vertices) for p in parts[:-1]])
    faces = np.concatenate(
        [p.faces[: p.outer_count] + o for p, o in zip(parts, offsets, strict=True)]
    )
    keys = np.round(vertices * 1e8).astype(np.int64)
    _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    return vertices[first], inverse.reshape(-1)[faces]


def _volume(vertices: np.ndarray, faces: np.ndarray, origin: np.ndarray) -> float:
    tri = vertices[faces] - origin
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0)


def _seam_coverage_cancels(vertices: np.ndarray, edges: list[tuple[int, int]]) -> list[str]:
    """Problems with the boundary ``edges`` of a surface whose parts meet on circles about the
    axis, sampled differently on either side: each edge must lie on such a circle (both ends at
    one height and one radius), and on every circle the arcs run one way must cover exactly the
    arcs run the other way."""
    problems: list[str] = []
    seams: dict[tuple[float, float], list[tuple[float, float]]] = {}
    for a, b in edges:
        pa, pb = vertices[a], vertices[b]
        ra, rb = np.hypot(pa[0], pa[1]), np.hypot(pb[0], pb[1])
        if abs(pa[2] - pb[2]) > 1e-9 or abs(ra - rb) > 1e-9 or ra < 1e-9:
            problems.append(f"edge {pa} -> {pb} is no seam")
            continue
        start = math.degrees(math.atan2(pa[1], pa[0]))
        turn = _wrap(math.degrees(math.atan2(pb[1], pb[0])) - start)
        seams.setdefault((round(pa[2], 7), round(ra, 7)), []).append((start, turn))
    for seam, arcs in seams.items():
        cuts = sorted({(s + t * k) % 360.0 for s, t in arcs for k in (0, 1)})
        for lo, hi in zip(cuts, [*cuts[1:], cuts[0] + 360.0], strict=True):
            if hi - lo < 1e-7:
                continue
            mid = (lo + hi) / 2.0
            forward = sum((mid - s) % 360.0 < t for s, t in arcs if t > 0)
            backward = sum((mid - (s + t)) % 360.0 < -t for s, t in arcs if t < 0)
            if forward != backward:
                problems.append(f"seam z={seam[0]} r={seam[1]} at {mid:.3f} deg")
                break
    return problems


@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_the_outer_faces_close_the_lead(lead: Lead, meshes: dict[str, list[Part]]) -> None:
    """The outer faces of all parts form one closed, outward surface: every edge is run once each
    way, but where two parts meet on a circle about the axis with different vertices there (a
    ring against a level of segments), and there the arcs run each way cover each other. It
    encloses the volume the parts fill."""
    parts = meshes[lead.id]
    vertices, faces = _outer(parts)
    edges = Counter(
        (int(a), int(b)) for face in faces for a, b in zip(face, np.roll(face, -1), strict=True)
    )
    assert max(edges.values()) == 1, f"{lead.id}: an edge run twice the same way"
    boundary = [(a, b) for a, b in edges if (b, a) not in edges]
    assert not _seam_coverage_cancels(vertices, boundary), lead.id
    _assert_outer_volume(parts, DEFAULT_RESOLUTION, lead.id)


def _seam_tolerance(resolution: int) -> float:
    """The relative volume the seams' slivers may leave: a sliver's area goes with the chord's
    sagitta, so with 1/resolution². Measured 1.0e-5 at 72 (B33005/B33015), 4.1e-4 at 12; a
    missing step (SNEX-100's) is 5e-3."""
    return 2e-5 * (DEFAULT_RESOLUTION / resolution) ** 2


def _assert_outer_volume(parts: list[Part], resolution: int, where: str) -> None:
    """The outer faces enclose the volume the parts fill, up to the seams' slivers."""
    vertices, faces = _outer(parts)
    origin = np.array([0.3, -0.2, -1.0])
    total = sum(_volume(p.vertices, p.faces, origin) for p in parts)
    rel = _seam_tolerance(resolution)
    assert _volume(vertices, faces, origin) == pytest.approx(total, rel=rel), where


@pytest.mark.parametrize("resolution", [12, 24, 144])
@pytest.mark.parametrize("lead", DIRECTIONAL, ids=lambda lead: lead.id)
def test_the_outer_faces_enclose_the_volume_at_any_resolution(lead: Lead, resolution: int) -> None:
    _assert_outer_volume(lead_mesh(lead, resolution=resolution), resolution, lead.id)


def _parity(points: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """For each point, whether a ray from it crosses the triangles an odd number of times."""
    direction = np.array([0.5773, 0.6191, 0.5325])
    direction /= np.linalg.norm(direction)
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-15
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    out = np.empty(len(points), dtype=bool)
    for start in range(0, len(points), 256):
        t = points[start : start + 256, None, :] - tri[None, :, 0]
        u = np.einsum("kij,ij->ki", t, p) * inv
        q = np.cross(t, e1[None])
        v = (q @ direction) * inv
        dist = np.einsum("ij,kij->ki", e2, q) * inv
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (dist > 0)
        out[start : start + 256] = hit.sum(axis=1) % 2 == 1
    return out


@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_outer_faces_have_nothing_beyond_them_and_inner_faces_the_lead(lead: Lead) -> None:
    """Just outside each outer face is outside the lead; just outside each other face is inside
    it (in the part across), so no outer face lies inside the lead and none is missed."""
    parts = lead_mesh(lead, resolution=12)
    tri = np.concatenate([p.vertices[p.faces] for p in parts])
    outer = np.concatenate([np.arange(len(p.faces)) < p.outer_count for p in parts])
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    # Off the centroid, which can lie on a wall through the axis (a cap's fan triangle).
    probes = np.einsum("j,ijk->ik", [0.47, 0.31, 0.22], tri) + 1e-6 * normal
    inside = _parity(probes, tri)
    assert not inside[outer].any(), f"{lead.id}: an outer face inside the lead"
    assert inside[~outer].all(), f"{lead.id}: a face inside the lead not marked as such"


def test_outer_faces_are_the_side_the_steps_and_the_shaft_top() -> None:
    """On a ring lead every outer face is on the side or the shaft's top cap. On a stepped lead
    a wider part's cap is outer exactly outside the narrower part's radius."""
    plain = lead_mesh(get_lead("medtronic_3389"), resolution=24)
    top = shaft_top(get_lead("medtronic_3389"))
    for part in plain:
        tri = part.vertices[part.faces]
        radial = np.hypot(tri[..., 0], tri[..., 1])
        on_side = (radial > 0.635 - 1e-9).all(axis=1)
        on_top = (np.abs(tri[..., 2] - top) < 1e-9).all(axis=1)
        dome = np.ptp(tri[..., 2], axis=1) > 1e-12  # not the flat cap on top of it
        outer = np.arange(len(tri)) < part.outer_count
        if part.kind == "insulation" and part.index == 1:  # the domed tip
            assert (outer == (on_side | dome)).all()
        else:
            assert (outer == (on_side | on_top)).all(), (part.kind, part.index)
    lead = get_lead("smartflow_ngs_nc_06")
    d = section_diameters(lead)
    top = shaft_top(lead)
    outer_caps, inner_caps = [], []
    for part in lead_mesh(lead, resolution=24):
        tri = part.vertices[part.faces]
        flat = (np.abs(tri[..., 2] - tri[:, :1, 2]) < 1e-12).all(axis=1)
        flat &= np.abs(tri[:, 0, 2] - top) > 1e-9
        outer = np.arange(len(tri)) < part.outer_count
        outer_caps.append(tri[flat & outer])
        inner_caps.append(tri[flat & ~outer])
    radii = {round(float(r), 9) for r in np.hypot(*np.concatenate(outer_caps)[..., :2].T).ravel()}
    assert radii == {d.tip / 2.0, d.contact / 2.0, d.body / 2.0}
    inner = np.hypot(*np.concatenate(inner_caps)[..., :2].T)
    assert inner.max() == pytest.approx(d.contact / 2.0, abs=1e-12)
