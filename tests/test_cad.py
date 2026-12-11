"""The exact solids and STEP files (``neurodevices.leads.cad``); skipped without build123d.

Each lead's solids are checked against values worked out here from the lead file alone
(volume, outer surface, each contact's tissue-facing area) and against the mesh at
:data:`MESH_RESOLUTION`.
"""

from __future__ import annotations

import functools
import importlib.util
import math
import re
import subprocess
import sys
from dataclasses import replace
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from _resources import reason as missing
from _tree import this_tree_env
from neurodevices.leads import Lead, contact_spans, get_lead, leads, levels_of, section_diameters
from neurodevices.leads.export import GLB_MATERIALS
from neurodevices.leads.mesh import Part, lead_mesh, shaft_top

LEADS = leads()

#: The mesh the solids are compared with: 720 facets around a circle (0.5 deg each).
MESH_RESOLUTION = 720
#: Solids against the values worked out from the file: OpenCascade integrates exact surfaces.
EXACT_REL = 1e-7
#: Solids against the mesh. Cylinders and sectors agree within 1.5e-5 (a 720-gon's area and
#: perimeter are within 1.3e-5 and 3.2e-6 of the circle's); a domed tip's 60 rings
#: (``resolution // 12``) leave 1.8e-4 on ELAINE's hemispherical tip contact.
MESH_REL = 5e-4
#: Bounding boxes: the mesh has vertices at 0, 90, 180 and 270 deg on every full ring.
BBOX_ABS = 1e-6


@functools.cache
def _bodies(lead_id: str) -> list[Any]:
    from neurodevices.leads.cad import lead_solids

    return lead_solids(get_lead(lead_id))


@functools.cache
def _mesh(lead_id: str) -> list[Part]:
    return lead_mesh(get_lead(lead_id), resolution=MESH_RESOLUTION)


needs_cad = pytest.mark.skipif(importlib.util.find_spec("build123d") is None, reason=missing("cad"))


# --- the values worked out from the file ------------------------------------------------------


def _profile(lead: Lead) -> list[tuple[float, float, float, bool]]:
    """``(z0, z1, radius, domed)`` from the tip to the shaft's top, as SCHEMA.md lays it out."""
    d = section_diameters(lead)
    spans = contact_spans(lead)
    rows: list[tuple[float, float, float, bool]] = []
    if not lead.tip_is_contact and lead.tip_length > 0.0:
        rows.append((0.0, lead.tip_length, d.tip / 2.0, True))
    for i, ((z0, z1), level) in enumerate(zip(spans, levels_of(lead), strict=True)):
        if rows and z0 > rows[-1][1] + 1e-9:
            rows.append((rows[-1][1], z0, d.gap / 2.0, False))
        tip = i == 0 and lead.tip_is_contact
        rows.append((z0, z1, (d.tip if tip else d.contact) / 2.0, tip and len(level) == 1))
    rows.append((spans[-1][1], shaft_top(lead), d.body / 2.0, False))
    return [row for row in rows if row[1] - row[0] > 1e-9]


def _side(z0: float, z1: float, r: float, domed: bool) -> tuple[float, float]:
    """Volume and side area of one row; a domed row starts with a spherical cap of height
    ``min(r, length)`` meeting the cylinder."""
    length = z1 - z0
    if not domed:
        return math.pi * r * r * length, 2.0 * math.pi * r * length
    h = min(r, length)
    s = (r * r + h * h) / (2.0 * h)
    cap_volume = math.pi * h * h * (3.0 * s - h) / 3.0
    return cap_volume + math.pi * r * r * (length - h), 2.0 * math.pi * (s * h + r * (length - h))


def _envelope(lead: Lead) -> tuple[float, float]:
    """The lead's volume and outer surface area."""
    rows = _profile(lead)
    volume = area = 0.0
    for z0, z1, r, domed in rows:
        v, a = _side(z0, z1, r, domed)
        volume += v
        area += a
    radii = [None if rows[0][3] else 0.0, *[r for _, _, r, _ in rows], 0.0]
    for below, above in zip(radii, radii[1:], strict=False):
        if below is not None and above is not None:
            area += math.pi * abs(above * above - below * below)
    return volume, area


