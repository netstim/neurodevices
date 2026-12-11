"""The OBJ, VTP and GIFTI exports, the tables and the JSON schemas, each read back by an
independent reader (meshio, VTK, nibabel, the csv module, jsonschema)."""

from __future__ import annotations

import csv
import io
import json
import math
import re
import tomllib
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from _resources import importorskip
from format_readers import read_mtl
from neurodevices.leads import Lead, contact_spans, get_lead, leads, leads_dir, levels_of
from neurodevices.leads.export import (
    GLB_MATERIALS,
    PART_KIND_CODES,
    gifti_label_bytes,
    gifti_surface_bytes,
    mtl_bytes,
    obj_bytes,
    part_material,
    part_name,
    srgb,
    vtp_bytes,
)
from neurodevices.leads.mesh import Part, lead_mesh
from neurodevices.leads.spec import KNOWN_KEYS
from neurodevices.leads.tables import (
    CONTACT_COLUMNS,
    LEAD_COLUMNS,
    contact_rows,
    lead_rows,
    table_csv,
    table_json,
)

SAMPLE = (
    "medtronic_3389",
    "dixi_d08_05am",
    "boston_vercise_cartesia_x",
    "medtronic_b33005",
    "aleva_directstim_directed",
    "microprobes_snex_100",
)
F32 = 1e-5
SCHEMAS = Path(__file__).parents[1] / "src" / "neurodevices" / "schema"


def _parts(lead_id: str) -> list[Part]:
    return lead_mesh(get_lead(lead_id), resolution=24)


def _material(lead_id: str, part: Part) -> str:
    """The material the exports must give ``part``: ``stripe`` for a printed marker piece."""
    printed = part.kind == "marker" and get_lead(lead_id).marker[part.index - 1].stripe
    return "stripe" if printed else part.kind


def _offsets(parts: list[Part]) -> list[int]:
    return [int(n) for n in np.cumsum([0] + [len(p.vertices) for p in parts])]


# --- OBJ + MTL -------------------------------------------------------------------------------


@pytest.mark.parametrize("lead", SAMPLE)
def test_obj_reads_back_with_meshio(lead: str, tmp_path: Path) -> None:
    meshio = importorskip("meshio", "readers")
    parts = _parts(lead)
    (tmp_path / f"{lead}.obj").write_bytes(obj_bytes(lead, parts))
    mesh = meshio.read(tmp_path / f"{lead}.obj")
    np.testing.assert_allclose(mesh.points, np.concatenate([p.vertices for p in parts]), atol=F32)
    assert len(mesh.cells) == len(parts)  # one block per group
    for block, part, offset in zip(mesh.cells, parts, _offsets(parts), strict=False):
        assert block.type == "triangle"
        assert (block.data - offset == part.faces).all()
    text = obj_bytes(lead, parts).decode("ascii")
    names = re.findall(r"^g (\S+)$", text, re.M)
    assert names == [f"{p.kind}_{p.index}" for p in parts]
    assert re.findall(r"^o (\S+)$", text, re.M) == names
    assert re.findall(r"^usemtl (\S+)$", text, re.M) == [_material(lead, p) for p in parts]
    assert f"mtllib {lead}.mtl" in text


def test_obj_coordinates_round_trip_to_float32() -> None:
    parts = _parts("boston_vercise_cartesia_x")
    rows = [
        line.split()[1:]
        for line in obj_bytes("x", parts).decode().splitlines()
        if line.startswith("v ")
    ]
    read = np.array(rows, dtype=np.float32)
    want = np.concatenate([p.vertices for p in parts]).astype(np.float32)
    assert (read == want).all()


def test_mtl_has_the_glb_colours() -> None:
    parts = _parts("medtronic_b33005")
    materials = read_mtl(mtl_bytes("medtronic_b33005", parts))
    assert sorted(materials) == ["contact", "insulation", "marker"]
    assert sorted(set(GLB_MATERIALS) - set(materials)) == ["stripe"]
    for kind, (colour, metallic, roughness) in GLB_MATERIALS.items():
        if kind not in materials:
            continue
        kd = [float(v) for v in materials[kind]["Kd"]]
        assert kd == pytest.approx(list(colour[:3]), abs=1e-4)
        assert float(materials[kind]["Pm"][0]) == metallic
        assert float(materials[kind]["Pr"][0]) == roughness
    assert sorted(read_mtl(mtl_bytes("x", _parts("medtronic_3389")))) == ["contact", "insulation"]


# --- VTP -------------------------------------------------------------------------------------


