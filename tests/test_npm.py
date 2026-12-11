"""``tools/npm``: the npm package written from a build."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import build_npm
import npm_types
import pytest

from _resources import reason
from _tree import REPO
from neurodevices import FAMILIES, __version__, data_digest
from neurodevices.build import build, content_hash, files_hash, select_exporters
from neurodevices.coils.mesh import DEFAULT_RESOLUTION as COIL_RESOLUTION

NPM = shutil.which("npm")
needs_node = pytest.mark.skipif(NPM is None or shutil.which("node") is None, reason=reason("node"))
#: The default formats that need no extra: what build_npm requires of a build.
FORMATS = [e.name for e in select_exporters(None) if e.extra is None]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A default build at 72 facets (export meshes coarse: the package has none of them)."""
    out = tmp_path_factory.mktemp("npm") / "build"
    build(out, resolution=72, export_resolution=12, formats=FORMATS)
    return out


@pytest.fixture(scope="module")
def package(built: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("npm") / "package"
    build_npm.build_package(built, out)
    return out


@pytest.fixture
def copy(built: Path, tmp_path: Path) -> Path:
    """A copy of the build a test may change."""
    return Path(shutil.copytree(built, tmp_path / "build"))


def _manifest(folder: Path) -> Any:
    return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def _reseal(build_dir: Path, **changes: Any) -> None:
    """Rewrite a changed build's manifest so its hashes hold again (index content hashes too)."""
    manifest = _manifest(build_dir)
    for family in manifest["families"]:
        text = (build_dir / family["index"]).read_text(encoding="utf-8")
        family["content_hash"] = content_hash(text)
        start = text.index('"content_hash": "') + len('"content_hash": "')
        text = text[:start] + family["content_hash"] + text[start + 64 :]
        (build_dir / family["index"]).write_text(text, encoding="utf-8", newline="\n")
    for entry in manifest["files"]:
        data = (build_dir / entry["path"]).read_bytes()
        entry.update(sha256=_sha(data), bytes=len(data))
    manifest["files_sha256"] = files_hash(manifest["files"])
    manifest.update(changes)
    (build_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _tree(folder: Path) -> dict[str, tuple[bytes, int, int]]:
    """Every file's bytes, mode and mtime, and every folder's mode and mtime, by path."""
    out = {}
    for p in sorted(folder.rglob("*")):
        st = p.stat()
        out[p.relative_to(folder).as_posix()] = (
            p.read_bytes() if p.is_file() else b"/",
            st.st_mode & 0o777,
            int(st.st_mtime),
        )
    return out


# The package's contents


def test_every_data_file_is_the_builds_byte_for_byte(built: Path, package: Path) -> None:
    manifest = build_npm.check_package(package)
    build_manifest = _manifest(built)
    by_build = {f["path"]: f for f in build_manifest["files"]}
    copied = [f for f in manifest["files"] if f["build"] is not None]
    for entry in copied:
        data = (package / entry["path"]).read_bytes()
        assert data == (built / entry["build"]).read_bytes(), entry["path"]
        assert entry["sha256"] == by_build[entry["build"]]["sha256"] == _sha(data)
    leads = json.loads((built / "leads.json").read_text(encoding="utf-8"))
    arrays = json.loads((built / "grids/arrays.json").read_text(encoding="utf-8"))
    coils = json.loads((built / "coils/coils.json").read_text(encoding="utf-8"))
    drawn = [c for c in coils["coils"] if c["drawing"]["geometry"] is not None]
    expected = {
        "leads/leads.json": "leads.json",
        "fixtures/leads/placement_cases.json": "placement_cases.json",
        "grids/arrays.json": "grids/arrays.json",
        "fixtures/grids/placement_cases.json": "grids/placement_cases.json",
        "coils/coils.json": "coils/coils.json",
        **{f"leads/{lead['mesh']['file']}": lead["mesh"]["file"] for lead in leads["leads"]},
        **{f"grids/{a['mesh']['file']}": f"grids/{a['mesh']['file']}" for a in arrays["arrays"]},
        **{f"coils/{p}": f"coils/{p}" for c in drawn for p in c["drawing"]["files"]["obj"]},
    }
    assert {f["path"]: f["build"] for f in copied} == expected
    assert drawn and len(expected) == 5 + len(leads["leads"]) + len(arrays["arrays"]) + 2 * len(
        drawn
    )
    added = {f["path"] for f in manifest["files"] if f["build"] is None}
    assert added == {"package.json", "README.md", "LICENSE", "index.d.ts"}
    assert (package / "LICENSE").read_bytes() == (REPO / "LICENSE").read_bytes()


def test_versions_and_digests_are_this_checkouts(package: Path) -> None:
    manifest = _manifest(package)
    package_json = json.loads((package / "package.json").read_text(encoding="utf-8"))
    assert manifest["neurodevices_version"] == __version__
    assert package_json["version"] == manifest["version"] == build_npm.npm_version(__version__)
    assert package_json["name"] == manifest["name"] == "@netstim/neurodevices"
    assert list(manifest["families"]) == list(FAMILIES)
    readme = (package / "README.md").read_text(encoding="utf-8")
    # The notice and what is inside come before anything else; then the install lines.
    assert readme.index("not for clinical use") < readme.index("| Family")
    assert "TMS coils" in readme.split("\n\n")[1]
    assert "not for clinical use" in package_json["description"]
    assert "npm install @netstim/neurodevices\n" in readme
    assert "pip install neurodevices`" in readme and "without warranty" in readme
    for name, entry in manifest["families"].items():
        assert entry["data_digest"] == data_digest(name)
        index = json.loads((package / entry["index"]).read_text(encoding="utf-8"))
        assert index["data_digest"] == data_digest(name)
        assert index["content_hash"] == entry["content_hash"]
        assert index["neurodevices_version"] == __version__
        assert entry["data_digest"] in readme
    assert manifest["families"]["leads"]["mesh"]["resolution"] == 72
    assert manifest["families"]["grids"]["mesh"]["resolution"] == 72


def test_paths_the_indexes_name_resolve_in_the_package(package: Path) -> None:
    manifest = _manifest(package)
    for name, entry in manifest["families"].items():
        index_path = package / entry["index"]
        index = json.loads(index_path.read_text(encoding="utf-8"))
        if name == "coils":
            named = [p for c in index["coils"] for p in c["drawing"]["files"].get("obj", [])]
        else:
            named = [
                item["mesh"]["file"] for item in index["leads" if name == "leads" else "arrays"]
            ]
        meshes = [p for p in named if not p.endswith(".mtl")]
        assert len(meshes) == entry["mesh"]["count"] > 0
        for relative in named:
            path = (index_path.parent / relative).resolve()
            assert path.is_file(), relative
            assert (
                path.relative_to(package.resolve()).as_posix().startswith(entry["mesh"]["folder"])
            )


def test_exports_reach_every_file_and_nothing_else(package: Path) -> None:
    package_json = json.loads((package / "package.json").read_text(encoding="utf-8"))
    exports = package_json["exports"]
    assert exports["."] == {"types": "./index.d.ts"} and package_json["types"] == "./index.d.ts"
    assert package_json["type"] == "module"
    assert package_json["license"] == "BSD-3-Clause"

    def exported(path: str) -> bool:
        for key, target in exports.items():
            if not isinstance(target, str):
                continue
            prefix = target.removeprefix("./").removesuffix("*")
            if target.endswith("*") and path.startswith(prefix) or path == prefix:
                assert key == target  # a subpath is the file's own path
                return True
        return False

    data = [f["path"] for f in _manifest(package)["files"]] + ["manifest.json"]
    assert [p for p in data if not exported(p)] == ["LICENSE", "README.md", "index.d.ts"]
    # Every wildcard and file target exists; no export points outside the package's files.
    for target in exports.values():
        if isinstance(target, str):
            assert any(p.startswith(target.removeprefix("./").removesuffix("*")) for p in data)


def test_types_follow_the_schemas(package: Path) -> None:
    text = (package / "index.d.ts").read_text(encoding="utf-8")
    for interface in ("PackageManifest", "LeadLibrary", "Lead", "MarkerPiece", "ArrayLibrary",
                      "CorticalArray", "CoilLibrary", "Coil"):  # fmt: skip
        assert f"export interface {interface} {{" in text
    schema_dir = REPO / "src" / "neurodevices" / "schema"
    for family, (schema_file, root, names) in npm_types.FAMILY_TYPES.items():
        schema = json.loads((schema_dir / schema_file).read_text(encoding="utf-8"))
        for name, node in [(root, schema), *((names[d], schema["$defs"][d]) for d in names)]:
            body = text.split(f"export interface {name} {{\n", 1)[1].split("\n}\n", 1)[0]
            top = [line.strip() for line in body.split("\n") if line.startswith("  ") and
                   not line.startswith("   ") and ":" in line]  # fmt: skip
            keys = [line.split(":", 1)[0].rstrip("?") for line in top]
            assert keys == list(node["properties"]), (family, name)
            for line in top:
                key = line.split(":", 1)[0]
                assert key.endswith("?") != (key.rstrip("?") in node.get("required", [])), line


def test_typescript_of_a_schema() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["a", "b", "c", "d"],
        "properties": {
            "a": {"type": ["integer", "null"], "minimum": 1},
            "b": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"$ref": "#/$defs/n"}},
            "c": {"enum": ["x", None]},
            "d": {"oneOf": [{"type": "null"}, {"$ref": "#/$defs/thing"}]},
            "e": {"type": "object", "additionalProperties": {"type": "string"}},
            "f": {"type": "array", "items": {"type": ["string", "number"]}},
            "g-h": {"const": [1, "two"]},
        },
        "$defs": {"n": {"type": "number"}, "thing": {"type": "object", "properties": {}}},
    }
    assert npm_types.family_declarations(schema, "Root", {"thing": "Thing"}) == (
        "export interface Root {\n"
        "  a: number | null;\n"
        "  b: [number, number];\n"
        '  c: "x" | null;\n'
        "  d: null | Thing;\n"
        "  e?: {\n    [key: string]: string;\n  };\n"
        "  f?: (string | number)[];\n"
        '  "g-h"?: [1, "two"];\n'
        "}\n\nexport interface Thing {\n  [key: string]: unknown;\n}\n"
    )
    with pytest.raises(ValueError, match="not supported"):
        npm_types.family_declarations({"type": "string", "format": "date"}, "X", {})
    with pytest.raises(ValueError, match="unresolved"):
        npm_types.family_declarations({"$ref": "#/$defs/none"}, "X", {})