def _contact_areas(lead: Lead) -> dict[int, float]:
    """Each contact's outer area: its side, and the ring of each end cap the lead's neighbouring
    row is narrower than (all of a cap nothing lies across), times its share of the circle."""
    rows = _profile(lead)
    spans = contact_spans(lead)
    areas: dict[int, float] = {}
    for (z0, z1), level in zip(spans, levels_of(lead), strict=True):
        i = next(n for n, row in enumerate(rows) if abs(row[0] - z0) < 1e-9)
        _, _, r, domed = rows[i]
        area = _side(z0, z1, r, domed)[1]
        below = None if domed else (rows[i - 1][2] if i > 0 else 0.0)
        above = rows[i + 1][2] if i + 1 < len(rows) else 0.0
        for neighbour in (below, above):
            if neighbour is not None and neighbour < r:
                area += math.pi * (r * r - neighbour * neighbour)
        share = 1.0 if len(level) == 1 else (lead.segment_arc or 0.0) / 360.0
        for k in level:
            areas[k] = area * share
    return areas


# --- checks -----------------------------------------------------------------------------------


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_bodies_are_named_valid_solids(lead: Lead) -> None:
    bodies = _bodies(lead.id)
    names = [b.name for b in bodies]
    expected = [f"contact_{k}" for k in range(1, lead.num_contacts + 1)]
    expected += [f"marker_{k}" for k, p in enumerate(lead.marker, start=1) if not p.stripe]
    assert names == [*expected, "insulation"]
    for body in bodies:
        assert body.shape.is_valid, f"{lead.id} {body.name}"
        assert body.shape.solids(), f"{lead.id} {body.name}"
        assert all(s.volume > 0.0 for s in body.shape.solids()), f"{lead.id} {body.name}"
        for face in body.shape.faces():  # exact: no triangulated or spline surfaces
            assert face.geom_type.name in {"PLANE", "CYLINDER", "SPHERE"}, (
                f"{lead.id} {body.name}: {face.geom_type}"
            )


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_bodies_do_not_overlap(lead: Lead) -> None:
    bodies = _bodies(lead.id)
    solids = [(b.name, s) for b in bodies for s in b.shape.solids()]
    for (name_a, a), (name_b, b) in combinations(solids, 2):
        box_a, box_b = a.bounding_box(), b.bounding_box()
        overlap = [
            min(hi_a, hi_b) - max(lo_a, lo_b)
            for lo_a, hi_a, lo_b, hi_b in zip(
                box_a.min, box_a.max, box_b.min, box_b.max, strict=True
            )
        ]
        if min(overlap) <= 1e-9:
            continue
        common = a.intersect(b)
        volume = 0.0 if common is None else sum(s.volume for s in common.solids())
        assert volume < 1e-9, f"{lead.id}: {name_a} and {name_b} share {volume} mm3"


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_bodies_fill_the_envelope(lead: Lead) -> None:
    """Without overlaps, the bodies' volumes add up to the lead's and their outer faces to its
    surface only if together they fill it once."""
    bodies = _bodies(lead.id)
    volume, area = _envelope(lead)
    assert sum(b.volume for b in bodies) == pytest.approx(volume, rel=EXACT_REL)
    assert sum(b.outer_area for b in bodies) == pytest.approx(area, rel=EXACT_REL)


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_contact_areas_match_the_file_and_the_mesh(lead: Lead) -> None:
    bodies = {b.name: b for b in _bodies(lead.id)}
    mesh = {(p.kind, p.index): p for p in _mesh(lead.id)}
    for k, expected in _contact_areas(lead).items():
        body = bodies[f"contact_{k}"]
        assert body.outer_area == pytest.approx(expected, rel=EXACT_REL), f"contact {k}"
        assert body.outer_area == pytest.approx(_outer_area(mesh["contact", k]), rel=MESH_REL)


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_volumes_match_the_mesh(lead: Lead) -> None:
    """Total and per contact; a marker piece's outer area (its volume differs where its wall
    beside the insulation is the taper's cut plane, ``cad`` docstring)."""
    bodies = {b.name: b for b in _bodies(lead.id)}
    parts = _mesh(lead.id)
    total = sum(_volume(p) for p in parts)
    assert sum(b.volume for b in bodies.values()) == pytest.approx(total, rel=MESH_REL)
    for part in parts:
        if part.kind == "contact":
            body = bodies[f"contact_{part.index}"]
            assert body.volume == pytest.approx(_volume(part), rel=MESH_REL), body.name
        elif part.kind == "marker":
            if lead.marker[part.index - 1].stripe:
                assert f"marker_{part.index}" not in bodies
                continue
            body = bodies[f"marker_{part.index}"]
            assert body.outer_area == pytest.approx(_outer_area(part), rel=MESH_REL), body.name
            if lead.marker[part.index - 1].taper is None:
                assert body.volume == pytest.approx(_volume(part), rel=MESH_REL), body.name


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_bounding_box_matches_the_mesh(lead: Lead) -> None:
    from build123d import Compound

    box = Compound([b.shape for b in _bodies(lead.id)]).bounding_box(optimal=True)
    vertices = np.concatenate([p.vertices for p in _mesh(lead.id)])
    np.testing.assert_allclose(tuple(box.min), vertices.min(axis=0), atol=BBOX_ABS)
    np.testing.assert_allclose(tuple(box.max), vertices.max(axis=0), atol=BBOX_ABS)


