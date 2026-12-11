"""The TMS coil family: the files, the loader, the schematic drawing and the build output.

Expected geometry is computed here from the parsed TOML (the drawing document's statements and
the drawn values), not with the package's geometry code. Files the build writes are read back
with readers written without the writers (``format_readers``, the csv module, XML, meshio, VTK,
nibabel, jsonschema).
"""

from __future__ import annotations

import copy
import csv
import io
import json
import math
import re
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import neurodevices
from _resources import importorskip
from format_readers import ReadPart, glb_parts, read_glb, read_mtl, read_ply, read_stl
from neurodevices.build import build
from neurodevices.coils import (
    KEYS,
    SOURCE_CLASSES,
    Coil,
    CoilSpecError,
    all_coils,
    coil_from_toml,
    documents,
    documents_from_toml,
    find_coil,
    get_coil,
    load_coils,
)
from neurodevices.coils.drawing import SCHEMATIC_NOTE, drawing_svg
from neurodevices.coils.export import COIL_MATERIALS
from neurodevices.coils.mesh import DEFAULT_RESOLUTION, coil_mesh
from neurodevices.coils.spec import _REQUIRED, KNOWN_KEYS
from neurodevices.coils.tables import (
    COIL_COLUMNS,
    VALUE_COLUMNS,
)
from neurodevices.grids import all_arrays
from neurodevices.leads import leads

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "src" / "neurodevices" / "devices" / "coils"
SCHEMAS = ROOT / "src" / "neurodevices" / "schema"
IDS = sorted(p.stem for p in FOLDER.glob("*.toml") if not p.name.startswith("_"))
DRAWN = sorted(
    i
    for i in IDS
    if "none" not in tomllib.loads((FOLDER / f"{i}.toml").read_text(encoding="utf-8"))["drawing"]
)
F32 = 1e-4


def raw(coil_id: str) -> dict[str, Any]:
    return tomllib.loads((FOLDER / f"{coil_id}.toml").read_text("utf-8"))


def raw_documents() -> dict[str, Any]:
    return tomllib.loads((FOLDER / "_documents.toml").read_text("utf-8"))


# --- what a file says, from the parsed TOML ---------------------------------------------------


def stated(data: dict[str, Any], key: str) -> float | None:
    """The drawing document's single value of ``key`` (no variant)."""
    source = data["drawing"]["source"]
    found = [
        v["value"]
        for v in data.get("values", [])
        if v["key"] == key and v["source"] == source and "variant" not in v
    ]
    assert len(found) <= 1
    return float(found[0]) if found else None


def expected(coil_id: str) -> dict[str, Any]:
    """What the drawing of ``coil_id`` must be, from its file alone."""
    data = raw(coil_id)
    d = data["drawing"]

    def get(key: str) -> float | None:
        return stated(data, key)

    out: dict[str, Any] = {
        "inner": get("winding.inner_diameter"),
        "outer": get("winding.outer_diameter"),
        "height": get("winding.height"),
        "thickness": get("casing.thickness"),
        "depth": d["winding_depth"]["drawn"] if "winding_depth" in d else None,
    }
    if data["shape"] == "circular":
        out["offsets"] = [0.0]
        out["casing"] = ("disc", get("casing.diameter"))
    else:
        spacing = get("winding.wing_centre_distance") or (
            d["wing_spacing"]["drawn"] if "wing_spacing" in d else None
        )
        out["offsets"] = [] if spacing is None else [-spacing / 2.0, spacing / 2.0]
        if get("casing.wing_diameter") is not None:
            out["casing"] = ("disc", get("casing.wing_diameter"))
        else:
            out["casing"] = ("box", get("casing.length"), get("casing.width"))
    angle = get("face.angle")
    out["tilt"] = 0.0 if angle is None else (180.0 - angle) / 2.0
    return out


# --- the files ---------------------------------------------------------------------------------


def test_every_file_loads_and_ids_follow_the_stems() -> None:
    coils = all_coils()
    assert [c.id for c in coils] == IDS
    assert len(IDS) == 37
    assert all(c.statements for c in coils)


def test_every_file_matches_the_json_schema() -> None:
    jsonschema = importorskip("jsonschema", "readers")
    validator = jsonschema.Draft202012Validator(
        json.loads((SCHEMAS / "coil.schema.json").read_text("utf-8"))
    )
    for coil_id in IDS:
        errors = [e.message for e in validator.iter_errors(raw(coil_id))]
        assert not errors, (coil_id, errors[:3])


def test_the_json_schema_knows_the_loaders_keys() -> None:
    schema = json.loads((SCHEMAS / "coil.schema.json").read_text("utf-8"))
    assert schema["$defs"]["statement"]["properties"]["key"]["enum"] == sorted(KEYS)
    assert schema["$defs"]["statement"]["properties"]["class"]["enum"] == list(SOURCE_CLASSES)
    assert set(schema["properties"]) == KNOWN_KEYS
    assert sorted(schema["required"]) == sorted(_REQUIRED)
    assert "drawing" in schema["required"]


