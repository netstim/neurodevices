"""The cortical array files' schema, their loader and the per-family data digest."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import neurodevices
from _grids import DATA, FIXTURES, IDS, fixture, load, raw
from _resources import importorskip
from _tree import SRC, this_tree_env
from neurodevices.grids import (
    DRAWABLE,
    ArraySpecError,
    all_arrays,
    arrays_dir,
    find_array,
    get_array,
    grid_cells,
    load_arrays,
    lookup_keys,
)
from neurodevices.grids.spec import KNOWN_KEYS, _table_keys

SCHEMAS = SRC / "neurodevices" / "schema"

# --- the files and the frame ------------------------------------------------------------------

#: Each fixture's contact centres, written out by hand from its file's layout (not computed by
#: the loader's code): the frame and the numbering checked through another path.
EXPECTED_COORDS: dict[str, list[tuple[float, float, float]]] = {
    "synthetic_strip_1x6": [(10.0 * k, 0.0, 0.0) for k in range(6)],
    # 4 rows of 5, numbered back and forth, rows following to +y, 10 mm along a row, 8 between.
    "synthetic_grid_4x5": [
        *[(x, 0.0, 0.0) for x in (0.0, 10.0, 20.0, 30.0, 40.0)],
        *[(x, 8.0, 0.0) for x in (40.0, 30.0, 20.0, 10.0, 0.0)],
        *[(x, 16.0, 0.0) for x in (0.0, 10.0, 20.0, 30.0, 40.0)],
        *[(x, 24.0, 0.0) for x in (40.0, 30.0, 20.0, 10.0, 0.0)],
    ],
    # 2 rows of 8 numbered down the columns, the second row at -y, 5 mm both ways.
    "synthetic_grid_2x8_columns": [
        (0.0, 0.0, 0.0),
        (0.0, -5.0, 0.0),
        (5.0, 0.0, 0.0),
        (5.0, -5.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, -5.0, 0.0),
        (15.0, 0.0, 0.0),
        (15.0, -5.0, 0.0),
        (20.0, 0.0, 0.0),
        (20.0, -5.0, 0.0),
        (25.0, 0.0, 0.0),
        (25.0, -5.0, 0.0),
        (30.0, 0.0, 0.0),
        (30.0, -5.0, 0.0),
        (35.0, 0.0, 0.0),
        (35.0, -5.0, 0.0),
    ],  # fmt: skip
    "synthetic_grid_staggered": [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (30.0, 0.0, 0.0),
        (5.0, 8.66, 0.0),
        (15.0, 8.66, 0.0),
        (25.0, 8.66, 0.0),
        (35.0, 8.66, 0.0),
        (0.0, 17.32, 0.0),
        (10.0, 17.32, 0.0),
        (20.0, 17.32, 0.0),
    ],  # fmt: skip
    # Four contacts on the front, four behind them on the back (z = the sheet's 0.9 mm).
    "synthetic_strip_2sided": [
        *[(10.0 * k, 0.0, 0.0) for k in range(4)],
        *[(10.0 * k, 0.0, 0.9) for k in range(4)],
    ],
}


def test_every_fixture_has_its_expected_contacts() -> None:
    assert sorted(EXPECTED_COORDS) == IDS
    for array in FIXTURES:
        assert array.coords_mm == tuple(EXPECTED_COORDS[array.id]), array.id
        assert array.num_contacts == len(EXPECTED_COORDS[array.id])


@pytest.mark.parametrize("array_id", IDS)
def test_contact_1_is_the_origin_and_its_row_runs_to_plus_x(array_id: str) -> None:
    array = fixture(array_id)
    assert array.coords_mm[0] == (0.0, 0.0, 0.0)
    row = [c for c in array.coords_mm[1:] if c[1] == 0.0 and c[2] == 0.0]
    nearest = min(row, key=lambda c: abs(c[0]))
    assert nearest[0] > 0.0


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        ("rows", [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]),
        ("rows-serpentine", [(0, 0), (0, 1), (0, 2), (1, 2), (1, 1), (1, 0)]),
        ("columns", [(0, 0), (1, 0), (0, 1), (1, 1), (0, 2), (1, 2)]),
        ("columns-serpentine", [(0, 0), (1, 0), (1, 1), (0, 1), (0, 2), (1, 2)]),
    ],
)
def test_the_numbering_orders(order: Any, expected: list[tuple[int, int]]) -> None:
    """2 rows of 3, as SCHEMA.md's table draws them."""
    assert list(grid_cells(2, 3, order)) == expected


