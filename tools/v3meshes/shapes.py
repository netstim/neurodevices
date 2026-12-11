"""Measuring a lead's pieces the same way on the generated mesh and on Lead-DBS 3.2.1's.

Shared by the comparison (``tests/test_parity_leaddbs3_meshes.py``) and
``tools/measure_leaddbs3_meshes.py``, which writes what :func:`v3_marker_shapes` and
:func:`measure` yield for 3.2.1's 40 meshes into ``tests/fixtures/leaddbs3_mesh_shapes.json``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from neurodevices.leads import Lead

from .mesh import V3Mesh

#: The leads whose Lead-DBS 3.2.1 mesh Lead-DBS 4.0 bundled, by id; the mesh file is
#: ``<matfname>.mat`` (``consumers/leads/leaddbs3.toml``).
BUNDLED = (
    "abbott_activetip_2mm",
    "abbott_activetip_3mm",
    "abbott_directed_05",
    "abbott_directed_15",
    "aleva_directstim_directed",
    "boston_vercise",
    "boston_vercise_cartesia_hx",
    "boston_vercise_cartesia_x",
    "boston_vercise_directed",
    "elaine_rat_electrode",
    "epc_05c",
    "epc_15c",
    "fhc_wu_rat_electrode",
    "medtronic_3387",
    "medtronic_3389",
    "medtronic_3391",
    "medtronic_b33005",
    "medtronic_b33015",
    "neuropace_dl_344_10",
    "neuropace_dl_344_35",
    "numed_minilead",
    "pins_l301",
    "pins_l302",
    "pins_l303",
    "sceneray_sr1200",
    "sceneray_sr1202",
    "sceneray_sr1210",
    "sceneray_sr1211",
    "sceneray_sr1212",
    "sceneray_sr1242",
    "sde_08_s10",
    "sde_08_s10_legacy",
    "sde_08_s12",
    "sde_08_s12_legacy",
    "sde_08_s14",
    "sde_08_s16",
    "sde_08_s16_legacy",
    "sde_08_s8",
    "sde_08_s8_legacy",
    "smartflow_ngs_nc_06",
)

#: Where a tapered marker piece is measured, as fractions of its length from ``z0``.
TAPER_LEVELS = (0.1, 0.3, 0.5, 0.7, 0.9)

#: 3.2.1 draws Aleva's marker stripe as this insulation piece (0-based).
ALEVA_STRIPE = 22


@dataclass(frozen=True)
class Shape:
    """One piece measured: ``centre``/``arc`` in degrees, ``centre`` ``None`` for a ring."""

    z0: float
    z1: float
    radius: float
    centre: float | None
    arc: float
    #: The axial extent of the vertices at the outer radius: a window's metal-facing surface
    #: (3.2.1 bevels a window's ends inwards, so its whole extent is longer).
    outer_z0: float = math.nan
    outer_z1: float = math.nan

    def record(self) -> dict[str, Any]:
        """The fixture's form: ``z0``, ``z1``, ``radius``, ``centre`` (null for a ring), ``arc``."""
        return {
            "z0": self.z0,
            "z1": self.z1,
            "radius": self.radius,
            "centre": self.centre,
            "arc": self.arc,
        }

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> Shape:
        return cls(record["z0"], record["z1"], record["radius"], record["centre"], record["arc"])


def wrap(angle: float) -> float:
    """``angle`` in [-180, 180)."""
    return (angle + 180.0) % 360.0 - 180.0


