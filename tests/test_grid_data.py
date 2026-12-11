"""The packaged cortical array files: each loads, follows the JSON schema and meshes into closed
solids; their key numbers are pinned, so an accidental edit fails here."""

from __future__ import annotations

import json
import math
import re
import tomllib
from typing import Any

import numpy as np
import pytest

from _grids import closed_and_outward, ngon_area
from _resources import importorskip
from _tree import REPO, SRC
from neurodevices.grids import CorticalArray, all_arrays, arrays_dir, find_array, get_array
from neurodevices.grids.mesh import DEFAULT_RESOLUTION, array_mesh
from neurodevices.leads import leads

ARRAYS = all_arrays()
IDS = [array.id for array in ARRAYS]

#: Per file: kind, rows x cols, contacts, pitch, row pitch, next_row, exposed and disc diameter,
#: contact metal, sheet thickness, the outline's bounds (x0, x1, y0, y1); "-" for none. Written
#: out from the documents (and DECISIONS.md, D6 to D15, for drawn values), not from the loader.
#: Ad-Tech: MKTG-3006 Rev. M pp. 4 to 7 (FG16B, FG32D, FG64D: no outline dimensioned, the margin
#: drawn by D6). PMT: PN 12876 Rev. 3 and AccessGUDID. DIXI: AccessGUDID
#: 03664539004037, -044, -051, 510(k) K201931, its web page, Cadwell 316008-000. NeuroPace:
#: DN 1019727 Rev. 3, SSED P100026.
_TABLE = """
adtech_ts04r_sp10x      strip 1 4  4 10 -  -  2.3  4.0  Pt   0.7  -4.0 34.0  -4.0  4.0
adtech_ts04r_sp15x      strip 1 4  4 15 -  -  2.3  4.0  Pt   0.7  -4.0 49.0  -4.0  4.0
adtech_ts06r_sp10x      strip 1 6  6 10 -  -  2.3  4.0  Pt   0.7  -4.0 54.0  -4.0  4.0
adtech_ts08r_sp10x      strip 1 8  8 10 -  -  2.3  4.0  Pt   0.7  -4.0 74.0  -4.0  4.0
adtech_ts08r_ap10x_0w6  strip 1 8  8 10 -  -  1.8  4.0  Pt   0.7  -3.0 73.0  -3.0  3.0
adtech_ts02r_sp10x      strip 1 2  2 10 -  -  2.3  4.0  Pt   0.7  -4.0 14.0  -4.0  4.0
adtech_ts10r_sp10x      strip 1 10 10 10 - -  2.3  4.0  Pt   0.7  -4.0 94.0  -4.0  4.0
adtech_ts12r_sp10x      strip 1 12 12 10 - -  2.3  4.0  Pt   0.7  -4.0 114.0 -4.0  4.0
adtech_ts04r_ap10x_0w6  strip 1 4  4 10 -  -  1.8  4.0  Pt   0.7  -3.0 33.0  -3.0  3.0
adtech_ts06r_ap10x_0w6  strip 1 6  6 10 -  -  1.8  4.0  Pt   0.7  -3.0 53.0  -3.0  3.0
adtech_fg08a_sp10x      grid  2 4  8 10 10 -y 2.3  4.0  Pt   0.7  -5.0 35.0 -14.0  4.0
adtech_fg16a_sp10x      grid  2 8 16 10 10 -y 2.3  4.0  Pt   0.7  -5.0 75.0 -14.0  4.0
adtech_fg20c_sp10x      grid  4 5 20 10 10 -y 2.3  4.0  Pt   0.7  -5.0 45.0 -34.0  4.0
adtech_fg32c_sp10x      grid  4 8 32 10 10 -y 2.3  4.0  Pt   0.7  -5.0 75.0 -34.0  4.0
adtech_fg48g_sp10x      grid  6 8 48 10 10 -y 2.3  4.0  Pt   0.7  -5.0 75.0 -55.0  5.0
adtech_fg64c_sp10x      grid  8 8 64 10 10 -y 2.3  4.0  Pt   0.7  -5.0 75.0 -75.0  5.0
adtech_fg16b_sp10x      grid  2 8 16 10 10 -y 2.3  4.0  Pt   0.7  -4.0 74.0 -14.0  4.0
adtech_fg32d_sp10x      grid  4 8 32 10 10 -y 2.3  4.0  Pt   0.7  -4.0 74.0 -34.0  4.0
adtech_fg64d_sp10x      grid  8 8 64 10 10 -y 2.3  4.0  Pt   0.7  -4.0 74.0 -74.0  4.0
pmt_2110_04_032         strip 1 4  4 10 -  -  3.0  3.0  Pt   0.76 -3.5 33.5  -3.5  3.5
pmt_2110_06_032         strip 1 6  6 10 -  -  3.0  3.0  Pt   0.76 -3.5 53.5  -3.5  3.5
pmt_2110_08_032         strip 1 8  8 10 -  -  3.0  3.0  Pt   0.76 -3.5 73.5  -3.5  3.5
pmt_2110_12_003         strip 1 6 12 10 -  -  3.0  3.0  Pt   1.01 -3.5 53.5  -3.5  3.5
pmt_2110tx_16_076       grid  2 8 16 10 10 -y 3.0  3.0  Pt   0.5  -3.5 73.5 -13.5  3.5
pmt_2110tx_20_063       grid  4 5 20 10 10 -y 3.0  3.0  Pt   0.5  -3.5 43.5 -33.5  3.5
pmt_2110tx_32_074       grid  4 8 32 10 10 -y 3.0  3.0  Pt   0.5  -3.5 73.5 -33.5  3.5
pmt_2110tx_64_051       grid  8 8 64 10 10 -y 3.0  3.0  Pt   0.76 -3.5 73.5 -73.5  3.5
dixi_302652_000         strip 1 4  4 10 -  -  4.0  6.0  SS   0.8  -5.0 35.0  -5.0  5.0
dixi_302653_000         strip 1 6  6 10 -  -  4.0  6.0  SS   0.8  -5.0 55.0  -5.0  5.0
dixi_302654_000         strip 1 8  8 10 -  -  4.0  6.0  SS   0.8  -5.0 75.0  -5.0  5.0
neuropace_cortical_strip_lead strip 1 4 4 10 - - 3.17 3.17 PtIr 0.7 -3.585 33.585 -3.585 3.585
"""
_METALS = {"Pt": "platinum", "PtIr": "platinum/iridium", "SS": "stainless steel"}