@pytest.mark.parametrize("lead", SAMPLE)
def test_vtp_reads_back_with_vtk(lead: str, tmp_path: Path) -> None:
    vtk = importorskip("vtk", "readers")
    from vtk.util.numpy_support import vtk_to_numpy

    parts = _parts(lead)
    path = tmp_path / f"{lead}.vtp"
    path.write_bytes(vtp_bytes(lead, parts))
    reader = vtk.vtkXMLPolyDataReader()
    reader.SetFileName(str(path))
    reader.Update()
    poly = reader.GetOutput()
    assert reader.GetErrorCode() == 0
    points = vtk_to_numpy(poly.GetPoints().GetData())
    np.testing.assert_allclose(points, np.concatenate([p.vertices for p in parts]), atol=F32)
    cells = vtk_to_numpy(poly.GetPolys().GetConnectivityArray()).reshape(-1, 3)
    data = {
        name: vtk_to_numpy(poly.GetCellData().GetArray(name))
        for name in ("part", "kind", "index", "outer")
    }
    row = 0
    for n, (part, offset) in enumerate(zip(parts, _offsets(parts), strict=False)):
        rows = slice(row, row + len(part.faces))
        assert (cells[rows] - offset == part.faces).all()
        assert (data["part"][rows] == n).all()
        assert (data["kind"][rows] == PART_KIND_CODES[_material(lead, part)]).all()
        assert (data["index"][rows] == part.index).all()
        assert data["outer"][rows].sum() == part.outer_count
        assert (data["outer"][rows][: part.outer_count] == 1).all()
        row += len(part.faces)
    assert row == poly.GetNumberOfCells()
    names = poly.GetFieldData().GetAbstractArray("kind_names")
    meaning = [names.GetValue(i) for i in range(names.GetNumberOfValues())]
    assert meaning == ["contact", "marker (metal)", "insulation", "printed stripe"]
    assert meaning[PART_KIND_CODES["stripe"]] == "printed stripe"


# --- GIFTI -----------------------------------------------------------------------------------


@pytest.mark.parametrize("lead", SAMPLE)
def test_gifti_reads_back_with_nibabel(lead: str, tmp_path: Path) -> None:
    nib = importorskip("nibabel", "readers")
    parts = _parts(lead)
    (tmp_path / "s.surf.gii").write_bytes(gifti_surface_bytes(lead, parts))
    (tmp_path / "s.label.gii").write_bytes(gifti_label_bytes(lead, parts))
    surface = nib.load(tmp_path / "s.surf.gii")
    points, triangles = surface.agg_data(("pointset", "triangle"))
    np.testing.assert_allclose(points, np.concatenate([p.vertices for p in parts]), atol=F32)
    want = np.concatenate([p.faces + o for p, o in zip(parts, _offsets(parts), strict=False)])
    assert (triangles == want).all()
    assert surface.meta["lead"] == lead
    labels = nib.load(tmp_path / "s.label.gii")
    keys = labels.agg_data()
    assert len(keys) == len(points)
    table = labels.labeltable.get_labels_as_dict()
    assert table[0] == "???"
    for n, (part, offset) in enumerate(zip(parts, _offsets(parts), strict=False)):
        printed = " (printed stripe)" if _material(lead, part) == "stripe" else ""
        assert table[n + 1] == part_name(part) + printed
        rgba = labels.labeltable.labels[n + 1].rgba
        colour = GLB_MATERIALS[part.kind][0]
        assert rgba[:3] == pytest.approx([srgb(c) for c in colour[:3]], abs=1e-4)
        assert (keys[offset : offset + len(part.vertices)] == n + 1).all()


# --- tables ----------------------------------------------------------------------------------


def _csv(data: bytes) -> list[dict[str, str]]:
    assert b"\r" not in data
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")))


def test_leads_table_reads_back() -> None:
    data = table_csv(lead_rows(leads()), LEAD_COLUMNS)
    assert data.decode().splitlines()[0] == ",".join(name for name, _ in LEAD_COLUMNS)
    rows = _csv(data)
    assert [r["id"] for r in rows] == [lead.id for lead in leads()]
    for row, lead in zip(rows, leads(), strict=True):
        assert row["name"] == lead.name and row["vendor"] == lead.vendor
        assert int(row["num_contacts"]) == lead.num_contacts
        assert row["directional"] == ("true" if lead.directional else "false")
        assert float(row["lead_diameter"]) == lead.lead_diameter
        assert float(row["contact_length"]) == lead.contact_length
        assert float(row["tip_length"]) == lead.tip_length
        spacing = [float(v) for v in row["contact_spacing"].split("; ")]
        want = lead.contact_spacing
        assert spacing == (list(want) if isinstance(want, tuple) else [want])
        spans = contact_spans(lead)
        assert float(row["array_span"]) == spans[-1][1] - spans[0][0]
        assert row["source"].split(" | ") == (list(lead.source) or [""])
        if lead.directional:
            assert float(row["segment_arc"]) == lead.segment_arc
            assert float(row["marker_position"]) == lead.marker_position
            assert float(row["marker_end"]) == lead.marker[-1].z1  # inf reads back as inf
        else:
            assert row["segment_arc"] == row["marker_position"] == row["marker_start"] == ""
    assert math.isinf(
        float(rows[[r["id"] for r in rows].index("aleva_directstim_directed")]["marker_end"])
    )


