"""Tetrahedral meshes of any family's STEP solids (Gmsh, the ``fem`` extra), as Gmsh ``.msh``
files: :func:`solids_msh_bytes`. Importing this module does not import Gmsh, the first call does.

Gmsh reads the STEP file, fragments the bodies so that touching bodies share their interface
(the same nodes on both sides), and meshes every body with tetrahedra. The same device and
options give the same bytes with the same Gmsh version: the mesher runs on one thread with a
fixed random seed.
"""

from __future__ import annotations

import collections
import math
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from neurodevices._optional import gmsh as import_gmsh

#: The ``.msh`` format version written by default. Gmsh converts a file to 2.2 for older readers:
#: ``gmsh lead.msh -save -format msh22 -o lead22.msh`` (or ``MeshOptions(msh_version=2.2)``).
MSH_VERSION = 4.1


class MeshFailed(RuntimeError):
    """Gmsh failed on a device, or the device's mesh failed a check (a body or group without
    elements, an inverted tetrahedron). Any other exception is a fault in the code."""


@dataclass(frozen=True)
class MeshOptions:
    """How fine the mesh is. Lengths in mm."""

    #: Largest edge anywhere.
    size_max: float = 0.2
    #: Smallest edge Gmsh may use (0: no lower limit).
    size_min: float = 0.0
    #: Edges around a full circle on curved faces (Gmsh's ``Mesh.MeshSizeFromCurvature``): a
    #: thin lead gets edges of its circumference divided by this, finer than ``size_max``.
    elements_per_circle: int = 16
    #: Netgen's optimiser after Gmsh's own (removes near-flat tetrahedra Gmsh leaves).
    netgen: bool = True
    #: Seed of Gmsh's random number generator.
    seed: int = 1
    #: ``.msh`` version, 4.1 or 2.2.
    msh_version: float = MSH_VERSION
    #: Binary instead of ASCII.
    binary: bool = False


@dataclass(frozen=True)
class Device:
    """What :func:`solids_msh_bytes` needs to know of a device's STEP file."""

    #: ``lead``, ``array``: in messages.
    noun: str
    #: The id the STEP header names.
    id: str
    #: The STEP bodies' names in the file's order; the first ``contacts`` are the contacts,
    #: ``contact_1`` .. ``contact_<contacts>``.
    bodies: Sequence[str]
    contacts: int
    #: The most a body's mesh may hold of its solid's volume, by body name (default 1): more
    #: where a neighbour's round faces, cut to facets, leave the body room (the sheet around an
    #: array's contacts). The mesh of all bodies together holds at most the solids' volume.
    ceilings: Mapping[str, float] = field(default_factory=dict)


def solids_msh_bytes(device: Device, step: bytes, opts: MeshOptions) -> bytes:
    """The ``.msh`` file of the STEP file ``step`` of ``device`` (module docstring): one
    physical volume per body, one surface per contact, the outer surface.

    Raises ``RuntimeError`` when a Gmsh session is open already, ``ValueError`` when ``step``'s
    header names another device (or none), and :class:`MeshFailed`."""
    gmsh = import_gmsh()
    if gmsh.isInitialized():
        raise RuntimeError(f"a Gmsh session is open; finalize it before meshing a {device.noun}")
    named = re.search(rb"FILE_NAME\('((?:[^']|'')*)'", step)
    if named is None or named.group(1).decode("ascii", "replace") != device.id:
        found = "no name" if named is None else repr(named.group(1).decode("ascii", "replace"))
        raise ValueError(
            f"the STEP file is not for {device.noun} {device.id!r}: its header names {found}"
        )
    with tempfile.TemporaryDirectory(prefix="neurodevices-fem-") as tmp:
        step_path = Path(tmp) / f"{device.id}.step"
        step_path.write_bytes(step)
        msh_path = Path(tmp) / f"{device.id}.msh"
        gmsh.initialize(argv=[], readConfigFiles=False, interruptible=False)
        try:
            gmsh.logger.start()
            _mesh(gmsh, device, step_path, opts)
            gmsh.write(str(msh_path))
            _check_log(gmsh, device)
        except Exception as exc:
            if type(exc) is not Exception:  # Gmsh's API raises plain Exception, nothing else
                raise
            raise MeshFailed(f"Gmsh failed on {device.noun} {device.id!r}: {exc}") from exc
        finally:
            gmsh.logger.stop()
            gmsh.finalize()
        return msh_path.read_bytes()


def volume_floor(elements_per_circle: int) -> float:
    """The least ratio of a body's mesh volume to its solid's that :func:`solids_msh_bytes` accepts:
    the area ratio of a polygon with ``elements_per_circle`` sides to its circle, cubed (a
    domed tip, curved both ways, loses about twice the polygon's share). A check against
    gross errors (a lost piece), not a bound on the mesh's accuracy."""
    n = max(elements_per_circle, 3)
    return (n * math.sin(2.0 * math.pi / n) / (2.0 * math.pi)) ** 3


#: A body's mesh volume may exceed its solid's by this share at most (rounding): the facets of
#: a convex surface lie inside it.
VOLUME_CEILING = 1e-6


def _check_log(gmsh: Any, device: Device) -> None:
    errors = [line for line in gmsh.logger.get() if line.startswith("Error")]
    if errors:
        raise MeshFailed(f"Gmsh failed on {device.noun} {device.id!r}: {'; '.join(errors)}")


