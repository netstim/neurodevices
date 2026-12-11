"""Write the npm package ``@netstim/neurodevices`` from a build.

    python -m neurodevices.build BUILD --resolution 72
    python tools/npm/build_npm.py BUILD OUT [--families leads,grids,coils]

``OUT`` becomes the package folder (``npm pack OUT`` packs it, ``npm publish OUT`` publishes it;
the release workflow does both). The layout is a
public contract, described in ``docs/formats.md`` ("The npm package"): each family's index and
the mesh files it names, at the same paths relative to the index as in the build, the placement
fixtures under ``fixtures/``, a ``manifest.json`` with each family's hashes and every file's
sha256, and ``index.d.ts`` with the documents' types (``npm_types.py``). Every data file is the
build's, byte for byte.

The build must be a default build (every format the default selects that needs no extra
written: ``coils/coils.json`` names the files of those formats) of this checkout's
neurodevices version with ``--resolution 72``, and every file must match its manifest; anything
else is refused. Only the families in the build are packaged, or those ``--families`` names.
The output is deterministic: files in a fixed order, mode 0644 and a fixed mtime. Every path
the build's documents name must be relative, without ``.`` or ``..`` parts, and no file or
folder of the build may be a symbolic link, so nothing is read from outside the build or written
outside ``OUT``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources import files as resource_files
from pathlib import Path
from typing import Any

import npm_types

from neurodevices import FAMILIES, __version__, data_digest
from neurodevices.build import (
    ARRAYS_FORMAT_VERSION,
    COILS_FORMAT_VERSION,
    LEADS_FORMAT_VERSION,
    MANIFEST_FORMAT_VERSION,
    content_hash,
    files_hash,
    select_exporters,
)
from neurodevices.coils.mesh import DEFAULT_RESOLUTION as COIL_RESOLUTION

REPO = Path(__file__).resolve().parents[2]
NAME = "@netstim/neurodevices"
PACKAGE_FORMAT = "neurodevices.npm"
PACKAGE_FORMAT_VERSION = 1
#: Facets around a full circle of the lead and array meshes: Lead-DBS 4.0 sends the embedded
#: viewer its leads at this resolution, so a packaged lead looks the same as a sent one.
RESOLUTION = 72
#: Every file's and folder's modification time: 2000-01-01T00:00:00Z.
MTIME = 946684800
REPOSITORY = "https://github.com/netstim/neurodevices"


class Refused(Exception):
    """The build cannot be packaged; the message says why."""


@dataclass(frozen=True)
class Family:
    """Where one device family's files are in a build and in the package."""

    name: str
    #: The index in the build, and in the package (its folder is the family's folder).
    index: str
    target: str
    format: str
    format_version: int
    #: The index's list of devices.
    items: str
    #: The placement fixture in the build, and in the package (None: the family has none).
    fixture: str | None
    fixture_target: str | None


FAMILY_LAYOUT: Mapping[str, Family] = {
    "leads": Family(
        "leads", "leads.json", "leads/leads.json", "neurodevices.leads", LEADS_FORMAT_VERSION,
        "leads", "placement_cases.json", "fixtures/leads/placement_cases.json",
    ),
    "grids": Family(
        "grids", "grids/arrays.json", "grids/arrays.json", "neurodevices.arrays",
        ARRAYS_FORMAT_VERSION, "arrays", "grids/placement_cases.json",
        "fixtures/grids/placement_cases.json",
    ),
    "coils": Family(
        "coils", "coils/coils.json", "coils/coils.json", "neurodevices.coils",
        COILS_FORMAT_VERSION, "coils", None, None,
    ),
}  # fmt: skip


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def npm_version(version: str) -> str:
    """The Python version ``version`` as npm writes it: ``X.Y.Z`` stays, ``X.Y.ZaN``,
    ``bN``, ``rcN`` become ``X.Y.Z-alpha.N``, ``-beta.N``, ``-rc.N``. Other forms (dev,
    post, local, fewer than three numbers) have no faithful npm spelling: ``Refused``."""
    found = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?", version)
    if not found:
        raise Refused(f"version {version!r} has no npm spelling (X.Y.Z, or with aN, bN, rcN)")
    major, minor, patch, pre, n = found.groups()
    core = f"{int(major)}.{int(minor)}.{int(patch)}"
    if pre is None:
        return core
    return f"{core}-{ {'a': 'alpha', 'b': 'beta', 'rc': 'rc'}[pre] }.{int(n)}"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refused(f"{path}: {error}") from error


