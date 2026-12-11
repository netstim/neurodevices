"""The tool tables in ``consumers/leads/``."""

from __future__ import annotations

import json
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any

import pytest

from neurodevices.leads import LeadSpecError, consumers, find_lead, get_lead, leads
from neurodevices.leads.consumers import (
    TABLE_VERSIONS,
    LeadDBS3Correction,
    LeadDBS3Model,
    leaddbs3,
    leaddbs4,
    ossdbs_names,
    ossdbs_overrides,
    parse_leaddbs3,
    parse_leaddbs4,
    parse_ossdbs,
    parse_ossdbs_overrides,
)


def _raw(name: str) -> dict[str, Any]:
    path = resources.files("neurodevices").joinpath("consumers", "leads", name)
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_the_packaged_tables_load() -> None:
    assert len(ossdbs_names()) == 58
    assert len(leaddbs4().diode_solver) == 7
    assert len(leaddbs3().models) == len(leads())
    assert sum(not m.in_3_2_1 for m in leaddbs3().models.values()) == 29


@pytest.mark.parametrize("name", ["ossdbs.toml", "leaddbs4.toml", "leaddbs3.toml"])
def test_every_consumer_table_names_an_existing_lead(name: str) -> None:
    ids = {lead.id for lead in leads()}
    tables = {k for k, v in _raw(name).items() if isinstance(v, dict)}
    assert tables <= ids


def test_the_consumer_dirs_hold_only_the_three_tables() -> None:
    folder = resources.files("neurodevices").joinpath("consumers")
    assert {p.name for p in folder.iterdir()} == {"leads"}
    tables = {p.name for p in folder.joinpath("leads").iterdir()}
    assert tables == {"ossdbs.toml", "leaddbs4.toml", "leaddbs3.toml"}


@pytest.mark.parametrize("name", ["ossdbs.toml", "leaddbs4.toml", "leaddbs3.toml"])
def test_every_table_states_its_own_version(name: str) -> None:
    assert _raw(name)["table_version"] == TABLE_VERSIONS[name] == 1
    assert "schema_version" not in _raw(name)


def test_a_lead_without_a_table_gets_the_defaults() -> None:
    raw = _raw("leaddbs3.toml")
    assert "neuropace_dl_330_35" not in raw
    model = leaddbs3().models["neuropace_dl_330_35"]
    assert model == LeadDBS3Model(matfname="neuropace_dl_330_35", in_3_2_1=False)
    # Every table says something a default does not.
    assert all(t for k, t in raw.items() if isinstance(t, dict))
    # Only SmartFlow's 3.2.1 file stem differs from its id: an id has no "-".
    assert {k for k, t in raw.items() if isinstance(t, dict) and "matfname" in t} == {
        "smartflow_ngs_nc_06"
    }
    four = _raw("leaddbs4.toml")
    shortened = parse_leaddbs4({**four, "model_order": four["model_order"][2:]}, leads())
    order = list(leaddbs4().model_order)
    assert list(shortened.model_order) == [*order[2:], *sorted(order[:2])]
    assert "medtronic_3389" not in leaddbs4().diode_solver
    assert "aleva_directstim_directed" not in ossdbs_names()


def test_directional_leads_and_their_solvers() -> None:
    solvers = leaddbs4().diode_solver
    assert solvers["medtronic_b33005"] == "medtronic"
    assert solvers["boston_vercise_directed"] == "auto"
    # Lead-DBS has no DiODe solver for Aleva's lead.
    assert get_lead("aleva_directstim_directed").directional
    assert "aleva_directstim_directed" not in solvers


def test_the_3_2_1_names_are_the_device_names_but_for_ad_tech() -> None:
    """3.2.1 spells the vendor "AdTech"; the files write "Ad-Tech"."""
    renamed = {k: m.name_3_2_1 for k, m in leaddbs3().models.items() if m.name_3_2_1 is not None}
    assert renamed == {
        lead_id: get_lead(lead_id).name.replace("Ad-Tech ", "AdTech ", 1)
        for lead_id, m in leaddbs3().models.items()
        if lead_id.startswith("adtech_") and m.in_3_2_1
    }
    assert len(renamed) == 16
    for lead_id, name in renamed.items():
        assert find_lead(name) is get_lead(lead_id)
    assert {k: m.matfname for k, m in leaddbs3().models.items() if m.matfname != k} == {
        "smartflow_ngs_nc_06": "smartflow_ngs-nc-06"
    }


