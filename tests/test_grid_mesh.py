"""The cortical array meshes (``neurodevices.grids.mesh``), on the synthetic fixtures."""

from __future__ import annotations

import ast
import hashlib
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from _grids import FIXTURES, IDS, closed_and_outward, fixture, ngon_area, signed_volume
from _tree import this_tree_env
from neurodevices.grids.mesh import DEFAULT_RESOLUTION, Part, array_mesh, outline_polygon

SETTINGS = [(3, None), (8, None), (DEFAULT_RESOLUTION, None), (8, 1.0), (DEFAULT_RESOLUTION, 0.7)]


@pytest.fixture(scope="module")
def meshes() -> dict[tuple[str, int, float | None], list[Part]]:
    return {
        (a.id, resolution, edge): array_mesh(a, resolution=resolution, max_edge_mm=edge)
        for a in FIXTURES
        for resolution, edge in SETTINGS
    }


CASES = [(a, r, e) for a in IDS for r, e in SETTINGS]


def _case_id(case: tuple[str, int, float | None]) -> str:
    return f"{case[0]}-{case[1]}-{case[2]}"


@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_every_part_is_a_closed_outward_solid(
    case: tuple[str, int, float | None], meshes: dict[tuple[str, int, float | None], list[Part]]
) -> None:
    for part in meshes[case]:
        assert part.vertices.dtype == np.float64 and part.faces.dtype == np.int64
        assert np.isfinite(part.vertices).all()
        assert closed_and_outward(part.vertices, part.faces) == [], (case, part.name)


@pytest.mark.parametrize("array_id", IDS)
def test_parts_come_as_contacts_by_number_then_the_sheet(
    array_id: str, meshes: dict[tuple[str, int, float | None], list[Part]]
) -> None:
    array = fixture(array_id)
    parts = meshes[(array_id, DEFAULT_RESOLUTION, None)]
    names = [p.name for p in parts]
    assert names == [f"contact_{k}" for k in range(1, array.num_contacts + 1)] + ["sheet"]
    assert [(p.kind, p.index) for p in parts[-1:]] == [("sheet", 1)]
    assert {p.material for p in parts[:-1]} == {array.contact.material}
    assert parts[-1].material == array.sheet.material


def _outer(parts: list[Part]) -> tuple[np.ndarray, np.ndarray]:
    """Every part's outer faces in one mesh, equal points made one vertex."""
    vertices = np.concatenate([p.vertices for p in parts])
    offsets = np.cumsum([0] + [len(p.vertices) for p in parts[:-1]])
    faces = np.concatenate(
        [p.faces[: p.outer_count] + o for p, o in zip(parts, offsets, strict=True)]
    )
    unique, inverse = np.unique(vertices, axis=0, return_inverse=True)
    faces = inverse.ravel()[faces]
    used, compact = np.unique(faces, return_inverse=True)
    return unique[used], compact.reshape(-1, 3)


def _inner(part: Part) -> set[tuple[tuple[float, ...], ...]]:
    """A part's inner triangles as point triples, each rotated to start at its least point."""
    out = set()
    for face in part.faces[part.outer_count :]:
        pts = [tuple(part.vertices[i]) for i in face]
        k = pts.index(min(pts))
        out.add(tuple(pts[k:] + pts[:k]))
    return out


@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_the_outer_faces_close_the_array_and_the_inner_faces_pair_up(
    case: tuple[str, int, float | None], meshes: dict[tuple[str, int, float | None], list[Part]]
) -> None:
    """The outer faces of all parts are one closed surface; every inner face of a contact is an
    inner face of the sheet, wound the other way, and the sheet has no other inner faces."""
    parts = meshes[case]
    vertices, faces = _outer(parts)
    assert closed_and_outward(vertices, faces) == []
    sheet = _inner(parts[-1])
    contacts: set[tuple[tuple[float, ...], ...]] = set()
    for part in parts[:-1]:
        contacts |= {(t[0], t[2], t[1]) for t in _inner(part)}
    rotated = set()
    for t in contacts:
        k = t.index(min(t))
        rotated.add(t[k:] + t[:k])
    assert rotated == sheet


@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_the_volumes_add_up_to_the_sheet(
    case: tuple[str, int, float | None], meshes: dict[tuple[str, int, float | None], list[Part]]
) -> None:
    """Each contact holds exactly its metal (regular polygons of ``resolution`` corners); the
    parts together fill the outline's prism once: they do not overlap and leave no gap."""
    array_id, resolution, _ = case
    array = fixture(array_id)
    parts = meshes[case]
    c = array.contact
    hole, disc = c.exposed_diameter / 2.0, c.disc_diameter / 2.0
    metal = (
        ngon_area(hole, resolution) * (c.cover or 0.0) + ngon_area(disc, resolution) * c.thickness
    )
    for part in parts[:-1]:
        assert signed_volume(part.vertices, part.faces) == pytest.approx(metal, rel=1e-12)
    x, y = outline_polygon(array.outline, resolution).T
    prism = 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)) * array.sheet.thickness
    total = sum(signed_volume(p.vertices, p.faces) for p in parts)
    assert total == pytest.approx(prism, rel=1e-12)
    sheet = signed_volume(parts[-1].vertices, parts[-1].faces)
    assert sheet == pytest.approx(prism - array.num_contacts * metal, rel=1e-12)


