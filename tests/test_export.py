"""``neurodevices.leads.export``: every format read back by an independent reader."""

from __future__ import annotations

import numpy as np
import pytest

from format_readers import glb_normals, glb_parts, read_glb, read_leadmesh, read_ply, read_stl
from neurodevices.leads import get_lead, leads
from neurodevices.leads.export import (
    GLB_MATERIALS,
    glb_bytes,
    leadmesh_bytes,
    part_name,
    ply_bytes,
    stl_bytes,
)
from neurodevices.leads.mesh import Part, lead_mesh, shaft_top

#: A ring lead, a tip-contact sEEG lead, and directional leads with plain and tapered markers.
SAMPLE = (
    "medtronic_3389",
    "dixi_d08_05am",
    "boston_vercise_cartesia_x",
    "medtronic_b33005",
    "aleva_directstim_directed",
)

F32 = 1e-5  # float32 rounding of coordinates below 100 mm


def _material(lead_id: str, part: Part) -> str:
    """The material the exports must give ``part``: ``stripe`` for a printed marker piece."""
    printed = part.kind == "marker" and get_lead(lead_id).marker[part.index - 1].stripe
    return "stripe" if printed else part.kind


def _parts(lead_id: str, resolution: int = 24) -> list[Part]:
    return lead_mesh(get_lead(lead_id), resolution=resolution)


def _all(parts: list[Part]) -> np.ndarray:
    return np.concatenate([p.vertices for p in parts])


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_leadmesh_round_trip(lead: str) -> None:
    parts = _parts(lead)
    data = leadmesh_bytes(lead, parts, resolution=24, shaft_top=shaft_top(get_lead(lead)))
    header, read = read_leadmesh(data)
    assert header["format"] == "neurodevices.leadmesh" and header["lead"] == lead
    assert header["resolution"] == 24 and header["units"] == "mm"
    assert header["index_type"] == "uint16"
    assert [p.name for p in read] == [part_name(p) for p in parts]
    assert [(e["kind"], e["index"]) for e in header["parts"]] == [(p.kind, p.index) for p in parts]
    for want, got in zip(parts, read, strict=True):
        assert got.faces.shape == want.faces.shape
        assert (got.faces == want.faces).all()
        assert got.outer_count == want.outer_count
        np.testing.assert_allclose(got.vertices, want.vertices, atol=F32)
    assert header["vertex_count"] == sum(len(p.vertices) for p in parts)
    assert header["triangle_count"] == sum(len(p.faces) for p in parts)


def test_leadmesh_switches_to_uint32_for_large_parts() -> None:
    n = 70_000
    big = Part("insulation", 1, np.zeros((n, 3)), np.array([[0, 1, n - 1]]), 1)
    header, (part,) = read_leadmesh(leadmesh_bytes("x", [big], resolution=3, shaft_top=1.0))
    assert header["index_type"] == "uint32"
    assert part.faces.tolist() == [[0, 1, n - 1]]


@pytest.mark.parametrize("lead", SAMPLE)
def test_ply_round_trip(lead: str) -> None:
    parts = _parts(lead)
    comments, vertices, faces, part = read_ply(ply_bytes(lead, parts))
    assert comments[0].startswith("neurodevices ") and f"lead {lead}" in comments[0]
    assert comments[1:] == [f"part {n} {p.kind} {p.index}" for n, p in enumerate(parts)]
    assert len(vertices) == sum(len(p.vertices) for p in parts)
    assert len(faces) == sum(len(p.faces) for p in parts)
    np.testing.assert_allclose(vertices.min(0), _all(parts).min(0), atol=F32)
    np.testing.assert_allclose(vertices.max(0), _all(parts).max(0), atol=F32)
    offset = 0
    for n, p in enumerate(parts):
        mine = faces[part == n]
        assert (mine - offset == p.faces).all()
        offset += len(p.vertices)


@pytest.mark.parametrize("lead", SAMPLE)
def test_stl_round_trip(lead: str) -> None:
    parts = _parts(lead)
    header, normals, corners = read_stl(stl_bytes(lead, parts))
    assert header.startswith(b"neurodevices ") and lead.encode() in header
    assert len(corners) == sum(len(p.faces) for p in parts)
    np.testing.assert_allclose(corners.reshape(-1, 3).min(0), _all(parts).min(0), atol=F32)
    np.testing.assert_allclose(corners.reshape(-1, 3).max(0), _all(parts).max(0), atol=F32)
    want = np.concatenate([p.vertices[p.faces] for p in parts])
    np.testing.assert_allclose(corners, want, atol=F32)
    np.testing.assert_allclose(np.linalg.norm(normals, axis=1), 1.0, atol=1e-5)
    # The normal agrees with the winding: outward, counterclockwise.
    cross = np.cross(want[:, 1] - want[:, 0], want[:, 2] - want[:, 0])
    assert (np.einsum("ij,ij->i", cross, normals) > 0).all()