@contextmanager
def _document(path: Path | str) -> Iterator[None]:
    """A missing key or a value of the wrong kind in the JSON document ``path``: ``Refused``."""
    try:
        yield
    except KeyError as error:
        raise Refused(f"{path}: no key {error.args[0]!r}") from error
    except (TypeError, ValueError, AttributeError, IndexError) as error:
        raise Refused(f"{path}: unexpected content ({error})") from error


def _require(entry: Mapping[str, Any], keys: Iterable[str]) -> None:
    """``KeyError`` (``Refused`` inside :func:`_document`) for the first of ``keys`` that
    ``entry`` lacks."""
    if missing := [k for k in keys if k not in entry]:
        raise KeyError(missing[0])


def _relative(path: Any, document: Path | str) -> str:
    """``path``, named by ``document``, if it is a relative POSIX path without ``.``, ``..``
    or empty parts (so it cannot leave the folder it is relative to); else ``Refused``."""
    if (
        not isinstance(path, str)
        or path.startswith("/")
        or "\\" in path
        or ":" in path
        or any(part in ("", ".", "..") for part in path.split("/"))
    ):
        raise Refused(f"{document}: {path!r} is not a relative path inside the folder")
    return path


def _inside(folder: Path, relative: str) -> Path:
    """``folder / relative``, after checking that it is no symbolic link and resolves inside
    ``folder`` (``relative`` already passed :func:`_relative`)."""
    path = folder / relative
    for part in (path, *path.parents):
        if part == folder:
            break
        if part.is_symlink():
            raise Refused(f"{folder}: {part.relative_to(folder).as_posix()} is a symbolic link")
    if not path.resolve().is_relative_to(folder.resolve()):
        raise Refused(f"{folder}: {relative} is outside the folder")
    return path


def _no_links(folder: Path) -> None:
    for path in sorted(folder.rglob("*")) if folder.is_dir() else []:
        if path.is_symlink():
            raise Refused(f"{folder}: {path.relative_to(folder).as_posix()} is a symbolic link")


def check_build(build: Path) -> dict[str, Any]:
    """The build's manifest, after checking that the build is one this package is made from:
    a ``neurodevices.build`` manifest of this version whose ``files_sha256`` and every listed
    file's size and sha256 hold, with no other file, and whose default formats were written."""
    _no_links(build)
    path = build / "manifest.json"
    manifest = _read_json(path) if path.is_file() else None
    if not isinstance(manifest, dict) or manifest.get("format") != "neurodevices.build":
        raise Refused(f"{build}: not a neurodevices build folder (no build manifest.json)")
    if manifest.get("format_version") != MANIFEST_FORMAT_VERSION:
        raise Refused(
            f"{build}: build manifest format version {manifest.get('format_version')}, "
            f"not {MANIFEST_FORMAT_VERSION}"
        )
    if manifest.get("neurodevices_version") != __version__:
        raise Refused(
            f"{build} was built by neurodevices {manifest.get('neurodevices_version')}, "
            f"this checkout is {__version__}"
        )
    with _document(path):
        listed = manifest["files"]
        if files_hash(listed) != manifest["files_sha256"]:
            raise Refused(f"{path}: files_sha256 does not match its file list")
        for entry in listed:
            file = _inside(build, _relative(entry["path"], path))
            if not file.is_file():
                raise Refused(f"{build}: {entry['path']} is in the manifest but missing")
            data = file.read_bytes()
            if len(data) != entry["bytes"] or _sha256(data) != entry["sha256"]:
                raise Refused(f"{build}: {entry['path']} differs from the manifest")
        names = {e["path"] for e in listed} | {"manifest.json"}
        for file in sorted(build.rglob("*")):
            if file.is_file() and file.relative_to(build).as_posix() not in names:
                raise Refused(
                    f"{build}: {file.relative_to(build).as_posix()} is not in the manifest"
                )
        status = {f["name"]: f["status"] for f in manifest["formats"]}
        for exporter in select_exporters(None):
            if exporter.extra is None and status.get(exporter.name) != "written":
                raise Refused(
                    f"{build}: format {exporter.name} is {status.get(exporter.name)!r}; the "
                    "package is made from a default build "
                    "(python -m neurodevices.build OUT --resolution 72)"
                )
        # The keys the families' entries are read by later, checked here.
        for family in manifest["families"]:
            _require(family, ("name", "index", "content_hash", "data_digest", "geometry_version"))
    return dict(manifest)


