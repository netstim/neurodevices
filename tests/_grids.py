"""Shared helpers for the cortical array tests: the synthetic fixtures, mesh checks written
without the mesh code, and an array bent over a sphere."""

from __future__ import annotations

import copy
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from neurodevices.grids import CorticalArray, array_from_toml, get_array, load_arrays

DATA = Path(__file__).resolve().parent / "data" / "grids"
FIXTURES = load_arrays(DATA)
IDS = [array.id for array in FIXTURES]


def build_fixtures(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the build's array family the synthetic fixtures."""
    monkeypatch.setattr("neurodevices.build.families.all_arrays", lambda: FIXTURES)


def fixture(array_id: str) -> CorticalArray:
    return get_array(array_id, FIXTURES)


def raw(array_id: str) -> dict[str, Any]:
    """A fixture's parsed file, a fresh copy to change."""
    data: dict[str, Any] = tomllib.loads((DATA / f"{array_id}.toml").read_text("utf-8"))
    return copy.deepcopy(data)


def load(data: dict[str, Any], array_id: str = "synthetic_test") -> CorticalArray:
    return array_from_toml(array_id, data)


def signed_volume(vertices: np.ndarray, faces: np.ndarray) -> float:
    tri = vertices[faces]
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0)


def closed_and_outward(vertices: np.ndarray, faces: np.ndarray) -> list[str]:
    """What is wrong with a mesh as a closed solid: unused vertices, degenerate triangles, an
    edge not run exactly once each way, a volume that is not positive."""
    problems = []
    if len(np.unique(faces)) != len(vertices):
        problems.append("unused vertices")
    tri = vertices[faces]
    areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    if areas.min() <= 1e-12:
        problems.append(f"degenerate triangle (area {areas.min():.3g})")
    edges = Counter(
        (int(a), int(b)) for face in faces for a, b in zip(face, np.roll(face, -1), strict=True)
    )
    open_edges = sum(1 for (a, b), n in edges.items() if n != 1 or edges[(b, a)] != 1)
    if open_edges:
        problems.append(f"{open_edges} edges not shared once each way")
    if signed_volume(vertices, faces) <= 0.0:
        problems.append("inward normals")
    return problems


def ngon_area(radius: float, n: int) -> float:
    """The area of a regular ``n``-gon with its corners ``radius`` from its centre."""
    return float(n / 2.0 * np.sin(2.0 * np.pi / n) * radius**2)


def random_rotation(seed: int) -> np.ndarray:
    q = np.random.default_rng(seed).normal(size=4)
    w, x, y, z = q / np.linalg.norm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def on_sphere(array: CorticalArray, radius: float) -> tuple[np.ndarray, np.ndarray]:
    """The array's contact centres laid on a sphere of ``radius`` with lengths along the sheet
    kept (an azimuthal equidistant map about the contacts' middle), contact faces towards the
    centre; a back contact the sheet's thickness further out. Returns the centres and the
    sphere's centre, in the array frame's orientation (the sphere below ``z = 0``)."""
    flat = np.asarray(array.coords_mm)
    middle = flat[:, :2].mean(axis=0)
    rel = flat[:, :2] - middle
    rho = np.linalg.norm(rel, axis=1)
    theta = rho / radius
    direction = np.zeros_like(rel)
    nonzero = rho > 0.0
    direction[nonzero] = rel[nonzero] / rho[nonzero, None]
    out = radius + flat[:, 2]  # a back contact's face is the sheet's thickness further out
    points = np.column_stack(
        [
            middle + direction * (out * np.sin(theta))[:, None],
            out * np.cos(theta) - radius,
        ]
    )
    return points, np.array([middle[0], middle[1], -radius])