@needs_cad
def test_plane_tapered_marker_area() -> None:
    """SenSight's wedges: the outer area is r times the integral of the width over z."""
    lead = get_lead("medtronic_b33005")
    bodies = {b.name: b for b in _bodies(lead.id)}
    r = lead.lead_diameter / 2.0
    for n, piece in enumerate(lead.marker, start=1):
        if piece.taper != "plane":
            continue
        z = np.linspace(piece.z0, piece.z1, 200_001)
        widths = np.radians([piece.arc_at(float(v)) for v in z])
        expected = r * float(np.sum((widths[1:] + widths[:-1]) / 2.0 * np.diff(z)))
        assert bodies[f"marker_{n}"].outer_area == pytest.approx(expected, rel=1e-6)


@needs_cad
def test_a_printed_stripe_is_not_a_body() -> None:
    """Aleva's stripe is ink: no marker body, and the insulation fills its place (the lead's
    volume is all contacts and insulation)."""
    lead = get_lead("aleva_directstim_directed")
    assert [p.stripe for p in lead.marker] == [True]
    bodies = _bodies(lead.id)
    assert [b.kind for b in bodies if b.kind != "contact"] == ["insulation"]
    assert sum(b.volume for b in bodies) == pytest.approx(_envelope(lead)[0], rel=EXACT_REL)


@needs_cad
def test_linear_taper_is_refused() -> None:
    from neurodevices.leads.cad import SolidNotBuildable, lead_solids

    lead = get_lead("medtronic_b33005")
    linear = replace(lead, marker=tuple(replace(p, taper="linear") for p in lead.marker))
    with pytest.raises(SolidNotBuildable, match="helical"):
        lead_solids(linear)


@needs_cad
def test_step_is_the_same_in_a_new_process(tmp_path: Path) -> None:
    from neurodevices.leads.cad import STEP_TIMESTAMP, step_bytes

    lead_id = "medtronic_b33005"
    out = tmp_path / "lead.step"
    code = (
        "import sys; from neurodevices.leads import get_lead; "
        "from neurodevices.leads.cad import write_step; "
        f"write_step(get_lead({lead_id!r}), sys.argv[1])"
    )
    subprocess.run([sys.executable, "-c", code, str(out)], check=True, env=this_tree_env())
    data = out.read_bytes()
    assert data == step_bytes(get_lead(lead_id))
    assert STEP_TIMESTAMP.encode() in data.split(b"ENDSEC;")[0]
    assert b"NEXT_ASSEMBLY_USAGE_OCCURRENCE('1'" in data


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_step_reads_back(lead: Lead, tmp_path: Path) -> None:
    from build123d import import_step

    from neurodevices.leads.cad import write_step

    path = write_step(lead, tmp_path / f"{lead.id}.step")
    text = path.read_text(encoding="ascii")
    assert "SI_UNIT(.MILLI.,.METRE.)" in text
    colours = {
        tuple(float(v) for v in m.group(1).split(","))
        for m in re.finditer(r"COLOUR_RGB\('',([^)]*)\)", text)
    }
    kinds = {b.kind for b in _bodies(lead.id)}
    expected_colours = {_srgb(GLB_MATERIALS[kind][0])[:3] for kind in kinds}
    assert len(colours) == len(kinds)
    for colour in colours:
        assert any(colour == pytest.approx(e, abs=1e-6) for e in expected_colours), colour
    root = import_step(path)
    assert root.label == lead.id
    bodies = _bodies(lead.id)
    children = list(root.children)
    assert [c.label for c in children] == [b.name for b in bodies]
    for child, body in zip(children, bodies, strict=True):
        assert child.volume == pytest.approx(body.volume, rel=1e-9), body.name
        assert len(child.solids()) == len(body.shape.solids()), body.name
        if child.color is not None:  # else on each of its solids, as for the insulation
            assert tuple(child.color) == pytest.approx(_srgb(GLB_MATERIALS[body.kind][0]), abs=1e-6)
        box, expected = child.bounding_box(), body.shape.bounding_box()
        np.testing.assert_allclose(tuple(box.min), tuple(expected.min), atol=1e-6)
        np.testing.assert_allclose(tuple(box.max), tuple(expected.max), atol=1e-6)


