"""File formats for a cortical array's meshes (:func:`neurodevices.grids.mesh.array_mesh`).

The mesh formats are every family's writers with the array family's names and materials,
:data:`ARRAY_FILES`: parts ``contact 1`` .. and ``sheet`` (``contact_1`` .. and ``sheet`` in OBJ
and VTP), materials ``contact`` (metal) and ``sheet`` (insulation). :func:`arraymesh_bytes` is
the compact mesh a viewer bundles: a mesh container with its own magic and header
(``docs/formats.md``). numpy only.
"""

from __future__ import annotations

import functools
from collections.abc import Sequence

from neurodevices import _meshio
from neurodevices._meshio import GLB_MATERIALS, MeshFamily, MeshPart

__all__ = [
    "ARRAYMESH_MAGIC",
    "ARRAYMESH_VERSION",
    "ARRAY_FILES",
    "ARRAY_MATERIALS",
    "arraymesh_bytes",
    "gifti_label_bytes",
    "gifti_surface_bytes",
    "glb_bytes",
    "mtl_bytes",
    "obj_bytes",
    "ply_bytes",
    "stl_bytes",
    "vtp_bytes",
]

ARRAYMESH_MAGIC = b"NDAM"
ARRAYMESH_VERSION = 1

#: The array family's materials, by part kind: the contact metal as a lead's contacts, the sheet
#: as a lead's insulation.
ARRAY_MATERIALS = {"contact": GLB_MATERIALS["contact"], "sheet": GLB_MATERIALS["insulation"]}


def _label(part: MeshPart) -> str:
    return "sheet" if part.kind == "sheet" else f"contact {part.index}"


#: The names and materials the mesh writers give an array's parts.
ARRAY_FILES = MeshFamily(
    noun="array",
    kinds=("contact", "sheet"),
    materials=ARRAY_MATERIALS,
    label=_label,
    ident=lambda part: _label(part).replace(" ", "_"),
)


def arraymesh_bytes(array_id: str, parts: Sequence[MeshPart], *, resolution: int) -> bytes:
    """The ``neurodevices.arraymesh`` file of ``parts`` (``docs/formats.md``): a mesh
    container with the magic ``"NDAM"``, its header naming the array (``array``) and the
    resolution."""
    head = {
        "format": "neurodevices.arraymesh",
        "version": ARRAYMESH_VERSION,
        "array": array_id,
        "units": "mm",
        "resolution": resolution,
    }
    return _meshio.mesh_container_bytes(ARRAYMESH_MAGIC, ARRAYMESH_VERSION, head, parts, _label)


ply_bytes = functools.partial(_meshio.ply_bytes, family=ARRAY_FILES)
stl_bytes = functools.partial(_meshio.stl_bytes, family=ARRAY_FILES)
glb_bytes = functools.partial(_meshio.glb_bytes, family=ARRAY_FILES)
obj_bytes = functools.partial(_meshio.obj_bytes, family=ARRAY_FILES)
mtl_bytes = functools.partial(_meshio.mtl_bytes, family=ARRAY_FILES)
vtp_bytes = functools.partial(_meshio.vtp_bytes, family=ARRAY_FILES)
gifti_surface_bytes = functools.partial(_meshio.gifti_surface_bytes, family=ARRAY_FILES)
gifti_label_bytes = functools.partial(_meshio.gifti_label_bytes, family=ARRAY_FILES)