@pytest.mark.parametrize("lead", SAMPLE)
def test_glb_round_trip(lead: str) -> None:
    parts = _parts(lead)
    document, blob = read_glb(glb_bytes(lead, parts))
    assert document["asset"]["version"] == "2.0"
    assert document["asset"]["generator"].startswith("neurodevices ")
    root = document["nodes"][document["scenes"][document["scene"]]["nodes"][0]]
    assert root["name"] == lead and root["scale"] == [0.001] * 3
    children = [document["nodes"][i] for i in root["children"]]
    assert [c["name"] for c in children] == [part_name(p) for p in parts]
    assert document["buffers"] == [{"byteLength": len(blob)}]
    read = glb_parts(document, blob)
    assert [r.name for r in read] == [part_name(p) for p in parts]
    for want, got, child in zip(parts, read, children, strict=True):
        assert document["meshes"][child["mesh"]]["name"] == part_name(want)
        # The same surface: the same triangles, in order, corner for corner; vertices on a sharp
        # edge are split, so the indices differ from the part's.
        assert got.faces.shape == want.faces.shape
        np.testing.assert_allclose(got.vertices[got.faces], want.vertices[want.faces], atol=F32)
        assert len(np.unique(got.faces)) == len(got.vertices)
        primitive = document["meshes"][child["mesh"]]["primitives"][0]
        position = document["accessors"][primitive["attributes"]["POSITION"]]
        np.testing.assert_allclose(position["min"], got.vertices.min(0), atol=0)
        np.testing.assert_allclose(position["max"], got.vertices.max(0), atol=0)
        material = document["materials"][primitive["material"]]
        assert material["name"] == _material(lead, want)
        colour, metallic, roughness = GLB_MATERIALS[_material(lead, want)]
        pbr = material["pbrMetallicRoughness"]
        assert pbr["baseColorFactor"] == list(colour)
        assert (pbr["metallicFactor"], pbr["roughnessFactor"]) == (metallic, roughness)
    kinds = {p.kind for p in parts}
    assert {m["name"] for m in document["materials"]} == {_material(lead, p) for p in parts}
    assert ("marker" in kinds) == get_lead(lead).directional


def _face_normals(corners: np.ndarray) -> np.ndarray:
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    unit: np.ndarray = cross / np.linalg.norm(cross, axis=1, keepdims=True)
    return unit


@pytest.mark.parametrize("lead", SAMPLE)
def test_glb_normals_are_unit_outward_smooth_and_sharp(lead: str) -> None:
    parts = _parts(lead, 48)
    document, blob = read_glb(glb_bytes(lead, parts))
    for part, got, normals in zip(
        parts, glb_parts(document, blob), glb_normals(document, blob), strict=True
    ):
        assert normals.shape == got.vertices.shape
        np.testing.assert_allclose(np.linalg.norm(normals, axis=1), 1.0, atol=1e-6)
        corners = got.vertices[got.faces]
        corner_n = normals[got.faces]  # (T, 3, 3)
        face_n = _face_normals(corners)
        # No corner normal leans more than the smoothing angle off its face.
        cos = np.einsum("tkc,tc->tk", corner_n, face_n)
        assert cos.min() > np.cos(np.radians(30.5))
        outer = corners[: part.outer_count]
        outer_n = corner_n[: part.outer_count]
        radial = outer[..., :2]
        r = np.linalg.norm(radial, axis=-1)
        side = (np.abs(face_n[: part.outer_count, 2]) < 0.2)[:, None] & (r > 1e-3)
        # On the cylinder: outward, and smooth (the true radial direction, not the facet's).
        dot = np.einsum("tkc,tkc->tk", outer_n[..., :2], radial) / np.where(r > 0, r, 1)
        assert (dot[side] > 0).all()
        # Smooth: on a ring the corner normal is the true radial direction, not the facet's
        # (3.75 deg off at 48 facets); at a segment's or marker piece's edge, where the side
        # stops, it is at most one facet's normal.
        straight = side & (np.abs(outer_n[..., 2]) < 1e-6)
        if straight.any():
            ring = not get_lead(lead).directional
            assert dot[straight].min() > np.cos(np.radians(0.1 if ring else 3.8))
    # Sharp where a ring contact's side meets its cap: a vertex there has both normals.
    if lead == "medtronic_3389":
        got = glb_parts(document, blob)[0]
        normals = glb_normals(document, blob)[0]
        r = np.linalg.norm(got.vertices[:, :2], axis=1)
        rim = np.isclose(r, r.max(), atol=1e-4)
        assert (np.abs(normals[rim, 2]) > 0.999).any()  # cap side
        assert (np.abs(normals[rim, 2]) < 1e-6).any()  # cylinder side


def test_glb_leaves_the_mesh_alone() -> None:
    parts = _parts("medtronic_b33005")
    before = [(p.vertices.copy(), p.faces.copy()) for p in parts]
    glb_bytes("medtronic_b33005", parts)
    for (v, f), p in zip(before, parts, strict=True):
        assert np.array_equal(v, p.vertices) and np.array_equal(f, p.faces)


def test_glb_refuses_no_parts() -> None:
    with pytest.raises(ValueError, match="at least one part"):
        glb_bytes("x", [])
