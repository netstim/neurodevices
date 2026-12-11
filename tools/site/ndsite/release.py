"""The release archives: one zip per family and format folder of a build, one per family and
look of the pictures.

Every archive holds its files under a folder of the format's name (``step/<id>.step``,
``pictures-studio-light/<id>/hero.png``), another family's under its root as well
(``grids/step/<id>.step``, ``coils/glb/<id>.glb``), so unpacking all of them in one place gives
the layout the site's ``link`` mode points to. The leads' archives are named by their folder
(``-step``, ``-index``, ``-pictures-<look>``); another family's carry its root first
(``-grids-step``, ``-coils-glb``), so a reader downloads only the family they need. The archives
are deterministic: entries sorted, every timestamp 1980-01-01 00:00, fixed permissions, no extra
fields.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from .data import FAMILIES, LEADS, Family, release_path, scan_renders
from .pictures import picture_folder, release_picture_path

__all__ = ["archive_name", "build_groups", "picture_groups", "write_zip"]

#: Files a format does not compress further: stored as they are.
_STORED = {".png", ".webp", ".mp4", ".jpg", ".jpeg", ".zip", ".gz"}
_EPOCH = (1980, 1, 1, 0, 0, 0)


def archive_name(version: str, group: str) -> str:
    return f"neurodevices-{version}-{group}.zip"


def group_of(arc: str) -> str:
    """The archive a path of the release lies in: its first folder (``step``), ``index`` for a
    file at the top; for a file of another family the same with ``<family>-`` before it."""
    for family in FAMILIES.values():
        if family.root and arc.startswith(family.root):
            rest = arc[len(family.root) :]
            return f"{family.name}-" + (rest.split("/")[0] if "/" in rest else "index")
    return arc.split("/")[0] if "/" in arc else "index"


def build_groups(build: Path) -> dict[str, list[tuple[str, Path]]]:
    """Group name -> (path in the archive, file): each folder of the build (``export/``'s
    folders by their own name), and ``index`` for the files at the build's top; per family."""
    groups: dict[str, list[tuple[str, Path]]] = {}
    for path in sorted(build.rglob("*")):
        if not path.is_file():
            continue
        arc = release_path(path.relative_to(build).as_posix())
        groups.setdefault(group_of(arc), []).append((arc, path))
    return groups


def picture_groups(
    renders: Path, ids: set[str], family: Family = LEADS
) -> dict[str, list[tuple[str, Path]]]:
    """``[<family>-]pictures-<look>`` -> (path in the archive, file): every render of the look of
    the devices ``ids`` of ``family`` (its pictures under ``RENDERS/<family root>``)."""
    groups: dict[str, list[tuple[str, Path]]] = {}
    root = renders / family.root if family.root else renders
    if not root.is_dir():
        return groups
    skip = [f.root.rstrip("/") for f in FAMILIES.values() if f.root and f is not family]
    for lead_id, files in sorted(scan_renders(root, ids, skip if not family.root else ()).items()):
        for f in files:
            arc = release_picture_path(f, lead_id, family)
            groups.setdefault(group_of(picture_folder(f.look, family) + "/x"), []).append(
                (arc, f.path)
            )
    for group, entries in groups.items():
        names = [arc for arc, _ in entries]
        if len(set(names)) != len(names):
            dup = sorted({n for n in names if names.count(n) > 1})
            raise ValueError(f"{group}: two renders map to the same archive path: {dup[:5]}")
    return groups


def write_zip(path: Path, entries: list[tuple[str, Path]]) -> None:
    """Write ``entries`` (path in the archive, file) to ``path``, sorted, deterministically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for arc, src in sorted(entries):
            info = zipfile.ZipInfo(arc, date_time=_EPOCH)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            stored = src.suffix.lower() in _STORED
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            with src.open("rb") as fh, zf.open(info, "w", force_zip64=True) as out:
                while chunk := fh.read(1 << 20):
                    out.write(chunk)
