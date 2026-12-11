"""File formats for a lead's meshes (:func:`neurodevices.leads.mesh.lead_mesh`), numpy only.

- :func:`leadmesh_bytes`: the compact mesh BrainDeer bundles (``docs/formats.md``);
- :func:`ply_bytes`: binary PLY, each face tagged with its part;
- :func:`stl_bytes`: binary STL (no part information: STL has none);
- :func:`glb_bytes`: binary glTF 2.0, one node and mesh per part, named, with one material per
  part kind and per-vertex normals (smooth on curved surfaces, sharp at edges);
- :func:`obj_bytes` and :func:`mtl_bytes`: Wavefront OBJ, one group per part, and its material
  library, one material per part kind;
- :func:`vtp_bytes`: VTK XML PolyData, each cell tagged with its part;
- :func:`gifti_surface_bytes` and :func:`gifti_label_bytes`: a GIFTI surface and the per-vertex
  part labels that go with it.

All take the parts in the device's own frame, in mm, and give the file's bytes. The output
depends only on the input: no time stamps, so a rebuild of unchanged leads is byte-identical.

The writers take any family's parts (:class:`MeshPart`); ``family`` (:class:`MeshFamily`) names
the device, its parts and their materials, default the leads' (:data:`LEAD_FILES`).
"""

from __future__ import annotations

import functools
from collections.abc import Sequence

from neurodevices import _meshio
from neurodevices._meshio import (
    GLB_MATERIALS,
    Material,
    MeshFamily,
    MeshPart,
    srgb,
)

__all__ = [
    "GLB_MATERIALS",
    "LEADMESH_MAGIC",
    "LEADMESH_VERSION",
    "LEAD_FILES",
    "PART_KIND_CODES",
    "PART_KIND_NAMES",
    "Material",
    "MeshFamily",
    "MeshPart",
    "gifti_label_bytes",
    "gifti_surface_bytes",
    "glb_bytes",
    "leadmesh_bytes",
    "mesh_container_bytes",
    "mtl_bytes",
    "obj_bytes",
    "part_material",
    "part_name",
    "ply_bytes",
    "srgb",
    "stl_bytes",
    "vtp_bytes",
]

LEADMESH_MAGIC = b"NDLM"
LEADMESH_VERSION = 1

_KINDS: tuple[str, ...] = ("contact", "marker", "insulation", "stripe")
#: The ``kind`` cell value of a VTP file: 0 contact, 1 marker (metal), 2 insulation, 3 a
#: printed stripe marker piece.
PART_KIND_CODES: dict[str, int] = {kind: code for code, kind in enumerate(_KINDS)}
#: What each ``kind`` code means, by code: the VTP's field data ``kind_names``.
PART_KIND_NAMES: tuple[str, ...] = ("contact", "marker (metal)", "insulation", "printed stripe")


def part_material(part: MeshPart) -> str:
    """``part``'s material (a key of :data:`GLB_MATERIALS`): its kind, or ``stripe`` for a marker
    piece printed on the insulation (:attr:`neurodevices.leads.mesh.Part.stripe`)."""
    return "stripe" if part.kind == "marker" and getattr(part, "stripe", False) else part.kind


def part_name(part: MeshPart) -> str:
    """``"contact 1"``, ``"marker 2"``, ``"insulation 3"``."""
    return f"{part.kind} {part.index}"


#: The lead family's names and materials (the writers' default).
LEAD_FILES = MeshFamily(
    noun="lead",
    kinds=_KINDS,
    kind_names=PART_KIND_NAMES,
    materials=GLB_MATERIALS,
    material_of=part_material,
    label=part_name,
    ident=lambda part: f"{part.kind}_{part.index}",
    label_notes={"stripe": " (printed stripe)"},
)


def leadmesh_bytes(
    lead_id: str, parts: Sequence[MeshPart], *, resolution: int, shaft_top: float
) -> bytes:
    """The ``neurodevices.leadmesh`` file of ``parts`` (``docs/formats.md``): a mesh container
    (:func:`mesh_container_bytes`) with the magic ``"NDLM"``, its header naming the lead, the
    resolution and where the drawn shaft ends."""
    head = {
        "format": "neurodevices.leadmesh",
        "version": LEADMESH_VERSION,
        "lead": lead_id,
        "units": "mm",
        "resolution": resolution,
        "shaft_top": shaft_top,
    }
    return _meshio.mesh_container_bytes(LEADMESH_MAGIC, LEADMESH_VERSION, head, parts, part_name)


#: The same layout as :func:`leadmesh_bytes` with another magic and header (``docs/formats.md``).
mesh_container_bytes = functools.partial(_meshio.mesh_container_bytes, label=part_name)
ply_bytes = functools.partial(_meshio.ply_bytes, family=LEAD_FILES)
stl_bytes = functools.partial(_meshio.stl_bytes, family=LEAD_FILES)
glb_bytes = functools.partial(_meshio.glb_bytes, family=LEAD_FILES)
obj_bytes = functools.partial(_meshio.obj_bytes, family=LEAD_FILES)
mtl_bytes = functools.partial(_meshio.mtl_bytes, family=LEAD_FILES)
vtp_bytes = functools.partial(_meshio.vtp_bytes, family=LEAD_FILES)
gifti_surface_bytes = functools.partial(_meshio.gifti_surface_bytes, family=LEAD_FILES)
gifti_label_bytes = functools.partial(_meshio.gifti_label_bytes, family=LEAD_FILES)
