"""The default mesh build is byte for byte the one recorded on Linux (``tools/build_hashes.py``),
and so are a few arrays meshed as placement bends them.

Runs on every CI platform, so macOS and Windows are checked against Linux's bytes. After a
change that is meant to change the meshes: ``python tools/build_hashes.py record``.
"""

from __future__ import annotations

import json
import struct
from dataclasses import replace
from pathlib import Path

import numpy as np

import build_hashes
from neurodevices import FAMILIES, __version__, data_digest
from neurodevices.grids import get_array
from neurodevices.grids.export import arraymesh_bytes
from neurodevices.grids.mesh import array_mesh
from neurodevices.leads import get_lead, leads
from neurodevices.leads.export import ply_bytes
from neurodevices.leads.mesh import lead_mesh

RECORDED = json.loads(build_hashes.FIXTURE.read_text(encoding="utf-8"))


def test_record_is_of_this_data() -> None:
    assert RECORDED["data_digest"] == data_digest()
    assert RECORDED["data_digests"] == {f: data_digest(f) for f in FAMILIES}
    assert list(RECORDED["geometry"]) == list(FAMILIES)
    assert RECORDED["neurodevices_version"] == __version__
    assert RECORDED["formats"] == list(build_hashes.FORMATS)
    assert RECORDED["bent"]["max_edge_mm"] == build_hashes.BENT_EDGE_MM
    assert list(RECORDED["bent"]["arrays"]) == list(build_hashes.BENT_ARRAYS)
    files = RECORDED["files"]
    assert "leads.json" in files and "manifest.json" not in files
    for folder in ("meshes", "export/ply", "export/stl", "export/glb"):
        assert sum(p.startswith(folder + "/") for p in files) == len(leads()), folder


def test_build_is_byte_identical_to_the_record(tmp_path: Path) -> None:
    build_hashes.build(tmp_path / "build")
    assert build_hashes.differences(tmp_path / "build", RECORDED) == []
    bent = build_hashes.bent_meshes()
    assert build_hashes.geometry_hashes(tmp_path / "build", bent) == RECORDED["geometry"]


def test_bent_array_meshes_are_the_recorded_ones() -> None:
    """Split for bending, not in the build; their triangles hang most on the last bit of an
    angle."""
    assert build_hashes.bent_differences(RECORDED) == []


def test_record_refuses_new_geometry_under_the_old_digest() -> None:
    old = {"data_digests": dict.fromkeys(FAMILIES, "d"), "geometry": dict.fromkeys(FAMILIES, "g")}
    new = {**old, "geometry": {**old["geometry"], "grids": "h"}}
    assert build_hashes.unbumped(old, new) == [
        "grids: meshes or placements changed but the data digest did not;"
        " bump GEOMETRY_VERSIONS['grids']"
    ]
    assert (
        build_hashes.unbumped(old, {**new, "data_digests": {**old["data_digests"], "grids": "e"}})
        == []
    )
    assert build_hashes.unbumped(old, old) == []
    assert build_hashes.unbumped({}, new) == []  # a record from before the geometry hashes


def test_geometry_leaves_out_the_version_and_the_readme() -> None:
    lead = get_lead("medtronic_3389")
    data = ply_bytes(lead.id, lead_mesh(lead, resolution=12))
    other = data.replace(f"neurodevices {__version__} ".encode(), b"neurodevices 9.9.9 ", 1)
    assert other != data
    geometry = build_hashes.geometry_bytes("x.ply", data)
    assert build_hashes.geometry_bytes("x.ply", other) == geometry
    moved = bytearray(data)
    moved[-20] ^= 1
    assert build_hashes.geometry_bytes("x.ply", bytes(moved)) != geometry
    cases = {"README": ["a"], "cases": [{"x": 1.5}]}
    reworded = json.dumps({**cases, "README": ["b"]}).encode()
    one = build_hashes.geometry_bytes("p.json", json.dumps(cases).encode())
    assert build_hashes.geometry_bytes("p.json", reworded) == one
    assert build_hashes.geometry_bytes("p.json", json.dumps({**cases, "cases": []}).encode()) != one


def _ply_build(folder: Path, data: bytes) -> None:
    (folder / "export" / "ply").mkdir(parents=True)
    (folder / "export" / "ply" / "medtronic_3389.ply").write_bytes(data)
    (folder / "leads.json").write_text(json.dumps({"leads": [{"x": [0.5, 1.0], "sha256": "a"}]}))