def test_contacts_table_reads_back() -> None:
    rows = _csv(table_csv(contact_rows(leads()), CONTACT_COLUMNS))
    assert len(rows) == sum(lead.num_contacts for lead in leads())
    by_lead: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_lead.setdefault(row["lead_id"], []).append(row)
    for lead in leads():
        mine = by_lead[lead.id]
        assert [int(r["contact"]) for r in mine] == list(range(1, lead.num_contacts + 1))
        for row in mine:
            k = int(row["contact"])
            assert (float(row["x"]), float(row["y"]), float(row["z"])) == (
                lead.template.coords_mm[k - 1]
            )
            level = levels_of(lead)[int(row["level"]) - 1]
            assert k in level
            kind = "segment" if len(level) > 1 else "ring"
            if int(row["level"]) == 1 and lead.tip_is_contact:
                kind = "tip"
            assert row["kind"] == kind
            assert float(row["arc"]) == (lead.segment_arc if kind == "segment" else 360.0)
            assert (row["azimuth"] == "") == (kind != "segment")


#: Stored minus layout height of the leads whose ``coords_mm`` are off the layout of their
#: lengths (OPEN-QUESTIONS.md; as in test_drawing.py): z0/z1 follow the layout.
LAYOUT_SHIFT = {
    "aleva_directstim_directed": 0.03,
    "elaine_rat_electrode": -0.05625,
    "fhc_wu_rat_electrode": -0.125,
}


def _number(cell: str) -> float | None:
    return None if cell == "" else float(cell)


def _contact_checks(lead: Lead, row: dict[str, str]) -> dict[str, bool]:
    """Each column of a ``contacts.csv`` row against the lead file."""
    k = int(row["contact"])
    x, y, z = lead.template.coords_mm[k - 1]
    levels = levels_of(lead)
    level = int(row["level"])
    segment = len(levels[level - 1]) > 1
    tip = level == 1 and lead.tip_is_contact
    length = lead.tip_length if tip else lead.contact_length
    centre = z + LAYOUT_SHIFT.get(lead.id, 0.0)
    body = lead.lead_diameter
    diameter = (lead.tip_diameter or body) if tip else (lead.contact_diameter or body)
    arc = lead.segment_arc if segment else 360.0
    assert arc is not None
    side = math.pi * diameter * length * arc / 360.0
    return {
        "lead_id": row["lead_id"] == lead.id,
        "contact": 1 <= k <= lead.num_contacts,
        "level": k in levels[level - 1],
        "kind": row["kind"] == ("segment" if segment else "tip" if tip else "ring"),
        "x": float(row["x"]) == x,
        "y": float(row["y"]) == y,
        "z": float(row["z"]) == z,
        "z0": float(row["z0"]) == pytest.approx(centre - length / 2, abs=1e-9),
        "z1": float(row["z1"]) == pytest.approx(centre + length / 2, abs=1e-9),
        "length": float(row["length"]) == pytest.approx(length, abs=1e-12),
        "diameter": float(row["diameter"]) == diameter,
        "azimuth": _number(row["azimuth"]) == (math.degrees(math.atan2(y, x)) if segment else None),
        "arc": float(row["arc"]) == arc,
        # the surface as drawn: at least the side; exactly it on a ring of a uniform lead
        "area": float(row["area"]) >= side * (1 - 1e-12)
        and (
            segment
            or tip
            or diameter != body
            or (lead.gap_diameter or body) != body
            or float(row["area"]) == pytest.approx(side, rel=1e-12)
        ),
    }


