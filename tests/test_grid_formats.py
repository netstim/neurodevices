"""The cortical arrays' build output (``docs/formats.md``, "Cortical arrays: ``grids/``"), each
file read back by a reader written without the writers (``format_readers``, the csv module, XML,
meshio, VTK, nibabel, jsonschema, build123d), and checked against what the array files say,
computed here from the parsed TOML without the package's geometry code.

The synthetic fixtures (``tests/data/grids/``) cover a strip, a regular grid in each numbering
direction, staggered rows on a polygon and a two-sided array.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from _grids import FIXTURES, IDS, build_fixtures, fixture, raw
from _resources import importorskip, reason
from format_readers import (
    ReadPart,
    glb_normals,
    glb_parts,
    read_arraymesh,
    read_glb,
    read_mtl,
    read_ply,
    read_stl,
)
from neurodevices import data_digest
from neurodevices.build import EXPORTERS, build, content_hash
from neurodevices.grids import find_array
from neurodevices.grids.export import ARRAY_MATERIALS
from neurodevices.grids.tables import ARRAY_COLUMNS, ARRAY_CONTACT_COLUMNS
from neurodevices.leads.export import srgb

EXPORTERS_BY_NAME = {e.name: e for e in EXPORTERS}
needs_cad = pytest.mark.skipif(bool(EXPORTERS_BY_NAME["step"].missing()), reason=reason("cad"))
needs_fem = pytest.mark.skipif(bool(EXPORTERS_BY_NAME["msh"].missing()), reason=reason("fem"))
SCHEMAS = Path(__file__).parents[1] / "src" / "neurodevices" / "schema"
F32 = 1e-5
EXPORT_RESOLUTION = 16  # the mesh files' too: the exports are compared with them

# --- what the array files say, from the parsed TOML -------------------------------------------


def _v(value: Any) -> Any:
    """A value as the drawing uses it: a drawn one's ``drawn``."""
    return value["drawn"] if isinstance(value, dict) and "drawn" in value else value


def _drawn_keys(data: dict[str, Any], prefix: str = "") -> set[str]:
    """The dotted keys the file gives as drawn (list items under their list's key)."""
    found = set()
    for key, value in data.items():
        if key == "sources":
            continue
        path = f"{prefix}{key}"
        if isinstance(value, dict) and "drawn" in value:
            found.add(path)
        elif isinstance(value, dict):
            found |= _drawn_keys(value, path + ".")
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    found |= _drawn_keys(item, path + ".")
    return found


def _cells(rows: int, cols: int, order: str) -> list[tuple[int, int]]:
    """``(row, col)`` of contact 1, 2, ..: ``devices/grids/SCHEMA.md``, "Numbering"."""
    if order == "rows":
        return [(r, c) for r in range(rows) for c in range(cols)]
    if order == "rows-serpentine":
        return [(r, c if r % 2 == 0 else cols - 1 - c) for r in range(rows) for c in range(cols)]
    if order == "columns":
        return [(r, c) for c in range(cols) for r in range(rows)]
    assert order == "columns-serpentine"
    return [(r if c % 2 == 0 else rows - 1 - r, c) for c in range(cols) for r in range(rows)]


def expected_contacts(array_id: str) -> list[tuple[float, float, float]]:
    """Each contact's centre, contact 1 first, from the file alone."""
    data = raw(array_id)
    layout, thickness = data["layout"], _v(data["sheet"]["thickness"])
    if "positions" in layout:
        back = set(layout.get("back", ()))
        return [
            (float(x), float(y), thickness if n in back else 0.0)
            for n, (x, y) in enumerate(_v(layout["positions"]), start=1)
        ]
    sign = -1.0 if _v(layout.get("next_row", "+y")) == "-y" else 1.0
    row_pitch = _v(layout.get("row_pitch", 0.0))
    return [
        (c * layout["pitch"], sign * r * row_pitch + 0.0, 0.0)
        for r, c in _cells(layout["rows"], layout["cols"], layout["order"])
    ]


def expected_outline(array_id: str) -> tuple[tuple[float, float, float, float], list[float], float]:
    """The outline's bounds, corner radii and area, from the file alone."""
    sheet = raw(array_id)["sheet"]
    if "outline" in sheet:
        points = _v(sheet["outline"])
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        area = 0.5 * sum(
            a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1], strict=True)
        )
        return (min(xs), max(xs), min(ys), max(ys)), [0.0] * 4, area
    if "size" in sheet:
        (w, length), (cx, cy) = _v(sheet["size"]), _v(sheet["centre"])
        bounds = (cx - w / 2, cx + w / 2, cy - length / 2, cy + length / 2)
    else:
        margin = _v(sheet["margin"])
        m = [margin] * 4 if isinstance(margin, float | int) else margin
        xs = [c[0] for c in expected_contacts(array_id)]
        ys = [c[1] for c in expected_contacts(array_id)]
        bounds = (min(xs) - m[0], max(xs) + m[1], min(ys) - m[2], max(ys) + m[3])
    radius = _v(sheet.get("corner_radius", 0.0))
    radii = [float(radius)] * 4 if isinstance(radius, float | int) else [float(r) for r in radius]
    w, length = bounds[1] - bounds[0], bounds[3] - bounds[2]
    return bounds, radii, w * length - sum((4.0 - math.pi) / 4.0 * r * r for r in radii)


def _back(array_id: str) -> set[int]:
    return set(raw(array_id)["layout"].get("back", ()))


# --- the build ----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("grids-build")
    with pytest.MonkeyPatch.context() as monkeypatch:
        build_fixtures(monkeypatch)
        build(folder, resolution=16, export_resolution=EXPORT_RESOLUTION, families=["grids"])
    return folder


@pytest.fixture(scope="module")
def doc(out: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out / "grids" / "arrays.json").read_text("utf-8"))
    return data