def measure(vertices: np.ndarray) -> Shape:
    """Axial extent; outer radius at mid-height; the angular extent of the vertices at (95 % of)
    that radius or beyond.

    The radius is taken within 10 % of the height around the middle, where ``coords_mm`` puts
    the contact, so a piece's ends do not set it: SmartFlow's contact 2 widens into a cone over
    its top 3 mm in 3.2.1's mesh, a domed tip narrows. A piece with no vertex there (a generated
    one has rows at its ends only) is measured whole.
    """
    z0, z1 = float(vertices[:, 2].min()), float(vertices[:, 2].max())
    centre, reach = (z0 + z1) / 2.0, (z1 - z0) / 10.0
    middle = vertices[np.abs(vertices[:, 2] - centre) <= reach]
    if len(middle) == 0:
        middle = vertices
    radius = float(np.hypot(middle[:, 0], middle[:, 1]).max())
    outer = vertices[np.hypot(vertices[:, 0], vertices[:, 1]) >= 0.95 * radius]
    angles = np.sort(np.degrees(np.arctan2(outer[:, 1], outer[:, 0])))
    gaps = np.diff(np.append(angles, angles[0] + 360.0))
    widest = int(np.argmax(gaps))
    arc = 360.0 - float(gaps[widest])
    oz0, oz1 = float(outer[:, 2].min()), float(outer[:, 2].max())
    if gaps[widest] < 60.0:  # no opening wider than a facet (5 to 15 deg): a ring
        return Shape(z0, z1, radius, None, 360.0, oz0, oz1)
    start = float(angles[(widest + 1) % len(angles)])
    return Shape(z0, z1, radius, wrap(start + arc / 2.0), arc, oz0, oz1)


def slice_span(vertices: np.ndarray, faces: np.ndarray, z: float) -> tuple[float, float]:
    """``(start, width)`` in degrees of a piece's surface where the plane at height ``z`` cuts
    it, counting the cut points at (95 % of) the outermost radius there."""
    tri = vertices[faces]
    points = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        p, q = tri[:, a], tri[:, b]
        dz = q[:, 2] - p[:, 2]
        crossing = (np.minimum(p[:, 2], q[:, 2]) <= z) & (np.maximum(p[:, 2], q[:, 2]) >= z)
        crossing &= dz != 0.0
        t = (z - p[crossing, 2]) / dz[crossing]
        points.append(p[crossing] + t[:, None] * (q[crossing] - p[crossing]))
    cut = np.vstack(points)
    radial = np.hypot(cut[:, 0], cut[:, 1])
    outer = cut[radial >= 0.95 * radial.max()]
    angles = np.sort(np.degrees(np.arctan2(outer[:, 1], outer[:, 0])))
    gaps = np.diff(np.append(angles, angles[0] + 360.0))
    widest = int(np.argmax(gaps))
    return float(angles[(widest + 1) % len(angles)]), 360.0 - float(gaps[widest])


def v3_marker_shapes(lead: Lead, mesh: V3Mesh) -> list[Shape]:
    """3.2.1's marker metal, distal first: each marker piece, a band less its window."""
    if lead.id == "aleva_directstim_directed":
        return [measure(mesh.insulation[ALEVA_STRIPE].vertices)]
    shapes: list[Shape] = []
    for piece in mesh.markers:
        band = measure(piece.vertices)
        if band.centre is not None:
            shapes.append(band)
            continue
        windows = [
            w
            for w in (measure(p.vertices) for p in mesh.insulation)
            if w.centre is not None
            and abs(w.radius - band.radius) < 0.01
            and w.z0 >= band.z0 - 1e-3
            and w.z1 <= band.z1 + 1e-3
        ]
        windows = [replace(w, z0=w.outer_z0, z1=w.outer_z1) for w in windows]
        if not windows:
            shapes.append(band)
            continue
        (w,) = windows
        assert w.centre is not None
        if w.z0 - band.z0 > 1e-3:
            shapes.append(Shape(band.z0, w.z0, band.radius, None, 360.0))
        shapes.append(Shape(w.z0, w.z1, band.radius, wrap(w.centre + 180.0), 360.0 - w.arc))
        if band.z1 - w.z1 > 1e-3:
            shapes.append(Shape(w.z1, band.z1, band.radius, None, 360.0))
    return shapes


def taper_heights(lead: Lead) -> list[tuple[int, float]]:
    """``(piece index, z)``: where each tapered marker piece of ``lead`` is measured."""
    return [
        (i, piece.z0 + f * (piece.z1 - piece.z0))
        for i, piece in enumerate(lead.marker)
        if piece.edge is not None
        for f in TAPER_LEVELS
    ]
