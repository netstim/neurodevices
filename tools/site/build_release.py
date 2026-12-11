"""Write the release archives of a build and its renders, and their checksums.

    python tools/site/build_release.py BUILD_DIR RENDER_DIR OUT [--site SITE_DIR]

One zip per family and folder of the build: for the leads ``neurodevices-<version>-step.zip``
holds ``step/<id>.step`` and ``-index.zip`` the files at the build's top, for the cortical arrays
``-grids-step.zip`` holds ``grids/step/<id>.step`` and ``-grids-index.zip`` ``grids/arrays.json``,
for the TMS coils ``-coils-glb.zip`` holds ``coils/glb/<id>.glb`` and ``-coils-index.zip``
``coils/coils.json``. One per family and look of the renders (``-pictures-<look>.zip``,
``-grids-pictures-<look>.zip``, ``-coils-pictures-<look>.zip``),
and ``SHA256SUMS`` (``sha256sum -c`` reads it). Unpacked in one place, the archives give the
layout ``build_site.py --downloads link`` points to. With
``--site``, also ``-site.zip``: a site written by ``build_site.py``, under ``site/``, for the
Pages workflow (``.github/workflows/pages.yml``). The archives are deterministic: the same
inputs give the same bytes. ``OUT`` must not exist or be empty.

The build must match its ``manifest.json``, be of this checkout's version and device data, and
have every default format that needs no extra written for every device (:func:`check_build`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import build_site
from ndsite.data import BuildMismatch, build_families, read_manifest, verify_build
from ndsite.release import archive_name, build_groups, picture_groups, write_zip

from neurodevices import __version__, data_digest
from neurodevices.build import select_exporters

#: What every device of a release has: the default formats that need no extra.
REQUIRED = tuple(e.name for e in select_exporters(None) if e.extra is None)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def check_build(build: Path) -> dict[str, Any]:
    """The build's manifest, after checking that the build is one to release: it matches its
    manifest (:func:`~ndsite.data.verify_build`), every format of :data:`REQUIRED` is written
    for every device, and it is of this checkout's version and data digests; else
    :class:`~ndsite.data.BuildMismatch`."""
    manifest = read_manifest(build)
    verify_build(build, manifest, REQUIRED)
    errors = [
        f"{f['name']}: data digest {str(f.get('data_digest'))[:12]}, this checkout's is "
        f"{data_digest(f['name'])[:12]}"
        for f in manifest["families"]
        if f.get("data_digest") != data_digest(f["name"])
    ]
    if manifest.get("neurodevices_version") != __version__:
        errors.append(f"neurodevices {manifest.get('neurodevices_version')}, this is {__version__}")
    if errors:
        raise BuildMismatch(f"{build} is not a build of this checkout:\n  " + "\n  ".join(errors))
    return manifest


def build_release(
    build: Path, renders: Path | None, out: Path, site: Path | None = None
) -> dict[str, int]:
    """Write the archives and ``SHA256SUMS`` to ``out``; return each archive's bytes."""
    manifest = check_build(build)
    version = str(manifest["neurodevices_version"])
    indexes = {
        family: json.loads((build / family.index).read_text(encoding="utf-8"))
        for family in build_families(manifest)
    }
    if site is not None and not (site / build_site.MARKER).is_file():
        raise SystemExit(f"{site}: not a site written by build_site.py (no {build_site.MARKER})")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    groups = build_groups(build)
    if renders is not None:
        for family, index in indexes.items():
            ids = {item["id"] for item in index[family.items]}
            groups.update(picture_groups(renders, ids, family))
    if site is not None:
        groups["site"] = [
            (f"site/{p.relative_to(site).as_posix()}", p)
            for p in sorted(site.rglob("*"))
            if p.is_file()
        ]
    sizes: dict[str, int] = {}
    sums = []
    for group in sorted(groups):
        path = out / archive_name(version, group)
        write_zip(path, groups[group])
        sizes[path.name] = path.stat().st_size
        sums.append(f"{_sha256(path)}  {path.name}\n")
    (out / "SHA256SUMS").write_text("".join(sums), encoding="ascii", newline="\n")
    return sizes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("build", type=Path, help="python -m neurodevices.build output")
    parser.add_argument("renders", type=Path, nargs="?", help="tools/render/render.py output")
    parser.add_argument("out", type=Path, help="folder for the archives (new or empty)")
    parser.add_argument("--site", type=Path, help="build_site.py output to archive as -site.zip")
    args = parser.parse_args(argv)
    if args.renders is not None and not args.renders.is_dir():
        parser.error(f"{args.renders}: not a folder")
    start = time.monotonic()
    try:
        sizes = build_release(args.build, args.renders, args.out, args.site)
    except BuildMismatch as exc:
        print(exc, file=sys.stderr)
        return 1
    for name, n in sizes.items():
        print(f"{n / 1e6:9.2f} MB  {name}")
    print(f"{sum(sizes.values()) / 1e6:9.2f} MB in {time.monotonic() - start:.0f} s -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
