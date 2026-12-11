"""The hashes of the build's JSON files and the manifest's entries (``docs/formats.md``), with
what they record of the code and libraries behind each format."""

from __future__ import annotations

import ast
import functools
import hashlib
import importlib.metadata
import importlib.util
import json
import pkgutil
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from neurodevices.build.formats import Exporter

MANIFEST_FORMAT_VERSION = 5
#: Where the cortical arrays' files go in the output folder: their library, meshes and every
#: format, laid out as the leads' are at the top.
GRIDS_ROOT = "grids"
#: Where the TMS coils' files go: ``coils/coils.json`` and every format.
COILS_ROOT = "coils"
#: Each family's folder in the output, with its trailing ``/`` (the leads' is the top).
ROOTS = {"leads": "", "grids": f"{GRIDS_ROOT}/", "coils": f"{COILS_ROOT}/"}

_HASH_FIELD = '"content_hash": "'
UNSET_HASH = "0" * 64


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def files_hash(files: Sequence[Mapping[str, Any]]) -> str:
    """The manifest's ``files_sha256``: the sha256 of one line ``<sha256> <bytes> <path>`` per
    listed file, in the listed order, each ending in ``\\n``."""
    lines = "".join(f"{f['sha256']} {f['bytes']} {f['path']}\n" for f in files)
    return sha256(lines.encode("utf-8"))


def content_hash(text: str) -> str:
    """The sha256 of a family index's text (``leads.json``) with its ``content_hash`` value set
    to 64 zeros. The meshes are covered through each device's ``mesh.sha256``."""
    start = text.index(_HASH_FIELD) + len(_HASH_FIELD)
    return sha256((text[:start] + UNSET_HASH + text[start + 64 :]).encode("utf-8"))


def finish(document: dict[str, Any]) -> bytes:
    """``document`` as indented JSON with its ``content_hash`` filled in."""
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    text = text.replace(_HASH_FIELD + UNSET_HASH, _HASH_FIELD + content_hash(text), 1)
    return text.encode("utf-8")


def _imports(module: str) -> set[str]:
    """The ``neurodevices`` modules ``module``'s source imports, anywhere in it."""
    spec = importlib.util.find_spec(module)
    if spec is None or spec.origin is None:
        raise ImportError(f"no source for {module}")
    found = set()
    for node in ast.walk(ast.parse(Path(spec.origin).read_bytes())):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module]
            names += [f"{node.module}.{alias.name}" for alias in node.names]
        for name in names:
            if name.split(".")[0] == "neurodevices" and _is_module(name):
                found.add(name)
    return found


def _is_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:  # a name imported from a module, not a submodule
        return False


def _closure(modules: Iterable[str]) -> list[str]:
    """``modules`` and every ``neurodevices`` module they import, directly or not, sorted."""
    seen: set[str] = set()
    todo = list(modules)
    while todo:
        module = todo.pop()
        if module not in seen:
            seen.add(module)
            todo += _imports(module)
    return sorted(seen)


def _build_modules() -> set[str]:
    """``neurodevices.build`` and its modules."""
    package = __name__.rpartition(".")[0]
    path = Path(__file__).parent
    return {package, *(f"{package}.{m.name}" for m in pkgutil.iter_modules([str(path)]))}


@functools.cache
def exporter_digest(exporter: Exporter) -> str:
    """The sha256 (hex) of the source of the modules that make ``exporter``'s bytes: for
    each of :attr:`Exporter.sources` and the ``neurodevices`` modules they import (directly or
    not), and the build's own modules (not their imports), sorted by name, a line with the name,
    a line with the file's length in bytes, its bytes and ``\\n``. It changes with the
    exporter's code; it does not cover the versions of the libraries
    (:attr:`Exporter.libraries`)."""
    digest = hashlib.sha256()
    for module in sorted({*_closure(exporter.sources), *_build_modules()}):
        spec = importlib.util.find_spec(module)
        assert spec is not None and spec.origin is not None
        data = Path(spec.origin).read_bytes()
        digest.update(f"{module}\n{len(data)}\n".encode() + data + b"\n")
    return digest.hexdigest()


def library_versions(distributions: Iterable[str]) -> dict[str, str]:
    """The installed versions of those of ``distributions`` that are installed."""
    found = {}
    for name in distributions:
        try:
            found[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return found


def format_entry(
    exporter: Exporter,
    status: str,
    note: str | None,
    missing: Mapping[str, Sequence[dict[str, str]]] | None = None,
    families: Sequence[str] = (),
) -> dict[str, Any]:
    """A format's manifest entry. ``missing`` holds, by family, the devices a written format
    has no file for; ``families`` the families the build wrote."""
    missing = missing or {}
    written = status in ("written", "partial")
    return {
        "name": exporter.name,
        "folder": exporter.folder,
        "status": status,
        "note": note,
        "families": {
            family: {
                "folder": ROOTS[family] + exporter.folder,
                "missing": list(missing.get(family, ())),
            }
            for family in families
        },
        "exporter_sha256": exporter_digest(exporter),  # cached: as read when the build started
        "libraries": library_versions(exporter.libraries) if written else {},
    }