def test_ids_are_unique_across_the_three_families() -> None:
    ids = Counter(
        [lead.id for lead in leads()] + [a.id for a in all_arrays()] + [c.id for c in all_coils()]
    )
    assert [i for i, n in ids.items() if n > 1] == []


def test_every_value_has_a_source_class_and_its_documents_class() -> None:
    docs = raw_documents()
    for coil_id in IDS:
        for v in raw(coil_id).get("values", []):
            assert v["class"] in SOURCE_CLASSES
            assert v["class"] == docs[v["source"]]["class"], (coil_id, v)
            assert v["quote"].strip() and v["where"].strip()


def test_every_document_is_cited_and_every_citation_known() -> None:
    docs = raw_documents()
    cited: set[str] = set()
    for coil_id in IDS:
        data = raw(coil_id)
        cited |= {v["source"] for v in data.get("values", [])}
        cited |= {r.split(":")[0] for refs in data["sources"].values() for r in refs}
        cited |= {data["drawing"]["source"]} if "source" in data["drawing"] else set()
    assert cited == set(docs) - {"schema_version"}
    for doc_id, doc in docs.items():
        if doc_id != "schema_version":
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["accessed"])
            assert "sha256" not in doc or re.fullmatch(r"[0-9a-f]{64}", doc["sha256"])


def test_the_drawing_takes_values_from_one_manufacturer_document() -> None:
    docs = raw_documents()
    for coil in all_coils():
        if coil.geometry is None:
            assert coil.drawing_source is None and coil.drawing_reason
            continue
        assert coil.drawing_source is not None
        assert docs[coil.drawing_source]["class"] == "manufacturer"
        used = [s for s in coil.statements if coil.used(s)]
        assert used and {s.source for s in used} == {coil.drawing_source}