def _index(build: Path, manifest: Mapping[str, Any], family: Family) -> tuple[bytes, Any]:
    """A family's index, checked against the manifest, this checkout's data and the layout."""
    entries = {f["name"]: f for f in manifest["families"]}
    if family.name not in entries:
        raise Refused(f"{build}: the build has no {family.name} family")
    entry = entries[family.name]
    if entry["index"] != family.index:
        raise Refused(f"{build}: the {family.name} index is {entry['index']}, not {family.index}")
    data = (build / family.index).read_bytes()
    digest = data_digest(family.name)
    with _document(family.index):
        text = data.decode("utf-8")
        doc = json.loads(text)
        if not isinstance(doc, dict):
            raise TypeError("not a JSON object")
        if doc.get("format") != family.format or doc.get("format_version") != family.format_version:
            raise Refused(f"{family.index}: not format {family.format} {family.format_version}")
        if (
            content_hash(text) != doc["content_hash"]
            or doc["content_hash"] != entry["content_hash"]
        ):
            raise Refused(f"{family.index}: content_hash does not match its text or the manifest")
        if doc["neurodevices_version"] != __version__:
            raise Refused(f"{family.index}: neurodevices {doc['neurodevices_version']}")
        if doc["data_digest"] != digest or entry["data_digest"] != digest:
            raise Refused(
                f"{family.index}: data digest {doc['data_digest']}, this checkout's "
                f"{family.name} data is {digest}"
            )
    return data, doc


def _family_files(
    build: Path, manifest: Mapping[str, Any], family: Family
) -> tuple[dict[str, str], dict[str, Any]]:
    """The family's files (package path to build path) and its entry of the package manifest."""
    _, doc = _index(build, manifest, family)
    root = family.index.rpartition("/")[0]
    target_root = family.target.rpartition("/")[0]
    by_build = {f["path"]: f for f in manifest["files"]}
    files = {family.target: family.index}

    def add(relative: Any, sha256: str | None = None) -> None:
        _relative(relative, family.index)
        source = f"{root}/{relative}" if root else relative
        if source not in by_build or (sha256 is not None and by_build[source]["sha256"] != sha256):
            raise Refused(f"{family.index} names {relative}, which the build does not have")
        files[f"{target_root}/{relative}"] = source

    with _document(family.index):
        if family.name == "coils":
            # Coil meshes are drawn at the build's fixed coil resolution, not at --resolution.
            if doc["mesh_resolution"] != COIL_RESOLUTION:
                raise Refused(
                    f"{family.index}: coil meshes of resolution {doc['mesh_resolution']}, "
                    f"not {COIL_RESOLUTION}"
                )
            for coil in doc["coils"]:
                if coil["drawing"]["geometry"] is None:
                    continue
                obj = coil["drawing"]["files"].get("obj", [])
                if not any(p.endswith(".obj") for p in obj):
                    raise Refused(f"{family.index}: coil {coil['id']} is drawn but has no OBJ file")
                for relative in obj:
                    add(relative)
            mesh = {
                "format": "obj",
                "version": None,
                "resolution": doc["mesh_resolution"],
                "folder": f"{target_root}/export/obj/",
                "count": sum(p.endswith(".obj") for p in files),
            }
        else:
            resolution = doc["mesh"]["resolution"]
            if resolution != RESOLUTION:
                raise Refused(
                    f"{family.index}: meshes of resolution {resolution}, not {RESOLUTION} "
                    f"(python -m neurodevices.build OUT --resolution {RESOLUTION})"
                )
            for item in doc[family.items]:
                add(item["mesh"]["file"], item["mesh"]["sha256"])
            mesh = {
                "format": doc["mesh"]["format"],
                "version": doc["mesh"]["version"],
                "resolution": resolution,
                "folder": f"{target_root}/meshes/",
                "count": len(doc[family.items]),
            }
        entry = {
            "index": family.target,
            "format": doc["format"],
            "format_version": doc["format_version"],
            "schema_version": doc["schema_version"],
            "geometry_version": next(
                f["geometry_version"] for f in manifest["families"] if f["name"] == family.name
            ),
            "count": len(doc[family.items]),
            "data_digest": doc["data_digest"],
            "content_hash": doc["content_hash"],
            "mesh": mesh,
            "fixtures": [],
        }
    if family.fixture is not None and family.fixture_target is not None:
        if family.fixture not in by_build:
            raise Refused(f"{build}: no {family.fixture} (built from other {family.name} files?)")
        files[family.fixture_target] = family.fixture
        entry["fixtures"].append(family.fixture_target)
    return files, entry