def _lead_checks(
    lead: Lead, row: dict[str, str], contacts: list[dict[str, str]]
) -> dict[str, bool]:
    """Each column of a ``leads.csv`` row against the lead file (and its contacts' rows)."""
    body = lead.lead_diameter
    spacing = lead.contact_spacing
    start = min(float(c["z0"]) for c in contacts)
    end = max(float(c["z1"]) for c in contacts)
    marker = lead.marker
    return {
        "id": row["id"] == lead.id,
        "name": row["name"] == lead.name,
        "vendor": row["vendor"] == lead.vendor,
        "group": row["group"] == lead.group,
        "num_contacts": int(row["num_contacts"]) == lead.num_contacts,
        "num_levels": int(row["num_levels"]) == len(levels_of(lead)),
        "directional": row["directional"] == ("true" if lead.directional else "false"),
        "tip_is_contact": row["tip_is_contact"] == ("true" if lead.tip_is_contact else "false"),
        "lead_diameter": float(row["lead_diameter"]) == body,
        "contact_diameter": float(row["contact_diameter"]) == (lead.contact_diameter or body),
        "tip_diameter": float(row["tip_diameter"]) == (lead.tip_diameter or body),
        "gap_diameter": float(row["gap_diameter"]) == (lead.gap_diameter or body),
        "contact_length": float(row["contact_length"]) == lead.contact_length,
        "tip_length": float(row["tip_length"]) == lead.tip_length,
        "contact_spacing": [float(v) for v in row["contact_spacing"].split("; ")]
        == (list(spacing) if isinstance(spacing, tuple) else [spacing]),
        "array_start": float(row["array_start"]) == start,
        "array_end": float(row["array_end"]) == end,
        "array_span": float(row["array_span"]) == pytest.approx(end - start, abs=1e-12),
        "segment_arc": _number(row["segment_arc"]) == lead.segment_arc,
        "marker_position": _number(row["marker_position"]) == lead.marker_position,
        "marker_start": _number(row["marker_start"]) == (marker[0].z0 if marker else None),
        "marker_end": _number(row["marker_end"]) == (marker[-1].z1 if marker else None),
        "source": row["source"].split(" | ") == (list(lead.source) or [""]),
        "note": row["note"] == (lead.note or ""),
    }


def test_every_table_column_is_checked_against_the_lead_file() -> None:
    """A column without a check here fails, as does any cell that differs from the file."""
    contacts = _csv(table_csv(contact_rows(leads()), CONTACT_COLUMNS))
    lead_table = _csv(table_csv(lead_rows(leads()), LEAD_COLUMNS))
    by_lead: dict[str, list[dict[str, str]]] = {}
    for row in contacts:
        by_lead.setdefault(row["lead_id"], []).append(row)
    assert [r["id"] for r in lead_table] == [lead.id for lead in leads()]
    for lead, row in zip(leads(), lead_table, strict=True):
        mine = by_lead[lead.id]
        assert sorted(int(c["contact"]) for c in mine) == list(range(1, lead.num_contacts + 1))
        for contact in mine:
            checks = _contact_checks(lead, contact)
            assert list(checks) == [name for name, _ in CONTACT_COLUMNS]
            assert not [c for c, ok in checks.items() if not ok], (lead.id, contact["contact"])
        checks = _lead_checks(lead, row, mine)
        assert list(checks) == [name for name, _ in LEAD_COLUMNS]
        assert not [c for c, ok in checks.items() if not ok], lead.id


def test_contact_areas_match_the_mesh() -> None:
    """The analytic outer area of each contact against its mesh's outer triangles."""
    for lead in leads():
        parts = {p.index: p for p in lead_mesh(lead, resolution=360) if p.kind == "contact"}
        for row in contact_rows([lead]):
            part = parts[row["contact"]]
            t = part.vertices[part.faces[: part.outer_count]]
            area = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
            assert area.sum() == pytest.approx(row["area"], rel=2e-3), (lead.id, row["contact"])


def test_a_ring_area_by_hand() -> None:
    (row,) = [r for r in contact_rows([get_lead("medtronic_3389")]) if r["contact"] == 2]
    assert row["area"] == pytest.approx(math.pi * 1.27 * 1.5)


def test_tables_as_json() -> None:
    document = json.loads(table_json("leads", lead_rows(leads()), LEAD_COLUMNS))
    assert document["format"] == "neurodevices.table" and document["table"] == "leads"
    assert [c["name"] for c in document["columns"]] == [n for n, _ in LEAD_COLUMNS]
    aleva = next(r for r in document["rows"] if r["id"] == "aleva_directstim_directed")
    assert aleva["marker_end"] == "inf"
    assert list(aleva) == [n for n, _ in LEAD_COLUMNS]


# --- JSON schemas ----------------------------------------------------------------------------


