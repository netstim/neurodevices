"""File formats for a coil's schematic drawing (:func:`neurodevices.coils.mesh.coil_mesh`).

Every family's mesh writers with the coil family's names and materials, :data:`COIL_FILES`:
parts ``winding 1`` .. and ``casing`` (``casing 1`` .. for a round casing per wing; ``winding_1``,
``casing`` in OBJ and VTP), materials ``winding`` (the metal of a lead's markers) and ``casing``
(a lead's insulation). numpy only.
"""

from __future__ import annotations

import functools

from neurodevices import _meshio
from neurodevices._meshio import GLB_MATERIALS, MeshFamily, MeshPart

__all__ = [
    "COIL_FILES",
    "COIL_MATERIALS",
    "gifti_label_bytes",
    "gifti_surface_bytes",
    "glb_bytes",
    "mtl_bytes",
    "obj_bytes",
    "ply_bytes",
    "stl_bytes",
    "vtp_bytes",
]

#: The coil family's materials, by part kind.
COIL_MATERIALS = {"winding": GLB_MATERIALS["marker"], "casing": GLB_MATERIALS["insulation"]}


def _label(part: MeshPart) -> str:
    """``"winding 1"`` .., ``"casing"`` or ``"casing 1"`` .. (a coil part's ``per_wing``)."""
    return f"{part.kind} {part.index}" if getattr(part, "per_wing", True) else part.kind


#: The names and materials the mesh writers give a coil's parts.
COIL_FILES = MeshFamily(
    noun="coil",
    kinds=("winding", "casing"),
    materials=COIL_MATERIALS,
    label=_label,
    ident=lambda part: _label(part).replace(" ", "_"),
)

ply_bytes = functools.partial(_meshio.ply_bytes, family=COIL_FILES)
stl_bytes = functools.partial(_meshio.stl_bytes, family=COIL_FILES)
glb_bytes = functools.partial(_meshio.glb_bytes, family=COIL_FILES)
obj_bytes = functools.partial(_meshio.obj_bytes, family=COIL_FILES)
mtl_bytes = functools.partial(_meshio.mtl_bytes, family=COIL_FILES)
vtp_bytes = functools.partial(_meshio.vtp_bytes, family=COIL_FILES)
gifti_surface_bytes = functools.partial(_meshio.gifti_surface_bytes, family=COIL_FILES)
gifti_label_bytes = functools.partial(_meshio.gifti_label_bytes, family=COIL_FILES)