def _exposed(part: Part) -> np.ndarray:
    return part.vertices[part.faces[: part.outer_count]]


@pytest.mark.parametrize("array_id", IDS)
def test_each_contact_face_is_its_exposed_disc_in_its_face_plane(
    array_id: str, meshes: dict[tuple[str, int, float | None], list[Part]]
) -> None:
    """A front contact's outer faces lie in z = 0 facing -z, a back contact's in z = thickness
    facing +z; centred on the contact's centre (the file's layout, written out in
    ``test_grids.EXPECTED_COORDS``); their area is the exposed disc's."""
    from test_grids import EXPECTED_COORDS

    array = fixture(array_id)
    parts = meshes[(array_id, DEFAULT_RESOLUTION, None)]
    for part, expected in zip(parts[:-1], EXPECTED_COORDS[array_id], strict=True):
        tri = _exposed(part)
        back = array.faces_back(part.index)
        level = array.sheet.thickness if back else 0.0
        assert np.abs(tri[:, :, 2] - level).max() < 1e-12, part.name
        normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        assert ((normals[:, 2] > 0.0) if back else (normals[:, 2] < 0.0)).all(), part.name
        area = float(np.linalg.norm(normals, axis=1).sum() / 2.0)
        assert area == pytest.approx(
            ngon_area(array.contact.exposed_diameter / 2.0, DEFAULT_RESOLUTION)
        )
        assert area == pytest.approx(math.pi * array.contact.exposed_diameter**2 / 4.0, rel=3e-3)
        rim = np.unique(tri.reshape(-1, 3), axis=0)
        assert np.allclose(rim.mean(axis=0), expected, atol=1e-12), part.name


@pytest.mark.parametrize("array_id", IDS)
def test_the_sheet_spans_the_outline_and_its_thickness(array_id: str) -> None:
    array = fixture(array_id)
    sheet = array_mesh(array)[-1]
    x0, x1, y0, y1 = array.outline.bounds
    lo, hi = sheet.vertices.min(axis=0), sheet.vertices.max(axis=0)
    assert np.allclose(lo, [x0, y0, 0.0]) and np.allclose(hi, [x1, y1, array.sheet.thickness])
    # Every outline point is on the outline: no rounded corner bulges or cuts in.
    for px, py in outline_polygon(array.outline):
        assert abs(array.outline.clearance(float(px), float(py))) < 1e-9


def test_a_rounded_outline_tends_to_its_exact_area() -> None:
    outline = fixture("synthetic_strip_1x6").outline
    for resolution, tolerance in ((8, 2e-2), (48, 5e-4), (400, 1e-5)):
        x, y = outline_polygon(outline, resolution).T
        area = 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))
        assert area == pytest.approx(outline.area_mm2, rel=tolerance)