def _mesh(gmsh: Any, device: Device, step_path: Path, opts: MeshOptions) -> None:
    what = f"{device.noun} {device.id!r}"
    for name, value in {
        "General.Terminal": 0,
        "General.NumThreads": 1,
        "Mesh.MaxNumThreads1D": 1,
        "Mesh.MaxNumThreads2D": 1,
        "Mesh.MaxNumThreads3D": 1,
        "Mesh.RandomSeed": opts.seed,
        "Geometry.OCCImportLabels": 1,
        "Mesh.MeshSizeMax": opts.size_max,
        "Mesh.MeshSizeMin": opts.size_min,
        "Mesh.MeshSizeFromCurvature": opts.elements_per_circle,
        "Mesh.OptimizeNetgen": int(opts.netgen),
        "Mesh.MshFileVersion": opts.msh_version,
        "Mesh.Binary": int(opts.binary),
        "Mesh.SaveAll": 0,
    }.items():
        gmsh.option.setNumber(name, value)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    gmsh.model.add(device.id)
    occ = gmsh.model.occ
    occ.importShapes(str(step_path))
    occ.synchronize()
    _check_log(gmsh, device)
    imported = gmsh.model.getEntities(3)
    # Each solid is named "<id>/<body>/..." after the STEP assembly; take the body's name.
    bodies = list(device.bodies)
    owner: dict[int, str] = {}
    for _, tag in imported:
        parts = set(gmsh.model.getEntityName(3, tag).split("/"))
        found = [b for b in bodies if b in parts]
        if len(found) != 1:
            raise MeshFailed(
                f"{what}: solid {tag} named {gmsh.model.getEntityName(3, tag)!r} "
                "is not one of the STEP bodies"
            )
        owner[tag] = found[0]
    _, children = occ.fragment(imported, [])
    occ.synchronize()
    groups: dict[str, list[int]] = {b: [] for b in bodies}
    for (_, tag), pieces in zip(imported, children, strict=True):
        groups[owner[tag]] += [t for d, t in pieces if d == 3]
    volumes = sorted(t for _, t in gmsh.model.getEntities(3))
    assigned = sorted(t for tags in groups.values() for t in tags)
    if assigned != volumes:
        raise MeshFailed(f"{what}: fragmenting left volumes without one body")
    faces_of = {
        t: {abs(s) for _, s in gmsh.model.getBoundary([(3, t)], oriented=False)} for t in volumes
    }
    shared = collections.Counter(f for faces in faces_of.values() for f in faces)
    outer = sorted(f for f, n in shared.items() if n == 1)
    for number, body in enumerate(bodies, start=1):
        if not groups[body]:
            raise MeshFailed(f"{what}: body {body} has no volume")
        gmsh.model.addPhysicalGroup(3, sorted(groups[body]), number, name=body)
    for k in range(1, device.contacts + 1):
        faces = {f for t in groups[f"contact_{k}"] for f in faces_of[t]}
        surface = sorted(f for f in faces if shared[f] == 1)
        if not surface:
            raise MeshFailed(f"{what}: contact {k} has no outer face")
        gmsh.model.addPhysicalGroup(2, surface, k, name=f"contact_{k}_surface")
    gmsh.model.addPhysicalGroup(2, outer, device.contacts + 1, name="outer_surface")
    solid_volume = {b: sum(occ.getMass(3, t) for t in groups[b]) for b in bodies}
    gmsh.model.mesh.generate(3)
    _check_log(gmsh, device)
    for dim, number in gmsh.model.getPhysicalGroups():
        name = gmsh.model.getPhysicalName(dim, number)
        count = 0
        for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, number):
            _, tags, _ = gmsh.model.mesh.getElements(dim, entity)
            count += sum(len(e) for e in tags)
        if count == 0:
            raise MeshFailed(f"{what}: group {name} got no elements")
    floor = volume_floor(opts.elements_per_circle)
    mesh_volume = {}
    for body in bodies:
        tags = [
            int(tag)
            for t in groups[body]
            for block in gmsh.model.mesh.getElements(3, t)[1]
            for tag in block
        ]
        mesh_volume[body] = sum(gmsh.model.mesh.getElementQualities(tags, "volume"))
    # A body may exceed its solid's volume where the facets of a neighbour's convex face cut
    # into it (an array's sheet around a contact's round hole); the whole device may not.
    whole = sum(mesh_volume.values()) / sum(solid_volume.values())
    if whole > 1.0 + VOLUME_CEILING:
        raise MeshFailed(f"{what}: the mesh has {whole:.6f} of the solids' volume (allowed: 1)")
    for body in bodies:
        ratio = mesh_volume[body] / solid_volume[body]
        ceiling = device.ceilings.get(body, 1.0) + VOLUME_CEILING
        if not floor <= ratio <= ceiling:
            raise MeshFailed(
                f"{what}: body {body}'s mesh has {ratio:.6f} of its solid's volume "
                f"(allowed: {floor:.4f} to {ceiling - VOLUME_CEILING:g})"
            )
    _, tags, _ = gmsh.model.mesh.getElements(3)
    quality = gmsh.model.mesh.getElementQualities([t for e in tags for t in e], "minSICN")
    if min(quality) <= 0.0:
        raise MeshFailed(f"{what}: the mesh has an inverted tetrahedron")