#: Every lead name Lead-DBS 3.0.1 to 3.3 defines, with its file stem; frozen (its README says
#: where the list comes from and which names it leaves out).
LEADDBS3_NAMES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "leaddbs3_lead_names.json").read_text("utf-8")
)


def test_the_3_x_name_list_is_complete() -> None:
    assert len(LEADDBS3_NAMES["names"]) == 73
    assert set(LEADDBS3_NAMES["left_out"]) == {
        "SEEG",
        "Aleva directSTIM 11500",
        "St. Jude ActiveTip",
    }
    assert not set(LEADDBS3_NAMES["names"]) & set(LEADDBS3_NAMES["left_out"])


@pytest.mark.parametrize("name", LEADDBS3_NAMES["names"])
def test_every_lead_dbs_3_x_name_finds_its_lead(name: str) -> None:
    """A dataset Lead-DBS 3.0.1 to 3.3 saved holds one of these names; it finds the lead 3.x
    drew, which 3.2.1 has under that name and file stem."""
    lead = find_lead(name)
    assert lead is not None, name
    model = leaddbs3().models[lead.id]
    assert model.matfname == LEADDBS3_NAMES["names"][name]
    assert model.in_3_2_1
    assert (model.name_3_2_1 or lead.name) == name


# --- validation ------------------------------------------------------------------------------


def test_an_unknown_lead_id_is_refused() -> None:
    with pytest.raises(LeadSpecError, match=r"ossdbs.toml: \[no_such_lead\] names no lead"):
        parse_ossdbs({"table_version": 1, "no_such_lead": {"ossdbs_name": "X"}}, leads())


@pytest.mark.parametrize(
    ("table", "match"),
    [
        ({"ossdbs_name": ""}, "must be a non-empty string"),
        ({"ossdbs_name": "X", "extra": 1}, r"unknown key\(s\) \['extra'\]"),
        ({}, r"missing key\(s\) \['ossdbs_name'\]"),
    ],
)
def test_a_malformed_ossdbs_table_is_refused(table: dict[str, Any], match: str) -> None:
    with pytest.raises(LeadSpecError, match=match):
        parse_ossdbs({"table_version": 1, "medtronic_3389": table}, leads())


#: The OSS-DBS parameters sent from the device file, with the device file's value.
OSSDBS_OVERRIDES = {
    "pins_l303": ("contact_spacing", 4.0),
    "medtronic_b33005": ("tip_length", 1.0),
    "medtronic_b33015": ("tip_length", 1.0),
    "abbott_directed_05": ("lead_diameter", 1.27),
    "abbott_directed_15": ("lead_diameter", 1.27),
    **{
        f"adtech_bf{n}r_sp{s}x": ("tip_length", 1.0)
        for n in ("08", "10", "12")
        for s in ("05", "21")
    },
}


def test_the_ossdbs_overrides_are_the_decided_ones() -> None:
    got = ossdbs_overrides()
    assert {k: list(v) for k, v in got.items()} == {
        k: [p] for k, (p, _) in OSSDBS_OVERRIDES.items()
    }
    for lead_id, (parameter, value) in OSSDBS_OVERRIDES.items():
        assert lead_id in ossdbs_names()
        assert getattr(get_lead(lead_id), parameter) == value
        override = got[lead_id][parameter]
        assert override.parameter == parameter and override.reason and override.source


_OVERRIDE = {"reason": "why", "source": "doi:10.5334/tohm.551"}