def test_next_row_puts_the_rows_on_either_side() -> None:
    data = raw("synthetic_grid_4x5")
    plus = load(data)
    data["layout"]["next_row"] = "-y"
    data["sheet"]["centre"]["drawn"] = [20.0, -12.0]
    minus = load(data)
    assert [(x, -y, z) for x, y, z in plus.coords_mm] == list(minus.coords_mm)


def test_the_derived_values() -> None:
    strip = fixture("synthetic_strip_1x6")
    assert strip.exposed_area_mm2 == math.pi * 2.3**2 / 4.0
    assert strip.contact.disc_diameter == 4.0
    assert strip.contact.depth == 0.2
    grid = fixture("synthetic_grid_4x5")
    assert grid.exposed_area_mm2 == 7.1  # stated, not computed
    assert grid.contact.disc_diameter == 3.0 and grid.contact.cover is None
    assert grid.outline.bounds == (-6.0, 46.0, -5.0, 29.0)
    assert strip.outline.bounds == (-5.0, 58.0, -4.0, 4.0)
    assert strip.outline.corner_radii == (4.0, 2.0, 2.0, 4.0)
    assert strip.outline.area_mm2 == pytest.approx(63.0 * 8.0 - (1 - math.pi / 4) * 40.0)
    two = fixture("synthetic_strip_2sided")
    assert two.layout.back == (5, 6, 7, 8)
    assert [two.faces_back(k) for k in (1, 4, 5, 8)] == [False, False, True, True]


def test_drawn_values_their_conventions_and_bounds() -> None:
    strip = fixture("synthetic_strip_1x6")
    assert set(strip.drawn) == {
        "contact.cover",
        "contact.thickness",
        "sheet.corner_radius",
        "tails.at",
    }
    assert strip.drawn["contact.thickness"] == "fixture: a thin disc"
    assert strip.sources_of("contact.thickness") == ()  # drawn: a convention, no source
    assert strip.sources_of("contact.exposed_diameter") == (
        "Synthetic test fixture, not a product",
    )
    assert strip.sources_of("sheet.material") == ("Synthetic test fixture, not a product",)
    grid = fixture("synthetic_grid_4x5")
    assert grid.bounds == {"sheet.thickness": (None, 0.8)}
    assert grid.sheet.thickness == 0.8
    assert grid.sources_of("sheet.thickness") == ("Synthetic test fixture, not a product",)
    assert fixture("synthetic_grid_2x8_columns").drawn == {}


def test_tails() -> None:
    (tail,) = fixture("synthetic_strip_1x6").tails
    assert (tail.edge, tail.at, tail.diameter, tail.length, tail.contacts) == (
        "+x",
        (58.0, 0.0),
        1.5,
        375.0,
        None,
    )
    tails = fixture("synthetic_grid_4x5").tails
    assert [t.contacts for t in tails] == [tuple(range(1, 11)), tuple(range(11, 21))]


def test_a_single_tail_lists_every_contact() -> None:
    single = [a for a in all_arrays() if len(a.tails) == 1]
    assert len(single) >= 20
    for array in single:
        assert array.tails[0].contacts == tuple(range(1, len(array.coords_mm) + 1)), array.id


# --- refusals ---------------------------------------------------------------------------------