def package_json(version: str, families: Sequence[str]) -> dict[str, Any]:
    """``package.json``: name, version, licence, the shipped ``files`` and the ``exports``."""
    exports: dict[str, Any] = {
        ".": {"types": "./index.d.ts"},
        "./package.json": "./package.json",
        "./manifest.json": "./manifest.json",
    }
    folders = []
    for name in families:
        family = FAMILY_LAYOUT[name]
        folder = family.target.rpartition("/")[0]
        folders.append(f"{folder}/")
        exports[f"./{family.target}"] = f"./{family.target}"
        meshes = "export/obj" if name == "coils" else "meshes"
        exports[f"./{folder}/{meshes}/*"] = f"./{folder}/{meshes}/*"
    if any(FAMILY_LAYOUT[n].fixture for n in families):
        folders.append("fixtures/")
        exports["./fixtures/*"] = "./fixtures/*"
    return {
        "name": NAME,
        "version": version,
        "description": "Open, sourced specifications of neurotechnology devices (DBS, sEEG and "
        "ECoG electrodes, TMS coils and more) as JSON indexes and meshes, from NeuroDevices. "
        "Research and education only, not for clinical use.",
        "keywords": ["deep brain stimulation", "DBS", "sEEG", "ECoG", "TMS", "electrode", "mesh"],
        "homepage": REPOSITORY,
        "bugs": f"{REPOSITORY}/issues",
        "repository": {"type": "git", "url": f"git+{REPOSITORY}.git"},
        "license": "BSD-3-Clause",
        "author": "Jan Philipp Payonk",
        "type": "module",
        "sideEffects": False,
        "types": "./index.d.ts",
        "exports": exports,
        "files": ["README.md", "LICENSE", "index.d.ts", "manifest.json", *folders],
    }


def readme(version: str, entries: Mapping[str, Mapping[str, Any]]) -> str:
    """The package's short ``README.md``."""
    lines = [
        "# @netstim/neurodevices",
        "",
        "Specifications of DBS and sEEG leads, cortical strips and grids (ECoG) and TMS coils "
        f"from [NeuroDevices]({REPOSITORY}) {version}: each family's index (JSON) and the mesh "
        f"files it names, built at {RESOLUTION} facets around a circle.",
        "",
        "> Research and education only, not for clinical use. The manufacturer's documentation "
        "is authoritative.",
        "",
        "```sh",
        "npm install @netstim/neurodevices",
        "```",
        "",
        "The Python package of the same version is `pip install neurodevices`; both come from "
        "the same device files and carry the same data digests.",
        "",
        "| Family | Index | Meshes | Data digest |",
        "| --- | --- | --- | --- |",
    ]
    for name, entry in entries.items():
        mesh = entry["mesh"]
        lines.append(
            f"| {name} ({entry['count']}) | `{entry['index']}` | `{mesh['folder']}` "
            f"({mesh['format']}) | `{entry['data_digest']}` |"
        )
    lines += [
        "",
        "```js",
        'import manifest from "@netstim/neurodevices/manifest.json" with { type: "json" };',
        *(
            [
                'import leads from "@netstim/neurodevices/leads/leads.json" with { type: "json" };',
                "// leads.leads[i].mesh.file is relative to leads.json: leads/meshes/<id>.ndlm",
            ]
            if "leads" in entries
            else []
        ),
        "```",
        "",
        "`manifest.json` lists every file with its sha256 and each family's format versions, "
        "data digest and content hash; `index.d.ts` has the documents' types. The formats are "
        f"described in [docs/formats.md]({REPOSITORY}/blob/main/docs/formats.md).",
        "",
        "The values are transcribed by hand from public documents and can be wrong: every device "
        "file names its sources, so check a value there before relying on it. The code, the "
        "device data and everything built from them are under the BSD 3-Clause licence "
        "(`LICENSE`) and come without warranty of any kind.",
        "",
        "© 2026 Network Stimulation Laboratory (netstim).",
        "",
    ]
    return "\n".join(lines)


def _schemas(families: Iterable[str]) -> dict[str, Any]:
    folder = resource_files("neurodevices") / "schema"
    return {
        name: json.loads((folder / npm_types.FAMILY_TYPES[name][0]).read_text(encoding="utf-8"))
        for name in families
    }