@pytest.mark.parametrize(
    ("lead_id", "overrides", "match"),
    [
        ("medtronic_3389", {}, "must be a non-empty table"),
        ("medtronic_3389", {"total_length": _OVERRIDE}, "not one of"),
        ("medtronic_3389", {"tip_length": {"reason": "why"}}, r"must be \{ reason"),
        ("medtronic_3389", {"tip_length": {**_OVERRIDE, "value": 1.0}}, r"must be \{ reason"),
        ("medtronic_3389", {"tip_length": {**_OVERRIDE, "reason": ""}}, "non-empty string"),
        ("medtronic_3389", {"tip_length": {**_OVERRIDE, "source": "doi:x"}}, "not a doi"),
        (
            "medtronic_3389",
            {"tip_length": {**_OVERRIDE, "source": "https://a.b"}},
            "web.archive.org",
        ),
        ("dixi_d08_15cm", {"contact_spacing": _OVERRIDE}, "gaps differ"),
    ],
)
def test_a_malformed_ossdbs_override_is_refused(
    lead_id: str, overrides: dict[str, Any], match: str
) -> None:
    table = {"ossdbs_name": "X", "overrides": overrides}
    with pytest.raises(LeadSpecError, match=match):
        parse_ossdbs_overrides({"table_version": 1, lead_id: table}, leads())
    with pytest.raises(LeadSpecError, match=match):
        parse_ossdbs({"table_version": 1, lead_id: table}, leads())


def test_a_table_needs_its_table_version() -> None:
    with pytest.raises(LeadSpecError, match="table_version must be 1"):
        parse_ossdbs({}, leads())
    with pytest.raises(LeadSpecError, match="table_version must be 1"):
        parse_ossdbs({"schema_version": 1}, leads())
    with pytest.raises(LeadSpecError, match="table_version must be 1, not 1.0"):
        parse_ossdbs({"table_version": 1.0}, leads())


def test_a_broken_tool_table_names_its_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "consumers" / "leads").mkdir(parents=True)
    (tmp_path / "consumers" / "leads" / "ossdbs.toml").write_text("x = ", encoding="utf-8")
    monkeypatch.setattr("importlib.resources.files", lambda _: tmp_path)
    with pytest.raises(LeadSpecError, match="^consumers/leads/ossdbs.toml: not valid TOML"):
        consumers._read("ossdbs.toml")


def _leaddbs4(**change: Any) -> dict[str, Any]:
    return {**_raw("leaddbs4.toml"), **change}


def test_model_order_lists_each_lead_at_most_once() -> None:
    order = list(leaddbs4().model_order)
    for broken in ([*order, order[0]], [*order[:-1], "no_such_lead"], "medtronic_3389", [3]):
        with pytest.raises(LeadSpecError, match="model_order must list lead ids, each at most"):
            parse_leaddbs4(_leaddbs4(model_order=broken), leads())


@pytest.mark.parametrize(
    ("lead_id", "solver", "match"),
    [
        ("medtronic_b33005", "manual", "diode_solver must be one of"),
        ("medtronic_3389", "auto", "not directional"),
    ],
)
def test_a_wrong_diode_solver_is_refused(lead_id: str, solver: str, match: str) -> None:
    with pytest.raises(LeadSpecError, match=match):
        parse_leaddbs4(_leaddbs4(**{lead_id: {"diode_solver": solver}}), leads())


def _leaddbs3(lead_id: str, **table: Any) -> dict[str, Any]:
    raw = _raw("leaddbs3.toml")
    return {**raw, lead_id: {**raw[lead_id], **table}}