def test_families_option(built: Path, tmp_path: Path) -> None:
    manifest = build_npm.build_package(built, tmp_path / "leads", ["leads"])
    assert list(manifest["families"]) == ["leads"]
    paths = [f["path"] for f in manifest["files"]]
    assert not [p for p in paths if p.startswith(("grids/", "coils/", "fixtures/grids/"))]
    package_json = json.loads((tmp_path / "leads" / "package.json").read_text(encoding="utf-8"))
    assert not [k for k in package_json["exports"] if "grids" in k or "coils" in k]
    assert package_json["files"][-2:] == ["leads/", "fixtures/"]
    types = (tmp_path / "leads" / "index.d.ts").read_text(encoding="utf-8")
    assert "LeadLibrary" in types and "ArrayLibrary" not in types and "CoilLibrary" not in types
    coils = build_npm.build_package(built, tmp_path / "coils", ["coils"])
    assert list(coils["families"]) == ["coils"]
    assert not (tmp_path / "coils" / "fixtures").exists()
    assert (
        "./fixtures/*"
        not in json.loads((tmp_path / "coils" / "package.json").read_text(encoding="utf-8"))[
            "exports"
        ]
    )
    for wrong in (["leads", "pins"], [""]):
        with pytest.raises(build_npm.Refused, match="--families"):
            build_npm.build_package(built, tmp_path / "x", wrong)