def _points_inside(part: Part, points: np.ndarray) -> np.ndarray:
    """Whether each point lies inside the closed ``part``: the parity of the triangles a ray in
    a fixed, generic direction crosses (Moller-Trumbore)."""
    direction = np.array([0.5773, 0.5774, 0.5775])
    tri = part.vertices[part.faces]
    v0, e1, e2 = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    inside = []
    for point in points:
        t_vec = point - v0
        u = np.einsum("ij,ij->i", t_vec, p) / det
        q = np.cross(t_vec, e1)
        v = (q @ direction) / det
        t = np.einsum("ij,ij->i", e2, q) / det
        hits = (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
        inside.append(int(hits.sum()) % 2 == 1)
    return np.asarray(inside)


@pytest.mark.parametrize("array_id", IDS)
def test_a_point_of_the_array_is_in_exactly_one_part(array_id: str) -> None:
    """Points in the metal, in the sheet beside and above it, and outside: each inside one part
    or none, as it should be."""
    array = fixture(array_id)
    parts = array_mesh(array, resolution=24)
    t = array.sheet.thickness
    c = array.contact
    points, owner = [], []
    for k, (x, y, z) in enumerate(array.coords_mm, start=1):
        sign = -1.0 if array.faces_back(k) else 1.0
        depth = c.depth / 2.0
        points.append((x + 0.01, y + 0.02, z + sign * depth))  # in the metal
        owner.append(f"contact_{k}")
        off = c.disc_diameter / 2.0 + 0.2
        points.append((x + off, y + 0.01, z + sign * depth))  # the sheet beside it
        owner.append("sheet")
    for x, y, _ in array.coords_mm:
        if not array.layout.back:
            points.append((x + 0.01, y + 0.02, (c.depth + t) / 2.0))  # the sheet over it
            owner.append("sheet")
        points.append((x + 0.01, y + 0.02, -0.1))  # below the face: outside
        owner.append("")
    pts = np.asarray(points)
    where = np.full(len(pts), "", dtype=object)
    for part in parts:
        inside = _points_inside(part, pts)
        assert not (inside & (where != "")).any(), f"{part.name} overlaps another part"
        where[inside] = part.name
    assert list(where) == owner


def test_the_mesh_is_the_same_in_a_new_process() -> None:
    """The same bytes in a fresh process with another hash seed."""

    def digest(parts: list[Part]) -> str:
        h = hashlib.sha256()
        for p in parts:
            h.update(p.vertices.tobytes() + p.faces.tobytes() + str(p.outer_count).encode())
        return h.hexdigest()

    here = [digest(array_mesh(a, max_edge_mm=1.0)) for a in FIXTURES]
    code = (
        "import hashlib, sys; sys.path.insert(0, 'tests'); from _grids import FIXTURES; "
        "from neurodevices.grids.mesh import array_mesh\n"
        "for a in FIXTURES:\n"
        "    h = hashlib.sha256()\n"
        "    for p in array_mesh(a, max_edge_mm=1.0):\n"
        "        h.update(p.vertices.tobytes() + p.faces.tobytes() + str(p.outer_count).encode())\n"
        "    print(h.hexdigest())"
    )
    from _tree import REPO

    env = {**this_tree_env(), "PYTHONHASHSEED": "12345"}
    run = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, env=env, check=True, capture_output=True, text=True
    )
    assert run.stdout.split() == here


#: Calls whose last bit differs between platforms (libm, numpy's SIMD loops, BLAS).
PLATFORM_MATH = {
    "math": {"sin", "cos", "tan", "atan", "atan2", "hypot", "dist"},
    "np": {"sin", "cos", "tan", "arctan", "arctan2", "hypot", "linalg", "dot", "matmul", "einsum"},
}


def test_the_mesh_does_not_use_the_platforms_math() -> None:
    """No sine, cosine, angle, distance or matrix product from ``math``, numpy or BLAS in
    ``grids/mesh.py``: the triangles are chosen by comparing angles that tie on paper."""
    from neurodevices.grids import mesh

    tree = ast.parse(Path(mesh.__file__).read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.attr in PLATFORM_MATH.get(node.value.id, ()):
                found.append(f"{node.lineno}: {node.value.id}.{node.attr}")
        elif isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, ast.MatMult):
            found.append(f"{node.lineno}: @")
        elif isinstance(node, ast.ImportFrom) and node.module in ("math", "numpy"):
            found.append(f"{node.lineno}: from {node.module} import")
    assert found == []


@pytest.mark.parametrize("array_id", IDS)
def test_max_edge_keeps_the_sheet_faces_fine(array_id: str) -> None:
    """With ``max_edge_mm`` no edge on the sheet's two faces is longer than 2.5 times it (an edge
    across a ring diagonally), and finer still means more triangles."""
    array = fixture(array_id)
    counts = []
    for edge in (2.0, 1.0, 0.5):
        sheet = array_mesh(array, max_edge_mm=edge)[-1]
        tri = sheet.vertices[sheet.faces[: sheet.outer_count]]
        flat = np.ptp(tri[:, :, 2], axis=1) == 0.0
        lengths = np.linalg.norm(tri[flat] - np.roll(tri[flat], 1, axis=1), axis=2)
        assert lengths.max() <= 2.5 * edge, edge
        counts.append(len(sheet.faces))
    assert counts == sorted(counts)


def test_the_resolution_sets_the_facets() -> None:
    array = fixture("synthetic_grid_4x5")  # contacts without a wider disc: a plain cylinder
    for resolution in (3, 7, 48):
        contact = array_mesh(array, resolution=resolution)[0]
        assert contact.outer_count == resolution
        assert len(contact.faces) == 4 * resolution


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [({"resolution": 2}, "resolution must be at least 3"), ({"max_edge_mm": 0.0}, "max_edge_mm")],
)
def test_bad_settings_are_refused(kwargs: dict[str, float], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        array_mesh(fixture("synthetic_strip_1x6"), **kwargs)  # type: ignore[arg-type]


def test_a_part_refuses_a_bad_outer_count() -> None:
    v = np.zeros((3, 3))
    with pytest.raises(ValueError, match="outer_count 2 of 1 faces"):
        Part("sheet", 1, v, np.array([[0, 1, 2]], dtype=np.int64), 2)