# Key numbers per file, as the cited page prints them: (key, source) -> value(s) in file order.
PINNED: dict[str, dict[tuple[str, str], tuple[Any, ...]]] = {
    "brainsway_h1": {
        ("performance.pulse_width", "k122288"): (370.0,),
        ("winding.inductance", "farah2026"): (23.6,),
    },
    "magandmore_pmd45_eeg": {
        ("performance.pulse_width", "mm-web"): (160.0,),
        ("casing.weight", "mm-web"): (1.1,),
        ("winding.diameter", "mm-web"): ("2 x 45",),
    },
    "magandmore_pmd70": {
        ("performance.field_strength", "mm-web"): (2.0,),
        ("winding.turns", "mm-web"): ("2 x 10",),
    },
    "magstim_d70mm_afc": {
        ("performance.peak_e_20mm", "ms2025"): (255.0,),
        ("performance.pulse_width", "ms2025"): (308.0,),
        ("winding.area", "k143531"): (33000.0,),
    },
    "magstim_d70mm_remote": {
        ("performance.peak_e_20mm", "ms2025"): (242.0,),
        ("performance.dbdt_at_surface", "ms2025"): (22.89,),
        ("winding.outer_diameter", "deng2013-simnibs"): (87.0,),
    },
    "magstim_horizon_3_ez_cool": {
        ("winding.outer_diameter", "farah2026"): (97.0,),
        ("winding.overlap", "farah2026"): (0.0,),
        ("winding.surface_gap", "farah2026"): (7.5,),
    },
    "magventure_c_100": {
        ("casing.diameter", "mv2011"): (123.0,),
        ("casing.thickness", "mv2011"): (11.5,),
        ("winding.outer_diameter", "mv2011"): (110.0,),
    },
    "magventure_c_b60": {
        ("casing.length", "mv2011"): (165.0,),
        ("winding.height", "mv2011"): (11.0,),
        ("winding.height", "k160309"): (12.0,),
        ("winding.turns", "mv2008"): ("2 x 10",),
    },
    "magventure_c_b70": {("casing.length", "mv2024"): (170.0,), ("face.angle", "mv2024"): (150.0,)},
    "magventure_cool_125": {
        ("casing.thickness", "mv2011"): (45.0,),
        ("winding.inner_diameter", "mv2011"): (15.0,),
    },
    "magventure_cool_b35": {
        ("casing.length", "mv2011"): (113.0,),
        ("winding.outer_diameter", "mv2011"): (46.0,),
        ("winding.height", "mv2011"): (15.0,),
    },
    "magventure_cool_b65": {
        ("casing.weight", "mv2011"): (1.7,),
        ("casing.weight", "mv2008"): (3.4,),
        ("casing.length", "mv2024"): (172.0,),
    },
    "magventure_cool_b70": {
        ("casing.thickness_max", "mv2011"): (64.0,),
        ("face.angle", "mv2011"): (150.0,),
    },
    "magventure_cool_d_b80": {
        ("casing.wing_diameter", "mv2011"): (110.0,),
        ("casing.thickness", "mv2011"): (30.0,),
        ("face.angle", "mv2011"): (120.0,),
        ("winding.inner_diameter", "mv2011"): (67.0,),
    },
    "magventure_d_b80": {
        ("casing.weight", "mv2011"): (0.9,),
        ("casing.weight", "mv2008"): (0.5,),
        ("winding.diameter", "mv2011"): ("2 x ø80mm",),
    },
    "magventure_mc_125": {
        ("casing.diameter", "mv2011"): (130.0,),
        ("winding.inner_diameter", "farah2026"): (28.1,),
    },
    "magventure_mc_b35": {
        ("casing.width", "mv2011"): (55.0,),
        ("performance.dbdt_near_surface", "mv2011"): (50.0,),
    },
    "magventure_mc_b65_ho": {
        ("casing.cable_length", "mv2011"): (2.0, 8.0),
        ("casing.length", "mv2011"): (162.0,),
    },
    "magventure_mc_b70": {
        ("winding.outer_diameter", "mv2011"): (97.0,),
        ("winding.outer_diameter", "mv2008"): (100.0,),
        ("winding.outer_diameter", "tk2004"): (108.0,),
        ("winding.overlap", "farah2026"): (26.0,),
    },
    "magventure_mc_p_b70": {
        ("casing.thickness_max", "mv2011"): (53.0,),
        ("winding.outer_diameter", "mv2011"): (100.0,),
    },
    "magventure_mcf_125": {
        ("casing.diameter", "mv2011"): (140.5,),
        ("casing.diameter", "mv2024"): (140.0,),
    },
    "magventure_mcf_75": {
        ("winding.height", "mv2011"): (18.0,),
        ("casing.thickness", "mv2011"): (41.5,),
    },
    "magventure_mcf_b65": {
        ("casing.thickness", "mv2011"): (53.0,),
        ("casing.length", "mv2024"): (172.0,),
    },
    "magventure_mcf_b70": {
        ("casing.length", "mv2011"): (180.0,),
        ("winding.inner_diameter", "mv2011"): (23.0,),
    },
    "magventure_mmc_140": {
        ("casing.thickness_max", "mv2011"): (33.0,),
        ("winding.outer_diameter", "mv2011"): (120.0,),
    },
    "magventure_mmc_140_ii": {
        ("winding.outer_diameter", "mv2011"): (126.0,),
        ("performance.didt_max", "drakaki2022"): (124.4,),
    },
    "magventure_mri_b90_ii": {
        ("winding.wing_centre_distance", "mv2011"): (79.0,),
        ("casing.thickness", "mv2011"): (34.0,),
    },
    "magventure_mri_b91": {
        ("casing.length", "mv2024"): (175.0,),
        ("casing.width", "mv2024"): (142.0,),
        ("casing.thickness", "mv2024"): (30.0,),
    },
    "magventure_mst_twin": {
        ("winding.outer_diameter", "deng2013-simnibs"): (119.0,),
        ("performance.pulse_width", "drakaki2022"): (358.8,),
    },
    "magventure_rt_120": {
        ("casing.length", "mv2011"): (200.0,),
        ("casing.length", "mv2024"): (175.0,),
    },
    "magventure_rt_120_ii": {
        ("casing.length", "mv2011"): (175.0,),
        ("casing.length", "mv2024"): (200.0,),
    },
    "neuronetics_neurostar": {
        ("performance.field_strength", "k083538"): (1.5,),
        ("winding.turns_per_wing", "k143531"): (5,),
        ("face.angle", "farah2026"): (140.0,),
    },
    "neurosoft_afec_02_100": {
        ("winding.area", "k160309"): (87200.0,),
        ("performance.dbdt_near_surface", "k160309"): (32.0,),
    },
    "neurosoft_afec_02_100_c": {
        ("winding.area", "k160309"): (184725.0,),
        ("performance.dbdt_near_surface", "k160309"): (38.0,),
    },
    "neurosoft_fec_02_100": {
        ("winding.area", "k160309"): (91560.0,),
        ("winding.outer_loop", "k160309"): ("97x100 mm",),
    },
    "neurosoft_fec_02_100_c": {
        ("winding.inductance", "k160309"): (10.0,),
        ("winding.layers", "k160309"): (2,),
    },
    "nexstim_nbt2_figure_of_eight": {
        ("winding.wing_centre_distance", "k171902"): (74.0,),
        ("winding.inductance", "k171902"): (10.4,),
    },
}


def test_the_pinned_values_cover_every_file() -> None:
    assert sorted(PINNED) == IDS


@pytest.mark.parametrize("coil_id", IDS)
def test_pinned_values(coil_id: str) -> None:
    data = raw(coil_id)
    for (key, source), values in PINNED[coil_id].items():
        found = tuple(
            v["value"] for v in data["values"] if v["key"] == key and v["source"] == source
        )
        assert found == values, (key, source)
        for v in data["values"]:
            if v["key"] == key and v["source"] == source and isinstance(v["value"], float):
                # the number printed in the quote (a stated radius is entered doubled)
                printed = [
                    float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", v["quote"])
                ]
                assert v["value"] in printed or "twice the stated radius" in v.get("note", "")