def _row(cells: list[str]) -> tuple[Any, ...]:
    kind, rows, cols, n, pitch, row_pitch, next_row, exposed, disc, metal, thick, *box = cells
    return (
        kind,
        int(rows),
        int(cols),
        int(n),
        float(pitch),
        None if row_pitch == "-" else float(row_pitch),
        None if next_row == "-" else next_row,
        float(exposed),
        float(disc),
        _METALS[metal],
        float(thick),
        tuple(float(v) for v in box),
    )


KEY_NUMBERS = {line.split()[0]: _row(line.split()[1:]) for line in _TABLE.strip().splitlines()}

#: The values each file draws rather than states (DECISIONS.md, D6 to D12).
_STRIP = {"contact.thickness", "contact.cover", "sheet.margin", "sheet.corner_radius"}
_ADTECH_GRID = {"contact.thickness", "contact.cover", "sheet.centre", "sheet.corner_radius"}
_PMT = {"contact.exposed_diameter", "contact.thickness", "sheet.margin", "sheet.corner_radius"}
DRAWN: dict[str, set[str]] = {
    **{i: _STRIP for i in IDS if i.startswith("adtech_ts")},
    **{i: _ADTECH_GRID for i in IDS if i.startswith("adtech_fg")},
    **{i: _PMT for i in IDS if i.startswith("pmt_2110_")},
    **{i: _PMT | {"layout.next_row"} for i in IDS if i.startswith("pmt_2110tx")},
    "pmt_2110_12_003": _PMT | {"layout.positions"},
    **{i: _STRIP for i in ("adtech_fg16b_sp10x", "adtech_fg32d_sp10x", "adtech_fg64d_sp10x")},
    **{i: _STRIP | {"sheet.thickness"} for i in IDS if i.startswith("dixi_")},
    "neuropace_cortical_strip_lead": _PMT | {"sheet.thickness"},
}


def _raw(array_id: str) -> dict[str, Any]:
    text = arrays_dir().joinpath(f"{array_id}.toml").read_text("utf-8")
    data: dict[str, Any] = tomllib.loads(text)
    return data


def test_every_researched_model_the_schema_describes_is_packaged() -> None:
    assert sorted(IDS) == sorted(KEY_NUMBERS)


@pytest.mark.parametrize("array_id", IDS)
def test_key_numbers(array_id: str) -> None:
    a = get_array(array_id)
    got = (
        a.kind,
        a.layout.rows,
        a.layout.cols,
        a.num_contacts,
        a.layout.pitch,
        a.layout.row_pitch,
        a.layout.next_row,
        a.contact.exposed_diameter,
        a.contact.disc_diameter,
        a.contact.material,
        a.sheet.thickness,
        a.outline.bounds,
    )
    assert got == KEY_NUMBERS[array_id]
    assert set(a.drawn) == DRAWN[array_id]


@pytest.mark.parametrize("array_id", IDS)
def test_contact_1_and_its_neighbours(array_id: str) -> None:
    """Contact 1 at the origin, contact 2 one pitch along +x; on a grid the first contact of
    row 2 one row pitch along ``next_row``."""
    a = get_array(array_id)
    c = a.coords_mm
    assert c[0] == (0.0, 0.0, 0.0)
    assert c[1] == (a.layout.pitch, 0.0, 0.0)
    if a.kind == "grid":
        assert a.layout.row_pitch is not None
        sign = -1.0 if a.layout.next_row == "-y" else 1.0
        assert c[a.layout.cols] == (0.0, sign * a.layout.row_pitch, 0.0)
        assert c[-1] == (
            (a.layout.cols - 1) * a.layout.pitch,
            sign * (a.layout.rows - 1) * a.layout.row_pitch,
            0.0,
        )


