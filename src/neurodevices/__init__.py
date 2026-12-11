"""Specifications of neural implants and stimulators, one file per device model.

Each device family has its own subpackage and data folder: leads (DBS and sEEG electrodes,
:mod:`neurodevices.leads`), cortical arrays (ECoG strips and grids, :mod:`neurodevices.grids`)
and TMS coils (:mod:`neurodevices.coils`).

:func:`data_digest` identifies one family's packaged data and the geometry code that reads it;
tools write it into their outputs next to :data:`__version__`.

Research and education only, not for clinical use; the manufacturer's documentation is
authoritative.
"""

from __future__ import annotations

import functools
import hashlib
from collections.abc import Iterator
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

__all__ = [
    "DATA_FOLDERS",
    "FAMILIES",
    "GEOMETRY_VERSION",
    "GEOMETRY_VERSIONS",
    "__version__",
    "data_digest",
    "digest_folders",
]

__version__ = "0.2.0"

#: The device families, by the name of their folder under ``devices/`` (and ``consumers/``).
FAMILIES = ("leads", "grids", "coils")

#: Each family's geometry version: bump it when the family's mesh or placement code changes
#: what is drawn or computed (``docs/formats.md`` names the modules per family). Part of the
#: family's :func:`data_digest`; ``tools/build_hashes.py record`` refuses a change of meshes or
#: placements that leaves the digest as it was.
GEOMETRY_VERSIONS: dict[str, int] = {"leads": 1, "grids": 1, "coils": 1}
#: The lead family's geometry version (``GEOMETRY_VERSIONS["leads"]``).
GEOMETRY_VERSION = GEOMETRY_VERSIONS["leads"]

#: The packaged data folders the digests read. A ``.toml`` file directly in one is shared by
#: every family (``devices/vendors.toml``); one in ``<folder>/<family>/`` belongs to that family.
DATA_FOLDERS = ("devices", "consumers")


def _is_data(item: Traversable | Path) -> bool:
    return item.is_file() and item.name.endswith(".toml") and not item.name.startswith(".")


def _files(root: Traversable | Path, family: str) -> Iterator[tuple[str, Traversable | Path]]:
    """The ``.toml`` files ``family``'s digest covers, by their path relative to ``root``."""
    for name in DATA_FOLDERS:
        for item in root.joinpath(name).iterdir():
            if item.name.startswith(".") or item.name == "__pycache__":
                continue
            if not item.is_dir():
                if _is_data(item):
                    yield f"{name}/{item.name}", item
            elif item.name not in FAMILIES:
                raise ValueError(f"{name}/{item.name} is no device family; known: {list(FAMILIES)}")
            elif item.name == family:
                for file in item.iterdir():
                    if _is_data(file):
                        yield f"{name}/{family}/{file.name}", file


def digest_folders(
    root: Traversable | Path, geometry_version: int | None = None, *, family: str = "leads"
) -> str:
    """:func:`data_digest` of ``family``'s files in the :data:`DATA_FOLDERS` under ``root``.

    The sha256 (hex) of the lines ``neurodevices data <family>`` and ``geometry_version <n>``,
    then, for every ``.toml`` file directly in a data folder or in its ``<family>/`` folder
    (names starting with ``.`` left out), sorted by its ``/``-separated path relative to
    ``root`` (by code point): a line with the path, a line with its length in bytes, its bytes
    and a ``\\n``. Line endings are read as ``\\n``, so a checkout with ``\\r\\n`` gives the
    same digest. These are the files the loaders read; ``SCHEMA.md`` and any other file are
    not covered. ``geometry_version`` defaults to the family's (:data:`GEOMETRY_VERSIONS`).
    Raises :class:`ValueError` for an unknown ``family`` or a data folder's subfolder that is no
    family.
    """
    if family not in FAMILIES:
        raise ValueError(f"unknown device family {family!r}; known: {list(FAMILIES)}")
    version = GEOMETRY_VERSIONS[family] if geometry_version is None else geometry_version
    digest = hashlib.sha256(f"neurodevices data {family}\ngeometry_version {version}\n".encode())
    for path, item in sorted(_files(root, family), key=lambda entry: entry[0]):
        data = item.read_bytes().replace(b"\r\n", b"\n")
        digest.update(f"{path}\n{len(data)}\n".encode())
        digest.update(data + b"\n")
    return digest.hexdigest()


@functools.cache
def data_digest(family: str = "leads") -> str:
    """The hex digest of ``family``'s packaged files and geometry version (:func:`digest_folders`).
    Equal digests draw and place every device of the family the same way. The lead digest is
    the one ``leads.json`` carries."""
    return digest_folders(resources.files("neurodevices"), family=family)