def test_only_built_families_are_packaged(tmp_path: Path) -> None:
    out = tmp_path / "build"
    build(out, resolution=72, formats=FORMATS, families=["grids"], export_resolution=8)
    manifest = build_npm.build_package(out, tmp_path / "package")
    assert list(manifest["families"]) == ["grids"]
    with pytest.raises(build_npm.Refused, match="has no leads family"):
        build_npm.build_package(out, tmp_path / "other", ["leads"])


# Determinism


def test_the_same_build_gives_the_same_folder(built: Path, package: Path, tmp_path: Path) -> None:
    again = tmp_path / "again"
    copied = Path(shutil.copytree(built, tmp_path / "build"))  # other mtimes, same bytes
    build_npm.build_package(copied, again)
    assert _tree(again) == _tree(package)
    if os.name != "nt":
        modes = {mode for _, mode, _ in _tree(package).values()}
        assert modes == {0o644, 0o755}
    assert {mtime for _, _, mtime in _tree(package).values()} == {build_npm.MTIME}


@needs_node
def test_npm_pack_ships_exactly_the_manifests_files(package: Path, tmp_path: Path) -> None:
    listed = json.loads(_npm(["pack", str(package), "--dry-run", "--json"], tmp_path))
    files = sorted(f["path"] for f in listed[0]["files"])
    assert files == sorted([f["path"] for f in _manifest(package)["files"]] + ["manifest.json"])