def _correction(lead_id: str, **change: Any) -> dict[str, Any]:
    return {**_raw("leaddbs3.toml")[lead_id]["correction"], **change}


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (_leaddbs3("medtronic_3389", in_3_2_1="true"), "in_3_2_1 must be true or false"),
        (_leaddbs3("medtronic_3389", name_3_2_1="Medtronic 3389"), "only where it differs"),
        (_leaddbs3("medtronic_3389", leaddbs3=False), r"unknown key\(s\) \['leaddbs3'\]"),
        (_leaddbs3("medtronic_3389", matfname="medtronic_3389"), "differs from the id"),
        (_leaddbs3("medtronic_3389", matfname="medtronic_3387"), "share the matfname"),
        (_leaddbs3("medtronic_3389", in_3_2_1=False), "is the default; leave it out"),
        ({**_raw("leaddbs3.toml"), "neuropace_dl_330_35": {}}, "is empty; leave it out"),
        (
            {**_raw("leaddbs3.toml"), "neuropace_dl_330_35": {"matfname": "medtronic_3389"}},
            "share the matfname",
        ),
        (
            {k: v for k, v in _raw("leaddbs3.toml").items() if k != "boston_vercise_directed"},
            "directional, levelled or corrected lead needs in_3_2_1 = true",
        ),
        (
            _leaddbs3("medtronic_b33005", correction=_correction("medtronic_b33005", roll_deg=0.0)),
            "roll_deg = 0.0 is the default",
        ),
        (
            _leaddbs3(
                "medtronic_b33005", correction=_correction("medtronic_b33005", contact_from=[])
            ),
            "contact_from = \\[\\] is the default",
        ),
        (
            _leaddbs3(
                "medtronic_b33005",
                correction=_correction("medtronic_b33005", v3_lead_diameter=float("inf")),
            ),
            "must be finite",
        ),
        (
            _leaddbs3(
                "medtronic_b33005", correction=_correction("medtronic_b33005", lead_diameter=1.3)
            ),
            "the device file holds the corrected lead",
        ),
        (
            _leaddbs3(
                "boston_vercise_cartesia_x",
                correction=_correction("boston_vercise_cartesia_x", roll_deg=120.0),
            ),
            "either turns the segments or renumbers them",
        ),
        (
            _leaddbs3(
                "boston_vercise_cartesia_x",
                correction=_correction("boston_vercise_cartesia_x", contact_from=[1, 1, 2]),
            ),
            "is not a renumbering",
        ),
        (
            _leaddbs3(
                "aleva_directstim_directed",
                correction=_correction("aleva_directstim_directed", v3_tip_diameter=1.4),
            ),
            r"v3_tip_diameter 1.4 must be positive and differ from the device file's tip \(1.4\)",
        ),
        (
            _leaddbs3(
                "aleva_directstim_directed",
                correction=_correction("aleva_directstim_directed", v3_tip_diameter=0.0),
            ),
            "v3_tip_diameter 0.0 must be positive",
        ),
        (
            _leaddbs3(
                "aleva_directstim_directed",
                correction=_correction("aleva_directstim_directed", v3_tip_diameter="0.5"),
            ),
            r"^leaddbs3.toml: \[aleva_directstim_directed.correction\] v3_tip_diameter must be a "
            "number",
        ),
        (
            _leaddbs3("numed_minilead", correction=_correction("numed_minilead", scale=2.0)),
            r"unknown key\(s\) \['scale'\]",
        ),
        ({**_raw("leaddbs3.toml"), "vendor_renames": [["St. Jude", "Abbott"]]}, "unknown top-l"),
    ],
)
def test_a_malformed_leaddbs3_table_is_refused(data: dict[str, Any], match: str) -> None:
    with pytest.raises(LeadSpecError, match=match):
        parse_leaddbs3(data, leads())


def test_the_corrections() -> None:
    corrections = {
        lead_id: m.correction
        for lead_id, m in leaddbs3().models.items()
        if m.correction is not None
    }
    assert sorted(corrections) == [
        "aleva_directstim_directed",
        "boston_vercise_cartesia_hx",
        "boston_vercise_cartesia_x",
        "medtronic_b33005",
        "medtronic_b33015",
        "numed_minilead",
    ]
    aleva = corrections["aleva_directstim_directed"]
    assert aleva == LeadDBS3Correction(
        v3_lead_diameter=1.35,
        lead_diameter=1.4,
        roll_deg=120.0,
        v3_tip_diameter=0.5,
        reason=aleva.reason,
    )
    assert corrections["numed_minilead"].v3_mesh_diameter == 0.625
    assert corrections["medtronic_b33005"].shift_mm == 0.1
    assert corrections["boston_vercise_cartesia_hx"].contact_from[:3] == (3, 1, 2)
    # Only a turn or a renumbering puts 3.2.1's contacts elsewhere against the markers.
    assert sorted(k for k, c in corrections.items() if c.contacts_moved) == [
        "aleva_directstim_directed",
        "boston_vercise_cartesia_hx",
        "boston_vercise_cartesia_x",
    ]
