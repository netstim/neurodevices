"""``python -m neurodevices.build``: :func:`main`."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from neurodevices import FAMILIES
from neurodevices._loader import SpecError
from neurodevices.build.builder import Incomplete, build, select_families
from neurodevices.build.families import BRAINDEER_RESOLUTION
from neurodevices.build.formats import EXPORTERS, Exporter, MissingExtra, select_exporters
from neurodevices.build.manifest import COILS_ROOT, GRIDS_ROOT
from neurodevices.leads.mesh import DEFAULT_RESOLUTION


def _list_formats(exporters: Sequence[Exporter]) -> str:
    rows = []
    for e in exporters:
        flags = [] if e.default else ["on request"]
        if missing := e.missing():
            flags.append(f"needs {', '.join(missing)}")
        suffix = f" ({'; '.join(flags)})" if flags else ""
        rows.append(f"{e.name:8} {e.folder + '/':14} {e.description}{suffix}")
    return "\n".join(rows)


def _report(manifest: dict[str, Any], seconds: dict[str, float]) -> None:
    """Print each folder's size (and each format's run time, on its leads' folder or else its
    first family's), then each family's count and hash."""
    sizes: dict[str, int] = {}
    for entry in manifest["files"]:
        path = entry["path"].split("/")
        start = 1 if path[0] in (GRIDS_ROOT, COILS_ROOT) else 0  # grids/meshes, coils/export/ply
        head = path[start:]
        width = 2 if head[0] == "export" else 1
        group = "/".join(path[: start + width]) if len(head) > 1 else entry["path"]
        sizes[group] = sizes.get(group, 0) + entry["bytes"]
    folders = {e.folder: e.name for e in EXPORTERS}

    def format_of(group: str) -> str | None:
        return folders.get(group.removeprefix(f"{GRIDS_ROOT}/").removeprefix(f"{COILS_ROOT}/"))

    timed: dict[str, str] = {}
    for group in sorted(sizes, key=lambda g: g.split("/")[0] in (GRIDS_ROOT, COILS_ROOT)):
        if (name := format_of(group)) in seconds:
            timed.setdefault(name, group)
    for group, size in sorted(sizes.items()):
        name = format_of(group)
        spent = f" {seconds[name]:8.1f} s" if name and timed.get(name) == group else ""
        print(f"{group:24} {size / 1e6:8.2f} MB{spent}")
    for entry in manifest["formats"]:
        if entry["status"] == "skipped":
            print(f"skipped {entry['name']}: {entry['note']}")
    for family in manifest["families"]:
        name, count = family["name"], family["count"]
        print(f"{name}: {count} devices, content_hash {family['content_hash']}")
        if missing := len(family.get("no_geometry", ())):
            print(f"{name}: {missing} of {count} without geometry (reasons in manifest.json)")


def _resolution(text: str) -> int:
    """An argparse ``type``: facets around a circle, at least 3."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < 3:
        raise argparse.ArgumentTypeError(f"at least 3, not {value}")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    """Build into the folder the arguments name. A data or environment error, an unknown format
    or family, or a format without a file for some device prints ``error:`` lines on stderr and
    returns 1, and the output folder is left as it was; a malformed argument exits 2 through
    argparse."""
    parser = argparse.ArgumentParser(
        prog="python -m neurodevices.build",
        description="Write every device as meshes, CAD solids, drawings and tables into OUT "
        "(docs/formats.md describes each file).",
    )
    parser.add_argument("out", type=Path, nargs="?", metavar="OUT", help="output folder (created)")
    parser.add_argument(
        "--resolution",
        type=_resolution,
        default=BRAINDEER_RESOLUTION,
        metavar="N",
        help="facets around a circle in the viewer meshes (meshes/, grids/meshes/); "
        "default: %(default)s",
    )
    parser.add_argument(
        "--export-resolution",
        type=_resolution,
        default=DEFAULT_RESOLUTION,
        metavar="N",
        help="facets around a circle in the lead and array mesh exports (export/); "
        "default: %(default)s",
    )
    parser.add_argument(
        "--formats",
        help="comma-separated formats to build (see --list-formats), 'all' or 'none'; "
        "default: every format not marked 'on request'",
    )
    parser.add_argument("--list-formats", action="store_true", help="list the formats and exit")
    parser.add_argument(
        "--families",
        help=f"comma-separated device families to build ({', '.join(FAMILIES)}); default: all",
    )
    args = parser.parse_args(argv)
    if args.list_formats:
        print(_list_formats(EXPORTERS))
        return 0
    if args.out is None:
        parser.error("the output folder is required")
    formats = None if args.formats is None else args.formats.split(",")
    families = None if args.families is None else args.families.split(",")
    try:
        select_exporters(formats)
        select_families(families)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    seconds: dict[str, float] = {}
    try:
        manifest = build(
            args.out,
            resolution=args.resolution,
            export_resolution=args.export_resolution,
            formats=formats,
            families=families,
            complete=True,
            seconds=seconds,
        )
    except Incomplete as exc:
        for line in str(exc).splitlines():
            print(f"error: {line}", file=sys.stderr)
        print(f"error: {args.out} left as it was", file=sys.stderr)
        return 1
    except (SpecError, MissingExtra, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _report(manifest, seconds)
    return 0