def test_conflicting_values_stay_side_by_side() -> None:
    mc = get_coil("magventure_mc_b70")
    outer = [(s.source, s.value) for s in mc.values("winding.outer_diameter")]
    assert outer == [
        ("mv2011", 97.0),
        ("mv2008", 100.0),
        ("tk2004", 108.0),
        ("farah2026", 96.5),
        ("deng2013-simnibs", 108.0),
    ]
    rt = get_coil("magventure_rt_120")
    assert [(s.source, s.value) for s in rt.values("casing.length")] == [
        ("mv2011", 200.0),
        ("mv2024", 175.0),
    ]
    cb60 = get_coil("magventure_c_b60")
    heights = [(s.source, s.value, cb60.used(s)) for s in cb60.values("winding.height")]
    assert heights == [("mv2011", 11.0, True), ("k160309", 12.0, False)]
    assert cb60.geometry is not None and cb60.geometry.height == 11.0
    # every value of each key is kept: nothing merged, nothing averaged
    for coil_id in IDS:
        data = raw(coil_id)
        coil = get_coil(coil_id)
        assert len(coil.statements) == len(data.get("values", []))


def test_find_coil_by_name_model_and_catalogue_number() -> None:
    assert find_coil("MagVenture C-B60") is get_coil("magventure_c_b60")
    assert find_coil("C-B60") is get_coil("magventure_c_b60")
    assert find_coil("9016E0482") is get_coil("magventure_c_b60")
    assert find_coil("3190-00") is get_coil("magstim_d70mm_remote")
    assert find_coil("MC-B65-HO-8") is get_coil("magventure_mc_b65_ho")
    assert find_coil("no such coil") is None


# --- the loader refuses what the schema does not allow ----------------------------------------


def _docs() -> dict[str, Any]:
    return documents_from_toml(raw_documents())


def _load(data: dict[str, Any]) -> Coil:
    return coil_from_toml("magventure_c_b60", data, _docs())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["values"][0].update(key="casing.colour"), "unknown key"),
        (lambda d: d["values"][0].update({"class": "measured"}), "class 'measured'"),
        (lambda d: d["values"][0].update(source="nowhere"), "not in _documents.toml"),
        (lambda d: d["values"][0].update(value=-1.0), "must be positive"),
        (lambda d: d["values"][0].update(value="0.7 kg"), "must be a number"),
        (lambda d: d["values"][0].pop("quote"), "quote"),
        (lambda d: d["sources"].pop("shape"), "no source for"),
        (lambda d: d.update(shape="hexagonal"), "shape"),
        (lambda d: d["drawing"].update(none="why"), "stands alone"),
        (lambda d: d["drawing"].update(source="k160309"), "manufacturer"),
        (lambda d: d["drawing"].pop("wing_spacing"), "spacing"),
        (lambda d: d["drawing"]["wing_spacing"].update(drawn=60.0), "overlap"),
        (lambda d: d.update(face="bent"), "face"),
        (lambda d: d.update(family="grid"), "family"),
        (lambda d: d.update(schema_version=1.0), "schema_version must be 1"),
        (lambda d: d.update(colour="red"), "colour"),
        (lambda d: d.pop("drawing"), r"missing key\(s\) \['drawing'\]: name the document"),
        (lambda d: d["values"].append(dict(d["values"][0])), "the same value from the same"),
        (
            lambda d: (d.update(face="bent"), d["sources"].update(face=["mv2011"])),
            "a bent face needs face.angle",
        ),
        (lambda d: d["drawing"]["winding_depth"].update(drawn=4.0), "past the head-side"),
        (lambda d: d["drawing"]["winding_depth"].update(drawn=14.0), "out of the casing's back"),
        (lambda d: d["drawing"]["wing_spacing"].update(drawn=100.0), "do not fit in the casing"),
        (lambda d: _set(d, "casing.width", 170.0), "casing.length is the longer side"),
    ],
)
def test_the_loader_refuses(change: Any, message: str) -> None:
    data = copy.deepcopy(raw("magventure_c_b60"))
    _load(data)
    change(data)
    with pytest.raises(CoilSpecError, match=message):
        _load(data)


def _set(data: dict[str, Any], key: str, value: float) -> None:
    """Set the drawing document's (``mv2011``) value of ``key``."""
    for v in data["values"]:
        if v["key"] == key and v["source"] == "mv2011":
            v["value"] = value


def test_a_bad_id_is_refused() -> None:
    with pytest.raises(CoilSpecError, match="an id is lowercase letters"):
        coil_from_toml("MagVenture C-B60", raw("magventure_c_b60"), _docs())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.update(schema_version=2), "schema_version must be 1"),
        (lambda d: d.update(schema_version=1.0), "schema_version must be 1"),
        (lambda d: d.update({"Bad Id": d["mv2011"]}), "a document id is"),
        (lambda d: d["mv2011"].update(accessed="2026/12/02"), "accessed must be YYYY-MM-DD"),
        (lambda d: d["mv2011"].update(sha256="ABC"), "sha256 must be 64 lowercase hex digits"),
    ],
)
def test_the_documents_file_refuses(change: Any, message: str) -> None:
    data = copy.deepcopy(raw_documents())
    change(data)
    with pytest.raises(CoilSpecError, match=f"_documents.toml: .*{message}"):
        documents_from_toml(data)


def test_a_broken_file_and_a_shared_name_are_refused(tmp_path: Path) -> None:
    for p in FOLDER.glob("*.toml"):
        (tmp_path / p.name).write_bytes(p.read_bytes())
    (tmp_path / "broken.toml").write_text("name = ", encoding="utf-8")
    with pytest.raises(CoilSpecError, match="broken.toml: not valid TOML"):
        load_coils(tmp_path)
    (tmp_path / "broken.toml").unlink()
    text = (tmp_path / "magventure_c_b60.toml").read_text("utf-8")
    (tmp_path / "copy_of_c_b60.toml").write_text(text, encoding="utf-8")
    with pytest.raises(CoilSpecError, match="both answer to"):
        load_coils(tmp_path)


def test_a_ring_wider_than_its_casing_is_refused() -> None:
    data = copy.deepcopy(raw("magventure_c_100"))
    for v in data["values"]:
        if v["key"] == "casing.diameter" and v["source"] == "mv2011":
            v["value"] = 100.0
    with pytest.raises(CoilSpecError, match="wider than its casing"):
        coil_from_toml("magventure_c_100", data, _docs())


def test_an_uncited_document_is_refused(tmp_path: Path) -> None:
    for p in FOLDER.glob("*.toml"):
        (tmp_path / p.name).write_bytes(p.read_bytes())
    with (tmp_path / "_documents.toml").open("a", encoding="utf-8") as f:
        f.write(
            '\n[unused]\nclass = "manufacturer"\ntitle = "x"\nurl = "x"\naccessed = "2026-12-02"\n'
        )
    with pytest.raises(CoilSpecError, match="unused"):
        load_coils(tmp_path)


# --- the drawing -------------------------------------------------------------------------------


def _closed_and_outward(vertices: np.ndarray, faces: np.ndarray) -> float:
    """The signed volume; asserts every edge is used once in each direction."""
    edges: Counter[tuple[int, int]] = Counter()
    for a, b, c in faces:
        for e in ((a, b), (b, c), (c, a)):
            edges[(int(e[0]), int(e[1]))] += 1
    assert all(n == 1 for n in edges.values())
    assert all(edges[(b, a)] == 1 for a, b in edges)
    v = vertices[faces]
    return float(np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2])).sum() / 6.0)


def _polygon_area(r: float, n: int = DEFAULT_RESOLUTION) -> float:
    return 0.5 * n * r * r * math.sin(2.0 * math.pi / n)


def _untilt(points: np.ndarray, offset: float, tilt: float) -> np.ndarray:
    """``points`` of a wing back in its own frame (origin at its centre on the surface)."""
    a = math.radians(tilt) * (1.0 if offset >= 0 else -1.0)
    c, s = math.cos(a), math.sin(a)
    x, z = points[:, 0], points[:, 2]
    px, pz = c * x + s * z, -s * x + c * z
    return np.column_stack([px - offset, points[:, 1], pz])


@pytest.mark.parametrize("coil_id", DRAWN)
def test_the_drawing_is_what_the_file_states(coil_id: str) -> None:
    e = expected(coil_id)
    parts = coil_mesh(get_coil(coil_id))
    windings = [p for p in parts if p.kind == "winding"]
    casings = [p for p in parts if p.kind == "casing"]
    has_ring = e["outer"] is not None
    assert len(windings) == (len(e["offsets"]) if has_ring else 0)
    for part in parts:
        volume = _closed_and_outward(part.vertices, part.faces)
        assert volume > 0
    for part, offset in zip(windings, e["offsets"], strict=True):
        h, depth = e["height"], e["depth"]
        area = _polygon_area(e["outer"] / 2) - _polygon_area(e["inner"] / 2)
        assert _closed_and_outward(part.vertices, part.faces) == pytest.approx(area * h, rel=1e-9)
        local = _untilt(part.vertices, offset, e["tilt"])
        radii = np.hypot(local[:, 0], local[:, 1])
        assert sorted(set(np.round(radii, 9))) == pytest.approx([e["inner"] / 2, e["outer"] / 2])
        assert local[:, 2].min() == pytest.approx(-depth - h / 2)
        assert local[:, 2].max() == pytest.approx(-depth + h / 2)
        assert part.outer_count == 0  # inside the casing
    t = e["thickness"]
    if e["casing"][0] == "box":
        (box,) = casings
        _, length, width = e["casing"]
        assert _closed_and_outward(box.vertices, box.faces) == pytest.approx(length * width * t)
        assert box.vertices.min(axis=0) == pytest.approx([-length / 2, -width / 2, -t])
        assert box.vertices.max(axis=0) == pytest.approx([length / 2, width / 2, 0.0])
    else:
        diameter = e["casing"][1]
        assert len(casings) == len(e["offsets"])
        for disc, offset in zip(casings, e["offsets"], strict=True):
            volume = _closed_and_outward(disc.vertices, disc.faces)
            assert volume == pytest.approx(_polygon_area(diameter / 2) * t, rel=1e-9)
            local = _untilt(disc.vertices, offset, e["tilt"])
            assert local.min(axis=0) == pytest.approx([-diameter / 2, -diameter / 2, -t], abs=1e-9)
            assert local.max(axis=0)[[0, 2]] == pytest.approx([diameter / 2, 0.0], abs=1e-9)
    if len(windings) == 2:  # the wings mirror each other in x = 0
        a, b = windings
        mirrored = a.vertices * np.array([-1.0, 1.0, 1.0])
        assert sorted(map(tuple, np.round(mirrored, 9))) == sorted(
            map(tuple, np.round(b.vertices, 9))
        )