# --- positions against the file ---------------------------------------------------------------

#: Centre of mass against the stored coordinates; exact solids.
POSITION_ABS = 1e-6
#: Centre of mass against the 720-facet mesh's centroid (domed tips, :data:`OFF_COORDS`).
MESH_CENTROID_ABS = 1e-3


def stored_azimuth(lead: Lead, k: int) -> float:
    """Contact ``k``'s azimuth in degrees, ``atan2(y, x)`` of its stored ``coords_mm``."""
    x, y, _ = lead.template.coords_mm[k - 1]
    return math.degrees(math.atan2(y, x))


def wrap(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def centre_by_mesh(lead: Lead, k: int) -> bool:
    """Whether contact ``k``'s centre is checked against the mesh part's centroid rather than
    its stored z: a domed tip contact, or a lead on ``test_mesh.OFF_COORDS``."""
    from test_mesh import OFF_COORDS

    first = levels_of(lead)[0]
    return lead.id in OFF_COORDS or (lead.tip_is_contact and first == [k])


def mesh_centroid(part: Part) -> np.ndarray:
    """The volume centroid of a closed mesh part."""
    v = part.vertices[part.faces]
    volumes = np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2])) / 6.0
    return np.asarray((volumes[:, None] * v.sum(axis=1) / 4.0).sum(axis=0) / volumes.sum())


def segmented(lead: Lead) -> set[int]:
    return {k for level in levels_of(lead) if len(level) > 1 for k in level}


@needs_cad
@pytest.mark.parametrize("lead", LEADS, ids=lambda lead: lead.id)
def test_contacts_sit_at_their_stored_coordinates(lead: Lead) -> None:
    """Each ``contact_k`` body's centre of mass: the stored z, and for a segment the stored
    azimuth; a ring's on the axis."""
    from build123d import CenterOf

    bodies = {b.name: b for b in _bodies(lead.id)}
    mesh = {(p.kind, p.index): p for p in _mesh(lead.id)}
    for k in range(1, lead.num_contacts + 1):
        x, y, z = bodies[f"contact_{k}"].shape.center(CenterOf.MASS)
        if centre_by_mesh(lead, k):
            expected_z = float(mesh_centroid(mesh["contact", k])[2])
            assert z == pytest.approx(expected_z, abs=MESH_CENTROID_ABS), k
        else:
            assert z == pytest.approx(lead.template.coords_mm[k - 1][2], abs=POSITION_ABS), k
        if k in segmented(lead):
            azimuth = math.degrees(math.atan2(y, x))
            assert wrap(azimuth - stored_azimuth(lead, k)) == pytest.approx(0.0, abs=1e-6), k
        else:
            assert math.hypot(x, y) < POSITION_ABS, k


DIRECTIONAL = [lead for lead in LEADS if lead.marker]