def test_the_grid_root_holds_every_file(out: Path) -> None:
    ids = sorted(IDS)
    root = out / "grids"
    assert sorted(p.name for p in out.iterdir()) == ["grids", "manifest.json"]
    assert sorted(p.name for p in (root / "meshes").iterdir()) == [f"{i}.ndam" for i in ids]
    for ext in ("ply", "stl", "glb", "vtp", "svg"):
        assert sorted(p.name for p in (root / "export" / ext).iterdir()) == [
            f"{i}.{ext}" for i in ids
        ]
    assert sorted(p.name for p in (root / "export" / "obj").iterdir()) == sorted(
        [f"{i}.obj" for i in ids] + [f"{i}.mtl" for i in ids]
    )
    assert sorted(p.name for p in (root / "export" / "gifti").iterdir()) == sorted(
        [f"{i}.surf.gii" for i in ids] + [f"{i}.label.gii" for i in ids]
    )
    if not EXPORTERS_BY_NAME["step"].missing():
        assert sorted(p.name for p in (root / "export" / "step").iterdir()) == [
            f"{i}.step" for i in ids
        ]
    assert not (root / "export" / "msh").exists()  # on request only
    assert sorted(p.name for p in (root / "tables").iterdir()) == [
        "array_contacts.csv",
        "array_contacts.json",
        "arrays.csv",
        "arrays.json",
    ]
    assert sorted(p.name for p in (root / "schema").iterdir()) == [
        "arrays.schema.json",
        "grid.schema.json",
    ]


def test_the_manifest_lists_the_family(out: Path, doc: dict[str, Any]) -> None:
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["format_version"] == 5
    assert manifest["data_digest"] is None and manifest["content_hash"] is None  # no leads
    (family,) = manifest["families"]
    assert family == {
        "name": "grids",
        "root": "grids/",
        "index": "grids/arrays.json",
        "data_digest": data_digest("grids"),
        "geometry_version": doc["geometry_version"],
        "schema_version": 1,
        "count": len(IDS),
        "content_hash": doc["content_hash"],
    }
    for entry in manifest["formats"]:
        if entry["status"] in ("written", "partial"):
            assert entry["status"] == "written"
            assert entry["families"] == {
                "grids": {"folder": f"grids/{entry['folder']}", "missing": []}
            }
            listed = [
                f for f in manifest["files"] if f["path"].startswith(f"grids/{entry['folder']}/")
            ]
            assert listed, entry["name"]
        else:
            assert entry["families"] == {}


def test_arrays_json_header(out: Path, doc: dict[str, Any]) -> None:
    text = (out / "grids" / "arrays.json").read_text("utf-8")
    assert doc["format"] == "neurodevices.arrays" and doc["format_version"] == 1
    assert doc["schema_version"] == 1 and doc["units"] == "mm"
    assert doc["data_digest"] == data_digest("grids")
    assert doc["content_hash"] == content_hash(text)
    assert doc["mesh"] == {"format": "neurodevices.arraymesh", "version": 1, "resolution": 16}
    assert [a["id"] for a in doc["arrays"]] == sorted(IDS)
    assert "-z" in doc["frame"] and "contact 1 at the origin" in doc["frame"]