def test_the_bent_coil_is_tilted_by_its_stated_angle() -> None:
    coil = get_coil("magventure_cool_d_b80")
    parts = coil_mesh(coil)
    for part in (p for p in parts if p.kind == "casing"):
        offset = 55.0 if part.vertices[:, 0].mean() > 0 else -55.0
        top = part.vertices[np.isclose(_untilt(part.vertices, offset, 30.0)[:, 2], 0.0)]
        centred = top - top.mean(axis=0)
        normal = np.linalg.svd(centred)[2][-1]
        normal *= np.sign(normal[2])
        # each head-side face is turned 30 degrees from +z; between them 120 degrees
        assert math.degrees(math.acos(normal[2])) == pytest.approx(30.0, abs=1e-9)
        assert np.sign(normal[0]) == -np.sign(part.vertices[:, 0].mean())
    # the head-side faces meet at x = 0, z = 0 and their outer ends lie towards the head
    both = np.concatenate([p.vertices for p in parts if p.kind == "casing"])
    assert both[:, 2].max() == pytest.approx(110.0 * math.sin(math.radians(30.0)), abs=1e-9)


def test_a_coil_without_a_drawing_says_why() -> None:
    coil = get_coil("magventure_mc_b70")
    assert coil.geometry is None and coil.no_geometry and "overlap" in coil.no_geometry
    with pytest.raises(ValueError, match="no geometry"):
        coil_mesh(coil)


def test_drawn_values_name_a_decision() -> None:
    decisions = (ROOT / "docs" / "DECISIONS.md").read_text("utf-8")
    for coil in all_coils():
        for key, convention in coil.drawn.items():
            (number,) = re.findall(r"DECISIONS\.md, (D\d+)", convention)
            assert f"**{number}." in decisions, (coil.id, key)


# --- the data sheet ----------------------------------------------------------------------------


def _svg(coil_id: str) -> ET.Element:
    return ET.fromstring(drawing_svg(get_coil(coil_id)))


def _all(root: ET.Element) -> list[ET.Element]:
    return list(root.iter())


@pytest.mark.parametrize("coil_id", IDS)
def test_every_sheet_says_it_is_a_schematic(coil_id: str) -> None:
    root = _svg(coil_id)
    texts = {"".join(e.itertext()) for e in _all(root) if e.tag.endswith("text")}
    assert SCHEMATIC_NOTE in texts
    assert root.get("data-coil") == coil_id
    if get_coil(coil_id).geometry is None:
        assert any(e.get("data-no-geometry") for e in _all(root))


@pytest.mark.parametrize("coil_id", DRAWN)
def test_the_sheets_labels_map_back_to_the_file(coil_id: str) -> None:
    coil = get_coil(coil_id)
    e = expected(coil_id)
    root = _svg(coil_id)
    elements = _all(root)
    top = next(x for x in elements if x.get("data-view") == "top")
    ox, oy = (float(v) for v in top.get("data-origin-top", "").split())
    k = float(top.get("data-scale", ""))
    circles = [x for x in elements if x.tag.endswith("circle") and x.get("data-part") == "winding"]
    for c in circles:
        wing = int(c.get("data-wing", ""))
        x = (float(c.get("cx", "")) - ox) / k
        y = (oy - float(c.get("cy", ""))) / k
        assert (x, y) == pytest.approx((e["offsets"][wing - 1], 0.0), abs=1e-3)
        d = e["outer"] if c.get("data-d") == "outer" else e["inner"]
        assert 2 * float(c.get("r", "")) / k == pytest.approx(d, abs=1e-3)
    assert len(circles) == (2 * len(e["offsets"]) if e["outer"] is not None else 0)
    values: dict[str, str] = {}
    for el in elements:
        key = el.get("data-key")
        if el.tag.endswith("text") and key and el.get("class") == "f v":
            values[key] = "".join(el.itertext())
    for key, shown in values.items():
        drawn = key in coil.drawn
        number = float(shown.lstrip("ø").rstrip("*"))
        assert shown.endswith("*") == drawn, key
        if drawn:
            assert number == pytest.approx(coil.drawn_values[key])
        else:
            assert number == pytest.approx(stated(raw(coil_id), key) or 0.0), key
    for key in coil.drawn:
        assert any(x.get("data-convention") == key for x in elements)


def test_the_sheet_lists_every_statement() -> None:
    for coil_id in ("magventure_mc_b70", "magventure_c_b60", "brainsway_h1"):
        coil = get_coil(coil_id)
        rows = [x for x in _all(_svg(coil_id)) if x.get("data-statement")]
        assert [r.get("data-statement") for r in rows] == [
            s.key for key in coil.keys for s in coil.values(key)
        ]
        assert sum(r.get("data-drawing") == "1" for r in rows) == sum(
            map(coil.used, coil.statements)
        )


