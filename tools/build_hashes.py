"""The sha256 of every file of the default mesh build, to check that every platform writes the
same files.

    python tools/build_hashes.py record         rebuild and write tests/fixtures/build_hashes.json
    python tools/build_hashes.py check [BUILD]  compare a build (or a fresh one) with the file
    python tools/build_hashes.py compare A B    compare two builds' meshes and JSON by value

The build is ``python -m neurodevices.build OUT --formats ply,stl,glb``: every family's index,
meshes and exports, and the placement fixtures. ``manifest.json`` is left out: it records the
installed library versions, which are not output.

The record also holds the ``.ndam`` bytes of a few arrays meshed as placement bends them
(:data:`BENT_ARRAYS`, ``max_edge_mm`` :data:`BENT_EDGE_MM`): not in the build, and the meshes
whose triangles hang most on the last bit of an angle. ``record`` and a fresh ``check`` mesh
them with the installed package.

The record also holds each family's data digest and a sha256 of its geometry: the meshes
(``meshes/``, ``grids/meshes/``, the coils' PLY files), the placement cases and, for the
arrays, the bent meshes, read by value, so that a new package version or a reworded README
line leaves it as it is. ``record`` refuses to write when a family's geometry changed but its
data digest did not: the change then needs a bump of ``GEOMETRY_VERSIONS[family]``.

Every file is compared byte for byte, except the normals of STL and GLB: they are hashed rounded
to multiples of 2^-20 (about 1e-6), with -0 as 0. numpy's SIMD code paths differ between CPUs
in the last bits of a cross product, so a normal component that is exactly 0 comes out as 0 or
as a residual of about 1e-17 (measured: a build with AVX-512 switched off,
``NPY_DISABLE_CPU_FEATURES=X86_V4``, differs from one with it in 102 of 102 GLB files, only
there and only by such residuals). Positions, triangles, part labels and headers stay byte for
byte. ``compare`` tells rounding (values within ``--tolerance``) from a real difference; CI runs
it when ``check`` fails on macOS or Windows, against the Linux build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from format_readers import (
    glb_normals,
    glb_parts,
    read_arraymesh,
    read_glb,
    read_leadmesh,
    read_ply,
    read_stl,
)
from neurodevices import FAMILIES

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "build_hashes.json"
FORMATS = ("ply", "stl", "glb")
LEFT_OUT = {"manifest.json"}
#: The largest grid, and the Ad-Tech TS, DIXI and PMT 2110 strips with the most tied angles.
BENT_ARRAYS = ("pmt_2110tx_64_051", "adtech_ts08r_ap10x_0w6", "dixi_302654_000", "pmt_2110_12_003")
#: ``conform_array``'s default.
BENT_EDGE_MM = 2.0
#: Each family's index file in the build, which carries its ``data_digest``.
INDEXES = {"leads": "leads.json", "grids": "grids/arrays.json", "coils": "coils/coils.json"}
#: Each family's geometry in the build: its meshes (a folder, ending in ``/``) and placement cases.
GEOMETRY = {
    "leads": ("meshes/", "placement_cases.json"),
    "grids": ("grids/meshes/", "grids/placement_cases.json"),
    "coils": ("coils/export/ply/",),
}


def build(out: Path) -> None:
    """``python -m neurodevices.build out --formats ply,stl,glb`` with the installed package."""
    subprocess.run(
        [sys.executable, "-m", "neurodevices.build", str(out), "--formats", ",".join(FORMATS)],
        check=True,
        stdout=subprocess.DEVNULL,
    )


#: Normals are hashed rounded to multiples of this (see the module's docstring).
NORMAL_STEP = 2.0**-20


def _rounded(normals: NDArray[Any]) -> NDArray[np.float32]:
    return (np.round(normals.astype(np.float64) / NORMAL_STEP) * NORMAL_STEP + 0.0).astype("<f4")


def comparable_bytes(path: Path) -> bytes:
    """The file's bytes, the normals of an STL or GLB rounded (:data:`NORMAL_STEP`)."""
    data = path.read_bytes()
    if path.suffix == ".stl":
        (count,) = np.frombuffer(data, "<u4", 1, 80)
        record = np.dtype([("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attr", "<u2")])
        rows = np.frombuffer(data, record, count, 84).copy()
        rows["normal"] = _rounded(rows["normal"])
        return data[:84] + rows.tobytes()
    if path.suffix == ".glb":
        (json_length,) = np.frombuffer(data, "<u4", 1, 12)
        document = json.loads(data[20 : 20 + json_length])
        at = 20 + int(json_length) + 8
        out = bytearray(data)
        for mesh in document["meshes"]:
            for primitive in mesh["primitives"]:
                accessor = document["accessors"][primitive["attributes"]["NORMAL"]]
                view = document["bufferViews"][accessor["bufferView"]]
                start = at + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
                n = 3 * accessor["count"]
                values = np.frombuffer(data, "<f4", n, start)
                out[start : start + 4 * n] = _rounded(values).tobytes()
        return bytes(out)
    return data


