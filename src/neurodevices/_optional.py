"""The optional extras' modules, imported on first use. Standard library only."""

from __future__ import annotations

import importlib
from typing import Any


def _extra(module: str, name: str, extra: str) -> Any:
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise ImportError(f'{name} is not installed: pip install "neurodevices[{extra}]"') from exc


def b3d() -> Any:
    """The ``build123d`` module, or an ``ImportError`` that names the ``cad`` extra."""
    return _extra("build123d", "build123d", "cad")


def gmsh() -> Any:
    """The ``gmsh`` module, or an ``ImportError`` that names the ``fem`` extra."""
    return _extra("gmsh", "Gmsh", "fem")
