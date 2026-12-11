"""``neurodevices.build`` with the device families: ``--families``, an empty array family, the
lead files untouched by the arrays, a missing array."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from _grids import FIXTURES, IDS, build_fixtures
from _resources import reason
from neurodevices import data_digest
from neurodevices.build import EXPORTERS, build, main, select_families
from neurodevices.leads import get_lead

EXPORTERS_BY_NAME = {e.name: e for e in EXPORTERS}
needs_cad = pytest.mark.skipif(bool(EXPORTERS_BY_NAME["step"].missing()), reason=reason("cad"))
FEW = ("medtronic_3389", "boston_vercise_cartesia_x")


def _few(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "neurodevices.build.families.leads", lambda: tuple(get_lead(i) for i in FEW)
    )


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def _manifest(folder: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((folder / "manifest.json").read_text("utf-8"))
    return data


def test_the_lead_files_do_not_depend_on_the_arrays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _few(monkeypatch)
    build_fixtures(monkeypatch)
    options: dict[str, Any] = {"resolution": 8, "export_resolution": 8}
    build(tmp_path / "leads", families=["leads"], **options)
    build(tmp_path / "both", families=["leads", "grids"], **options)
    leads_only, both = _files(tmp_path / "leads"), _files(tmp_path / "both")
    grids = {p for p in both if p.startswith("grids/")}
    assert grids and not any(p.startswith("grids/") for p in leads_only)
    assert set(both) - grids == set(leads_only)
    for path, data in leads_only.items():
        if path != "manifest.json":
            assert both[path] == data, path
    one, two = _manifest(tmp_path / "leads"), _manifest(tmp_path / "both")
    assert one["data_digest"] == two["data_digest"] == data_digest()
    assert one["content_hash"] == two["content_hash"]
    assert [f["name"] for f in one["families"]] == ["leads"]
    assert [f["name"] for f in two["families"]] == ["leads", "grids"]
    assert one["families"][0] == two["families"][0]
    for a, b in zip(one["formats"], two["formats"], strict=True):
        assert a["folder"] == b["folder"]
        if a["status"] == "written":
            assert a["families"]["leads"] == b["families"]["leads"]
            assert b["families"]["grids"]["folder"] == f"grids/{a['folder']}"


def test_an_empty_array_family(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("neurodevices.build.families.all_arrays", lambda: ())
    manifest = build(tmp_path / "out", families=["grids"], resolution=8, export_resolution=8)
    out = tmp_path / "out"
    doc = json.loads((out / "grids" / "arrays.json").read_text("utf-8"))
    assert doc["arrays"] == []
    assert not (out / "grids" / "meshes").exists() and not (out / "grids" / "export").exists()
    header = (out / "grids" / "tables" / "arrays.csv").read_text("utf-8")
    assert header.count("\n") == 1  # the header line only
    (family,) = manifest["families"]
    assert family["count"] == 0
    statuses = {f["name"]: f["status"] for f in manifest["formats"]}
    assert statuses["ply"] == statuses["tables"] == "written"


def test_select_families() -> None:
    assert select_families() == ["leads", "grids", "coils"]
    assert select_families(["grids", " leads "]) == ["leads", "grids"]
    with pytest.raises(ValueError, match="no family named"):
        select_families(["", " "])
    with pytest.raises(ValueError, match="unknown famil"):
        select_families(["leads", "strips"])


def test_the_command_line_families(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for bad in ("strips", "", ","):
        assert main([str(tmp_path / "x"), "--families", bad]) == 1
        assert capsys.readouterr().err.startswith("error: ")
    assert not (tmp_path / "x").exists()
    build_fixtures(monkeypatch)
    out = tmp_path / "out"
    args = [str(out), "--families", "grids", "--resolution", "8"]
    assert main([*args, "--formats", "svg,tables"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert any(line.startswith("grids/export/svg ") and line.endswith(" s") for line in printed)
    assert any(line.startswith("grids/meshes ") for line in printed)
    assert any(line.startswith(f"grids: {len(IDS)} devices, content_hash ") for line in printed)
    assert sorted(p.name for p in out.iterdir()) == ["grids", "manifest.json"]


def _fail_array_step(monkeypatch: pytest.MonkeyPatch, array_id: str) -> None:
    from neurodevices.grids import cad
    from neurodevices.leads.cad import SolidNotBuildable

    real = cad.step_bytes

    def step_bytes(array: Any) -> bytes:
        if array.id == array_id:
            raise SolidNotBuildable("no glue")
        return real(array)

    monkeypatch.setattr(cad, "step_bytes", step_bytes)


@needs_cad
def test_a_missing_array_makes_the_format_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _few(monkeypatch)
    build_fixtures(monkeypatch)
    _fail_array_step(monkeypatch, "synthetic_strip_1x6")
    manifest = build(tmp_path, resolution=8, formats=["step"], families=["leads", "grids"])
    entry = {f["name"]: f for f in manifest["formats"]}["step"]
    assert entry["status"] == "partial"
    assert entry["families"]["leads"]["missing"] == []
    assert entry["families"]["grids"]["missing"] == [
        {"id": "grids/synthetic_strip_1x6", "reason": "SolidNotBuildable: no glue"}
    ]
    written = sorted(p.stem for p in (tmp_path / "grids" / "export" / "step").iterdir())
    assert written == sorted(a.id for a in FIXTURES if a.id != "synthetic_strip_1x6")
    assert sorted(p.stem for p in (tmp_path / "export" / "step").iterdir()) == sorted(FEW)