def hashes(folder: Path, *, raw: bool = False) -> dict[str, str]:
    """Path relative to ``folder`` (``/``-separated) -> sha256 of every file but ``LEFT_OUT``:
    of its bytes with ``raw``, else of :func:`comparable_bytes`."""
    found = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        if path.is_file() and rel not in LEFT_OUT:
            data = path.read_bytes() if raw else comparable_bytes(path)
            found[rel] = hashlib.sha256(data).hexdigest()
    return found


def bent_meshes() -> dict[str, bytes]:
    """Array id -> its ``.ndam`` file meshed with ``max_edge_mm`` :data:`BENT_EDGE_MM` by the
    installed package, for each of :data:`BENT_ARRAYS`."""
    from neurodevices.grids import get_array
    from neurodevices.grids.export import arraymesh_bytes
    from neurodevices.grids.mesh import DEFAULT_RESOLUTION, array_mesh

    found = {}
    for array_id in BENT_ARRAYS:
        parts = array_mesh(get_array(array_id), max_edge_mm=BENT_EDGE_MM)
        found[array_id] = arraymesh_bytes(array_id, parts, resolution=DEFAULT_RESOLUTION)
    return found


def bent_hashes(meshes: dict[str, bytes] | None = None) -> dict[str, str]:
    """Array id -> sha256 of its bent ``.ndam`` file (:func:`bent_meshes`)."""
    meshes = bent_meshes() if meshes is None else meshes
    return {array_id: hashlib.sha256(data).hexdigest() for array_id, data in meshes.items()}


def geometry_bytes(name: str, data: bytes) -> bytes:
    """What of a mesh or placement file is geometry: a mesh's header without its format version
    and its parts' names, vertices and faces; a PLY's vertices, faces and part labels; a
    placement file's JSON without its README."""
    out = [name.encode()]
    if name.endswith((".ndlm", ".ndam")):
        header, parts = (read_leadmesh if name.endswith(".ndlm") else read_arraymesh)(data)
        head = {k: v for k, v in header.items() if k not in ("version", "parts")}
        out.append(json.dumps(head, sort_keys=True).encode())
        for p in parts:
            out += [p.name.encode(), p.vertices.astype("<f8").tobytes()]
            out.append(p.faces.astype("<i8").tobytes())
    elif name.endswith(".ply"):
        comments, vertices, faces, part = read_ply(data)
        out += [line.encode() for line in comments if line.startswith("part ")]
        out += [vertices.astype("<f8").tobytes(), faces.astype("<i8").tobytes()]
        out.append(np.asarray(part).astype("<i8").tobytes())
    elif name.endswith(".json"):
        document = {k: v for k, v in json.loads(data).items() if k != "README"}
        out.append(json.dumps(document, sort_keys=True).encode())
    else:
        raise ValueError(f"{name}: not a mesh or placement file")
    return b"\0".join(out)


def geometry_hashes(folder: Path, bent: dict[str, bytes]) -> dict[str, str]:
    """Family -> sha256 of its geometry in the build in ``folder`` (:data:`GEOMETRY`, by
    :func:`geometry_bytes`); the arrays' includes the ``bent`` meshes."""
    files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    found = {}
    for family in FAMILIES:
        digest = hashlib.sha256()
        for rel in files:
            if any(rel.startswith(g) if g.endswith("/") else rel == g for g in GEOMETRY[family]):
                digest.update(
                    hashlib.sha256(geometry_bytes(rel, (folder / rel).read_bytes())).digest()
                )
        if family == "grids":
            for array_id, data in bent.items():
                digest.update(hashlib.sha256(geometry_bytes(f"{array_id}.ndam", data)).digest())
        found[family] = digest.hexdigest()
    return found