@needs_node
def test_npm_pack_is_deterministic(package: Path, built: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    build_npm.build_package(Path(shutil.copytree(built, tmp_path / "build")), other)
    tarballs = []
    for folder, name in ((package, "a"), (other, "b")):
        (tmp_path / name).mkdir()
        _npm(["pack", str(folder), "--pack-destination", str(tmp_path / name)], tmp_path)
        (tarball,) = (tmp_path / name).iterdir()
        tarballs.append(tarball.read_bytes())
    assert tarballs[0] == tarballs[1]


def _npm(args: list[str], tmp: Path, cwd: Path | None = None) -> str:
    assert NPM is not None
    env = {
        **os.environ,
        "npm_config_cache": str(tmp / "npm-cache"),
        "npm_config_update_notifier": "false",
        "npm_config_fund": "false",
        "npm_config_audit": "false",
    }
    result = subprocess.run(
        [NPM, *args, "--ignore-scripts"], cwd=cwd or tmp, env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


# Refusals


def test_refuses_a_changed_file(copy: Path, tmp_path: Path) -> None:
    mesh = next((copy / "meshes").iterdir())
    mesh.write_bytes(mesh.read_bytes()[:-4])
    with pytest.raises(build_npm.Refused, match=f"{mesh.name} differs from the manifest"):
        build_npm.build_package(copy, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_refuses_a_broken_file_list(copy: Path, tmp_path: Path) -> None:
    manifest = _manifest(copy)
    manifest["files"] = manifest["files"][1:]
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(build_npm.Refused, match="files_sha256"):
        build_npm.build_package(copy, tmp_path / "out")
    _reseal(copy)
    with pytest.raises(build_npm.Refused, match="is not in the manifest"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_an_index_that_does_not_match_its_hash(copy: Path, tmp_path: Path) -> None:
    text = (copy / "grids/arrays.json").read_text(encoding="utf-8")
    changed = text.replace('"units": "mm"', '"units": "cm"')
    (copy / "grids/arrays.json").write_text(changed, encoding="utf-8", newline="\n")
    manifest = _manifest(copy)
    for entry in manifest["files"]:
        data = (copy / entry["path"]).read_bytes()
        entry.update(sha256=_sha(data), bytes=len(data))
    manifest["files_sha256"] = files_hash(manifest["files"])
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(build_npm.Refused, match="content_hash"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_another_resolution(copy: Path, tmp_path: Path) -> None:
    text = (copy / "leads.json").read_text(encoding="utf-8")
    assert text.count('"resolution": 72') == 1
    (copy / "leads.json").write_text(
        text.replace('"resolution": 72', '"resolution": 48'), encoding="utf-8"
    )
    _reseal(copy)
    with pytest.raises(build_npm.Refused, match="resolution 48, not 72"):
        build_npm.build_package(copy, tmp_path / "out")
    # Without the leads, the rest of the build is packaged.
    build_npm.build_package(copy, tmp_path / "others", ["grids", "coils"])


def test_refuses_another_version(
    copy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_npm, "__version__", "9.9.9")
    with pytest.raises(build_npm.Refused, match=f"built by neurodevices {__version__}"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_other_data(copy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_npm, "data_digest", lambda family: "0" * 64)
    with pytest.raises(build_npm.Refused, match="data digest"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_a_build_without_the_default_formats(copy: Path, tmp_path: Path) -> None:
    manifest = _manifest(copy)
    for entry in manifest["formats"]:
        if entry["name"] == "gifti":
            entry["status"] = "not selected"
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(build_npm.Refused, match="format gifti is 'not selected'"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_what_is_not_a_build_and_a_full_output(
    built: Path, package: Path, tmp_path: Path
) -> None:
    with pytest.raises(build_npm.Refused, match="not a neurodevices build"):
        build_npm.build_package(tmp_path, tmp_path / "out")
    with pytest.raises(build_npm.Refused, match="not a neurodevices build"):
        build_npm.build_package(package, tmp_path / "out")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("")
    with pytest.raises(build_npm.Refused, match="is not empty"):
        build_npm.build_package(built, tmp_path / "full")


def test_main(built: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert build_npm.main([str(built), str(tmp_path / "out"), "--families", "leads"]) == 0
    assert "@netstim/neurodevices" in capsys.readouterr().out
    assert build_npm.main([str(built), str(tmp_path / "out")]) == 1
    assert "is not empty" in capsys.readouterr().err


def _entry(path: str, data: bytes) -> dict[str, Any]:
    return {"path": path, "sha256": _sha(data), "bytes": len(data)}


def _point_first_lead_at(copy: Path, mesh_file: str, data: bytes) -> None:
    """Make the build's first lead name ``mesh_file`` (with ``data``'s sha256), listed in the
    build manifest with consistent hashes."""
    doc = json.loads((copy / "leads.json").read_text(encoding="utf-8"))
    doc["leads"][0]["mesh"].update(file=mesh_file, sha256=_sha(data))
    (copy / "leads.json").write_text(json.dumps(doc, indent=1))
    manifest = _manifest(copy)
    manifest["files"].append(_entry(mesh_file, data))
    (copy / "manifest.json").write_text(json.dumps(manifest))
    _reseal(copy)


def test_refuses_a_path_out_of_the_build(built: Path, tmp_path: Path) -> None:
    """A crafted build whose hashes hold but whose lead names a mesh two folders up: nothing
    is read from outside the build, nothing written outside OUT."""
    copy = Path(shutil.copytree(built, tmp_path / "a" / "build"))
    payload = b"NDLM outside"
    (tmp_path / "outside.ndlm").write_bytes(payload)
    _point_first_lead_at(copy, "../../outside.ndlm", payload)
    with pytest.raises(build_npm.Refused, match="'../../outside.ndlm' is not a relative path"):
        build_npm.build_package(copy, tmp_path / "a" / "out")
    assert not (tmp_path / "a" / "out").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "outside.ndlm"]


@pytest.mark.parametrize(
    "path",
    ["/etc/x.ndlm", "../x.ndlm", "meshes/../../x.ndlm", "./meshes/x.ndlm", "meshes//x.ndlm",
     "meshes/", "", "C:/x.ndlm", "meshes\\..\\x.ndlm", 7, None],
)  # fmt: skip
def test_refuses_a_path_that_may_leave_the_folder(path: Any) -> None:
    with pytest.raises(build_npm.Refused, match="is not a relative path inside the folder"):
        build_npm._relative(path, "leads.json")


def test_refuses_an_absolute_path_in_the_build_manifest(copy: Path, tmp_path: Path) -> None:
    payload = b"NDLM outside"
    (tmp_path / "outside.ndlm").write_bytes(payload)
    _point_first_lead_at(copy, str(tmp_path / "outside.ndlm"), payload)
    with pytest.raises(build_npm.Refused, match="is not a relative path inside the folder"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_symbolic_links_in_the_build(copy: Path, tmp_path: Path) -> None:
    mesh = sorted((copy / "meshes").iterdir())[0]
    outside = tmp_path / "outside.ndlm"
    outside.write_bytes(mesh.read_bytes())
    mesh.unlink()
    mesh.symlink_to(outside)
    with pytest.raises(build_npm.Refused, match=f"meshes/{mesh.name} is a symbolic link"):
        build_npm.build_package(copy, tmp_path / "out")
    mesh.unlink()
    shutil.move(str(copy / "meshes"), tmp_path / "meshes")
    (copy / "meshes").symlink_to(tmp_path / "meshes")
    with pytest.raises(build_npm.Refused, match="meshes is a symbolic link"):
        build_npm.build_package(copy, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_writes_nothing_outside_the_package(tmp_path: Path) -> None:
    out = tmp_path / "out"
    with pytest.raises(build_npm.Refused, match="is not a relative path"):
        build_npm._write(out, {"leads/../../x": b"x"})
    (tmp_path / "elsewhere").mkdir()
    (out / "leads").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(build_npm.Refused, match="leads is a symbolic link"):
        build_npm._write(out, {"leads/x": b"x"})
    assert not list((tmp_path / "elsewhere").iterdir())


def test_check_package_refuses_symbolic_links(package: Path, tmp_path: Path) -> None:
    folder = Path(shutil.copytree(package, tmp_path / "package"))
    (tmp_path / "LICENSE").write_bytes((folder / "LICENSE").read_bytes())
    (folder / "LICENSE").unlink()
    (folder / "LICENSE").symlink_to(tmp_path / "LICENSE")
    with pytest.raises(build_npm.Refused, match="LICENSE is a symbolic link"):
        build_npm.check_package(folder)


def test_refuses_a_manifest_without_formats(copy: Path, tmp_path: Path) -> None:
    manifest = _manifest(copy)
    del manifest["formats"]
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(build_npm.Refused, match="manifest.json: no key 'formats'"):
        build_npm.build_package(copy, tmp_path / "out")
    manifest["formats"] = [{"name": "gifti"}]
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(build_npm.Refused, match="manifest.json: no key 'status'"):
        build_npm.build_package(copy, tmp_path / "out")
    manifest["formats"] = "all"
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(build_npm.Refused, match="manifest.json: unexpected content"):
        build_npm.build_package(copy, tmp_path / "out")


def _replace_index(copy: Path, index: str, data: bytes) -> None:
    """Write ``data`` as the build's ``index`` and fix its size and sha256 in the manifest."""
    (copy / index).write_bytes(data)
    manifest = _manifest(copy)
    for entry in manifest["files"]:
        if entry["path"] == index:
            entry.update(_entry(index, data))
    manifest["files_sha256"] = files_hash(manifest["files"])
    (copy / "manifest.json").write_text(json.dumps(manifest))


@pytest.mark.parametrize("data", [b"{not json", b"[]", b'"text"', b"\xff"])
def test_refuses_an_index_that_is_not_json(copy: Path, tmp_path: Path, data: bytes) -> None:
    _replace_index(copy, "grids/arrays.json", data)
    with pytest.raises(build_npm.Refused, match="grids/arrays.json: unexpected content"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_an_index_without_a_key(copy: Path, tmp_path: Path) -> None:
    doc = json.loads((copy / "leads.json").read_text(encoding="utf-8"))
    del doc["schema_version"]
    (copy / "leads.json").write_text(json.dumps(doc, indent=1))
    _reseal(copy)
    with pytest.raises(build_npm.Refused, match="leads.json: no key 'schema_version'"):
        build_npm.build_package(copy, tmp_path / "out")


def test_refuses_another_coil_resolution(copy: Path, tmp_path: Path) -> None:
    text = (copy / "coils/coils.json").read_text(encoding="utf-8")
    stated = f'"mesh_resolution": {COIL_RESOLUTION}'
    assert text.count(stated) == 1
    (copy / "coils/coils.json").write_text(
        text.replace(stated, '"mesh_resolution": 48'), encoding="utf-8"
    )
    _reseal(copy)
    with pytest.raises(build_npm.Refused, match="coil meshes of resolution 48, not"):
        build_npm.build_package(copy, tmp_path / "out")
    build_npm.build_package(copy, tmp_path / "others", ["leads", "grids"])


@pytest.mark.parametrize(
    ("python", "npm"),
    [("0.1.0", "0.1.0"), ("1.2.30", "1.2.30"), ("0.2.0a1", "0.2.0-alpha.1"),
     ("0.2.0b2", "0.2.0-beta.2"), ("1.0.0rc1", "1.0.0-rc.1")],
)  # fmt: skip
def test_npm_version(python: str, npm: str) -> None:
    assert build_npm.npm_version(python) == npm


@pytest.mark.parametrize("python", ["0.1", "0.1.0.dev1", "0.1.0.post1", "0.1.0+local", "1.0.0c1"])
def test_npm_version_refused(python: str) -> None:
    with pytest.raises(build_npm.Refused, match="no npm spelling"):
        build_npm.npm_version(python)


def test_check_package_refuses_a_changed_folder(package: Path, tmp_path: Path) -> None:
    folder = Path(shutil.copytree(package, tmp_path / "package"))
    build_npm.check_package(folder)
    (folder / "leads" / "extra.json").write_text("{}")
    with pytest.raises(build_npm.Refused, match="files differ"):
        build_npm.check_package(folder)
    (folder / "leads" / "extra.json").unlink()
    (folder / "README.md").write_text("changed")
    with pytest.raises(build_npm.Refused, match="README.md differs"):
        build_npm.check_package(folder)


# Installing the packed package


@needs_node
def test_npm_installs_the_tarball(package: Path, tmp_path: Path) -> None:
    """The tarball npm publish uploads installs with exactly the package's files."""
    packed = tmp_path / "packed"
    packed.mkdir()
    _npm(["pack", str(package), "--pack-destination", str(packed)], tmp_path)
    (tarball,) = packed.iterdir()
    app = tmp_path / "app"
    app.mkdir()
    (app / "package.json").write_text(json.dumps({"name": "app", "private": True}))
    _npm(["install", str(tarball)], tmp_path, cwd=app)
    installed = app / "node_modules" / "@netstim" / "neurodevices"
    assert sorted(
        p.relative_to(installed).as_posix() for p in installed.rglob("*") if p.is_file()
    ) == sorted(p.relative_to(package).as_posix() for p in package.rglob("*") if p.is_file())
    build_npm.check_package(installed)
    # The exports resolve in Node: the manifest and an index by their subpaths, and no file
    # that is not exported.
    script = (
        'import m from "@netstim/neurodevices/manifest.json" with { type: "json" };\n'
        'import l from "@netstim/neurodevices/leads/leads.json" with { type: "json" };\n'
        "console.log(JSON.stringify([m.families.leads.data_digest, l.data_digest]));\n"
    )
    (app / "check.mjs").write_text(script)
    node = shutil.which("node")
    assert node is not None
    out = subprocess.run([node, "check.mjs"], cwd=app, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [data_digest("leads")] * 2
    (app / "bad.mjs").write_text('import "@netstim/neurodevices/LICENSE";\n')
    bad = subprocess.run([node, "bad.mjs"], cwd=app, capture_output=True, text=True)
    assert bad.returncode != 0 and "ERR_PACKAGE_PATH_NOT_EXPORTED" in bad.stderr
