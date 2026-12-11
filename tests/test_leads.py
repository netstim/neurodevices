"""The lead files, their loader and the geometry helpers."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import neurodevices
from _tree import SRC, this_tree_env
from neurodevices import _names
from neurodevices.leads import (
    SOURCE_PATTERNS,
    Lead,
    LeadSpecError,
    build_name_index,
    contact_spans,
    derive_template_geometry,
    design_lead,
    find_lead,
    get_lead,
    lead_from_toml,
    leads,
    leads_dir,
    levels_of,
    load_leads,
    lookup_keys,
    parse_vendor_renames,
    rename_vendors,
    section_diameters,
    source_kind,
    vendor_renames,
)
from neurodevices.leads.spec import KNOWN_KEYS

#: A complete, valid lead file, for the tests that break one thing in it.
MINIMAL: dict[str, Any] = {
    "schema_version": 1,
    "family": "lead",
    "name": "Synthetic Lead",
    "vendor": "Nobody",
    "group": "Synthetic",
    "num_contacts": 4,
    "contact_spacing": 0.5,
    "contact_length": 1.5,
    "lead_diameter": 1.27,
    "tip_length": 1.5,
    "directional": False,
    "tip_is_contact": False,
    "coords_mm": [[0.0, 0.0, 2.25], [0.0, 0.0, 4.25], [0.0, 0.0, 6.25], [0.0, 0.0, 8.25]],
    "head_position": [0.0, 0.0, 2.25],
    "tail_position": [0.0, 0.0, 8.25],
    "x_position": [0.635, 0.0, 2.25],
    "y_position": [0.0, 0.635, 2.25],
}


def synthetic(**change: Any) -> Lead:
    return lead_from_toml("synthetic_lead", {**MINIMAL, **change})


def _raw(lead_id: str) -> dict[str, Any]:
    return tomllib.loads(leads_dir().joinpath(f"{lead_id}.toml").read_text(encoding="utf-8"))


# --- the packaged files ----------------------------------------------------------------------


def test_every_lead_file_loads_and_validates() -> None:
    files = [p.name for p in leads_dir().iterdir() if p.name.endswith(".toml")]
    assert len(files) == len(leads()) == 102
    assert [lead.id for lead in leads()] == sorted(f.removesuffix(".toml") for f in files)


def test_only_lead_files_and_the_schema_sit_in_the_folder() -> None:
    other = {p.name for p in leads_dir().iterdir() if not p.name.endswith(".toml")}
    assert other == {"SCHEMA.md"}


@pytest.mark.parametrize("lead", leads(), ids=lambda lead: lead.id)
def test_no_file_has_an_unknown_key(lead: Lead) -> None:
    raw = _raw(lead.id)
    assert set(raw) <= KNOWN_KEYS
    assert raw["schema_version"] == 1 and raw["family"] == "lead"


def test_ids_and_names_are_unique() -> None:
    ids = [lead.id for lead in leads()]
    assert len(set(ids)) == len(ids)
    assert not [i for i in ids if "-" in i]  # SCHEMA.md: joined by single "_"
    names = [lead.name for lead in leads()]
    assert len(set(names)) == len(names)
    build_name_index(leads())  # raises on a key two leads share


def test_lookup_by_id_and_name() -> None:
    lead = get_lead("medtronic_3389")
    for name in ["Medtronic 3389", "medtronic_3389", "MEDTRONIC 3389", "  medtronic 3389  "]:
        assert find_lead(name) is lead
    assert find_lead("smartflow ngs nc 06") is get_lead("smartflow_ngs_nc_06")
    assert find_lead("no such lead") is None
    with pytest.raises(KeyError, match="no lead with id"):
        get_lead("Medtronic 3389")


def test_an_old_vendor_name_finds_the_lead() -> None:
    abbott = get_lead("abbott_directed_05")
    assert vendor_renames() == (("St. Jude", "Abbott"),)
    assert find_lead("St. Jude Directed 6172 (short)") is abbott
    assert find_lead("st_jude_directed_6172_short") is abbott
    assert rename_vendors("St. Jude Directed 6172 (short)") == abbott.name
    assert rename_vendors("Medtronic 3389") == "Medtronic 3389"
    assert lookup_keys(abbott) == [
        "abbott_directed_6172_short",
        "abbott_directed_05",
        "st_jude_directed_6172_short",
    ]
    assert lookup_keys(abbott, []) == ["abbott_directed_6172_short", "abbott_directed_05"]
    assert lookup_keys(get_lead("medtronic_3389")) == ["medtronic_3389"]
    for lead in leads():
        for key in lookup_keys(lead):
            assert find_lead(key) is lead


@pytest.mark.parametrize(
    ("data", "match"),
    [
        ({"renames": [["St. Jude", "Abbott"]]}, "schema_version must be 1"),
        ({"schema_version": 1.0, "renames": []}, "schema_version must be 1"),
        ({"schema_version": 1, "renames": [["St. Jude"]]}, "renames must be"),
        ({"schema_version": 1, "renames": [["Abbott", "Abbott"]]}, "renames must be"),
        ({"schema_version": 1, "renames": [["", "Abbott"]]}, "renames must be"),
        ({"schema_version": 1, "renames": [], "aliases": []}, "unknown key"),
    ],
)
def test_a_malformed_vendors_file_is_refused(data: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=f"devices/vendors.toml: {match}"):
        parse_vendor_renames(data)


def test_a_broken_vendors_file_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "devices").mkdir()
    (tmp_path / "devices" / "vendors.toml").write_text("renames = ", encoding="utf-8")
    monkeypatch.setattr("importlib.resources.files", lambda _: tmp_path)
    with pytest.raises(ValueError, match="^devices/vendors.toml: not valid TOML"):
        _names.vendor_renames.__wrapped__()


def test_an_old_vendor_name_that_is_another_leads_name_is_refused() -> None:
    abbott = synthetic(name="Abbott Synthetic")
    other = lead_from_toml("st_jude_synthetic", {**MINIMAL, "name": "Other"})
    with pytest.raises(LeadSpecError, match="both answer to 'st_jude_synthetic'"):
        build_name_index([abbott, other], [("St. Jude", "Abbott")])


def test_medtronic_3389() -> None:
    lead = get_lead("medtronic_3389")
    assert lead.name == "Medtronic 3389"
    assert (lead.num_contacts, lead.contact_spacing, lead.contact_length) == (4, 0.5, 1.5)
    assert (lead.lead_diameter, lead.tip_length) == (1.27, 1.5)
    assert lead.template.coords_mm[0] == (0.0, 0.0, 2.25)


def test_the_corrected_leads_hold_the_corrected_values() -> None:
    """The device file is the corrected lead; what 3.2.1 has is in consumers/leads/leaddbs3.toml."""
    assert get_lead("aleva_directstim_directed").lead_diameter == 1.4
    assert get_lead("numed_minilead").lead_diameter == 0.625
    for lead_id, marker in (("medtronic_b33005", 14.5), ("medtronic_b33015", 17.5)):
        lead = get_lead(lead_id)
        assert (lead.lead_diameter, lead.tip_length, lead.marker_position) == (1.36, 1.0, marker)
    for lead_id in ("boston_vercise_cartesia_x", "boston_vercise_cartesia_hx"):
        assert get_lead(lead_id).template.coords_mm[1] == (0.0, 0.65, 1.85)  # 1A at the marker


def test_no_lead_is_both_vector_spaced_and_levelled() -> None:
    """``_gap_after`` indexes vector spacing by contact pair, which is unambiguous only when
    every level is one contact."""
    offenders = [
        lead.id for lead in leads() if isinstance(lead.contact_spacing, tuple) and lead.levels
    ]
    assert not offenders


def test_every_lead_but_one_names_its_source() -> None:
    """The Choi variant's numbers are Lead-DBS 3.2.1's, with no published source; its note says
    so."""
    assert [lead.id for lead in leads() if not lead.source] == ["adtech_sd10r_sp05x_choi"]
    assert get_lead("adtech_sd10r_sp05x_choi").note is not None


def test_every_source_item_has_a_known_form() -> None:
    kinds = set()
    for lead in leads():
        for item in lead.source:
            kind, value = source_kind(item)
            kinds.add(kind)
            if kind in SOURCE_PATTERNS:
                assert SOURCE_PATTERNS[kind].fullmatch(value), item
            elif kind == "citation":
                assert ":" not in item.split()[0] and "://" not in item, item
    assert {"gudid", "510k", "pma", "doi", "hal", "url", "citation"} <= kinds


# --- validation ------------------------------------------------------------------------------


def test_a_valid_file_loads() -> None:
    lead = synthetic()
    assert lead.id == "synthetic_lead"
    assert lead.contact_spacing == 0.5 and lead.levels is None and lead.source == ()
    packed = synthetic(
        tip_length=0.0,
        contact_spacing=0.0,
        coords_mm=[[0.0, 0.0, z] for z in (0.75, 2.25, 3.75, 5.25)],
        head_position=[0.0, 0.0, 0.75],
        tail_position=[0.0, 0.0, 5.25],
        x_position=[0.635, 0.0, 0.75],
        y_position=[0.0, 0.635, 0.75],
    )
    assert packed.tip_length == packed.contact_spacing == 0.0


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"tip_iscontact": True}, r"unknown key\(s\) \['tip_iscontact'\]"),
        ({"ossdbs_name": "Medtronic3389Custom"}, r"unknown key\(s\) \['ossdbs_name'\]"),
        ({"schema_version": 2}, "schema_version must be 1"),
        ({"schema_version": True}, "schema_version must be 1"),
        ({"schema_version": 1.0}, "schema_version must be 1"),
        ({"family": "grid"}, "family must be 'lead'"),
        ({"name": ""}, "name must be a non-empty string"),
        ({"vendor": 3}, "vendor must be a non-empty string"),
        ({"num_contacts": 4.0}, "num_contacts must be an integer"),
        ({"num_contacts": True}, "num_contacts must be an integer"),
        ({"num_contacts": 0}, "at least 1"),
        ({"lead_diameter": "1.27"}, "lead_diameter must be a number"),
        ({"lead_diameter": float("nan")}, "lead_diameter must be finite"),
        ({"lead_diameter": 0.0}, "lead_diameter must be positive"),
        ({"lead_diameter": -1.27}, "lead_diameter must be positive"),
        ({"tip_length": -0.1}, "tip_length must not be negative"),
        ({"contact_spacing": -0.5}, "contact_spacing must not be negative"),
        ({"contact_spacing": [0.5, -0.5, 0.5]}, "contact_spacing must not be negative"),
        ({"contact_spacing": [0.5, 0.5]}, "has 2 gaps for 4 contacts"),
        ({"contact_spacing": [0.5] * 4}, "has 4 gaps for 4 contacts"),
        ({"levels": [[1], [2, 3]]}, "each contact 1..4 once"),
        ({"levels": [[1], [2, 2], [3, 4]]}, "each contact 1..4 once"),
        ({"levels": [[1], []]}, "non-empty lists"),
        ({"levels": [[1], [2], [4], [3]], "contact_spacing": [0.5] * 3}, "once, in order"),
        ({"directional": True}, "marker_position is set on a directional lead"),
        ({"marker_position": 10.0}, "marker_position is set on a directional lead"),
        ({"coords_mm": [[0.0, 0.0, 1.0]] * 3}, "coords_mm must be 4 rows"),
        ({"coords_mm": [[0.0, 0.0]] * 4}, r"coords_mm must be \[x, y, z\]"),
        ({"head_position": [0.0, 0.0]}, r"head_position must be \[x, y, z\]"),
        ({"contact_length": -0.5}, "contact_length must not be negative"),
        ({"contact_diameter": 0.0}, "contact_diameter must be positive"),
        ({"tip_diameter": -1.0}, "tip_diameter must be positive"),
        ({"gap_diameter": 0.0}, "gap_diameter must be positive"),
        ({"head_position": [0.1, 0.0, 2.25]}, "head_position must be on the axis"),
        ({"tail_position": [0.0, 0.0, 2.25]}, "tail_position must lie above head_position"),
        ({"x_position": [0.635, 0.0, 3.0]}, "x_position must be at head_position's height"),
        ({"y_position": [0.0, 0.0, 2.25]}, "y_position must lie off the axis"),
        ({"y_position": [1.0, 0.0, 2.25]}, "must not lie in one plane with the axis"),
        (
            {"coords_mm": [[0.0, 0.0, 2.25], [0.0, 0.0, 4.25], [0.0, 0.0, 6.25], [0.0, 0.0, 9.5]]},
            r"coords_mm row 4 lies at z 9.5, outside its contact \(7.5..9.0\)",
        ),
        ({"source": []}, "source must be a non-empty list"),
        ({"source": [""]}, "source must be a non-empty list"),
        ({"source": "gudid:00650551041825"}, "source must be a non-empty list"),
        ({"note": "  "}, "note must be a non-empty string"),
        ({"source": ["udi:00650551041825"]}, "unknown prefix 'udi'"),
        ({"source": ["gudid:0065055104182"]}, "not a gudid identifier"),
        ({"source": ["510k:P100026"]}, "not a 510k identifier"),
        ({"source": ["https://example.com/sheet.pdf"]}, "web.archive.org"),
    ],
)
def test_an_invalid_file_is_refused_with_its_id(change: dict[str, Any], match: str) -> None:
    with pytest.raises(LeadSpecError, match=match) as exc:
        synthetic(**change)
    assert "synthetic_lead" in str(exc.value)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"marker_position": -1.0}, r"marker_position must be in \[0, 70.0\]"),
        ({"marker_position": 80.0}, r"marker_position must be in \[0, 70.0\]"),
        ({"y_position": [0.0, -0.65, 0.75]}, r"y_position must lie on the marker side \(\+y\)"),
    ],
)
def test_a_directional_lead_keeps_its_marker_on_the_shaft_and_y(
    change: dict[str, Any], match: str
) -> None:
    data = _raw("boston_vercise_directed")
    lead_from_toml("boston_vercise_directed", data)
    with pytest.raises(LeadSpecError, match=match):
        lead_from_toml("boston_vercise_directed", {**data, **change})


@pytest.mark.parametrize("key", ["directional", "tip_is_contact"])
@pytest.mark.parametrize("value", ["false", "true", 0, 1])
def test_flags_must_be_booleans(key: str, value: object) -> None:
    """A quoted ``"false"`` would otherwise load as true."""
    with pytest.raises(LeadSpecError, match=f"{key} must be true or false"):
        synthetic(**{key: value})


def test_a_missing_key_is_refused() -> None:
    spec = {k: v for k, v in MINIMAL.items() if k != "y_position"}
    with pytest.raises(LeadSpecError, match=r"missing key\(s\) \['y_position'\]"):
        lead_from_toml("synthetic_lead", spec)


@pytest.mark.parametrize("lead_id", ["Medtronic_3389", "a__b", "a b", "-a", "a_", "a-b"])
def test_a_malformed_id_is_refused(lead_id: str) -> None:
    with pytest.raises(LeadSpecError, match="an id is"):
        lead_from_toml(lead_id, MINIMAL)


def _write(folder: Path, lead_id: str, body: str) -> None:
    (folder / f"{lead_id}.toml").write_text(body, encoding="utf-8")


def _toml(spec: dict[str, Any]) -> str:
    def literal(v: Any) -> str:
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, str):
            return f'"{v}"'
        if isinstance(v, list):
            return "[" + ", ".join(literal(x) for x in v) + "]"
        return repr(v)

    return "".join(f"{k} = {literal(v)}\n" for k, v in spec.items())


def test_load_leads_refuses_two_leads_with_one_name(tmp_path: Path) -> None:
    _write(tmp_path, "lead_a", _toml(MINIMAL))
    _write(tmp_path, "lead_b", _toml(MINIMAL))
    with pytest.raises(LeadSpecError, match="'lead_a' and 'lead_b' both answer to"):
        load_leads(tmp_path)


def test_load_leads_refuses_a_name_that_is_another_leads_id(tmp_path: Path) -> None:
    _write(tmp_path, "lead_a", _toml(MINIMAL))
    _write(tmp_path, "synthetic_lead", _toml({**MINIMAL, "name": "Other"}))
    with pytest.raises(LeadSpecError, match="both answer to 'synthetic_lead'"):
        load_leads(tmp_path)


def test_load_leads_passes_over_what_is_not_a_toml_file(tmp_path: Path) -> None:
    _write(tmp_path, "synthetic_lead", _toml(MINIMAL))
    for name in (".DS_Store", "Thumbs.db", "notes.txt", "medtronic_3389.toml.bak"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "other.toml").write_text("name = ", encoding="utf-8")
    assert [lead.id for lead in load_leads(tmp_path)] == ["synthetic_lead"]


def test_load_leads_takes_an_empty_folder(tmp_path: Path) -> None:
    assert load_leads(tmp_path) == ()


def test_load_leads_names_a_broken_file(tmp_path: Path) -> None:
    _write(tmp_path, "broken", "name = ")
    with pytest.raises(LeadSpecError, match="broken.toml: not valid TOML"):
        load_leads(tmp_path)


# --- geometry --------------------------------------------------------------------------------


def test_levels_default_to_one_contact_each() -> None:
    assert levels_of(synthetic()) == [[1], [2], [3], [4]]
    assert levels_of(get_lead("boston_vercise_directed")) == [[1], [2, 3, 4], [5, 6, 7], [8]]


def test_contact_spans_follow_tip_and_vector_spacing() -> None:
    """An inactive tip pushes contact 1 up; a tip contact spans the tip; vector gaps per pair."""
    ring = synthetic(lead_diameter=1.27)
    assert contact_spans(ring) == [(1.5, 3.0), (3.5, 5.0), (5.5, 7.0), (7.5, 9.0)]
    tip = replace(ring, tip_is_contact=True, contact_spacing=(1.0, 2.0, 3.0))
    assert contact_spans(tip) == [(0.0, 1.5), (2.5, 4.0), (6.0, 7.5), (10.5, 12.0)]


def test_contact_spans_take_a_short_spacing_vector_on_a_lead_built_directly() -> None:
    """A lead built without the loader (from a Lead-DBS spec, say) may give one gap per level;
    the last gap is reused, an empty vector gives none."""
    directed = get_lead("boston_vercise_directed")
    per_level = replace(directed, contact_spacing=(0.5, 0.5, 0.5))
    assert contact_spans(per_level) == [(0.0, 1.5), (2.0, 3.5), (4.0, 5.5), (6.0, 7.5)]
    assert contact_spans(replace(directed, contact_spacing=()))[-1] == (4.5, 6.0)


def test_section_diameters_default_to_the_lead_diameter() -> None:
    plain = section_diameters(synthetic())
    assert (plain.tip, plain.contact, plain.gap, plain.body) == (1.27, 1.27, 1.27, 1.27)
    snex = get_lead("microprobes_snex_100")
    stepped = section_diameters(snex)
    assert snex.gap_diameter is not None and stepped.gap == snex.gap_diameter
    assert stepped.body == snex.lead_diameter


#: Leads whose stored marker points differ from :func:`derive_template_geometry`'s, with the
#: points that differ. Their ``coords_mm`` still match.
DERIVED_MARKER_EXCEPTIONS = {
    # 3.2.1's templates put the tail on contact 8, not contact 4 as ea_runtraccore does.
    "sceneray_sr1202": {"tail_position"},
    "sceneray_sr1212": {"tail_position"},
    # x/y sit at the 0.2 mm tip's radius, not the 1.65 mm body's.
    "smartflow_ngs_nc_06": {"x_position", "y_position"},
}

DERIVABLE = [
    lead for lead in leads() if not lead.directional and not lead.levels and lead.num_contacts >= 2
]


def _close(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= 1e-9 for x, y in zip(a, b, strict=True))


@pytest.mark.parametrize("lead", DERIVABLE, ids=lambda lead: lead.id)
def test_derived_template_geometry_reproduces_the_stored_points(lead: Lead) -> None:
    """The layout rule reproduces every stored non-directional lead with >= 2 contacts, to 1e-9.

    Marker points match too, apart from :data:`DERIVED_MARKER_EXCEPTIONS`, and each listed
    exception must still be one.
    """
    derived = derive_template_geometry(lead)
    stored = lead.template
    assert len(derived.coords_mm) == len(stored.coords_mm)
    for got, want in zip(derived.coords_mm, stored.coords_mm, strict=True):
        assert _close(got, want), lead.id
    differing = {
        key
        for key in ("head_position", "tail_position", "x_position", "y_position")
        if not _close(getattr(derived, key), getattr(stored, key))
    }
    assert differing == DERIVED_MARKER_EXCEPTIONS.get(lead.id, set())


def test_derived_marker_exceptions_are_derivable_leads() -> None:
    assert set(DERIVED_MARKER_EXCEPTIONS) <= {lead.id for lead in DERIVABLE}
    assert len(DERIVABLE) == 92  # 102 less 8 directional and 2 single-contact


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"directional": True}, "stored, never derived"),
        ({"levels": ((1,), (2, 3), (4,))}, "stored, never derived"),
        ({"num_contacts": 1, "contact_spacing": 0.0}, "fewer than 2"),
        ({"contact_spacing": (0.5, 0.5)}, "has 2 gaps for 4 contacts"),
    ],
)
def test_derive_template_geometry_refuses_what_it_cannot_derive(
    change: dict[str, Any], match: str
) -> None:
    with pytest.raises(LeadSpecError, match=f"^synthetic_lead: .*{match}"):
        derive_template_geometry(replace(synthetic(), **change))


def test_a_design_lead_is_laid_out_as_a_lead_file() -> None:
    stored = get_lead("medtronic_3389")
    lead = design_lead(
        "medtronic_3389",
        stored.name,
        num_contacts=4,
        contact_spacing=0.5,
        contact_length=1.5,
        lead_diameter=1.27,
        tip_length=1.5,
    )
    assert lead.template == derive_template_geometry(stored)
    assert contact_spans(lead) == contact_spans(stored)
    assert not lead.directional and lead.marker == ()
    vector = design_lead(
        "x",
        "X",
        num_contacts=3,
        contact_spacing=[1, 2],
        contact_length=1.0,
        lead_diameter=1.0,
        tip_length=1.0,
    )
    assert vector.contact_spacing == (1.0, 2.0)
    assert [z for _, _, z in vector.template.coords_mm] == [1.5, 3.5, 6.5]


def test_a_design_lead_refuses_what_cannot_be_derived() -> None:
    with pytest.raises(LeadSpecError, match="fewer than 2"):
        design_lead(
            "x",
            "X",
            num_contacts=1,
            contact_spacing=0.0,
            contact_length=1.0,
            lead_diameter=1.0,
            tip_length=1.0,
        )


# --- packaging -------------------------------------------------------------------------------


def test_importing_the_package_does_not_import_numpy() -> None:
    """In a fresh interpreter on this tree's ``src``: loading every lead and consumer table and
    the data digest imports no numpy."""
    code = (
        "import sys, neurodevices, neurodevices.leads, neurodevices.leads.consumers as c; "
        "neurodevices.leads.leads(); c.leaddbs3(); c.leaddbs4(); c.ossdbs_names(); "
        "neurodevices.data_digest(); print(neurodevices.__file__); "
        "sys.exit('numpy' in sys.modules)"
    )
    run = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        env=this_tree_env(),
    )
    assert Path(run.stdout.strip()) == SRC / "neurodevices" / "__init__.py"


def test_the_wheel_carries_every_data_file(tmp_path: Path) -> None:
    import zipfile

    repo = Path(__file__).resolve().parents[1]
    subprocess.run(
        [sys.executable, "-m", "hatchling", "build", "-t", "wheel", "-d", str(tmp_path)],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (wheel,) = tmp_path.glob("neurodevices-*.whl")
    names = set(zipfile.ZipFile(wheel).namelist())
    leads_in_wheel = {n for n in names if n.startswith("neurodevices/devices/leads/")}
    assert len([n for n in leads_in_wheel if n.endswith(".toml")]) == len(leads())
    assert "neurodevices/devices/leads/SCHEMA.md" in leads_in_wheel
    tables = {f"neurodevices/consumers/leads/{n}.toml" for n in ("ossdbs", "leaddbs4", "leaddbs3")}
    assert tables <= names
    assert "neurodevices/devices/vendors.toml" in names
    assert "neurodevices/leads/placement_cases.json" in names
    assert {
        "neurodevices/schema/lead.schema.json",
        "neurodevices/schema/leads.schema.json",
        "neurodevices/schema/grid.schema.json",
        "neurodevices/devices/grids/SCHEMA.md",
    } <= names
    assert "neurodevices/py.typed" in names
    assert not any(n.startswith(("tests/", "tools/")) for n in names)


# --- data digest -----------------------------------------------------------------------------


def _data_copy(tmp_path: Path) -> Path:
    import shutil

    package = Path(neurodevices.__file__).parent
    for name in neurodevices.DATA_FOLDERS:
        shutil.copytree(package / name, tmp_path / name)
    return tmp_path


def test_the_data_digest_covers_every_data_file_and_the_geometry_version(tmp_path: Path) -> None:
    digest = neurodevices.data_digest()
    assert len(digest) == 64 and int(digest, 16) >= 0
    root = _data_copy(tmp_path)
    assert neurodevices.digest_folders(root) == digest
    assert neurodevices.digest_folders(root, neurodevices.GEOMETRY_VERSION + 1) != digest
    for rel in (
        "devices/leads/medtronic_3389.toml",
        "devices/vendors.toml",
        "consumers/leads/leaddbs3.toml",
    ):
        path = root / rel
        text = path.read_bytes()
        path.write_bytes(text + b"\n")
        assert neurodevices.digest_folders(root) != digest, rel
        path.write_bytes(text.replace(b"\n", b"\r\n"))
        assert neurodevices.digest_folders(root) == digest, rel
        path.write_bytes(text)
    (root / "consumers" / "leads" / "new.toml").write_bytes(b"")
    assert neurodevices.digest_folders(root) != digest


def test_the_data_digest_covers_only_the_toml_files_the_loaders_read(tmp_path: Path) -> None:
    digest = neurodevices.data_digest()
    root = _data_copy(tmp_path)
    schema = root / "devices" / "leads" / "SCHEMA.md"
    schema.write_bytes(schema.read_bytes() + b"\nA typo fixed.\n")
    (root / "devices" / "leads" / "medtronic_3389.toml.orig").write_bytes(b"x")
    (root / "consumers" / "leads" / "notes.txt").write_bytes(b"x")
    (root / "devices" / "leads" / "old").mkdir()
    (root / "devices" / "leads" / "old" / "x.toml").write_bytes(b"x")
    assert neurodevices.digest_folders(root) == digest
    coils = neurodevices.data_digest("coils")
    (root / "devices" / "coils" / "SCHEMA.md").write_bytes(b"")
    assert neurodevices.digest_folders(root, family="coils") == coils
    documents = root / "devices" / "coils" / "_documents.toml"
    documents.write_bytes(documents.read_bytes() + b"\n")
    assert neurodevices.digest_folders(root, family="coils") != coils


def test_the_data_digest_skips_hidden_files_and_bytecode(tmp_path: Path) -> None:
    root = _data_copy(tmp_path)
    (root / "devices" / "leads" / ".DS_Store").write_bytes(b"x")
    (root / "consumers" / "__pycache__").mkdir()
    (root / "consumers" / "__pycache__" / "x.pyc").write_bytes(b"x")
    for family in neurodevices.FAMILIES:
        got = neurodevices.digest_folders(root, family=family)
        assert got == neurodevices.data_digest(family), family


def test_the_data_folders_hold_the_families() -> None:
    """Every family has its device folder, and no folder is a family the digests do not know."""
    package = Path(neurodevices.__file__).parent

    def folders(name: str) -> set[str]:
        return {p.name for p in (package / name).iterdir() if p.is_dir()}

    assert folders("devices") == set(neurodevices.FAMILIES)
    assert folders("consumers") <= set(neurodevices.FAMILIES)