def build_package(build: Path, out: Path, families: Iterable[str] | None = None) -> dict[str, Any]:
    """Write the package of ``build`` into ``out`` (new or empty); return its manifest."""
    manifest = check_build(build)
    built = [f["name"] for f in manifest["families"]]
    if families is None:
        chosen = built
    else:
        wanted = {n.strip() for n in families if n.strip()}
        if not wanted or wanted - set(FAMILIES):
            raise Refused(f"--families: name some of {', '.join(FAMILIES)}")
        if missing := sorted(wanted - set(built)):
            raise Refused(f"{build}: the build has no {', '.join(missing)} family")
        chosen = [n for n in FAMILIES if n in wanted]
    version = npm_version(__version__)
    copies: dict[str, str] = {}
    entries: dict[str, dict[str, Any]] = {}
    for name in chosen:
        files, entries[name] = _family_files(build, manifest, FAMILY_LAYOUT[name])
        copies.update(files)
    header = (
        f"// Types of the documents of {NAME} {version}, generated by NeuroDevices'\n"
        "// tools/npm/build_npm.py from the JSON Schemas in src/neurodevices/schema/.\n"
    )
    added = {
        "package.json": (json.dumps(package_json(version, chosen), indent=2) + "\n").encode(),
        "README.md": readme(__version__, entries).encode("utf-8"),
        "LICENSE": (REPO / "LICENSE").read_bytes(),
        "index.d.ts": npm_types.declarations(_schemas(chosen), header).encode("utf-8"),
    }
    contents = {path: (build / source).read_bytes() for path, source in copies.items()}
    contents.update(added)
    listed = [
        {"path": p, "sha256": _sha256(contents[p]), "bytes": len(contents[p]),
         "build": copies.get(p)}
        for p in sorted(contents)
    ]  # fmt: skip
    package_manifest = {
        "format": PACKAGE_FORMAT,
        "format_version": PACKAGE_FORMAT_VERSION,
        "name": NAME,
        "version": version,
        "neurodevices_version": __version__,
        "families": entries,
        "files_sha256": files_hash(listed),
        "files": listed,
    }
    contents["manifest.json"] = (json.dumps(package_manifest, indent=1) + "\n").encode()
    if out.exists() and any(out.iterdir()):
        raise Refused(f"{out} is not empty")
    _write(out, contents)
    return package_manifest


def _write(out: Path, contents: Mapping[str, bytes]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    targets = {path: _inside(out, _relative(path, "the package")) for path in contents}
    folders = {out}
    for path in sorted(contents):
        target = targets[path]
        target.parent.mkdir(parents=True, exist_ok=True)
        folders.update(p for p in target.parents if out in (p, *p.parents))
        target.write_bytes(contents[path])
        target.chmod(0o644)
        os.utime(target, (MTIME, MTIME))
    for folder in sorted(folders, key=lambda p: -len(p.parts)):
        folder.chmod(0o755)
        os.utime(folder, (MTIME, MTIME))


def check_package(folder: Path) -> dict[str, Any]:
    """The manifest of a package folder written by :func:`build_package`, after checking that
    the folder holds exactly its files (and ``manifest.json``) with their sizes and sha256."""
    manifest = _read_json(folder / "manifest.json")
    if not isinstance(manifest, dict) or manifest.get("format") != PACKAGE_FORMAT:
        raise Refused(f"{folder}: not an npm package folder written by build_npm.py")
    _no_links(folder)
    with _document(folder / "manifest.json"):
        listed = manifest["files"]
        if files_hash(listed) != manifest["files_sha256"]:
            raise Refused(f"{folder / 'manifest.json'}: files_sha256 does not match its file list")
        paths = [_relative(e["path"], folder / "manifest.json") for e in listed]
        present = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
        if present != sorted([*paths, "manifest.json"]):
            raise Refused(f"{folder}: the files differ from manifest.json's list")
        for entry in listed:
            data = _inside(folder, entry["path"]).read_bytes()
            if len(data) != entry["bytes"] or _sha256(data) != entry["sha256"]:
                raise Refused(f"{folder}: {entry['path']} differs from manifest.json")
        package = _read_json(folder / "package.json")
        if not isinstance(package, dict) or (package.get("name"), package.get("version")) != (
            manifest["name"],
            manifest["version"],
        ):
            raise Refused(f"{folder}: package.json and manifest.json name different packages")
        _require(manifest, ("version", "neurodevices_version", "families"))
    return dict(manifest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("build", type=Path, help="python -m neurodevices.build output")
    parser.add_argument("out", type=Path, help="the package folder (new or empty)")
    parser.add_argument("--families", help="families to package (default: those built)")
    args = parser.parse_args(argv)
    families = args.families.split(",") if args.families is not None else None
    try:
        manifest = build_package(args.build, args.out, families)
    except Refused as error:
        print(f"build_npm: {error}", file=sys.stderr)
        return 1
    total = sum(f["bytes"] for f in manifest["files"])
    summary = ", ".join(f"{n} {e['count']}" for n, e in manifest["families"].items())
    print(
        f"{NAME} {manifest['version']}: {summary}; {len(manifest['files']) + 1} files, "
        f"{total / 1e6:.2f} MB -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
