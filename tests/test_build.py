"""``neurodevices.build``: the output folder, ``leads.json`` and the manifest."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from _resources import reason
from format_readers import read_glb, read_leadmesh, read_ply, read_stl
from neurodevices import __version__, data_digest
from neurodevices.build import (
    EXPORTERS,
    PLACEMENT_CASES,
    Exporter,
    Incomplete,
    MissingExtra,
    NotExported,
    build,
    content_hash,
    exporter_digest,
    files_hash,
    main,
)
from neurodevices.build.formats import BuildItem
from neurodevices.leads import (
    SCHEMA_VERSION,
    LeadSpecError,
    get_lead,
    leads,
    levels_of,
    lookup_keys,
    normalize_name,
    rename_vendors,
)
from neurodevices.leads.cad import SolidNotBuildable
from neurodevices.leads.consumers import leaddbs3
from neurodevices.leads.mesh import marker_arcs

EXPORTERS_BY_NAME = {e.name: e for e in EXPORTERS}
needs_step = pytest.mark.skipif(bool(EXPORTERS_BY_NAME["step"].missing()), reason=reason("cad"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("build")
    build(folder, resolution=16, export_resolution=12)
    return folder


@pytest.fixture(scope="module")
def doc(out: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out / "leads.json").read_text("utf-8"))
    return data


def test_the_folder_holds_every_file(out: Path) -> None:
    ids = sorted(lead.id for lead in leads())
    assert sorted(p.stem for p in (out / "meshes").iterdir()) == ids
    for ext in ("ply", "stl", "glb", "vtp", "svg"):
        assert sorted(p.stem for p in (out / "export" / ext).iterdir()) == ids
    obj = sorted(p.name for p in (out / "export" / "obj").iterdir())
    assert obj == sorted([f"{i}.obj" for i in ids] + [f"{i}.mtl" for i in ids])
    gifti = sorted(p.name for p in (out / "export" / "gifti").iterdir())
    assert gifti == sorted([f"{i}.surf.gii" for i in ids] + [f"{i}.label.gii" for i in ids])
    assert sorted(p.name for p in (out / "tables").iterdir()) == [
        "contacts.csv",
        "contacts.json",
        "leads.csv",
        "leads.json",
    ]
    assert sorted(p.name for p in (out / "schema").iterdir()) == [
        "lead.schema.json",
        "leads.schema.json",
    ]
    assert (out / "placement_cases.json").read_bytes() == PLACEMENT_CASES.read_bytes()
    assert (
        PLACEMENT_CASES.read_bytes()
        == (Path(__file__).parents[1] / "src/neurodevices/leads/placement_cases.json").read_bytes()
    )


def test_the_manifest_hashes_every_other_file(out: Path) -> None:
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert manifest["format"] == "neurodevices.build"
    assert manifest["neurodevices_version"] == __version__
    on_disk = sorted(
        p.relative_to(out).as_posix()
        for p in out.rglob("*")
        if p.is_file() and p.name != "manifest.json"
    )
    assert [f["path"] for f in manifest["files"]] == on_disk
    for entry in manifest["files"]:
        path = out / entry["path"]
        assert entry["sha256"] == _sha(path) and entry["bytes"] == path.stat().st_size
    assert (
        manifest["content_hash"]
        == json.loads((out / "leads.json").read_text(encoding="utf-8"))["content_hash"]
    )
    assert manifest["format_version"] == 5
    assert manifest["data_digest"] == data_digest()
    leads_family, grids_family, coils_family = manifest["families"]
    assert leads_family["name"] == "leads" and leads_family["root"] == ""
    assert leads_family["data_digest"] == data_digest()
    assert leads_family["count"] == len(leads())
    assert leads_family["content_hash"] == manifest["content_hash"]
    assert grids_family["name"] == "grids" and grids_family["index"] == "grids/arrays.json"
    assert grids_family["data_digest"] == data_digest("grids")
    assert coils_family["name"] == "coils" and coils_family["index"] == "coils/coils.json"
    assert coils_family["data_digest"] == data_digest("coils")
    lines = "".join(f"{f['sha256']} {f['bytes']} {f['path']}\n" for f in manifest["files"])
    assert manifest["files_sha256"] == hashlib.sha256(lines.encode()).hexdigest()
    assert manifest["files_sha256"] == files_hash(manifest["files"])


def test_leads_json_header(doc: dict[str, Any], out: Path) -> None:
    assert doc["format"] == "neurodevices.leads" and doc["format_version"] == 2
    assert doc["schema_version"] == SCHEMA_VERSION
    assert doc["neurodevices_version"] == __version__
    assert doc["data_digest"] == data_digest()
    assert doc["lookup"]["vendor_renames"] == [["St. Jude", "Abbott"]]
    assert doc["mesh"]["resolution"] == 16
    text = (out / "leads.json").read_text("utf-8")
    assert doc["content_hash"] == content_hash(text)
    zeroed = text.replace(doc["content_hash"], "0" * 64)
    assert doc["content_hash"] == hashlib.sha256(zeroed.encode()).hexdigest()


def test_content_hash_covers_every_byte(out: Path) -> None:
    text = (out / "leads.json").read_text("utf-8")
    assert content_hash(text.replace('"Medtronic 3389"', '"Medtronic 3388"')) != content_hash(text)


def test_each_lead_matches_its_file(doc: dict[str, Any], out: Path) -> None:
    assert [e["id"] for e in doc["leads"]] == [lead.id for lead in leads()]
    for entry in doc["leads"]:
        lead = get_lead(entry["id"])
        t = lead.template
        assert entry["name"] == lead.name and entry["vendor"] == lead.vendor
        assert entry["num_contacts"] == lead.num_contacts
        assert entry["directional"] == lead.directional
        assert entry["levels"] == levels_of(lead)
        assert entry["lead_diameter"] == lead.lead_diameter
        assert entry["contacts"] == [list(c) for c in t.coords_mm]
        assert entry["anchors"] == {
            "head": list(t.head_position),
            "tail": list(t.tail_position),
            "x": list(t.x_position),
            "y": list(t.y_position),
        }
        assert entry["segment_arc"] == lead.segment_arc
        correction = leaddbs3().models[lead.id].correction
        moved = correction is not None and correction.contacts_moved
        assert entry["consumers"] == {"leaddbs3": {"contacts_moved": moved}}
        mesh = out / entry["mesh"]["file"]
        assert entry["mesh"]["sha256"] == _sha(mesh)
        assert entry["mesh"]["bytes"] == mesh.stat().st_size
        header, parts = read_leadmesh(mesh.read_bytes())
        assert header["lead"] == lead.id and header["resolution"] == 16
        names = [p.name for p in parts]
        contacts = [n for n in names if n.startswith("contact ")]
        assert contacts == [f"contact {k}" for k in range(1, lead.num_contacts + 1)]
        markers = [n for n in names if n.startswith("marker ")]
        assert markers == [f"marker {k}" for k in range(1, len(lead.marker) + 1)]
        counts = {k: sum(n.startswith(k + " ") for n in names) for k in entry["mesh"]["parts"]}
        assert counts == entry["mesh"]["parts"]


def test_contacts_moved_marks_the_turned_and_renumbered_leads(doc: dict[str, Any]) -> None:
    moved = sorted(e["id"] for e in doc["leads"] if e["consumers"]["leaddbs3"]["contacts_moved"])
    assert moved == [
        "aleva_directstim_directed",
        "boston_vercise_cartesia_hx",
        "boston_vercise_cartesia_x",
    ]


def test_marker_pieces_are_drawn_finite(doc: dict[str, Any]) -> None:
    directional = [e for e in doc["leads"] if e["directional"]]
    assert directional
    for entry in directional:
        lead = get_lead(entry["id"])
        marker = entry["marker"]
        assert marker["position"] == lead.marker_position
        assert marker["source"] == lead.marker_source
        for piece, arc in zip(marker["pieces"], marker_arcs(lead), strict=True):
            assert piece["z"] == [arc.z0, arc.z1] and math.isfinite(piece["z"][1])
            assert piece["open_ended"] == (not math.isfinite(arc.piece.z1))
            assert piece["facing"] == arc.piece.facing and piece["edge"] == arc.piece.edge
            assert piece["taper"] == arc.piece.taper
            assert piece["stripe"] == arc.piece.stripe
    assert all(e["marker"] is None for e in doc["leads"] if not e["directional"])


def test_every_key_finds_its_lead_and_st_jude_names_find_abbott(doc: dict[str, Any]) -> None:
    owner: dict[str, str] = {}
    for entry in doc["leads"]:
        for key in entry["keys"]:
            assert owner.setdefault(key, entry["id"]) == entry["id"], key
        assert normalize_name(entry["name"]) in entry["keys"]
        assert normalize_name(entry["id"]) in entry["keys"]
    abbott = [e for e in doc["leads"] if e["name"].startswith("Abbott")]
    assert len(abbott) == 4
    for entry in abbott:
        st_jude = entry["name"].replace("Abbott", "St. Jude")
        assert owner[normalize_name(st_jude)] == entry["id"]
        assert owner[normalize_name(rename_vendors(st_jude))] == entry["id"]
        assert entry["keys"] == lookup_keys(get_lead(entry["id"]))


def test_lookup_keys() -> None:
    lead = get_lead("abbott_directed_05")
    assert lookup_keys(lead, [("St. Jude", "Abbott")]) == [
        "abbott_directed_6172_short",
        "abbott_directed_05",
        "st_jude_directed_6172_short",
    ]
    assert lookup_keys(get_lead("medtronic_3389"), [("St. Jude", "Abbott")]) == ["medtronic_3389"]


def test_exports_read_back(out: Path) -> None:
    for lead in ("medtronic_3389", "boston_vercise_cartesia_hx"):
        _, parts = read_leadmesh((out / "meshes" / f"{lead}.ndlm").read_bytes())
        _, vertices, _, _ = read_ply((out / "export" / "ply" / f"{lead}.ply").read_bytes())
        _, _, corners = read_stl((out / "export" / "stl" / f"{lead}.stl").read_bytes())
        document, _ = read_glb((out / "export" / "glb" / f"{lead}.glb").read_bytes())
        assert len(document["meshes"]) == len(parts)
        assert len(vertices) > 0 and len(corners) > 0


def test_a_rebuild_is_byte_identical(
    out: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not EXPORTERS_BY_NAME["step"].missing():  # STEP's determinism is test_cad's; reuse them
        from neurodevices.leads import cad

        def step_bytes(lead: Any) -> bytes:
            return (out / "export" / "step" / f"{lead.id}.step").read_bytes()

        monkeypatch.setattr(cad, "step_bytes", step_bytes)
    build(tmp_path, resolution=16, export_resolution=12)
    for path in out.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (tmp_path / path.relative_to(out)).read_bytes(), path


def test_the_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path), "--resolution", "8", "--formats", "none"]) == 0
    printed = capsys.readouterr().out
    assert "meshes" in printed and "content_hash" in printed
    assert not (tmp_path / "export").exists()
    doc = json.loads((tmp_path / "leads.json").read_text(encoding="utf-8"))
    assert doc["mesh"]["resolution"] == 8


def test_the_command_line_sums_up_the_devices_without_geometry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path), "--families", "coils", "--formats", "none"]) == 0
    printed = capsys.readouterr().out.splitlines()
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    (coils,) = manifest["families"]
    summary = f"coils: {len(coils['no_geometry'])} of {coils['count']} without geometry"
    assert [line for line in printed if "geometry" in line] == [
        f"{summary} (reasons in manifest.json)"
    ]


def test_the_command_line_help_is_plain_text(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    printed = capsys.readouterr().out
    assert "``" not in printed and ":func:" not in printed
    assert printed.count("facets around a circle") == 2


@pytest.mark.parametrize("option", ["--resolution", "--export-resolution"])
@pytest.mark.parametrize("value", ["0", "2", "x"])
def test_the_command_line_refuses_a_resolution_below_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str, value: str
) -> None:
    with pytest.raises(SystemExit) as exc:
        main([str(tmp_path / "out"), option, value])
    assert exc.value.code == 2
    assert f"argument {option}:" in capsys.readouterr().err.splitlines()[-1]
    assert not (tmp_path / "out").exists()


def test_the_command_line_names_a_folder_it_cannot_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def rename(source: Path, target: Path) -> None:
        raise PermissionError(13, "Permission denied", str(target))

    monkeypatch.setattr("neurodevices.build.builder.os.rename", rename)
    out = tmp_path / "out"
    assert main([str(out), "--families", "coils", "--formats", "none"]) == 1
    # OSError shows the file name as its repr (doubled backslashes on Windows).
    assert capsys.readouterr().err == f"error: [Errno 13] Permission denied: {str(out)!r}\n"
    assert not out.exists()


def test_a_rebuild_drops_stale_files(tmp_path: Path) -> None:
    build(tmp_path, resolution=8, formats=["none"])
    (tmp_path / "meshes" / "gone.ndlm").write_bytes(b"x")
    (tmp_path / "notes.txt").write_bytes(b"x")
    build(tmp_path, resolution=8, formats=["none"])
    assert not (tmp_path / "meshes" / "gone.ndlm").exists()
    assert not (tmp_path / "notes.txt").exists()
    assert [p.name for p in tmp_path.parent.iterdir() if p.name.startswith(".")] == []


def test_a_folder_that_is_no_build_is_not_replaced(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "mine.txt").write_bytes(b"keep")
    with pytest.raises(FileExistsError, match="neither empty nor an earlier build"):
        build(tmp_path, resolution=8, formats=["none"])
    assert main([str(tmp_path), "--resolution", "8", "--formats", "none"]) == 1
    assert capsys.readouterr().err.startswith("error: ")
    assert [p.name for p in tmp_path.iterdir()] == ["mine.txt"]


def test_a_failed_swap_keeps_the_earlier_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    first = build(out, resolution=8, formats=["none"], families=["coils"])
    real = os.rename

    def rename(source: Path, target: Path) -> None:
        if Path(source).name.endswith(".new"):
            raise OSError("disk full")
        real(source, target)

    monkeypatch.setattr("neurodevices.build.builder.os.rename", rename)
    with pytest.raises(OSError, match="disk full"):
        build(out, resolution=8, formats=["svg"], families=["coils"])
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == first
    assert [p.name for p in tmp_path.iterdir()] == ["out"]


def test_the_manifest_lists_every_format(out: Path) -> None:
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    assert [f["name"] for f in manifest["formats"]] == [e.name for e in EXPORTERS]
    for entry, exporter in zip(manifest["formats"], EXPORTERS, strict=True):
        assert entry["exporter_sha256"] == exporter_digest(exporter)
        if entry["status"] == "written":
            assert set(entry["libraries"]) <= set(exporter.libraries)
            assert bool(entry["libraries"]) == bool(exporter.libraries)
        else:
            assert entry["libraries"] == {}
        written = any(f["path"].startswith(entry["folder"] + "/") for f in manifest["files"])
        if not exporter.default:
            assert entry["status"] == "not selected" and not written
        elif exporter.missing():
            assert entry["status"] == "skipped" and not written
            assert f"neurodevices[{exporter.extra}]" in entry["note"]
        else:
            assert entry["status"] == "written" and entry["note"] is None and written
    assert [e.name for e in EXPORTERS if not e.default] == ["msh"]


@needs_step
def test_step_files_are_the_cad_modules(out: Path) -> None:
    from neurodevices.leads.cad import step_bytes

    ids = sorted(lead.id for lead in leads())
    assert sorted(p.stem for p in (out / "export" / "step").iterdir()) == ids
    path = out / "export" / "step" / "medtronic_b33005.step"
    assert path.read_bytes() == step_bytes(get_lead("medtronic_b33005"))


def test_tables_and_drawings_are_the_writers_output(out: Path) -> None:
    from neurodevices.leads.drawing import drawing_svg
    from neurodevices.leads.tables import (
        CONTACT_COLUMNS,
        LEAD_COLUMNS,
        contact_rows,
        lead_rows,
        table_csv,
        table_json,
    )

    all_leads = leads()
    tables = out / "tables"
    assert (tables / "leads.csv").read_bytes() == table_csv(lead_rows(all_leads), LEAD_COLUMNS)
    assert (tables / "contacts.csv").read_bytes() == table_csv(
        contact_rows(all_leads), CONTACT_COLUMNS
    )
    assert (tables / "leads.json").read_bytes() == table_json(
        "leads", lead_rows(all_leads), LEAD_COLUMNS
    )
    assert (tables / "contacts.json").read_bytes() == table_json(
        "contacts", contact_rows(all_leads), CONTACT_COLUMNS
    )
    for lead in all_leads:
        svg = (out / "export" / "svg" / f"{lead.id}.svg").read_bytes()
        assert svg == drawing_svg(lead).encode("utf-8"), lead.id


def _few(monkeypatch: pytest.MonkeyPatch, *ids: str) -> dict[str, Any]:
    """Build only the leads ``ids``: the build options for that."""
    monkeypatch.setattr(
        "neurodevices.build.families.leads", lambda: tuple(get_lead(i) for i in ids)
    )
    return {"families": ["leads"], "resolution": 8}


def _fail_step(
    monkeypatch: pytest.MonkeyPatch, lead_id: str, message: str, error: type = SolidNotBuildable
) -> None:
    """Make ``cad.step_bytes`` raise ``error(message)`` for ``lead_id``."""
    from neurodevices.leads import cad

    real = cad.step_bytes

    def step_bytes(lead: Any) -> bytes:
        if lead.id == lead_id:
            raise error(message)
        return real(lead)

    monkeypatch.setattr(cad, "step_bytes", step_bytes)


@needs_step
def test_any_other_error_stops_the_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "out"
    options = _few(monkeypatch, "medtronic_3389", "elaine_rat_electrode")
    first = build(out, formats=["none"], **options)
    _fail_step(monkeypatch, "elaine_rat_electrode", "a fault in the code", RuntimeError)
    with pytest.raises(RuntimeError, match="a fault in the code") as raised:
        build(out, formats=["step"], **options)
    assert raised.value.__notes__ == ["while writing step for elaine_rat_electrode"]
    # the earlier build stays as it was, and nothing is left beside it
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == first
    assert not (out / "export").exists()
    assert [p.name for p in tmp_path.iterdir()] == ["out"]


@needs_step
def test_the_command_line_fails_on_a_missing_lead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _few(monkeypatch, "medtronic_3389", "elaine_rat_electrode")
    args = [str(tmp_path), "--resolution", "8", "--families", "leads", "--formats"]
    assert main([*args, "none"]) == 0
    first = (tmp_path / "manifest.json").read_bytes()
    _fail_step(monkeypatch, "elaine_rat_electrode", "no glue")
    capsys.readouterr()
    assert main([*args, "step"]) == 1
    assert capsys.readouterr().err == (
        "error: step: no file for elaine_rat_electrode: SolidNotBuildable: no glue\n"
        f"error: {tmp_path} left as it was\n"
    )
    assert (tmp_path / "manifest.json").read_bytes() == first
    with pytest.raises(Incomplete, match="no file for elaine_rat_electrode"):
        build(tmp_path, formats=["step"], complete=True, families=["leads"])


def test_a_mesh_that_fails_makes_its_format_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from neurodevices.leads import cad, fem

    options = _few(monkeypatch, "medtronic_3389", "elaine_rat_electrode")

    def msh_bytes(lead: Any, step: bytes) -> bytes:
        if lead.id == "elaine_rat_electrode":
            raise fem.MeshFailed("too few tetrahedra")
        return step

    monkeypatch.setattr(cad, "step_bytes", lambda lead: lead.id.encode())
    monkeypatch.setattr(fem, "msh_bytes", msh_bytes)
    msh = dataclasses.replace(EXPORTERS_BY_NAME["msh"], needs=())
    manifest = build(tmp_path, formats=["msh"], exporters=[msh], **options)
    (entry,) = manifest["formats"]
    assert entry["status"] == "partial"
    assert entry["families"]["leads"]["missing"] == [
        {"id": "elaine_rat_electrode", "reason": "MeshFailed: too few tetrahedra"}
    ]
    assert [p.name for p in (tmp_path / "export" / "msh").iterdir()] == ["medtronic_3389.msh"]


def test_the_command_line_without_an_extra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "build123d", None)
    assert main([str(tmp_path / "out"), "--formats", "step"]) == 1
    assert capsys.readouterr().err == (
        "error: format 'step' needs build123d (pip install 'neurodevices[cad]')\n"
    )
    assert not (tmp_path / "out").exists()


def test_a_data_error_is_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> None:
        raise LeadSpecError("x.toml: lead_diameter must be positive, not 0.0")

    monkeypatch.setattr("neurodevices.build.families.leads", broken)
    assert main([str(tmp_path / "out"), "--formats", "none"]) == 1
    assert capsys.readouterr().err == "error: x.toml: lead_diameter must be positive, not 0.0\n"
    assert not (tmp_path / "out").exists()


@pytest.mark.skipif(bool(EXPORTERS_BY_NAME["msh"].missing()), reason=reason("fem"))
def test_msh_is_built_on_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import meshio

    options = _few(monkeypatch, "medtronic_3389", "elaine_rat_electrode")
    _fail_step(monkeypatch, "elaine_rat_electrode", "OpenCascade could not glue the lead's bodies")
    manifest = build(tmp_path, formats=["step", "msh"], **options)
    by_name = {f["name"]: f for f in manifest["formats"]}
    reason = "SolidNotBuildable: OpenCascade could not glue the lead's bodies"
    for name in ("step", "msh"):
        assert by_name[name]["status"] == "partial"
        missing = by_name[name]["families"]["leads"]["missing"]
        assert missing == [{"id": "elaine_rat_electrode", "reason": reason}]
    assert sorted(p.name for p in (tmp_path / "export" / "msh").iterdir()) == ["medtronic_3389.msh"]
    mesh = meshio.read(tmp_path / "export" / "msh" / "medtronic_3389.msh")
    assert "contact_4_surface" in mesh.field_data and "insulation" in mesh.field_data


def test_formats_select_a_subset(tmp_path: Path) -> None:
    manifest = build(tmp_path, resolution=8, export_resolution=8, formats=["stl", "tables"])
    status = {f["name"]: f["status"] for f in manifest["formats"]}
    assert status["stl"] == status["tables"] == "written"
    assert {s for n, s in status.items() if n not in ("stl", "tables")} == {"not selected"}
    assert sorted(p.name for p in (tmp_path / "export").iterdir()) == ["stl"]
    assert (tmp_path / "tables" / "leads.csv").exists() and not (tmp_path / "schema").exists()
    with pytest.raises(ValueError, match="unknown format"):
        build(tmp_path, formats=["nope"])


def test_a_subset_build_drops_the_formats_it_did_not_write(tmp_path: Path) -> None:
    build(tmp_path, resolution=8, export_resolution=8, formats=["svg", "schema"])
    build(tmp_path, resolution=8, export_resolution=8, formats=["ply"])
    assert sorted(p.name for p in (tmp_path / "export").iterdir()) == ["ply"]
    assert not (tmp_path / "schema").exists()


def _one(item: BuildItem) -> dict[str, bytes]:
    if item.id == "medtronic_3389":
        raise NotExported("no solid for this lead")
    return {f"{item.id}.txt": item.device.name.encode()}


def test_optional_and_slow_exporters(tmp_path: Path) -> None:
    missing = Exporter(
        "cadlike",
        "export/cad",
        "needs a missing module",
        {"leads": _one},
        needs=("no_such_module_xyz",),
        extra="cad",
    )
    slow = Exporter("slow", "export/slow", "on request only", {"leads": _one}, default=False)
    table = (*EXPORTERS[:1], missing, slow)
    options: dict[str, Any] = {"resolution": 8, "families": ["leads"], "exporters": table}
    manifest = build(tmp_path, export_resolution=8, **options)
    by_name = {f["name"]: f for f in manifest["formats"]}
    assert by_name["cadlike"]["status"] == "skipped"
    assert "no_such_module_xyz" in by_name["cadlike"]["note"]
    assert "neurodevices[cad]" in by_name["cadlike"]["note"]
    assert by_name["slow"]["status"] == "not selected"
    assert not (tmp_path / "export" / "slow").exists()
    with pytest.raises(MissingExtra, match="cad"):
        build(tmp_path, formats=["cadlike"], **options)
    manifest = build(tmp_path, formats=["slow"], **options)
    entry = {f["name"]: f for f in manifest["formats"]}["slow"]
    assert entry["status"] == "partial"
    assert entry["families"]["leads"]["missing"] == [
        {"id": "medtronic_3389", "reason": "no solid for this lead"}
    ]
    written = sorted(p.stem for p in (tmp_path / "export" / "slow").iterdir())
    assert written == sorted(lead.id for lead in leads() if lead.id != "medtronic_3389")


def test_the_exporter_digest_follows_the_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    by_name = {e.name: e for e in EXPORTERS}
    assert exporter_digest(by_name["step"]) != exporter_digest(by_name["msh"])
    assert exporter_digest(by_name["ply"]) == exporter_digest(by_name["glb"])  # same sources
    module = tmp_path / "nd_digest_probe.py"
    module.write_text("from neurodevices.leads import spec\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    probe = Exporter("p", "p", "probe", {"leads": _one}, sources=("nd_digest_probe",))
    first = exporter_digest(probe)
    exporter_digest.cache_clear()
    module.write_text("from neurodevices.leads import spec  # changed\n")
    assert exporter_digest(probe) != first
    # spec is followed: its own imports are in the closure
    from neurodevices.build.manifest import _closure

    assert "neurodevices._sources" in _closure(["nd_digest_probe"])
    exporter_digest.cache_clear()


def test_an_exporter_writes_known_families() -> None:
    for writers in ({}, {"strips": _one}):
        with pytest.raises(ValueError, match="writers for some of"):
            Exporter("x", "x", "x", writers)


def test_the_command_line_formats(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--list-formats"]) == 0
    listed = capsys.readouterr().out
    assert all(e.name in listed for e in EXPORTERS)
    assert main([str(tmp_path), "--resolution", "8", "--formats", "svg,tables"]) == 0
    assert sorted(p.name for p in (tmp_path / "export").iterdir()) == ["svg"]
    printed = capsys.readouterr().out.splitlines()
    for folder in ("export/svg", "tables"):  # size and seconds
        assert any(line.startswith(folder + " ") and line.endswith(" s") for line in printed)
    for bad in ("nope", "", ",", "none,svg", "all,none"):
        assert main([str(tmp_path), "--formats", bad]) == 1
        assert capsys.readouterr().err.startswith("error: ")
    with pytest.raises(ValueError, match="no format named"):
        build(tmp_path, formats=[])
