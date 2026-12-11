"""Lead-DBS 3.2.1's lead meshes (``templates/electrode_models/<matfname>.mat``), for comparison.

Reads the ``electrode`` struct (h5py for the MATLAB
v7.3 files, scipy for the two v5 SceneRay files), puts the contact pieces in contact order with
the marker pieces after them, and takes the mesh into the device file's frame with the model's
correction from ``consumers/leads/leaddbs3.toml``: scaled across the axis, turned, the tip
lengthened and the contacts renumbered, as Lead-DBS 4.0 does with these meshes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from neurodevices.leads import Lead
from neurodevices.leads.consumers import LeadDBS3Correction, leaddbs3

Array = NDArray[np.float64]


@dataclass(frozen=True)
class Piece:
    vertices: Array
    faces: NDArray[np.int64]


@dataclass(frozen=True)
class V3Mesh:
    """One ``.mat`` lead mesh in the template's frame."""

    #: Contact pieces in contact order (device numbering once :func:`corrected` ran).
    contacts: list[Piece]
    #: Contact pieces that are no contact: the orientation marker's metal, distal first.
    markers: list[Piece]
    insulation: list[Piece]
    coords_mm: Array
    #: ``head``, ``tail``, ``x``, ``y`` as ``(4, 3)``.
    anchors: Array


class ContactMatchError(ValueError):
    """The contact pieces cannot be matched to the contact coordinates one to one."""


def _h5_pieces(handle: Any, group: Any) -> list[Piece]:
    vertices, faces = group["vertices"], group["faces"]
    if vertices.dtype.kind != "O":  # a one-element struct array is stored inline
        pairs = [(vertices, faces)]
    else:
        pairs = [
            (handle[v], handle[f])
            for v, f in zip(np.asarray(vertices).ravel(), np.asarray(faces).ravel(), strict=True)
        ]
    pieces = []
    for v, f in pairs:
        verts = np.array(v, dtype=np.float64).T
        tris = np.array(f, dtype=np.int64).T - 1  # MATLAB is 1-based
        if verts.size and tris.size:
            pieces.append(Piece(verts, tris))
    return pieces


def _read_h5(path: Path) -> tuple[list[Piece], list[Piece], Array, Array]:
    import h5py

    with h5py.File(path, "r") as handle:
        e = handle["electrode"]
        anchors = np.vstack(
            [
                np.array(e[k], dtype=np.float64).ravel()[:3]
                for k in ("head_position", "tail_position", "x_position", "y_position")
            ]
        )
        coords = np.array(e["coords_mm"], dtype=np.float64).T
        return (
            _h5_pieces(handle, e["contacts"]),
            _h5_pieces(handle, e["insulation"]),
            coords,
            anchors,
        )


def _read_v5(path: Path) -> tuple[list[Piece], list[Piece], Array, Array]:
    from scipy.io import loadmat

    e = loadmat(path, squeeze_me=True, struct_as_record=False)["electrode"]

    def pieces(group: Any) -> list[Piece]:
        items = np.atleast_1d(group)
        return [
            Piece(
                np.asarray(item.vertices, dtype=np.float64),
                np.asarray(item.faces, dtype=np.int64) - 1,
            )
            for item in items
        ]

    anchors = np.vstack(
        [
            np.asarray(getattr(e, k), dtype=np.float64).ravel()[:3]
            for k in ("head_position", "tail_position", "x_position", "y_position")
        ]
    )
    coords = np.asarray(e.coords_mm, dtype=np.float64).reshape(-1, 3)
    return pieces(e.contacts), pieces(e.insulation), coords, anchors


def read(path: Path) -> V3Mesh:
    """``path``'s mesh in 3.2.1's template frame, contacts matched to ``coords_mm``.

    Each contact piece is the contact whose coordinate is nearest its bounding box's centre
    (not the vertex centroid, which dense tessellation at one end pulls away); a piece
    more than 1 mm from every coordinate is a marker piece. Raises :class:`ContactMatchError`
    for an ambiguous or incomplete match.
    """
    contacts, insulation, coords, anchors = (_read_h5 if _is_v73(path) else _read_v5)(path)
    matched: dict[int, Piece] = {}
    markers: list[Piece] = []
    for piece in contacts:
        box = (piece.vertices.min(axis=0) + piece.vertices.max(axis=0)) / 2.0
        distances = np.linalg.norm(coords - box, axis=1)
        k = int(np.argmin(distances))
        if distances[k] > 1.0:
            markers.append(piece)
            continue
        ties = np.count_nonzero(np.isclose(distances, distances[k], rtol=0.0, atol=1e-6))
        if ties != 1 or k in matched:
            raise ContactMatchError(f"{path.name}: ambiguous contact pieces")
        matched[k] = piece
    if set(matched) != set(range(len(coords))):
        raise ContactMatchError(f"{path.name}: contact pieces missing")
    markers.sort(key=lambda p: float(p.vertices[:, 2].min()))
    return V3Mesh(
        contacts=[matched[k] for k in range(len(coords))],
        markers=markers,
        insulation=insulation,
        coords_mm=coords,
        anchors=anchors,
    )


def _is_v73(path: Path) -> bool:
    """A MATLAB v7.3 file is HDF5 behind a 512-byte header."""
    with path.open("rb") as f:
        f.seek(512)
        return f.read(8) == b"\x89HDF\r\n\x1a\n"


def _to_device(lead: Lead, c: LeadDBS3Correction, vertices: Array) -> Array:
    """3.2.1's template frame into the device file's (``leaddbs3.toml``'s header)."""
    scale = c.lead_diameter / (c.v3_mesh_diameter or c.v3_lead_diameter)
    angle = math.radians(c.roll_deg)
    linear = scale * np.array(
        [[math.cos(angle), -math.sin(angle), 0.0], [math.sin(angle), math.cos(angle), 0.0]]
    )
    out = vertices.copy()
    out[:, :2] = vertices[:, :2] @ linear[:, :2].T
    if c.shift_mm:
        tip, v3_tip = lead.tip_length, lead.tip_length - c.shift_mm
        z = vertices[:, 2]
        out[:, 2] = np.where(z < v3_tip, z * (tip / v3_tip), z + c.shift_mm)
    return out


def corrected(lead: Lead, mesh: V3Mesh) -> V3Mesh:
    """``mesh`` in the device file's frame and numbering, with ``lead``'s 3.2.1 correction.

    The anchors only move along the axis (``shift_mm``); their ``x``/``y`` are not turned or
    scaled, as the device file's are not.
    """
    c = leaddbs3().models[lead.id].correction
    if c is None:
        return mesh

    def move(pieces: list[Piece]) -> list[Piece]:
        return [replace(p, vertices=_to_device(lead, c, p.vertices)) for p in pieces]

    contacts = move(mesh.contacts)
    coords = _to_device(lead, c, mesh.coords_mm)
    if c.contact_from:
        contacts = [contacts[k - 1] for k in c.contact_from]
        coords = coords[[k - 1 for k in c.contact_from]]
    anchors = mesh.anchors.copy()
    anchors[:, 2] += c.shift_mm
    return V3Mesh(
        contacts=contacts,
        markers=move(mesh.markers),
        insulation=move(mesh.insulation),
        coords_mm=coords,
        anchors=anchors,
    )