@needs_cad
@pytest.mark.parametrize("lead", DIRECTIONAL, ids=lambda lead: lead.id)
def test_marker_pieces_face_their_contacts(lead: Lead) -> None:
    """A piece with ``facing`` sits at the faced contact's stored azimuth (a tapered piece: a
    point in the middle of its span is inside it at three heights, the opposite point is not);
    a plain piece faces +y; a full ring is centred on the axis. Its z extent is the file's."""
    from build123d import CenterOf, Vector

    top = shaft_top(lead)
    r = section_diameters(lead).body / 2.0
    for body in _bodies(lead.id):
        if body.kind != "marker":
            continue
        piece = lead.marker[body.index - 1]
        box = body.shape.bounding_box()
        assert abs(box.min.Z - piece.z0) < 1e-6, body.name
        assert abs(box.max.Z - min(piece.z1, top)) < 1e-6, body.name
        x, y, _ = body.shape.center(CenterOf.MASS)
        if piece.facing is None:
            assert math.hypot(x, y) < POSITION_ABS, body.name
            continue
        facing = stored_azimuth(lead, piece.facing)
        if piece.edge is None:
            azimuth = math.degrees(math.atan2(y, x))
            assert wrap(azimuth - facing) == pytest.approx(0.0, abs=1e-6), body.name
            assert wrap(azimuth - 90.0) == pytest.approx(0.0, abs=1e-6), body.name
            continue
        solid = body.shape.solids()[0]
        for t in (0.1, 0.5, 0.9):  # on the surface: the wall is a chord plane
            z = piece.z0 + t * (min(piece.z1, top) - piece.z0)
            start, end = piece.span_at(facing, z)
            for angle, inside in (((start + end) / 2.0, True), ((start + end) / 2.0 + 180, False)):
                a = math.radians(angle)
                point = Vector(0.9995 * r * math.cos(a), 0.9995 * r * math.sin(a), z)
                assert solid.is_inside(point) == inside, (body.name, z, angle)


@needs_cad
def test_canonical_form_keeps_every_entity(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurodevices import _solids
    from neurodevices.leads import cad

    real = _solids._renumber

    def drops_one(data: bytes) -> bytes:
        out = real(data)
        first = out.index(b"\n") + 1
        return out[first:]  # one entity fewer

    monkeypatch.setattr(_solids, "_renumber", drops_one)
    with pytest.raises(RuntimeError, match="changed the entities' types"):
        cad.step_bytes(get_lead("medtronic_3389"))


_GOOD = (
    b"#1 = CARTESIAN_POINT ( 'a  b', ( 0., 1.0000000000001, -2.5E-33 ) ) ;\n"
    b"#2 = DIRECTION('',(0.,0.,1.));\nENDSEC;\nEND-ISO-10303-21;\n"
)
_MDGPR = b"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION"


def test_canonical_data_rewrites_reals_and_space() -> None:
    from neurodevices._solids import _canonical_data

    assert _canonical_data(_GOOD) == (
        b"#1 = CARTESIAN_POINT('a  b',(0.,1.,0.));\n"
        b"#2 = DIRECTION('',(0.,0.,1.));\nENDSEC;\nEND-ISO-10303-21;\n"
    )


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"#1 = A(#3);\n#3 = B();\nENDSEC;\n", "not numbered 1..n"),
        (b"#1 = A(#2);\n#2 = " + _MDGPR + b"('',(#1),#1);\nENDSEC;\n", "refers to a colour"),
        (b"#1 = A();\n#2 = " + _MDGPR + b"('',(),#1);\nENDSEC;\n", "presentation without items"),
        (
            b"#1 = A();\n#2 = "
            + _MDGPR
            + b"('',(#3),#1);\n#3 = STYLED_ITEM('',(#2),#1);\nENDSEC;\n",
            "unreachable",
        ),
    ],
    ids=["gap", "geometry-to-colour", "no-items", "cycle"],
)
def test_canonical_data_refuses_another_layout(data: bytes, message: str) -> None:
    from neurodevices._solids import _canonical_data

    with pytest.raises(RuntimeError, match=message):
        _canonical_data(data)


# --- helpers ----------------------------------------------------------------------------------


def _srgb(linear: tuple[float, ...]) -> tuple[float, ...]:
    """A linear RGBA colour (the GLB's) as STEP files carry it: sRGB, alpha unchanged."""
    rgb = [12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in linear[:3]]
    return (*rgb, *linear[3:])


def _triangle_areas(part: Part, faces: np.ndarray) -> float:
    v = part.vertices[faces]
    return float(np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1).sum() / 2)


def _outer_area(part: Part) -> float:
    return _triangle_areas(part, part.faces[: part.outer_count])


def _volume(part: Part) -> float:
    v = part.vertices[part.faces]
    return float(np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2])).sum() / 6.0)


# --- without the extra ------------------------------------------------------------------------


def test_import_does_not_load_build123d() -> None:
    code = "import sys, neurodevices.leads.cad; print('build123d' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        env=this_tree_env(),
    )
    assert out.stdout.strip() == "False"


def test_missing_extra_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurodevices.leads import cad

    monkeypatch.setitem(sys.modules, "build123d", None)
    with pytest.raises(ImportError, match=r"neurodevices\[cad\]"):
        cad.lead_solids(get_lead("medtronic_3389"))