def test_arrays_json_follows_its_schema(doc: dict[str, Any]) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    schema = json.loads((SCHEMAS / "arrays.schema.json").read_text("utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(doc, schema)
    bad = json.loads(json.dumps(doc))
    bad["arrays"][0]["kind"] = "sheet"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)
    bad = json.loads(json.dumps(doc))
    del bad["arrays"][0]["contacts"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)


@pytest.mark.parametrize("array_id", IDS)
def test_each_array_entry_matches_its_file(doc: dict[str, Any], out: Path, array_id: str) -> None:
    data = raw(array_id)
    entry = next(a for a in doc["arrays"] if a["id"] == array_id)
    assert entry["name"] == data["name"] and entry["vendor"] == data["vendor"]
    assert entry["kind"] == data["kind"] and entry["models"] == data.get("models", [])
    assert entry["note"] == data.get("note")
    contacts = expected_contacts(array_id)
    assert entry["num_contacts"] == len(contacts)
    assert [tuple(c) for c in entry["contacts"]] == contacts
    assert sorted(entry["back"]) == sorted(_back(array_id))
    layout = data["layout"]
    assert entry["layout"] == {
        "rows": layout["rows"],
        "cols": layout["cols"],
        "pitch": layout["pitch"],
        "row_pitch": _v(layout.get("row_pitch")),
        "order": layout.get("order"),
        "next_row": _v(layout.get("next_row")),
    }
    contact = data["contact"]
    exposed = _v(contact["exposed_diameter"])
    assert entry["contact"]["exposed_diameter"] == exposed
    assert entry["contact"]["diameter"] == _v(contact.get("diameter", exposed))
    area = contact.get("exposed_area", math.pi * exposed**2 / 4.0)
    assert entry["contact"]["exposed_area"] == pytest.approx(area, rel=1e-12)
    assert entry["contact"]["exposed_area_stated"] == ("exposed_area" in contact)
    assert entry["contact"]["thickness"] == _v(contact["thickness"])
    assert entry["contact"]["cover"] == _v(contact.get("cover"))
    assert entry["contact"]["material"] == contact["material"]
    bounds, radii, _ = expected_outline(array_id)
    sheet = entry["sheet"]
    assert sheet["thickness"] == _v(data["sheet"]["thickness"])
    assert sheet["material"] == data["sheet"].get("material")
    assert sheet["outline"]["bounds"] == pytest.approx(list(bounds), abs=1e-12)
    assert sheet["outline"]["corner_radii"] == radii
    polygon = _v(data["sheet"].get("outline"))
    assert sheet["outline"]["polygon"] == polygon
    assert set(entry["drawn"]) == _drawn_keys(data)
    for convention in entry["drawn"].values():
        assert convention in (out / "grids" / "export" / "svg" / f"{array_id}.svg").read_text(
            encoding="utf-8"
        )
        assert convention.startswith("fixture:")
    assert len(entry["tails"]) == len(data.get("tails", []))
    for read, tail in zip(entry["tails"], data.get("tails", []), strict=True):
        assert read["edge"] == _v(tail["edge"]) and read["at"] == _v(tail.get("at"))
        assert read["contacts"] == tail.get("contacts")
        assert (read["diameter"], read["length"]) == (tail.get("diameter"), tail.get("length"))
    mesh = (out / "grids" / entry["mesh"]["file"]).read_bytes()
    assert entry["mesh"]["file"] == f"meshes/{array_id}.ndam"
    assert entry["mesh"]["bytes"] == len(mesh)
    assert entry["mesh"]["sha256"] == hashlib.sha256(mesh).hexdigest()
    assert entry["mesh"]["parts"] == {"contact": len(contacts), "sheet": 1}


def test_every_key_finds_its_array(doc: dict[str, Any]) -> None:
    for entry in doc["arrays"]:
        assert entry["id"] in entry["keys"]
        for key in entry["keys"]:
            found = find_array(key, FIXTURES)
            assert found is not None and found.id == entry["id"], key


# --- the meshes, every format -------------------------------------------------------------------


def _triangle_areas(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each triangle's area and unit normal (by its winding)."""
    tri = vertices[faces]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    norm = np.linalg.norm(cross, axis=1)
    return norm / 2.0, cross / norm[:, None]


def check_positions(array_id: str, parts: list[ReadPart]) -> None:
    """Contact ``k``'s part, ``k``-th of the parts, sits at the file's centre of contact ``k``
    and spans the sheet's faces it should; the sheet spans the outline. Works on any format's
    parts (no outer-face count needed)."""
    contacts = expected_contacts(array_id)
    thickness = _v(raw(array_id)["sheet"]["thickness"])
    names = [p.name.replace("_", " ") for p in parts]
    assert names == [f"contact {k}" for k in range(1, len(contacts) + 1)] + ["sheet"]
    for k, (part, (x, y, z)) in enumerate(zip(parts, contacts, strict=False), start=1):
        lo, hi = part.vertices.min(axis=0), part.vertices.max(axis=0)
        centre = (lo + hi) / 2.0
        assert centre[:2] == pytest.approx([x, y], abs=F32), (array_id, k)
        face = lo[2] if z == 0.0 else hi[2]
        assert face == pytest.approx(z, abs=F32), (array_id, k)  # the face on its side
        assert lo[2] >= 0.0 - F32 and hi[2] <= thickness + F32
    bounds, _, _ = expected_outline(array_id)
    sheet = parts[-1].vertices
    lo, hi = sheet.min(axis=0), sheet.max(axis=0)
    assert [lo[0], hi[0], lo[1], hi[1]] == pytest.approx(list(bounds), abs=F32)
    assert [lo[2], hi[2]] == pytest.approx([0.0, thickness], abs=F32)


@pytest.mark.parametrize("array_id", IDS)
def test_the_mesh_file_reads_back_and_each_contact_faces_its_side(out: Path, array_id: str) -> None:
    header, parts = read_arraymesh((out / "grids" / "meshes" / f"{array_id}.ndam").read_bytes())
    contacts = expected_contacts(array_id)
    assert header["format"] == "neurodevices.arraymesh" and header["version"] == 1
    assert header["array"] == array_id and header["units"] == "mm"
    assert "shaft_top" not in header and header["resolution"] == 16
    assert [(p["kind"], p["index"]) for p in header["parts"]] == [
        ("contact", k) for k in range(1, len(contacts) + 1)
    ] + [("sheet", 1)]
    check_positions(array_id, parts)
    exposed = _v(raw(array_id)["contact"]["exposed_diameter"]) / 2.0
    polygon = 16 / 2.0 * math.sin(2.0 * math.pi / 16) * exposed**2  # the 16-gon's area
    back = _back(array_id)
    for k, (part, (x, y, z)) in enumerate(zip(parts, contacts, strict=False), start=1):
        assert part.outer_count is not None
        outer = part.faces[: part.outer_count]
        areas, normals = _triangle_areas(part.vertices, outer)
        facing = 1.0 if k in back else -1.0  # towards the brain unless on the back
        assert normals[:, 2] == pytest.approx(np.full(len(outer), facing), abs=1e-6), k
        assert part.vertices[outer][..., 2] == pytest.approx(np.full((len(outer), 3), z), abs=F32)
        centroid = (part.vertices[outer].mean(axis=1) * areas[:, None]).sum(axis=0) / areas.sum()
        assert centroid[:2] == pytest.approx([x, y], abs=F32), (array_id, k)
        assert areas.sum() == pytest.approx(polygon, rel=1e-5), (array_id, k)


@cache
def _ndam_parts(out: Path, array_id: str) -> list[ReadPart]:
    """The array's parts as its mesh file holds them, which the export formats are compared
    with: the build writes both at the same resolution."""
    return read_arraymesh((out / "grids" / "meshes" / f"{array_id}.ndam").read_bytes())[1]


def _offsets(parts: list[ReadPart]) -> list[int]:
    return [int(n) for n in np.cumsum([0] + [len(p.vertices) for p in parts])]


def _kind(name: str) -> str:
    return "sheet" if name == "sheet" else "contact"


@pytest.mark.parametrize("array_id", IDS)
def test_glb_reads_back(out: Path, array_id: str) -> None:
    document, blob = read_glb((out / "grids" / "export" / "glb" / f"{array_id}.glb").read_bytes())
    parts = glb_parts(document, blob)
    check_positions(array_id, parts)
    root, *nodes = document["nodes"]
    assert root["name"] == array_id and root["scale"] == [0.001] * 3  # glTF is in metres
    assert [n["name"] for n in nodes] == [p.name for p in parts]
    materials = [m["name"] for m in document["materials"]]
    assert materials == ["contact", "sheet"]
    for mesh, part in zip(document["meshes"], parts, strict=True):
        material = document["materials"][mesh["primitives"][0]["material"]]
        assert material["name"] == _kind(part.name)
        colour = ARRAY_MATERIALS[_kind(part.name)][0]
        assert material["pbrMetallicRoughness"]["baseColorFactor"] == pytest.approx(list(colour))
    for got, want in zip(parts, _ndam_parts(out, array_id), strict=True):
        np.testing.assert_allclose(got.vertices[got.faces], want.vertices[want.faces], atol=F32)
    for normals, part in zip(glb_normals(document, blob), parts, strict=True):
        assert len(normals) == len(part.vertices)
        assert np.linalg.norm(normals, axis=1) == pytest.approx(np.ones(len(normals)), abs=1e-5)


@pytest.mark.parametrize("array_id", IDS)
def test_ply_and_stl_read_back(out: Path, array_id: str) -> None:
    parts = _ndam_parts(out, array_id)
    comments, vertices, faces, tags = read_ply(
        (out / "grids" / "export" / "ply" / f"{array_id}.ply").read_bytes()
    )
    assert f"array {array_id}" in " ".join(comments)
    offsets = _offsets(parts)
    read = [
        ReadPart(
            p.name,
            vertices[offsets[n] : offsets[n + 1]],
            faces[tags == n] - offsets[n],
        )
        for n, p in enumerate(parts)
    ]
    check_positions(array_id, read)
    for got, want in zip(read, parts, strict=True):
        assert (got.faces == want.faces).all()
        np.testing.assert_allclose(got.vertices, want.vertices, atol=F32)
    header, normals, corners = read_stl(
        (out / "grids" / "export" / "stl" / f"{array_id}.stl").read_bytes()
    )
    assert f"array {array_id}".encode() in header
    want_corners = np.concatenate([p.vertices[p.faces] for p in parts])
    np.testing.assert_allclose(corners, want_corners, atol=F32)
    _, by_winding = _triangle_areas(
        corners.reshape(-1, 3), np.arange(len(corners) * 3).reshape(-1, 3)
    )
    # the writer's normals are of the float64 mesh; from the float32 corners of a thin sliver
    # they come out a little off, never the other way
    assert np.einsum("ij,ij->i", normals, by_winding).min() > 0.999


@pytest.mark.parametrize("array_id", IDS)
def test_obj_and_mtl_read_back(out: Path, array_id: str, tmp_path: Path) -> None:
    meshio = importorskip("meshio", "readers")
    parts = _ndam_parts(out, array_id)
    folder = out / "grids" / "export" / "obj"
    mesh = meshio.read(folder / f"{array_id}.obj")
    offsets = _offsets(parts)
    assert len(mesh.cells) == len(parts)
    read = [
        ReadPart(p.name, mesh.points[offsets[n] : offsets[n + 1]], block.data - offsets[n])
        for n, (p, block) in enumerate(zip(parts, mesh.cells, strict=True))
    ]
    check_positions(array_id, read)
    text = (folder / f"{array_id}.obj").read_text("ascii")
    names = re.findall(r"^g (\S+)$", text, re.M)
    assert names == [f"contact_{k}" for k in range(1, len(parts))] + ["sheet"]
    assert re.findall(r"^usemtl (\S+)$", text, re.M) == [_kind(p.name) for p in parts]
    assert f"mtllib {array_id}.mtl" in text
    materials = read_mtl((folder / f"{array_id}.mtl").read_bytes())
    assert sorted(materials) == ["contact", "sheet"]
    for kind, (colour, metallic, roughness) in ARRAY_MATERIALS.items():
        assert [float(v) for v in materials[kind]["Kd"]] == pytest.approx(
            list(colour[:3]), abs=1e-4
        )
        assert float(materials[kind]["Pm"][0]) == metallic
        assert float(materials[kind]["Pr"][0]) == roughness


@pytest.mark.parametrize("array_id", IDS)
def test_vtp_reads_back(out: Path, array_id: str) -> None:
    vtk = importorskip("vtk", "readers")
    from vtk.util.numpy_support import vtk_to_numpy

    _, mesh_parts = read_arraymesh((out / "grids" / "meshes" / f"{array_id}.ndam").read_bytes())
    parts = _ndam_parts(out, array_id)
    reader = vtk.vtkXMLPolyDataReader()
    reader.SetFileName(str(out / "grids" / "export" / "vtp" / f"{array_id}.vtp"))
    reader.Update()
    assert reader.GetErrorCode() == 0
    poly = reader.GetOutput()
    points = vtk_to_numpy(poly.GetPoints().GetData()).astype(np.float64)
    cells = vtk_to_numpy(poly.GetPolys().GetConnectivityArray()).reshape(-1, 3)
    data = {
        name: vtk_to_numpy(poly.GetCellData().GetArray(name))
        for name in ("part", "kind", "index", "outer")
    }
    offsets = _offsets(parts)
    read = []
    for n, part in enumerate(parts):
        rows = data["part"] == n
        read.append(
            ReadPart(part.name, points[offsets[n] : offsets[n + 1]], cells[rows] - offsets[n])
        )
        assert (data["kind"][rows] == (1 if part.name == "sheet" else 0)).all()
        assert (data["index"][rows] == (1 if part.name == "sheet" else n + 1)).all()
    check_positions(array_id, read)
    # the outer faces as the mesh file has them, at the export resolution's count
    for n, part in enumerate(read):
        outer = data["outer"][data["part"] == n]
        assert (outer[: int(outer.sum())] == 1).all()
        if n < len(parts) - 1:  # a contact's outer faces: its exposed face, on its side
            areas, normals = _triangle_areas(part.vertices, part.faces[outer == 1])
            assert set(np.round(normals[:, 2], 6)) == {1.0 if n + 1 in _back(array_id) else -1.0}
    assert len(mesh_parts) == len(read)
    names = poly.GetFieldData().GetAbstractArray("kind_names")
    assert [names.GetValue(i) for i in range(names.GetNumberOfValues())] == ["contact", "sheet"]


@pytest.mark.parametrize("array_id", IDS)
def test_gifti_reads_back(out: Path, array_id: str) -> None:
    nib = importorskip("nibabel", "readers")
    parts = _ndam_parts(out, array_id)
    folder = out / "grids" / "export" / "gifti"
    surface = nib.load(folder / f"{array_id}.surf.gii")
    points, triangles = surface.agg_data(("pointset", "triangle"))
    assert surface.meta["array"] == array_id
    labels = nib.load(folder / f"{array_id}.label.gii")
    keys = labels.agg_data()
    table = labels.labeltable.get_labels_as_dict()
    assert table[0] == "???"
    read = []
    for n, part in enumerate(parts):
        assert table[n + 1] == part.name
        rgba = labels.labeltable.labels[n + 1].rgba
        colour = ARRAY_MATERIALS[_kind(part.name)][0]
        assert rgba[:3] == pytest.approx([srgb(c) for c in colour[:3]], abs=1e-4)
        mine = np.flatnonzero(keys == n + 1)
        first = int(mine[0])
        faces = triangles[np.isin(triangles[:, 0], mine)] - first
        read.append(ReadPart(part.name, points[mine].astype(np.float64), faces))
    check_positions(array_id, read)


# --- drawings ---------------------------------------------------------------------------------


def _tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _svg(out: Path, array_id: str) -> ET.Element:
    return ET.fromstring((out / "grids" / "export" / "svg" / f"{array_id}.svg").read_bytes())


def _view(root: ET.Element, name: str) -> ET.Element:
    (view,) = [g for g in root.iter() if _tag(g) == "g" and g.get("data-view") == name]
    return view


def _number(text: str) -> float:
    found = re.search(r"-?\d+(?:\.\d+)?", text)
    assert found, text
    return float(found.group())


def _scales(root: ET.Element) -> list[float]:
    return [float(t.get("data-scale", "")) for t in root.iter() if t.get("data-scale")]


#: Each dimension the views print and the drawn keys of the file it depends on: from
#: ``SCHEMA.md`` (where each value comes from), not from the drawing module.
DEPENDS_ON = {
    "pitch": {"layout.positions"},
    "row_pitch": {"layout.row_pitch", "layout.positions"},
    "offset_x": {"sheet.margin", "sheet.size", "sheet.centre", "sheet.outline", "layout.positions"},
    "offset_y": {"sheet.margin", "sheet.size", "sheet.centre", "sheet.outline", "layout.positions"},
    "sheet_width": {"sheet.margin", "sheet.size", "sheet.outline", "layout.positions"},
    "sheet_length": {"sheet.margin", "sheet.size", "sheet.outline", "layout.positions"},
    "corner_radius": {"sheet.corner_radius"},
    "exposed_diameter": {"contact.exposed_diameter"},
    "contact_thickness": {"contact.thickness"},
    "cover": {"contact.cover"},
    "sheet_thickness": {"sheet.thickness"},
}


def _expected_dims(array_id: str) -> dict[str, float]:
    """The value each dimension of the views must show, from the file alone."""
    data = raw(array_id)
    contacts = expected_contacts(array_id)
    back = _back(array_id)
    (x0, x1, y0, y1), _, _ = expected_outline(array_id)
    front = [c for n, c in enumerate(contacts, start=1) if n not in back]
    row = sorted(c[0] for c in front if c[1] == 0.0 and c[0] > 0.0)
    others = sorted({abs(c[1]) for c in front} - {0.0})
    contact = data["contact"]
    dims = {
        "offset_x": -x0,
        "offset_y": -y0,
        "sheet_width": x1 - x0,
        "sheet_length": y1 - y0,
        "exposed_diameter": _v(contact["exposed_diameter"]),
        "contact_thickness": _v(contact["thickness"]),
        "sheet_thickness": _v(data["sheet"]["thickness"]),
    }
    if row:
        dims["pitch"] = row[0]
    if others:
        dims["row_pitch"] = others[0]
    if "diameter" in contact and _v(contact["diameter"]) > dims["exposed_diameter"]:
        dims["disc_diameter"] = _v(contact["diameter"])
        dims["cover"] = _v(contact["cover"])
    return dims


@pytest.mark.parametrize("array_id", IDS)
def test_the_contacts_map_back_through_the_scale(out: Path, array_id: str) -> None:
    root = _svg(out, array_id)
    top = _view(root, "top")
    k = _scales(root)[0]
    circles = {int(c.get("data-contact", "")): c for c in top.iter() if c.get("data-contact")}
    contacts = expected_contacts(array_id)
    back = _back(array_id)
    assert sorted(circles) == list(range(1, len(contacts) + 1))
    cx1, cy1 = float(circles[1].get("cx", "")), float(circles[1].get("cy", ""))
    radius = _v(raw(array_id)["contact"]["exposed_diameter"]) / 2.0
    for n, (x, y, _) in enumerate(contacts, start=1):
        circle = circles[n]
        # seen from the contact side: +x to the right, +y down the page
        assert (float(circle.get("cx", "")) - cx1) / k == pytest.approx(x, abs=1e-9), n
        assert (float(circle.get("cy", "")) - cy1) / k == pytest.approx(y, abs=1e-9), n
        assert float(circle.get("r", "")) / k == pytest.approx(radius, abs=1e-9)
        assert (circle.get("data-back") == "1") == (n in back)
        assert ("stroke-dasharray" in circle.attrib) == (n in back)  # hidden from this side
    labelled = sorted(
        int(n)
        for t in top.iter()
        if t.get("data-contact-label")
        for n in t.get("data-contact-label", "").split(",")
    )
    assert labelled == list(range(1, len(contacts) + 1))
    text = " ".join(t.text or "" for t in root.iter())
    assert "seen from the contact side" in text and "faces the brain" in text


@pytest.mark.parametrize("array_id", IDS)
def test_each_dimension_measures_its_value(out: Path, array_id: str) -> None:
    root = _svg(out, array_id)
    want = _expected_dims(array_id)
    seen = set()
    for view, k in zip(("top", "section"), _scales(root), strict=True):
        group = _view(root, view)
        values = {
            t.get("data-key"): t for t in group.iter() if _tag(t) == "text" and t.get("data-key")
        }
        for line in group.iter():
            if line.get("data-role") != "dim-line":
                continue
            key = line.get("data-key", "")
            length = math.hypot(
                float(line.get("x2", "")) - float(line.get("x1", "")),
                float(line.get("y2", "")) - float(line.get("y1", "")),
            )
            assert length / k == pytest.approx(want[key], abs=1e-6), (view, key)
            assert _number(values[key].text or "") == pytest.approx(want[key], abs=1e-9), key
            seen.add(key)
    assert seen == set(want), sorted(set(want) ^ seen)


@pytest.mark.parametrize("array_id", IDS)
def test_drawn_values_are_marked(out: Path, array_id: str) -> None:
    root = _svg(out, array_id)
    drawn = _drawn_keys(raw(array_id))
    marked = 0
    for element in root.iter():
        key = element.get("data-key")
        if key not in DEPENDS_ON or element.get("data-table"):
            continue
        expected = bool(DEPENDS_ON[key] & drawn)
        assert (element.get("data-drawn") == "1") == expected, (key, element.attrib)
        if element.get("data-role") == "dim-line":
            assert ("stroke-dasharray" in element.attrib) == expected, key
        if _tag(element) == "text":
            assert (element.text or "").endswith("*") == expected, key
            assert (element.get("font-style") == "italic") == expected, key
        marked += expected
    assert bool(marked) == bool(drawn - {"tails.at"})  # a tail is not in the views
    conventions = {e.get("data-convention") for e in root.iter() if e.get("data-convention")}
    assert conventions == drawn
    if drawn:
        legend = " ".join(t.text or "" for t in _view(root, "legend").iter())
        assert "drawn, not stated" in legend


def test_a_fixture_with_and_one_without_drawn_values() -> None:
    assert _drawn_keys(raw("synthetic_grid_4x5")) and not _drawn_keys(
        raw("synthetic_grid_2x8_columns")
    )


# --- tables -----------------------------------------------------------------------------------


def _csv(data: bytes) -> list[dict[str, str]]:
    assert b"\r" not in data
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")))


def _cell(value: Any) -> str:
    return "" if value is None else str(value)


def _array_checks(array_id: str, row: dict[str, str]) -> dict[str, bool]:
    """One check per column of ``arrays.csv``, from the file alone."""
    data = raw(array_id)
    layout, contact, sheet = data["layout"], data["contact"], data["sheet"]
    exposed = _v(contact["exposed_diameter"])
    (x0, x1, y0, y1), radii, area = expected_outline(array_id)
    sources = list(dict.fromkeys(i for items in data["sources"].values() for i in items))
    stated_area = contact.get("exposed_area")
    return {
        "id": row["id"] == array_id,
        "name": row["name"] == data["name"],
        "vendor": row["vendor"] == data["vendor"],
        "kind": row["kind"] == data["kind"],
        "models": row["models"] == " | ".join(data.get("models", [])),
        "num_contacts": int(row["num_contacts"]) == len(expected_contacts(array_id)),
        "num_back": int(row["num_back"]) == len(_back(array_id)),
        "rows": int(row["rows"]) == layout["rows"],
        "cols": int(row["cols"]) == layout["cols"],
        "pitch": float(row["pitch"]) == layout["pitch"],
        "row_pitch": row["row_pitch"] == _cell(_v(layout.get("row_pitch"))),
        "order": row["order"] == _cell(layout.get("order")),
        "next_row": row["next_row"] == _cell(_v(layout.get("next_row"))),
        "exposed_diameter": float(row["exposed_diameter"]) == exposed,
        "disc_diameter": float(row["disc_diameter"]) == _v(contact.get("diameter", exposed)),
        "exposed_area": math.isclose(
            float(row["exposed_area"]),
            math.pi * exposed**2 / 4.0 if stated_area is None else stated_area,
            rel_tol=1e-12,
        ),
        "exposed_area_stated": row["exposed_area_stated"]
        == ("true" if stated_area is not None else "false"),
        "contact_thickness": float(row["contact_thickness"]) == _v(contact["thickness"]),
        "cover": row["cover"] == _cell(_v(contact.get("cover"))),
        "contact_material": row["contact_material"] == contact["material"],
        "sheet_thickness": float(row["sheet_thickness"]) == _v(sheet["thickness"]),
        "sheet_material": row["sheet_material"] == _cell(sheet.get("material")),
        "width": math.isclose(float(row["width"]), x1 - x0, abs_tol=1e-12),
        "length": math.isclose(float(row["length"]), y1 - y0, abs_tol=1e-12),
        "outline_area": math.isclose(float(row["outline_area"]), area, rel_tol=1e-12),
        "corner_radius": [float(r) for r in row["corner_radius"].split("; ")] == radii,
        "drawn": set(filter(None, row["drawn"].split(" | "))) == _drawn_keys(data),
        "source": row["source"].split(" | ") == sources,
        "note": row["note"] == data.get("note", ""),
    }


def test_every_column_of_arrays_csv_is_checked_against_the_files(out: Path) -> None:
    data = (out / "grids" / "tables" / "arrays.csv").read_bytes()
    assert data.decode().splitlines()[0] == ",".join(name for name, _ in ARRAY_COLUMNS)
    rows = _csv(data)
    assert [r["id"] for r in rows] == sorted(IDS)
    for row in rows:
        checks = _array_checks(row["id"], row)
        assert list(checks) == [name for name, _ in ARRAY_COLUMNS]
        assert [name for name, ok in checks.items() if not ok] == [], row["id"]


def test_every_column_of_array_contacts_csv_is_checked_against_the_files(out: Path) -> None:
    data = (out / "grids" / "tables" / "array_contacts.csv").read_bytes()
    assert data.decode().splitlines()[0] == ",".join(name for name, _ in ARRAY_CONTACT_COLUMNS)
    rows = _csv(data)
    assert len(rows) == sum(len(expected_contacts(i)) for i in IDS)
    for array_id in sorted(IDS):
        mine = [r for r in rows if r["array_id"] == array_id]
        file = raw(array_id)
        layout = file["layout"]
        cells = (
            None
            if "positions" in layout
            else _cells(layout["rows"], layout["cols"], layout["order"])
        )
        tails = {
            n: i for i, t in enumerate(file.get("tails", []), 1) for n in t.get("contacts", [])
        }
        back = _back(array_id)
        for n, (row, (x, y, z)) in enumerate(
            zip(mine, expected_contacts(array_id), strict=True), 1
        ):
            checks = {
                "array_id": row["array_id"] == array_id,
                "contact": int(row["contact"]) == n,
                "x": float(row["x"]) == x,
                "y": float(row["y"]) == y,
                "z": float(row["z"]) == z,
                "face": row["face"] == ("back" if n in back else "front"),
                "row": row["row"] == ("" if cells is None else str(cells[n - 1][0] + 1)),
                "col": row["col"] == ("" if cells is None else str(cells[n - 1][1] + 1)),
                "tail": row["tail"] == _cell(tails.get(n)),
            }
            assert list(checks) == [name for name, _ in ARRAY_CONTACT_COLUMNS]
            assert [name for name, ok in checks.items() if not ok] == [], (array_id, n)


def test_the_json_tables_hold_the_csv_rows(out: Path) -> None:
    for name, columns in (("arrays", ARRAY_COLUMNS), ("array_contacts", ARRAY_CONTACT_COLUMNS)):
        document = json.loads((out / "grids" / "tables" / f"{name}.json").read_text("utf-8"))
        assert document["format"] == "neurodevices.table" and document["table"] == name
        assert [c["name"] for c in document["columns"]] == [n for n, _ in columns]
        rows = _csv((out / "grids" / "tables" / f"{name}.csv").read_bytes())
        assert len(document["rows"]) == len(rows)
        for got, want in zip(document["rows"], rows, strict=True):
            for column, _ in columns:
                value = got[column]
                if isinstance(value, list):
                    sep = " | " if value and isinstance(value[0], str) else "; "
                    value = sep.join(str(v) for v in value)
                elif isinstance(value, bool):
                    value = "true" if value else "false"
                elif isinstance(value, float):
                    value = repr(value)
                assert _cell(value) == want[column], (name, column)


# --- STEP and Gmsh ----------------------------------------------------------------------------


@needs_cad
@pytest.mark.parametrize("array_id", IDS)
def test_step_reads_back_with_named_bodies_in_place(out: Path, array_id: str) -> None:
    from build123d import import_step

    path = out / "grids" / "export" / "step" / f"{array_id}.step"
    text = path.read_text("ascii")
    contacts = expected_contacts(array_id)
    names = [f"contact_{k}" for k in range(1, len(contacts) + 1)] + ["sheet"]
    assert "SI_UNIT(.MILLI.,.METRE.)" in text and f"FILE_NAME('{array_id}'" in text
    products = re.findall(r"PRODUCT\('([^']*)'", text)
    assert set(names) <= set(products) and array_id in products
    root = import_step(path)
    assert root.label == array_id
    children = list(root.children)
    assert [c.label for c in children] == names
    thickness = _v(raw(array_id)["sheet"]["thickness"])
    back = _back(array_id)
    for k, (child, (x, y, z)) in enumerate(zip(children, contacts, strict=False), start=1):
        box = child.bounding_box()
        assert pytest.approx([x, y], abs=1e-6) == [
            (box.min.X + box.max.X) / 2,
            (box.min.Y + box.max.Y) / 2,
        ], k
        face = box.max.Z if k in back else box.min.Z
        assert face == pytest.approx(z, abs=1e-9), k
        exposed = [f for f in child.faces() if abs(f.center().Z - z) < 1e-9]
        radius = _v(raw(array_id)["contact"]["exposed_diameter"]) / 2.0
        assert sum(f.area for f in exposed) == pytest.approx(math.pi * radius**2, rel=1e-9), k
    bounds, _, area = expected_outline(array_id)
    sheet = children[-1].bounding_box()
    assert pytest.approx(list(bounds), abs=1e-6) == [
        sheet.min.X,
        sheet.max.X,
        sheet.min.Y,
        sheet.max.Y,
    ]
    assert pytest.approx([0.0, thickness], abs=1e-9) == [sheet.min.Z, sheet.max.Z]
    total = sum(c.volume for c in children)
    assert total == pytest.approx(area * thickness, rel=1e-7)


@needs_cad
def test_step_is_deterministic(out: Path) -> None:
    from neurodevices.grids.cad import step_bytes

    for array_id in ("synthetic_strip_2sided", "synthetic_grid_staggered"):
        written = (out / "grids" / "export" / "step" / f"{array_id}.step").read_bytes()
        assert step_bytes(fixture(array_id)) == written


MSH_SAMPLE = ("synthetic_strip_1x6", "synthetic_strip_2sided")


@cache
def _msh(array_id: str) -> bytes:
    from neurodevices.grids.fem import msh_bytes

    return msh_bytes(fixture(array_id))


@needs_fem
@pytest.mark.parametrize("array_id", MSH_SAMPLE)
def test_msh_has_the_groups_in_place(array_id: str, tmp_path: Path) -> None:
    import meshio

    path = tmp_path / f"{array_id}.msh"
    path.write_bytes(_msh(array_id))
    mesh = meshio.read(path)
    contacts = expected_contacts(array_id)
    n = len(contacts)
    volumes = {f"contact_{k}": [k, 3] for k in range(1, n + 1)} | {"sheet": [n + 1, 3]}
    surfaces = {f"contact_{k}_surface": [k, 2] for k in range(1, n + 1)} | {
        "outer_surface": [n + 1, 2]
    }
    assert {k: list(v) for k, v in mesh.field_data.items()} == volumes | surfaces

    def cells(name: str, kind: str) -> np.ndarray:
        blocks = [
            block.data[selected]
            for block, selected in zip(mesh.cells, mesh.cell_sets[name], strict=True)
            if block.type == kind and selected is not None and len(selected)
        ]
        return np.concatenate(blocks)

    radius = _v(raw(array_id)["contact"]["exposed_diameter"]) / 2.0
    for k, (x, y, z) in enumerate(contacts, start=1):
        tri = mesh.points[cells(f"contact_{k}_surface", "triangle")]
        assert tri[..., 2] == pytest.approx(np.full(tri.shape[:2], z), abs=1e-9), k
        areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
        centroid = (tri.mean(axis=1) * areas[:, None]).sum(axis=0) / areas.sum()
        assert centroid[:2] == pytest.approx([x, y], abs=1e-6), k
        assert areas.sum() == pytest.approx(math.pi * radius**2, rel=0.03), k
    total = 0.0
    for name in volumes:
        tets = mesh.points[cells(name, "tetra")]
        a, b, c, d = (tets[:, i] for i in range(4))
        total += float(np.abs(np.einsum("ij,ij->i", b - a, np.cross(c - a, d - a))).sum() / 6.0)
    _, _, area = expected_outline(array_id)
    thickness = _v(raw(array_id)["sheet"]["thickness"])
    assert 0.97 <= total / (area * thickness) <= 1.0 + 1e-6


@needs_fem
def test_msh_is_deterministic() -> None:
    from neurodevices.grids.fem import msh_bytes

    assert msh_bytes(fixture("synthetic_strip_1x6")) == _msh("synthetic_strip_1x6")


@needs_fem
def test_the_msh_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    import gmsh

    from neurodevices import _tetmesh
    from neurodevices.grids.cad import step_bytes
    from neurodevices.grids.fem import ARRAY_MESH_OPTIONS, MeshFailed, MeshOptions, msh_bytes

    array = fixture("synthetic_strip_1x6")
    with pytest.raises(ValueError, match="not for array 'synthetic_strip_1x6'"):
        msh_bytes(array, step=step_bytes(fixture("synthetic_strip_2sided")))
    with pytest.raises(ValueError, match="msh_version"):
        msh_bytes(array, MeshOptions(msh_version=3.0))
    assert not gmsh.isInitialized()
    assert ARRAY_MESH_OPTIONS.size_max == 1.0
    monkeypatch.setattr(_tetmesh, "VOLUME_CEILING", -0.5)  # the whole array over half its solids
    with pytest.raises(MeshFailed, match="of the solids' volume"):
        msh_bytes(array)
    monkeypatch.undo()
    monkeypatch.setattr(_tetmesh, "volume_floor", lambda _: 0.99999)
    with pytest.raises(MeshFailed, match="of its solid's volume"):
        msh_bytes(array)
    assert not gmsh.isInitialized()


def test_import_of_the_grid_writers_stays_light() -> None:
    import subprocess
    import sys

    code = (
        "import sys, neurodevices.grids.export, neurodevices.grids.drawing, "
        "neurodevices.grids.tables, neurodevices.grids.cad, neurodevices.grids.fem;"
        "print(sorted(m for m in ('build123d', 'gmsh', 'OCP') if m in sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


@pytest.mark.parametrize("array_id", ["pmt_2110_12_003", "synthetic_grid_staggered"])
def test_the_table_shows_a_stated_pitch_as_stated(array_id: str) -> None:
    """The table's pitches are the file's ``layout.pitch`` (never drawn) and ``layout.row_pitch``:
    stated values stay upright when the positions are drawn (pmt_2110_12_003; before, both
    were printed ``10*`` as drawn)."""
    from neurodevices.grids import array_from_toml, get_array
    from neurodevices.grids.drawing import drawing_svg

    if array_id.startswith("synthetic"):
        data = raw(array_id)
        data["layout"]["positions"] = {"drawn": data["layout"]["positions"], "convention": "x"}
        array = array_from_toml(array_id, data)
    else:
        array = get_array(array_id)
    assert "layout.positions" in array.drawn
    root = ET.fromstring(drawing_svg(array))
    cells = {e.get("data-key"): e for e in root.iter() if e.get("data-table")}
    for key in ("pitch", "row_pitch"):
        if key not in cells:
            continue
        cell = cells[key]
        assert cell.get("data-drawn") is None and not (cell.text or "").endswith("*"), key
