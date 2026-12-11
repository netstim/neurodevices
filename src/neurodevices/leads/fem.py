"""Tetrahedral meshes of a lead's exact solids (Gmsh), written as Gmsh ``.msh`` files.

Needs the optional extra ``fem`` (``pip install "neurodevices[fem]"``: Gmsh and the ``cad``
extra); importing this module imports neither, the first call does.

:func:`msh_bytes` reads the lead's STEP file (:func:`neurodevices.leads.cad.step_bytes`) into
Gmsh, fragments the bodies so that touching bodies share their interface (the same nodes on both
sides), and meshes every body with tetrahedra. The mesh holds:

- one physical volume per body, named like the STEP body (``contact_1``, ``marker_1``,
  ``insulation``), numbered 1.. in the STEP file's order; a printed stripe (``stripe = true``)
  is no body and has no group;
- one physical surface per contact, ``contact_<n>_surface`` (number ``n``): the contact's faces
  no other body shares, its tissue-facing surface;
- ``outer_surface`` (number ``num_contacts + 1``): every face only one body has, the lead's whole
  surface, the cut at the shaft's top included.

The lead alone, not a head model.

The same lead and options give the same bytes with the same Gmsh version: the mesher runs on
one thread with a fixed random seed.
"""

from __future__ import annotations

from pathlib import Path

from neurodevices._optional import gmsh as _gmsh
from neurodevices._tetmesh import (
    MSH_VERSION,
    VOLUME_CEILING,
    Device,
    MeshFailed,
    MeshOptions,
    solids_msh_bytes,
    volume_floor,
)
from neurodevices.leads.cad import body_name, solid_markers
from neurodevices.leads.spec import Lead

__all__ = [
    "MSH_VERSION",
    "Device",
    "MeshFailed",
    "MeshOptions",
    "VOLUME_CEILING",
    "msh_bytes",
    "solids_msh_bytes",
    "volume_floor",
    "write_msh",
]


def msh_bytes(
    lead: Lead, options: MeshOptions | None = None, *, step: bytes | None = None
) -> bytes:
    """The tetrahedral mesh of ``lead``'s STEP solids as a Gmsh ``.msh`` file (module
    docstring). ``step`` is the lead's STEP file if the caller has it already.

    Runs its own Gmsh session (initialised and finalised here); raises ``RuntimeError`` when
    one is open already, ``ValueError`` when ``step``'s header names another lead (or none),
    and :class:`MeshFailed` when Gmsh fails or the mesh fails a check.
    Raises ``ImportError`` without the ``fem`` extra, and what
    :func:`~neurodevices.leads.cad.step_bytes` raises.
    """
    opts = options or MeshOptions()
    if opts.msh_version not in (2.2, 4.1):
        raise ValueError(f"msh_version must be 2.2 or 4.1, not {opts.msh_version}")
    _gmsh()  # without the extra, fail before the STEP file is made
    if step is None:
        from neurodevices.leads.cad import step_bytes

        step = step_bytes(lead)
    bodies = [body_name("contact", k) for k in range(1, lead.num_contacts + 1)]
    bodies += [body_name("marker", k) for k in solid_markers(lead)]
    bodies.append(body_name("insulation", 1))
    return solids_msh_bytes(Device("lead", lead.id, bodies, lead.num_contacts), step, opts)


def write_msh(lead: Lead, path: str | Path, options: MeshOptions | None = None) -> Path:
    """Write :func:`msh_bytes` to ``path``; returns it."""
    out = Path(path)
    out.write_bytes(msh_bytes(lead, options))
    return out