def _set(data: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    """``data`` with the dotted ``path`` set to ``value`` (``...`` deletes it)."""
    *tables, key = path.split(".")
    target = data
    for table in tables:
        target = target[table]
    if value is ...:
        del target[key]
    else:
        target[key] = value
    return data


#: (fixture, changes, the message's key part).
REFUSED: list[tuple[str, dict[str, Any], str]] = [
    ("synthetic_strip_1x6", {"colour": "red"}, r"unknown key\(s\) \['colour'\]"),
    ("synthetic_strip_1x6", {"sources": ...}, r"missing key\(s\) \['sources'\]"),
    ("synthetic_strip_1x6", {"schema_version": 2}, "schema_version must be 1"),
    ("synthetic_strip_1x6", {"schema_version": 1.0}, "schema_version must be 1"),
    ("synthetic_strip_1x6", {"family": "lead"}, "family must be 'grid'"),
    ("synthetic_strip_1x6", {"kind": "grid"}, "kind is 'strip' exactly when layout.rows is 1"),
    ("synthetic_strip_1x6", {"name": " "}, "name must be a non-empty string"),
    ("synthetic_strip_1x6", {"models": []}, "models must be a non-empty list"),
    ("synthetic_strip_1x6", {"layout.columns": 6}, r"layout: unknown key\(s\) \['columns'\]"),
    ("synthetic_strip_1x6", {"layout.rows": 0}, "layout.rows must be at least 1"),
    ("synthetic_strip_1x6", {"layout.cols": "6"}, "layout.cols must be an integer"),
    ("synthetic_strip_1x6", {"layout.pitch": -10.0}, "layout.pitch must be positive"),
    ("synthetic_strip_1x6", {"layout.pitch": math.inf}, "layout.pitch must be finite"),
    (
        "synthetic_strip_1x6",
        {"layout.pitch": {"drawn": 10.0, "convention": "a guess"}},
        "layout.pitch cannot be drawn",
    ),
    ("synthetic_strip_1x6", {"layout.order": "spiral"}, "layout.order must be one of"),
    ("synthetic_strip_1x6", {"layout.order": ...}, "layout.order is required"),
    ("synthetic_strip_1x6", {"layout.next_row": "+y"}, "layout.next_row is set on a grid only"),
    ("synthetic_strip_1x6", {"layout.row_pitch": 10.0}, "layout.row_pitch is set on a grid only"),
    ("synthetic_strip_1x6", {"layout.back": [2]}, "layout.back needs layout.positions"),
    (
        "synthetic_grid_4x5",
        {
            "layout.cols": 1,
            "layout.order": "columns",
            "sheet.size": [6.0, 34.0],
            "sheet.centre": {"drawn": [0.0, 12.0], "convention": "x"},
            "tails": [{"edge": "-y"}],
        },
        "one column is a strip",
    ),
    ("synthetic_grid_4x5", {"layout.row_pitch": ...}, "layout.row_pitch is required on a grid"),
    ("synthetic_grid_4x5", {"layout.next_row": ...}, "layout.next_row is required on a grid"),
    ("synthetic_grid_4x5", {"layout.next_row": "up"}, "layout.next_row must be one of"),
    ("synthetic_grid_staggered", {"layout.order": "rows"}, "layout.order is set on a regular"),
    (
        "synthetic_grid_staggered",
        {"layout.positions": [[1.0, 0.0], [10.0, 0.0]]},
        "contact 1 is at the origin",
    ),
    (
        "synthetic_grid_staggered",
        {"layout.positions": [[0.0, 0.0], [10.0, 0.0], [10.0, 0.0]]},
        "contacts 2 and 3 are both at",
    ),
    ("synthetic_grid_staggered", {"layout.cols": 3}, "11 contacts on one face of 3 x 3"),
    ("synthetic_strip_2sided", {"layout.back": [1, 5]}, "contact 1 is on the front"),
    ("synthetic_strip_2sided", {"layout.back": [5, 9]}, "there is no contact 9"),
    ("synthetic_strip_2sided", {"layout.back": [5, 5]}, "names a contact twice"),
    ("synthetic_strip_2sided", {"layout.back": [6, 7, 8]}, "5 contacts on one face of 1 x 4"),
    ("synthetic_strip_1x6", {"contact.diameter": 2.0}, "contact.diameter 2.0 is smaller than"),
    ("synthetic_strip_1x6", {"contact.cover": ...}, "contact.cover"),
    ("synthetic_grid_4x5", {"contact.cover": 0.1}, "contact.cover"),
    ("synthetic_grid_4x5", {"contact.exposed_area": 9.0}, "differ by more than 10%"),
    ("synthetic_strip_1x6", {"contact.material": 1}, "contact.material must be a non-empty"),
    (
        "synthetic_strip_1x6",
        {"contact.thickness": {"drawn": 0.1}},
        "a drawn value is { drawn = ..., convention",
    ),
    (
        "synthetic_strip_1x6",
        {"contact.thickness": {"drawn": 0.1, "convention": "x", "source": "y"}},
        r"a drawn value has no key\(s\) \['source'\]",
    ),
    (
        "synthetic_grid_4x5",
        {"sheet.thickness": {"drawn": 0.9, "convention": "x", "at_most": 0.8}},
        "drawn 0.9 lies outside its stated bounds",
    ),
    (
        "synthetic_strip_1x6",
        {"contact.material": {"drawn": "gold", "convention": "x"}},
        "contact.material cannot be drawn",
    ),
    ("synthetic_strip_1x6", {"sheet.size": [70.0, 8.0]}, "exactly one of margin, size and outline"),
    ("synthetic_grid_4x5", {"sheet.centre": ...}, "sheet.centre is set exactly when sheet.size"),
    ("synthetic_strip_1x6", {"sheet.corner_radius": ...}, "sheet.corner_radius is required"),
    ("synthetic_strip_1x6", {"sheet.corner_radius": [5.0, 0.0, 0.0, 4.0]}, "two corners overlap"),
    ("synthetic_strip_1x6", {"sheet.corner_radius": -1.0}, "must not be negative"),
    ("synthetic_strip_1x6", {"sheet.margin": [5.0, 8.0, 4.0]}, "sheet.margin must be a list of 4"),
    (
        "synthetic_grid_staggered",
        {"sheet.outline": [[-6.0, -6.0], [-6.0, 24.0], [40.0, 24.0], [40.0, -6.0]]},
        "sheet.outline must be convex and counterclockwise",
    ),
    (
        "synthetic_grid_staggered",
        {"sheet.outline": [[-6.0, -6.0], [40.0, -6.0], [10.0, 5.0], [40.0, 24.0], [-6.0, 24.0]]},
        "sheet.outline must be convex",
    ),
    ("synthetic_strip_1x6", {"sheet.margin": [1.5, 8.0, 4.0, 4.0]}, "contact 1's disc at"),
    ("synthetic_strip_1x6", {"layout.pitch": 4.0}, "the discs of contacts 1 and 2 touch"),
    ("synthetic_strip_1x6", {"contact.thickness": 0.6}, "must leave sheet.thickness"),
    ("synthetic_strip_2sided", {"contact.thickness": 0.4}, "from both faces"),
    ("synthetic_strip_1x6", {"sources.layout": ...}, "layout.cols is stated without a source"),
    (
        "synthetic_strip_1x6",
        {"sources.contact.thickness": ["x"]},
        "a drawn value has a convention, not a source",
    ),
    ("synthetic_strip_1x6", {"sources.colour": ["x"]}, "names 'colour', which is not a stated"),
    (
        "synthetic_strip_1x6",
        {"sources.layout": ["https://example.com/catalogue.pdf"]},
        "web.archive.org",
    ),
    ("synthetic_strip_1x6", {"sources.layout": ["gudid:123"]}, "not a gudid identifier"),
    ("synthetic_strip_1x6", {"sources.layout": []}, "sources.layout must be a non-empty list"),
    (
        "synthetic_grid_4x5",
        {"sources.sheet": ..., "sources.sheet.size": ["x"], "sources.sheet.corner_radius": ["x"]},
        "a drawn value's bounds are stated without a source: add sheet.thickness",
    ),
    ("synthetic_strip_1x6", {"tails": []}, "tails must be a non-empty list"),
    ("synthetic_strip_1x6", {"tails": [{"edge": "left"}]}, r"tails\[1\].edge must be one of"),
    ("synthetic_strip_1x6", {"tails": [{"exit": "+x"}]}, r"tails\[1\]: unknown key"),
    ("synthetic_strip_1x6", {"tails": [{"edge": "+x", "length": 0}]}, "length must be positive"),
    (
        "synthetic_grid_4x5",
        {"tails": [{"edge": "-y", "contacts": [1, 2]}, {"edge": "-y", "contacts": [2]}]},
        "contact 2 is on tail 1 too",
    ),
    ("synthetic_grid_4x5", {"tails": [{"edge": "-y", "contacts": [21]}]}, "no contact 21"),
]


@pytest.mark.parametrize(
    ("array_id", "changes", "match"), REFUSED, ids=[f"{c}" for _, c, _ in REFUSED]
)
def test_an_invalid_file_is_refused_naming_the_file_and_the_key(
    array_id: str, changes: dict[str, Any], match: str
) -> None:
    data = raw(array_id)
    for path, value in changes.items():
        if path.startswith("sources."):
            if value is ...:
                del data["sources"][path.removeprefix("sources.")]
            else:
                data["sources"][path.removeprefix("sources.")] = value
        else:
            _set(data, path, value)
    with pytest.raises(ArraySpecError, match=match) as exc:
        load(data)
    assert str(exc.value).startswith("synthetic_test.toml: ")


def test_a_bad_id_and_bad_toml_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ArraySpecError, match="an id is lowercase letters"):
        load(raw("synthetic_strip_1x6"), "Synthetic Strip")
    (tmp_path / "broken.toml").write_text("name = ", encoding="utf-8")
    with pytest.raises(ArraySpecError, match="broken.toml: not valid TOML"):
        load_arrays(tmp_path)