def _schema(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((SCHEMAS / name).read_text("utf-8"))
    return data


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_every_lead_file_follows_the_schema(lead: str) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    schema = _schema("lead.schema.json")
    jsonschema.Draft202012Validator.check_schema(schema)
    data = tomllib.loads(leads_dir().joinpath(f"{lead}.toml").read_text("utf-8"))
    jsonschema.Draft202012Validator(schema).validate(data)


@pytest.mark.parametrize(
    "change",
    [
        {"colour": "red"},
        {"num_contacts": 0},
        {"directional": "false"},
        {"marker_position": 10.0},
        {"source": ["https://example.org/manual.pdf"]},
        {"source": ["isbn:123"]},
        {"coords_mm": [[0.0, 0.0]]},
    ],
)
def test_the_lead_schema_refuses_what_the_loader_refuses(change: dict[str, Any]) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    data = tomllib.loads(leads_dir().joinpath("medtronic_3389.toml").read_text("utf-8"))
    validator = jsonschema.Draft202012Validator(_schema("lead.schema.json"))
    assert list(validator.iter_errors({**data, **change}))


def test_the_lead_schema_refuses_a_bad_marker() -> None:
    jsonschema = importorskip("jsonschema", "readers")
    data = tomllib.loads(leads_dir().joinpath("medtronic_b33005.toml").read_text("utf-8"))
    validator = jsonschema.Draft202012Validator(_schema("lead.schema.json"))
    piece = dict(data["marker"][0])
    for bad in ({"edge": None}, {"taper": "cubic"}, {"facing": None}):
        broken = {k: v for k, v in {**piece, **bad}.items() if v is not None}
        assert list(validator.iter_errors({**data, "marker": [broken]})), bad
    ring = {"z": [14.5, 15.0], "facing": 2}
    assert list(validator.iter_errors({**data, "marker": [ring]}))


def _md_keys(section: str) -> set[str]:
    """The backticked keys in the first column of the first table under ``## <section>`` of
    SCHEMA.md."""
    text = leads_dir().joinpath("SCHEMA.md").read_text("utf-8")
    body = text.split(f"\n## {section}\n", 1)[1].split("\n## ", 1)[0]
    table = body[body.index("\n| Key") :].split("\n\n", 1)[0]
    keys: set[str] = set()
    for line in table.splitlines():
        if line.startswith("| `"):
            keys |= set(re.findall(r"`([a-z_0-9]+)`", line.split("|")[1]))
    return keys


def test_the_schema_and_schema_md_name_the_same_keys() -> None:
    schema = _schema("lead.schema.json")
    assert set(schema["properties"]) == _md_keys("Fields") == set(KNOWN_KEYS)
    assert set(schema["required"]) <= set(schema["properties"])
    piece = schema["$defs"]["marker_piece"]["properties"]
    assert set(piece) == _md_keys("Marker")


def test_leads_json_follows_its_schema(tmp_path: Path) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    from neurodevices.build import build

    build(tmp_path, resolution=8, formats=["none"], families=["leads"])
    schema = _schema("leads.schema.json")
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(
        json.loads((tmp_path / "leads.json").read_text("utf-8"))
    )


def test_a_printed_stripe_is_its_own_non_metallic_material() -> None:
    """Aleva's marker is ink on the insulation: material ``stripe`` in OBJ/MTL and GLB, VTP
    kind 3, a GIFTI label that says so; part order and geometry are those of the mesh."""
    lead = "aleva_directstim_directed"
    parts = _parts(lead)
    (marker,) = [p for p in parts if p.kind == "marker"]
    assert part_material(marker) == "stripe"
    assert GLB_MATERIALS["stripe"][1] == 0.0  # not metallic
    text = obj_bytes(lead, parts).decode("ascii")
    assert re.findall(r"^g (\S+)$", text, re.M) == [f"{p.kind}_{p.index}" for p in parts]
    used = re.findall(r"^usemtl (\S+)$", text, re.M)
    assert used == ["stripe" if p is marker else p.kind for p in parts]
    assert sorted(read_mtl(mtl_bytes(lead, parts))) == ["contact", "insulation", "stripe"]
    vtp = vtp_bytes(lead, parts).decode("ascii")
    assert "3 printed stripe" in vtp
    label = gifti_label_bytes(lead, parts).decode("utf-8")
    assert "marker 1 (printed stripe)" in label
    # a metal marker keeps its material
    b33005 = _parts("medtronic_b33005")
    assert set(
        re.findall(r"^usemtl (\S+)$", obj_bytes("medtronic_b33005", b33005).decode(), re.M)
    ) == {
        "contact",
        "marker",
        "insulation",
    }
