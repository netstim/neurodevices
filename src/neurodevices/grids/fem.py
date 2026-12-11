"""Tetrahedral meshes of a cortical array's exact solids (Gmsh), as Gmsh ``.msh`` files.

Needs the optional extra ``fem`` (``pip install "neurodevices[fem]"``); importing this module
imports neither Gmsh nor build123d, the first call does.

The lead route (:mod:`neurodevices.leads.fem`) applied to :func:`neurodevices.grids.cad.step_bytes`:
Gmsh reads the STEP file, fragments the bodies (a conforming interface between each contact and
the sheet) and meshes every body with linear tetrahedra. Physical groups: ``contact_1`` ..
``contact_<n>`` and ``sheet`` (dimension 3, numbered 1.. in that order), ``contact_<k>_surface``
(dimension 2, number ``k``: the contact's exposed face) and ``outer_surface`` (number ``n + 1``:
the array's whole surface). The same checks as for a lead: no Gmsh error, no empty group, no
inverted tetrahedron, each body's mesh volume at least ``volume_floor`` of its solid's, and the
mesh of all bodies together at most the solids' volume; each contact's at most its own solid's.
The sheet's may exceed its own a little: the facets of a contact's round hole lie inside the
hole, so the sheet's mesh fills a sliver of it.

The array is a thin plate: :data:`ARRAY_MESH_OPTIONS` sets the edge length to suit (about 1 mm;
finer where the curvature asks, around the contacts).
"""

from __future__ import annotations

import math
from pathlib import Path

from neurodevices._optional import gmsh as _gmsh
from neurodevices._tetmesh import Device, MeshFailed, MeshOptions, solids_msh_bytes
from neurodevices.grids.cad import body_names
from neurodevices.grids.spec import CorticalArray

__all__ = ["ARRAY_MESH_OPTIONS", "MeshFailed", "MeshOptions", "msh_bytes", "write_msh"]

#: The defaults for an array: a 1 mm edge across the sheet, 16 edges round a contact's circle.
ARRAY_MESH_OPTIONS = MeshOptions(size_max=1.0)


def msh_bytes(
    array: CorticalArray, options: MeshOptions | None = None, *, step: bytes | None = None
) -> bytes:
    """The tetrahedral mesh of ``array``'s STEP solids as a Gmsh ``.msh`` file (module
    docstring). ``step`` is the array's STEP file if the caller has it already; ``options``
    default to :data:`ARRAY_MESH_OPTIONS`.

    Raises ``ImportError`` without the ``fem`` extra, ``RuntimeError`` when a Gmsh session is
    open, ``ValueError`` when ``step`` names another array, :class:`MeshFailed` when Gmsh fails
    or the mesh fails a check, and what :func:`neurodevices.grids.cad.step_bytes` raises."""
    opts = options or ARRAY_MESH_OPTIONS
    if opts.msh_version not in (2.2, 4.1):
        raise ValueError(f"msh_version must be 2.2 or 4.1, not {opts.msh_version}")
    _gmsh()  # without the extra, fail before the STEP file is made
    if step is None:
        from neurodevices.grids.cad import step_bytes

        step = step_bytes(array)
    device = Device(
        "array",
        array.id,
        body_names(array),
        array.num_contacts,
        # The sheet's mesh fills a sliver of each hole; all bodies together are checked.
        ceilings={"sheet": math.inf},
    )
    return solids_msh_bytes(device, step, opts)


def write_msh(array: CorticalArray, path: str | Path, options: MeshOptions | None = None) -> Path:
    """Write :func:`msh_bytes` to ``path``; returns it."""
    out = Path(path)
    out.write_bytes(msh_bytes(array, options))
    return out