def test_two_arrays_answering_to_one_name_are_refused(tmp_path: Path) -> None:
    for name in ("synthetic_strip_1x6", "synthetic_grid_4x5"):
        shutil.copy(DATA / f"{name}.toml", tmp_path)
    text = (tmp_path / "synthetic_grid_4x5.toml").read_text("utf-8")
    (tmp_path / "synthetic_grid_4x5.toml").write_text(
        text.replace("SYN-G20", "syn s6"), encoding="utf-8"
    )
    with pytest.raises(ArraySpecError, match="both answer to 'syn_s6'"):
        load_arrays(tmp_path)


# --- finding an array -------------------------------------------------------------------------


def test_an_array_is_found_by_name_id_and_model_number() -> None:
    strip = fixture("synthetic_strip_1x6")
    assert lookup_keys(strip) == ["synthetic_strip_1x6", "syn_s6"]
    for name in ("Synthetic Strip 1x6", "synthetic_strip_1x6", "SYN-S6", " syn s6 "):
        assert find_array(name, FIXTURES) is strip
    assert find_array("Synthetic Strip 1x8", FIXTURES) is None
    assert get_array("synthetic_grid_4x5", FIXTURES).name == "Synthetic Grid 4x5"
    with pytest.raises(KeyError, match="no array with id 'nothing'"):
        get_array("nothing", FIXTURES)