# --- tables and the build ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("coils") / "build"
    build(
        folder,
        families=["coils"],
        formats=["ply", "stl", "glb", "obj", "vtp", "gifti", "svg", "tables", "schema"],
    )
    return folder


def test_the_build_writes_the_coil_family(out: Path) -> None:
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    (family,) = manifest["families"]
    assert family["name"] == "coils" and family["root"] == "coils/"
    assert family["data_digest"] == neurodevices.data_digest("coils")
    assert family["count"] == len(IDS)
    assert [n["id"] for n in family["no_geometry"]] == [i for i in IDS if i not in DRAWN]
    for entry in manifest["formats"]:
        if entry["status"] == "written":
            assert entry["families"]["coils"]["missing"] == []
    svg = sorted(p.stem for p in (out / "coils" / "export" / "svg").glob("*.svg"))
    assert svg == IDS
    for fmt in ("ply", "stl", "glb", "vtp"):
        assert sorted(p.stem for p in (out / "coils" / "export" / fmt).iterdir()) == DRAWN
    assert not (out / "coils" / "export" / "step").exists()


def test_coils_json_matches_its_schema_and_the_files(out: Path) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    doc = json.loads((out / "coils" / "coils.json").read_text("utf-8"))
    schema = json.loads((SCHEMAS / "coils.schema.json").read_text("utf-8"))
    jsonschema.Draft202012Validator(schema).validate(doc)
    assert [c["id"] for c in doc["coils"]] == IDS
    assert set(doc["documents"]) == set(documents())
    for entry in doc["coils"]:
        data = raw(entry["id"])
        assert [(v["key"], v["value"], v["source"]) for v in entry["values"]] == [
            (v["key"], v["value"], v["source"]) for v in data.get("values", [])
        ]
        assert (entry["drawing"]["geometry"] is None) == ("none" in data["drawing"])
    assert doc["frame"]["origin_status"] == "convention"