def test_compare_tells_rounding_from_a_real_change(tmp_path: Path) -> None:
    lead = get_lead("medtronic_3389")
    data = ply_bytes(lead.id, lead_mesh(lead, resolution=12))
    first = data.index(b"end_header\n") + len(b"end_header\n")
    (x,) = struct.unpack_from("<f", data, first)
    nudged = bytearray(data)
    struct.pack_into("<f", nudged, first, x + 1e-6)  # a float32 step at this magnitude
    _ply_build(tmp_path / "a", data)
    _ply_build(tmp_path / "b", bytes(nudged))
    lines = build_hashes.compare(tmp_path / "a", tmp_path / "b", 1e-5)
    assert lines == ["float noise: export/ply/medtronic_3389.ply (max 1e-06)"], lines

    struct.pack_into("<f", nudged, first, x + 0.01)
    (tmp_path / "b" / "export" / "ply" / "medtronic_3389.ply").write_bytes(bytes(nudged))
    index = json.loads((tmp_path / "b" / "leads.json").read_text())
    index["leads"][0]["x"][1] = 1.1
    index["leads"][0]["sha256"] = "b"  # follows from the meshes' bytes: not compared
    (tmp_path / "b" / "leads.json").write_text(json.dumps(index))
    lines = build_hashes.compare(tmp_path / "a", tmp_path / "b", 1e-5)
    assert lines == [
        "REAL export/ply/medtronic_3389.ply: floats differ by up to 0.01",
        "REAL leads.json.leads[0].x[1]: 1.0 != 1.1",
    ], lines
    assert build_hashes.main(["compare", str(tmp_path / "a"), str(tmp_path / "b")]) == 1
    assert build_hashes.main(["compare", str(tmp_path / "a"), str(tmp_path / "a")]) == 0


def test_compare_reads_array_meshes(tmp_path: Path) -> None:
    """The arrays' ``grids/meshes/*.ndam`` are compared by value like the leads' meshes."""
    array = get_array("adtech_fg20c_sp10x")
    parts = array_mesh(array, resolution=8)
    for name, offset in (("a", 0.0), ("b", 1e-7)):
        moved = [replace(p, vertices=p.vertices + offset) for p in parts]
        folder = tmp_path / name / "grids" / "meshes"
        folder.mkdir(parents=True)
        (folder / f"{array.id}.ndam").write_bytes(arraymesh_bytes(array.id, moved, resolution=8))
    lines = build_hashes.compare(tmp_path / "a", tmp_path / "b", 1e-5)
    assert len(lines) == 1 and lines[0].startswith("float noise: grids/meshes/"), lines


def test_normals_compared_rounded_positions_exactly(tmp_path: Path) -> None:
    """A residual of 1e-17 or a -0 in a normal component that is 0 (numpy's SIMD paths differ
    by CPU) hashes the same; a one-step change of a position does not."""
    from format_readers import read_glb
    from neurodevices.leads.export import glb_bytes, stl_bytes

    lead = get_lead("medtronic_b33005")
    parts = lead_mesh(lead, resolution=12)
    for name, data in (("a.glb", glb_bytes(lead.id, parts)), ("a.stl", stl_bytes(lead.id, parts))):
        if name == "a.glb":
            document, _ = read_glb(data)
            bin_at = 20 + struct.unpack_from("<I", data, 12)[0] + 8
            attributes = document["meshes"][0]["primitives"][0]["attributes"]
            views = [
                document["bufferViews"][document["accessors"][attributes[k]]["bufferView"]]
                for k in ("NORMAL", "POSITION")
            ]
            normals_at, position_at = (bin_at + v["byteOffset"] for v in views)
            count = views[0]["byteLength"] // 4
            normals = np.frombuffer(data, "<f4", count, normals_at)
            zeros = [normals_at + 4 * int(i) for i in np.flatnonzero(normals == 0.0)[:2]]
        else:  # each record: normal, three corners, attribute
            count = struct.unpack_from("<I", data, 80)[0]
            normals = np.array([struct.unpack_from("<3f", data, 84 + 50 * r) for r in range(count)])
            flat = np.flatnonzero(normals == 0)[:2]
            zeros = [84 + 50 * (int(i) // 3) + 4 * (int(i) % 3) for i in flat]
            position_at = 84 + 12
        assert len(zeros) == 2, name
        noisy, moved = bytearray(data), bytearray(data)
        struct.pack_into("<f", noisy, zeros[0], 1e-17)
        struct.pack_into("<f", noisy, zeros[1], -0.0)
        (x,) = struct.unpack_from("<f", data, position_at)
        struct.pack_into("<f", moved, position_at, np.nextafter(np.float32(x), np.float32(9)))
        paths = {}
        for tag, blob in (("orig", data), ("noisy", bytes(noisy)), ("moved", bytes(moved))):
            paths[tag] = tmp_path / f"{tag}-{name}"
            paths[tag].write_bytes(blob)
        comparable = build_hashes.comparable_bytes
        assert bytes(noisy) != data, name
        assert comparable(paths["noisy"]) == comparable(paths["orig"]), name
        assert comparable(paths["moved"]) != comparable(paths["orig"]), name