def test_the_packaged_family_loads() -> None:
    """Every packaged array file is valid (``test_grid_data.py`` checks them one by one); the
    folder holds the schema."""
    assert arrays_dir().joinpath("SCHEMA.md").is_file()
    packaged = all_arrays()
    assert packaged and all(array.id for array in packaged)
    for array in packaged:
        assert find_array(array.name) is array
    assert find_array("synthetic_strip_1x6") is None  # fixtures are not packaged


# --- the data digest --------------------------------------------------------------------------


def test_the_families_and_their_geometry_versions() -> None:
    assert neurodevices.data_digest() == neurodevices.data_digest("leads")
    assert neurodevices.GEOMETRY_VERSIONS["leads"] == neurodevices.GEOMETRY_VERSION == 1
    assert neurodevices.FAMILIES == ("leads", "grids", "coils")


def _data_copy(tmp_path: Path) -> Path:
    package = Path(neurodevices.__file__).parent
    for name in neurodevices.DATA_FOLDERS:
        shutil.copytree(package / name, tmp_path / name)
    return tmp_path


def test_each_family_digest_covers_its_own_files_and_the_shared_ones(tmp_path: Path) -> None:
    root = _data_copy(tmp_path)
    leads = neurodevices.digest_folders(root)
    grids = neurodevices.digest_folders(root, family="grids")
    assert leads == neurodevices.data_digest()
    assert grids == neurodevices.data_digest("grids") != leads
    assert neurodevices.digest_folders(root, 2, family="grids") != grids

    def both() -> tuple[str, str]:
        return neurodevices.digest_folders(root), neurodevices.digest_folders(root, family="grids")

    new = root / "devices" / "grids" / "synthetic_strip_1x6.toml"
    shutil.copy(DATA / new.name, new)
    assert both()[0] == leads and both()[1] != grids
    new.unlink()
    (root / "consumers" / "grids").mkdir()
    (root / "consumers" / "grids" / "tool.toml").write_bytes(b"")
    assert both()[0] == leads and both()[1] != grids
    shutil.rmtree(root / "consumers" / "grids")
    lead = root / "devices" / "leads" / "medtronic_3389.toml"
    lead.write_bytes(lead.read_bytes() + b"\n")
    assert both()[0] != leads and both()[1] == grids
    lead.write_bytes(lead.read_bytes()[:-1])
    vendors = root / "devices" / "vendors.toml"
    vendors.write_bytes(vendors.read_bytes() + b"\n")
    assert both()[0] != leads and both()[1] != grids
    vendors.write_bytes(vendors.read_bytes()[:-1])
    assert both() == (leads, grids)
    # A folder of no family is an error, not a file of some family's digest.
    (root / "devices" / "other").mkdir()
    (root / "devices" / "other" / "x.toml").write_bytes(b"")
    for family in neurodevices.FAMILIES:
        with pytest.raises(ValueError, match="devices/other is no device family"):
            neurodevices.digest_folders(root, family=family)