def test_the_long_table_has_one_row_per_statement(out: Path) -> None:
    text = (out / "coils" / "tables" / "coil_values.csv").read_text("utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert list(rows[0]) == [name for name, _ in VALUE_COLUMNS]
    expected_rows = [
        (c, v["key"], v["class"], v["source"], v["quote"])
        for c in IDS
        for v in raw(c).get("values", [])
    ]
    assert [
        (r["coil_id"], r["key"], r["source_class"], r["source"], r["quote"]) for r in rows
    ] == expected_rows
    assert all(r["source_class"] in SOURCE_CLASSES for r in rows)
    coils = list(
        csv.DictReader(
            io.StringIO((out / "coils" / "tables" / "coils.csv").read_text(encoding="utf-8"))
        )
    )
    assert [r["id"] for r in coils] == IDS and list(coils[0]) == [n for n, _ in COIL_COLUMNS]
    assert {r["id"] for r in coils if r["drawn"] == "true"} == set(DRAWN)


def test_the_json_tables_keep_lists_and_the_csv_joins_them(out: Path) -> None:
    tables = out / "coils" / "tables"
    rows = json.loads((tables / "coils.json").read_text("utf-8"))["rows"]
    joined = list(csv.DictReader(io.StringIO((tables / "coils.csv").read_text("utf-8"))))
    for row, line in zip(rows, joined, strict=True):
        coil = get_coil(row["id"])
        for key in ("models", "catalogue_numbers", "stimulators", "source_classes"):
            assert row[key] == list(getattr(coil, key)), (coil.id, key)
            assert line[key] == " | ".join(getattr(coil, key)), (coil.id, key)
        assert isinstance(row["conventions"], list)


def _check_parts(coil_id: str, read: list[ReadPart]) -> None:
    mine = coil_mesh(get_coil(coil_id))
    assert len(read) == len(mine)
    for got, part in zip(read, mine, strict=True):
        assert got.vertices[got.faces].reshape(-1, 3) == pytest.approx(
            part.vertices[part.faces].reshape(-1, 3), abs=F32
        )


@pytest.mark.parametrize("coil_id", DRAWN)
def test_ply_stl_glb_read_back(out: Path, coil_id: str) -> None:
    folder = out / "coils" / "export"
    comments, vertices, faces, part = read_ply((folder / "ply" / f"{coil_id}.ply").read_bytes())
    mine = coil_mesh(get_coil(coil_id))
    read = []
    first = 0
    for n, p in enumerate(mine):
        rows = faces[part == n]
        read.append(ReadPart(str(n), vertices, rows))
        first += len(p.vertices)
    _check_parts(coil_id, read)
    _, _, corners = read_stl((folder / "stl" / f"{coil_id}.stl").read_bytes())
    expected_corners = np.concatenate([p.vertices[p.faces] for p in mine])
    assert corners == pytest.approx(expected_corners, abs=F32)
    document, blob = read_glb((folder / "glb" / f"{coil_id}.glb").read_bytes())
    parts = glb_parts(document, blob)
    names = [p.name for p in parts]
    windings = [n for n in names if n.startswith("winding")]
    assert windings == [f"winding {i}" for i in range(1, len(windings) + 1)]
    assert names[len(windings) :] in (["casing"], ["casing 1", "casing 2"])
    _check_parts(coil_id, parts)
    materials = {m["name"] for m in document["materials"]}
    assert materials == {p.kind for p in mine}


@pytest.mark.parametrize(
    "coil_id", ["magventure_c_b60", "magventure_cool_d_b80", "magventure_mri_b91"]
)
def test_obj_vtp_gifti_read_back(out: Path, coil_id: str) -> None:
    meshio = importorskip("meshio", "readers")
    vtk = importorskip("vtk", "readers")
    nib = importorskip("nibabel", "readers")
    from vtk.util.numpy_support import vtk_to_numpy

    mine = coil_mesh(get_coil(coil_id))
    offsets = np.cumsum([0] + [len(p.vertices) for p in mine])
    folder = out / "coils" / "export"
    mesh = meshio.read(folder / "obj" / f"{coil_id}.obj")
    read = [
        ReadPart(str(n), mesh.points[offsets[n] : offsets[n + 1]], block.data - offsets[n])
        for n, block in enumerate(mesh.cells)
    ]
    _check_parts(coil_id, read)
    materials = read_mtl((folder / "obj" / f"{coil_id}.mtl").read_bytes())
    assert set(materials) == {p.kind for p in mine} <= set(COIL_MATERIALS)

    reader = vtk.vtkXMLPolyDataReader()
    reader.SetFileName(str(folder / "vtp" / f"{coil_id}.vtp"))
    reader.Update()
    poly = reader.GetOutput()
    points = vtk_to_numpy(poly.GetPoints().GetData()).astype(np.float64)
    cells = vtk_to_numpy(poly.GetPolys().GetConnectivityArray()).reshape(-1, 3)
    part = vtk_to_numpy(poly.GetCellData().GetArray("part"))
    kind = vtk_to_numpy(poly.GetCellData().GetArray("kind"))
    read = [
        ReadPart(str(n), points[offsets[n] : offsets[n + 1]], cells[part == n] - offsets[n])
        for n in range(len(mine))
    ]
    _check_parts(coil_id, read)
    for n, p in enumerate(mine):
        assert (kind[part == n] == ("winding", "casing").index(p.kind)).all()

    surface = nib.load(folder / "gifti" / f"{coil_id}.surf.gii")
    pts, tris = surface.agg_data(("pointset", "triangle"))
    assert len(pts) == offsets[-1] and len(tris) == sum(len(p.faces) for p in mine)


def test_the_lead_and_array_files_do_not_depend_on_the_coils(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    few = tuple(leads()[:3])
    monkeypatch.setattr("neurodevices.build.families.leads", lambda: few)
    options: dict[str, Any] = {
        "resolution": 8,
        "export_resolution": 8,
        "formats": ["ply", "svg", "tables"],
    }
    build(tmp_path / "two", families=["leads", "grids"], **options)
    build(tmp_path / "three", **options)
    two = {
        p.relative_to(tmp_path / "two").as_posix(): p.read_bytes()
        for p in (tmp_path / "two").rglob("*")
        if p.is_file()
    }
    three = {
        p.relative_to(tmp_path / "three").as_posix(): p.read_bytes()
        for p in (tmp_path / "three").rglob("*")
        if p.is_file()
    }
    assert set(three) - set(two) == {p for p in three if p.startswith("coils/")}
    for path, data in two.items():
        if path != "manifest.json":
            assert three[path] == data, path


def test_each_family_has_its_own_digest() -> None:
    digests = {neurodevices.data_digest(family) for family in ("leads", "grids", "coils")}
    assert len(digests) == 3
    assert neurodevices.GEOMETRY_VERSIONS["coils"] == 1


def test_every_field_model_pointer_has_its_sha256() -> None:
    pointers = [(c.id, m) for c in all_coils() for m in c.field_models]
    assert pointers
    assert [(cid, m.path) for cid, m in pointers if m.sha256 is None] == []


def test_no_third_party_field_model_is_in_the_repository() -> None:
    found = [
        p.relative_to(ROOT).as_posix()
        for top in ("src", "tests", "tools")
        for p in (ROOT / top).rglob("*")
        if p.is_file() and re.search(r"\.(ccd|tcd|nii|nii\.gz)$", p.name.lower())
    ]
    assert found == []


def test_importing_the_coil_loader_does_not_import_numpy() -> None:
    code = (
        "import sys, neurodevices, neurodevices.coils as c; c.all_coils(); c.find_coil('x'); "
        "neurodevices.data_digest('coils'); print('numpy' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"


def test_every_coils_open_question_names_known_coils() -> None:
    text = (ROOT / "docs" / "OPEN-QUESTIONS.md").read_text("utf-8")
    lines = re.findall(r"^Coils:(.*)$", text, re.M)
    assert lines
    for line in lines:
        for coil_id in re.findall(r"`([^`]+)`", line):
            assert coil_id in IDS, coil_id