def test_the_two_sided_strip() -> None:
    a = get_array("pmt_2110_12_003")
    assert a.layout.back == (7, 8, 9, 10, 11, 12)
    for n in range(1, 7):
        x, y, _ = a.coords_mm[n - 1]
        assert a.coords_mm[n + 5] == (x, y, a.sheet.thickness)
    assert [t.contacts for t in a.tails] == [(1, 2, 3, 4, 5, 6), (7, 8, 9, 10, 11, 12)]


def test_stated_bounds_and_areas() -> None:
    dixi = get_array("dixi_302654_000")
    assert dixi.bounds == {"sheet.thickness": (None, 0.8)}
    assert dixi.sources_of("sheet.thickness")
    assert dixi.contact.exposed_area == 12.6
    neuropace = get_array("neuropace_cortical_strip_lead")
    assert neuropace.exposed_area_mm2 == 7.9
    assert math.pi * neuropace.contact.exposed_diameter**2 / 4.0 == pytest.approx(7.9, rel=2e-3)


@pytest.mark.parametrize("array_id", IDS)
def test_every_file_follows_the_json_schema(array_id: str) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    schema = json.loads((SRC / "neurodevices" / "schema" / "grid.schema.json").read_text("utf-8"))
    jsonschema.Draft202012Validator(schema).validate(_raw(array_id))


@pytest.mark.parametrize("array_id", IDS)
def test_every_stated_value_has_a_source(array_id: str) -> None:
    a = get_array(array_id)
    data = _raw(array_id)
    for table in ("layout", "contact", "sheet"):
        for key, value in data[table].items():
            dotted = f"{table}.{key}"
            if isinstance(value, dict):
                assert dotted in a.drawn and value["convention"].strip(), dotted
            else:
                assert a.sources_of(dotted), dotted
    for dotted in a.drawn:
        if dotted not in a.bounds:
            assert not a.sources_of(dotted), dotted


def _mesh_checks(array: CorticalArray) -> None:
    parts = array_mesh(array)
    assert [p.name for p in parts] == [
        *(f"contact_{k}" for k in range(1, array.num_contacts + 1)),
        "sheet",
    ]
    exact = math.pi * array.contact.exposed_diameter**2 / 4.0
    for part in parts:
        assert closed_and_outward(part.vertices, part.faces) == [], part.name
    for part, centre in zip(parts[:-1], array.coords_mm, strict=True):
        tri = part.vertices[part.faces[: part.outer_count]]
        back = array.faces_back(part.index)
        assert np.abs(tri[:, :, 2] - centre[2]).max() < 1e-12, part.name
        normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        assert ((normals[:, 2] > 0.0) if back else (normals[:, 2] < 0.0)).all(), part.name
        area = float(np.linalg.norm(normals, axis=1).sum() / 2.0)
        assert area == pytest.approx(
            ngon_area(array.contact.exposed_diameter / 2.0, DEFAULT_RESOLUTION), rel=1e-12
        )
        assert area == pytest.approx(exact, rel=3e-3), part.name
        rim = np.unique(tri.reshape(-1, 3), axis=0)
        assert np.allclose(rim.mean(axis=0), centre, atol=1e-9), part.name


@pytest.mark.parametrize("array_id", IDS)
def test_every_array_meshes_into_closed_solids(array_id: str) -> None:
    _mesh_checks(get_array(array_id))


def test_ids_are_unique_across_families() -> None:
    lead_ids = {lead.id for lead in leads()}
    assert len(set(IDS)) == len(IDS)
    assert not lead_ids & set(IDS)


@pytest.mark.parametrize("array_id", IDS)
def test_found_by_name_id_and_every_model_number(array_id: str) -> None:
    a = get_array(array_id)
    for name in (a.name, a.id, *a.models):
        assert find_array(name) is a, name


def test_open_questions_name_packaged_arrays() -> None:
    """Every ``Arrays:`` line of OPEN-QUESTIONS.md names packaged arrays only."""
    text = (REPO / "docs" / "OPEN-QUESTIONS.md").read_text("utf-8")
    lines = re.findall(r"^Arrays:(.*)$", text, re.MULTILINE)
    named = {i for line in lines for i in re.findall(r"`([^`]+)`", line)}
    assert lines and named
    assert named <= set(IDS), named - set(IDS)
    for pmt in ("pmt_2110tx_16_076", "pmt_2110tx_20_063", "pmt_2110tx_32_074", "pmt_2110tx_64_051"):
        assert pmt in named  # next_row drawn: the drawing's side is an open question