def test_an_unknown_family_has_no_digest() -> None:
    with pytest.raises(ValueError, match="unknown device family 'stimulators'"):
        neurodevices.data_digest("stimulators")


def test_importing_the_array_loader_does_not_import_numpy() -> None:
    code = (
        "import sys, neurodevices, neurodevices.grids as g; g.all_arrays(); "
        "g.find_array('x'); neurodevices.data_digest('grids'); "
        "sys.exit('numpy' in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True, env=this_tree_env())


# --- SCHEMA.md and the JSON schema ------------------------------------------------------------


def _schema() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((SCHEMAS / "grid.schema.json").read_text("utf-8"))
    return data


def _md_rows(section: str) -> dict[str, str]:
    """The rows of the first table under ``## <section>`` of SCHEMA.md, by their backticked
    key."""
    text = arrays_dir().joinpath("SCHEMA.md").read_text("utf-8")
    body = text.split(f"\n## {section}\n", 1)[1].split("\n## ", 1)[0]
    table = body[body.index("\n| Key") :].split("\n\n", 1)[0]
    rows = {}
    for line in table.splitlines():
        if line.startswith("| `"):
            (key,) = re.findall(r"`([a-z_0-9]+)`", line.split("|")[1])
            rows[key] = line
    return rows


def test_the_schema_schema_md_and_the_loader_name_the_same_keys() -> None:
    schema = _schema()
    assert set(schema["properties"]) == set(_md_rows("Fields")) == set(KNOWN_KEYS)
    for table, section in (
        ("layout", "Layout"),
        ("contact", "Contact"),
        ("sheet", "Sheet"),
        ("tails", "Tails"),
    ):
        node = schema["properties"][table]
        props = node["items"]["properties"] if table == "tails" else node["properties"]
        assert set(props) == set(_md_rows(section)) == _table_keys(table), table


def test_schema_md_marks_exactly_the_drawable_keys() -> None:
    marked = {
        f"{table.lower()}.{key}"
        for table in ("Layout", "Contact", "Sheet", "Tails")
        for key, row in _md_rows(table).items()
        if "May be drawn" in row
    }
    assert marked == DRAWABLE


@pytest.mark.parametrize("array_id", IDS)
def test_every_fixture_follows_the_json_schema(array_id: str) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    schema = _schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(raw(array_id))


@pytest.mark.parametrize(
    ("array_id", "changes"),
    [
        ("synthetic_strip_1x6", {"colour": "red"}),
        ("synthetic_strip_1x6", {"family": "lead"}),
        ("synthetic_strip_1x6", {"layout.rows": 0}),
        ("synthetic_strip_1x6", {"layout.pitch": {"drawn": 10.0}}),
        ("synthetic_strip_1x6", {"contact.thickness": {"drawn": 0.1, "source": "x"}}),
        ("synthetic_strip_1x6", {"sheet.size": [70.0, 8.0]}),
        ("synthetic_grid_4x5", {"sheet.centre": ...}),
        ("synthetic_strip_1x6", {"tails": [{"edge": "left"}]}),
        ("synthetic_strip_1x6", {"sources": {"layout": ["https://example.com/x.pdf"]}}),
        ("synthetic_strip_1x6", {"sources": {"colour": ["x"]}}),
    ],
)
def test_the_json_schema_refuses_what_the_loader_refuses(
    array_id: str, changes: dict[str, Any]
) -> None:
    jsonschema = importorskip("jsonschema", "readers")
    data = raw(array_id)
    for path, value in changes.items():
        _set(data, path, value)
    with pytest.raises(ArraySpecError):
        load(data)
    assert list(jsonschema.Draft202012Validator(_schema()).iter_errors(data))