def record_of(folder: Path) -> dict[str, Any]:
    index = json.loads((folder / "leads.json").read_text(encoding="utf-8"))
    digests = {
        family: json.loads((folder / path).read_text(encoding="utf-8"))["data_digest"]
        for family, path in INDEXES.items()
    }
    bent = bent_meshes()
    return {
        "about": "sha256 of each file of `python -m neurodevices.build OUT --formats ply,stl,glb`"
        " but manifest.json, the normals of STL and GLB rounded to multiples of 2^-20; in bent,"
        " of the .ndam bytes of arrays meshed with that max_edge_mm; in geometry, of each"
        " family's meshes and placement cases by value; written by tools/build_hashes.py record",
        "formats": list(FORMATS),
        "neurodevices_version": index["neurodevices_version"],
        "data_digest": index["data_digest"],
        "data_digests": digests,
        "geometry": geometry_hashes(folder, bent),
        "files": hashes(folder),
        "bent": {"max_edge_mm": BENT_EDGE_MM, "arrays": bent_hashes(bent)},
    }


def unbumped(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """The families whose geometry differs between the records ``old`` and ``new`` while their
    data digest does not, one line each; none if ``old`` has no geometry yet."""
    if "geometry" not in old or "data_digests" not in old:
        return []
    return [
        f"{family}: meshes or placements changed but the data digest did not;"
        f" bump GEOMETRY_VERSIONS[{family!r}]"
        for family in FAMILIES
        if old["data_digests"].get(family) == new["data_digests"][family]
        and old["geometry"].get(family) != new["geometry"][family]
    ]


def differences(folder: Path, recorded: dict[str, Any]) -> list[str]:
    """What differs between the build in ``folder`` and ``recorded``, one line each."""
    want: dict[str, str] = recorded["files"]
    have = hashes(folder)
    lines = [f"missing: {p}" for p in sorted(set(want) - set(have))]
    lines += [f"not recorded: {p}" for p in sorted(set(have) - set(want))]
    lines += [f"differs: {p}" for p in sorted(set(want) & set(have)) if want[p] != have[p]]
    return lines


def bent_differences(recorded: dict[str, Any]) -> list[str]:
    """The arrays whose bent mesh (:func:`bent_hashes`) differs from ``recorded``."""
    want: dict[str, str] = recorded["bent"]["arrays"]
    have = bent_hashes()
    return [
        f"bent differs: {a}" for a in sorted(set(want) | set(have)) if want.get(a) != have.get(a)
    ]


# --- by value ---------------------------------------------------------------------------------


def _arrays(path: Path) -> Iterator[tuple[str, NDArray[Any]]]:
    """The named arrays a mesh file holds, read with the independent readers the tests use."""
    data = path.read_bytes()
    if path.suffix in (".ndlm", ".ndam"):
        header, parts = (read_leadmesh if path.suffix == ".ndlm" else read_arraymesh)(data)
        yield "header", np.array([json.dumps({**header, "parts": None}, sort_keys=True)])
        for i, p in enumerate(parts):
            yield f"part {i} vertices", p.vertices
            yield f"part {i} faces", p.faces
    elif path.suffix == ".ply":
        comments, vertices, faces, part = read_ply(data)
        yield "comments", np.array(comments)
        yield "vertices", vertices
        yield "faces", faces
        yield "parts", np.asarray(part)
    elif path.suffix == ".stl":
        stl_header, stl_normals, corners = read_stl(data)
        yield "header", np.array([stl_header.hex()])
        yield "normals", stl_normals
        yield "corners", corners
    elif path.suffix == ".glb":
        document, blob = read_glb(data)
        meshes, normals = glb_parts(document, blob), glb_normals(document, blob)
        for i, (p, n) in enumerate(zip(meshes, normals, strict=True)):
            yield f"mesh {i} vertices", p.vertices
            yield f"mesh {i} faces", p.faces
            yield f"mesh {i} normals", n
    else:
        raise ValueError(f"{path}: not a mesh file")


def _json_diff(a: Any, b: Any, where: str, tol: float) -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return [f"{where}: keys differ"]
        return [
            line
            for k in a
            if k not in ("sha256", "content_hash")  # follow from the bytes compared elsewhere
            for line in _json_diff(a[k], b[k], f"{where}.{k}", tol)
        ]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{where}: lengths differ"]
        pairs = enumerate(zip(a, b, strict=True))
        return [line for i, (x, y) in pairs for line in _json_diff(x, y, f"{where}[{i}]", tol)]
    if isinstance(a, float) and isinstance(b, float):
        return [] if abs(a - b) <= tol else [f"{where}: {a!r} != {b!r}"]
    return [] if a == b else [f"{where}: {a!r} != {b!r}"]


def compare(a: Path, b: Path, tol: float) -> list[str]:
    """Each file of two builds whose bytes differ, compared by value: structure and integers
    exactly, floats within ``tol``. Lines starting with ``REAL`` are differences beyond that."""
    ha, hb = hashes(a, raw=True), hashes(b, raw=True)
    lines = [f"REAL only in one build: {p}" for p in sorted(set(ha) ^ set(hb))]
    for rel in sorted(set(ha) & set(hb)):
        if ha[rel] == hb[rel]:
            continue
        if rel.endswith(".json"):
            found = _json_diff(
                json.loads((a / rel).read_text("utf-8")),
                json.loads((b / rel).read_text("utf-8")),
                rel,
                tol,
            )
            lines += [f"REAL {line}" for line in found] or [f"float noise: {rel}"]
            continue
        worst = 0.0
        real = []
        for (name, x), (_, y) in zip(_arrays(a / rel), _arrays(b / rel), strict=True):
            if x.shape != y.shape or x.dtype.kind != y.dtype.kind:
                real.append(f"{name}: shape {x.shape} != {y.shape}")
            elif x.dtype.kind == "f":
                worst = max(worst, float(np.abs(x - y).max(initial=0.0)))
            elif not np.array_equal(x, y):
                real.append(f"{name}: values differ")
        if worst > tol:
            real.append(f"floats differ by up to {worst:.3g}")
        lines += [f"REAL {rel}: {r}" for r in real] or [f"float noise: {rel} (max {worst:.3g})"]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="rebuild and write the recorded hashes")
    rec.add_argument("--out", type=Path, default=FIXTURE)
    chk = sub.add_parser("check", help="compare a build (default: a fresh one) with the record")
    chk.add_argument("build", type=Path, nargs="?")
    chk.add_argument("--record", type=Path, default=FIXTURE)
    cmp_ = sub.add_parser("compare", help="compare two builds by value")
    cmp_.add_argument("a", type=Path)
    cmp_.add_argument("b", type=Path)
    cmp_.add_argument("--tolerance", type=float, default=1e-5, help="mm (default 1e-5)")
    args = parser.parse_args(argv)

    if args.command == "compare":
        lines = compare(args.a, args.b, args.tolerance)
        print("\n".join(lines) or "the builds are byte-identical")
        return 1 if any(line.startswith("REAL") for line in lines) else 0
    with tempfile.TemporaryDirectory() as tmp:
        folder = getattr(args, "build", None)
        if folder is None:
            folder = Path(tmp) / "build"
            build(folder)
        if args.command == "record":
            record = record_of(folder)
            if args.out.exists():
                refused = unbumped(json.loads(args.out.read_text(encoding="utf-8")), record)
                if refused:
                    print("\n".join(refused), file=sys.stderr)
                    return 1
            args.out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
            print(f"{len(hashes(folder))} files -> {args.out}")
            return 0
        recorded = json.loads(args.record.read_text(encoding="utf-8"))
        lines = differences(folder, recorded)
        done = f"all {len(recorded['files'])} files"
        if args.build is None:
            lines += bent_differences(recorded)
            done += f" and {len(recorded['bent']['arrays'])} bent meshes"
        print("\n".join(lines) or f"{done} as recorded")
        return 1 if lines else 0


if __name__ == "__main__":
    raise SystemExit(main())
