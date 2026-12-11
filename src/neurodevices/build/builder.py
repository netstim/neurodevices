"""The build: every chosen family's files and the manifest, written into a folder at once."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from neurodevices import FAMILIES, __version__
from neurodevices.build.families import BRAINDEER_RESOLUTION, BUILDERS, Run
from neurodevices.build.formats import EXPORTERS, Exporter, MissingExtra, select_exporters
from neurodevices.build.manifest import (
    MANIFEST_FORMAT_VERSION,
    exporter_digest,
    files_hash,
    format_entry,
    sha256,
)
from neurodevices.leads.mesh import DEFAULT_RESOLUTION


class Incomplete(Exception):
    """A build with ``complete`` set in which a format has no file for some devices; nothing
    was written."""


def select_families(names: Iterable[str] | None = None) -> list[str]:
    """The device families to build, in :data:`neurodevices.FAMILIES` order: ``names``, or all
    when ``None``. Raises ``ValueError`` for an unknown name or when ``names`` names none."""
    if names is None:
        return list(FAMILIES)
    wanted = {n.strip() for n in names if n.strip()}
    if not wanted:
        raise ValueError("no family named; leave out --families for all of them")
    if unknown := sorted(wanted - set(FAMILIES)):
        raise ValueError(f"unknown famil(ies) {unknown}; known: {list(FAMILIES)}")
    return [f for f in FAMILIES if f in wanted]


def build(
    out: Path,
    *,
    resolution: int = BRAINDEER_RESOLUTION,
    export_resolution: int = DEFAULT_RESOLUTION,
    formats: Iterable[str] | None = None,
    families: Iterable[str] | None = None,
    complete: bool = False,
    exporters: Sequence[Exporter] = EXPORTERS,
    seconds: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Write every output into ``out`` and return the manifest.

    The build is written into a new folder beside ``out`` and replaces ``out`` only when it is
    complete, so ``out`` holds exactly the files the manifest lists, from one build. ``out``
    must not exist, be empty or hold an earlier build (a ``manifest.json`` of format
    ``neurodevices.build``); else ``FileExistsError``.

    ``families`` are the device families to build (:func:`select_families`; default all). Each
    family's index and meshes (``resolution`` facets around a circle) are always written. Of
    ``exporters``, those :func:`select_exporters` picks from ``formats`` run, at
    ``export_resolution`` for meshes. A format that has no file for some devices
    (:class:`NotExported`) has the status ``partial``, or with ``complete`` set raises
    :class:`Incomplete` and leaves ``out`` alone; any other exception from a writer stops the
    build. A selected exporter whose optional dependencies are missing is skipped with a note
    in the manifest, or, when ``formats`` names it, raises :class:`MissingExtra`. Raises
    ``ValueError`` for an unknown format or family name.

    ``seconds``, if given, receives each written format's run time (not in the manifest, which
    stays the same from build to build). A device's STEP file is made once, by the first format
    that needs it, and counted there.
    """
    chosen_families = select_families(families)
    chosen = {e.name for e in select_exporters(formats, exporters)}
    entries: dict[str, dict[str, Any]] = {}
    active: list[Exporter] = []
    for exporter in exporters:
        if exporter.name not in chosen:
            entries[exporter.name] = format_entry(exporter, "not selected", None)
        elif missing := exporter.missing():
            hint = f"needs {', '.join(missing)}"
            if exporter.extra:
                hint += f" (pip install 'neurodevices[{exporter.extra}]')"
            if formats is not None:
                raise MissingExtra(f"format {exporter.name!r} {hint}")
            entries[exporter.name] = format_entry(exporter, "skipped", hint)
        else:
            active.append(exporter)

    _check_replaceable(out)
    for exporter in exporters:  # the source the build runs, not as it may be when it ends
        exporter_digest(exporter)
    run = Run(active, chosen_families, resolution, export_resolution)
    family_entries = [BUILDERS[family](run) for family in chosen_families]
    for exporter in active:
        absent = run.missing[exporter.name]
        status = "partial" if any(absent.values()) else "written"
        entries[exporter.name] = format_entry(exporter, status, None, absent, chosen_families)
    if complete and (gaps := _gaps(run.missing)):
        raise Incomplete("\n".join(gaps))
    listed = [
        {"path": name, "sha256": sha256(data), "bytes": len(data)}
        for name, data in sorted(run.files.items())
    ]
    leads = next((f for f in family_entries if f["name"] == "leads"), {})
    manifest = {
        "format": "neurodevices.build",
        "format_version": MANIFEST_FORMAT_VERSION,
        "neurodevices_version": __version__,
        "data_digest": leads.get("data_digest"),
        "content_hash": leads.get("content_hash"),
        "families": family_entries,
        "files_sha256": files_hash(listed),
        "formats": [entries[e.name] for e in exporters],
        "files": listed,
    }
    run.files["manifest.json"] = (json.dumps(manifest, indent=1) + "\n").encode("utf-8")
    _write_folder(out, run.files)
    if seconds is not None:
        seconds.update(run.spent)
    return manifest


def _gaps(missing: Mapping[str, Mapping[str, Sequence[Mapping[str, str]]]]) -> list[str]:
    """``<format>: no file for <device>: <reason>``, one per device a format has no file for."""
    return [
        f"{name}: no file for {m['id']}: {m['reason']}"
        for name, by_family in missing.items()
        for devices in by_family.values()
        for m in devices
    ]


def _check_replaceable(out: Path) -> None:
    """Raise ``FileExistsError`` unless ``out`` is missing, empty or an earlier build."""
    if not out.exists() or (out.is_dir() and not any(out.iterdir())):
        return
    try:
        earlier = json.loads((out / "manifest.json").read_text("utf-8"))["format"]
    except (OSError, ValueError, KeyError, TypeError):
        earlier = None
    if earlier != "neurodevices.build":
        raise FileExistsError(f"{out} is neither empty nor an earlier build; not replacing it")


def _write_folder(out: Path, files: Mapping[str, bytes]) -> None:
    """Write ``files`` into a new folder beside ``out``, then put it in ``out``'s place."""
    out = out.absolute()
    out.parent.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(prefix=f".{out.name}.", suffix=".new", dir=out.parent))
    old = new.with_suffix(".old")
    try:
        for name, data in files.items():
            path = new / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        new.chmod(0o777 & ~_umask())  # mkdtemp's folder is the owner's only
        if out.exists():
            os.rename(out, old)
        os.rename(new, out)
    except BaseException:
        if old.exists() and not out.exists():
            os.rename(old, out)
        shutil.rmtree(new, ignore_errors=True)
        raise
    if old.exists():
        shutil.rmtree(old)


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask
