"""What a test may need beyond the core package, by name, and the skip reason that names it.

A test that skips because one of these is missing skips with :func:`skip`, :func:`importorskip`
or a ``skipif`` mark with :func:`reason`, so ``NEURODEVICES_ALLOW_MISSING`` (``tests/conftest.py``)
can allow that skip by name under ``NEURODEVICES_REQUIRE_ALL=1``. Any other skip fails there.
"""

from __future__ import annotations

import importlib
import re
from types import ModuleType
from typing import NoReturn

import pytest

RESOURCES = {
    "blender": "Blender (NEURODEVICES_BLENDER, or blender on PATH)",
    "leaddbs3-meshes": "Lead-DBS 3.2.1's lead meshes (NEURODEVICES_LEADDBS3_MESHES)",
    "cad": 'the "cad" extra (build123d)',
    "fem": 'the "fem" extra (gmsh, build123d)',
    "readers": 'the "readers" extra (meshio, vtk, nibabel, jsonschema, trimesh)',
    "render": 'the "render" extra (pillow)',
    "node": "Node.js and npm on PATH (the npm package tests)",
    "model-viewer": "the site's vendored viewer, tools/site/vendor/ (not in the sdist)",
}

_REASON = re.compile(r"missing resource ([a-z0-9-]+):")


def reason(resource: str) -> str:
    """The skip reason of a test that cannot run without ``resource``."""
    return f"missing resource {resource}: needs {RESOURCES[resource]}"


def resource_of(skip_reason: str) -> str | None:
    """The resource a skip reason names, or None for any other skip."""
    found = _REASON.search(skip_reason)
    return found.group(1) if found and found.group(1) in RESOURCES else None


def skip(resource: str) -> NoReturn:
    """Skip the test (or module) for want of ``resource``."""
    __tracebackhide__ = True  # report the caller's line
    pytest.skip(reason(resource), allow_module_level=True)  # noqa: TID251


def importorskip(module: str, resource: str) -> ModuleType:
    """``pytest.importorskip`` whose skip names ``resource``."""
    __tracebackhide__ = True
    try:
        return importlib.import_module(module)
    except ImportError:
        skip(resource)
