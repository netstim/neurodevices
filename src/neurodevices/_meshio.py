"""The mesh file formats of every family: binary PLY, STL and glTF, Wavefront OBJ and MTL,
VTK XML PolyData, GIFTI surface and labels, and the compact mesh container. numpy only.

Every writer takes a device's id, its parts in the device's own frame, in mm (:class:`MeshPart`),
and ``family`` (:class:`MeshFamily`): what the family calls its device, its parts and their
materials. The output depends only on the input: no time stamps, so a rebuild of unchanged
devices is byte-identical.
"""

from __future__ import annotations

import base64
import json
import struct
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from neurodevices import __version__


class MeshPart(Protocol):
    """One part of a device's mesh, as the writers read it."""

    @property
    def kind(self) -> str: ...

    @property
    def index(self) -> int: ...

    @property
    def vertices(self) -> NDArray[np.float64]: ...

    @property
    def faces(self) -> NDArray[np.int64]: ...

    @property
    def outer_count(self) -> int: ...


#: A glTF material: base colour (linear RGBA), metallic, roughness.
Material = tuple[tuple[float, float, float, float], float, float]

#: glTF materials by part kind: base colour (linear RGBA), metallic, roughness. ``stripe`` is a
#: marker piece printed on the insulation (``stripe = true``): ink, not metal.
GLB_MATERIALS: dict[str, Material] = {
    "contact": ((0.91, 0.91, 0.89, 1.0), 1.0, 0.2),
    "marker": ((0.83, 0.62, 0.25, 1.0), 1.0, 0.3),
    "insulation": ((0.12, 0.13, 0.15, 1.0), 0.0, 0.5),
    "stripe": ((0.83, 0.62, 0.25, 1.0), 0.0, 0.6),
}


def by_kind(part: MeshPart) -> str:
    """A part's material when the family has one per part kind: its kind."""
    return part.kind


@dataclass(frozen=True)
class MeshFamily:
    """What the mesh writers write about one device family's parts."""

    #: The device, in the files' comments and metadata: ``lead``, ``array``, ``coil``.
    noun: str
    #: The part kinds, in VTP ``kind`` code order.
    kinds: tuple[str, ...]
    #: Each material, by name (a kind, or what ``material_of`` gives).
    materials: Mapping[str, Material]
    #: A part's name in GLB, GIFTI and mesh container files: ``contact 1``.
    label: Callable[[MeshPart], str]
    #: A part's name in OBJ and VTP files, without spaces: ``contact_1``.
    ident: Callable[[MeshPart], str]
    #: What each ``kind`` code means (VTP field data ``kind_names``), by code; default ``kinds``.
    kind_names: tuple[str, ...] = ()
    #: A part's material (a key of ``materials``); default its kind.
    material_of: Callable[[MeshPart], str] = by_kind
    #: Added to a GIFTI label's name, by material.
    label_notes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.kind_names:
            object.__setattr__(self, "kind_names", self.kinds)


def _pad(data: bytes, multiple: int, fill: bytes) -> bytes:
    return data + fill * (-len(data) % multiple)


def _positions(part: MeshPart) -> NDArray[np.float32]:
    return np.ascontiguousarray(part.vertices, dtype="<f4")


def _index_dtype(parts: Sequence[MeshPart]) -> tuple[str, str]:
    """``("uint16", "<u2")`` when every part's local indices fit, else ``("uint32", "<u4")``."""
    largest = max((len(p.vertices) for p in parts), default=0)
    return ("uint16", "<u2") if largest <= 0xFFFF else ("uint32", "<u4")


def mesh_container_bytes(
    magic: bytes,
    version: int,
    head: Mapping[str, Any],
    parts: Sequence[MeshPart],
    label: Callable[[MeshPart], str],
) -> bytes:
    """A mesh container file (``docs/formats.md``): the 4-byte ``magic``, ``version`` and the
    header's length as little-endian ``uint32``, the JSON header (``head``'s keys, then
    ``index_type``, the counts, the offsets and ``parts``, each named by ``label``) padded with
    spaces to a multiple of 4 bytes, then every part's positions (``float32``) and after them
    every part's triangles (``uint16`` or ``uint32``, 0-based within the part), each part's outer
    triangles first (``outer_triangle_count``)."""
    if len(magic) != 4:
        raise ValueError(f"magic must be 4 bytes, not {magic!r}")
    index_type, index_dtype = _index_dtype(parts)
    entries: list[dict[str, Any]] = []
    first_vertex = first_triangle = 0
    for part in parts:
        entries.append(
            {
                "kind": part.kind,
                "index": part.index,
                "name": label(part),
                "first_vertex": first_vertex,
                "vertex_count": len(part.vertices),
                "first_triangle": first_triangle,
                "triangle_count": len(part.faces),
                "outer_triangle_count": part.outer_count,
            }
        )
        first_vertex += len(part.vertices)
        first_triangle += len(part.faces)
    positions = b"".join(_positions(p).tobytes() for p in parts)
    triangles = b"".join(np.ascontiguousarray(p.faces, dtype=index_dtype).tobytes() for p in parts)
    header = {
        **head,
        "index_type": index_type,
        "vertex_count": first_vertex,
        "triangle_count": first_triangle,
        "positions_offset": 0,
        "triangles_offset": len(positions),
        "parts": entries,
    }
    text = _pad(json.dumps(header, separators=(",", ":")).encode("utf-8"), 4, b" ")
    return magic + struct.pack("<II", version, len(text)) + text + positions + triangles


def ply_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """Binary little-endian PLY of all ``parts``; each face's ``part`` is its part's place in
    ``parts`` (0-based), named in a ``comment part <n> <kind> <index>`` header line."""
    noun = family.noun
    vertex_count = sum(len(p.vertices) for p in parts)
    face_count = sum(len(p.faces) for p in parts)
    lines = [
        "ply",
        "format binary_little_endian 1.0",
        f"comment neurodevices {__version__} {noun} {device_id}, mm, the {noun}'s own frame",
        *(f"comment part {n} {p.kind} {p.index}" for n, p in enumerate(parts)),
        f"element vertex {vertex_count}",
        "property float x",
        "property float y",
        "property float z",
        f"element face {face_count}",
        "property list uchar uint vertex_indices",
        "property ushort part",
        "end_header",
    ]
    face_type = np.dtype([("n", "u1"), ("v", "<u4", (3,)), ("part", "<u2")])
    faces = np.empty(face_count, dtype=face_type)
    faces["n"] = 3
    offset = row = 0
    for n, part in enumerate(parts):
        rows = slice(row, row + len(part.faces))
        faces["v"][rows] = part.faces + offset
        faces["part"][rows] = n
        offset += len(part.vertices)
        row += len(part.faces)
    positions = b"".join(_positions(p).tobytes() for p in parts)
    return ("\n".join(lines) + "\n").encode("ascii") + positions + faces.tobytes()


def _triangles(parts: Sequence[MeshPart]) -> NDArray[np.float64]:
    """``(T, 3, 3)``: each triangle's three corners."""
    corners: NDArray[np.float64] = np.concatenate([p.vertices[p.faces] for p in parts])
    return corners


def _normals(triangles: NDArray[np.float64]) -> NDArray[np.float64]:
    cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    length = np.linalg.norm(cross, axis=1, keepdims=True)
    unit: NDArray[np.float64] = np.divide(cross, length, out=np.zeros_like(cross), where=length > 0)
    return unit


def stl_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """Binary STL of all ``parts``: the 80-byte header names the device, every triangle has its
    unit normal and attribute ``0``."""
    triangles = _triangles(parts)
    record = np.dtype([("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attr", "<u2")])
    rows = np.zeros(len(triangles), dtype=record)
    rows["normal"] = _normals(triangles)
    rows["corners"] = triangles
    header = f"neurodevices {__version__} {family.noun} {device_id}, mm".encode("ascii")[:80]
    return header.ljust(80, b" ") + struct.pack("<I", len(triangles)) + rows.tobytes()


#: Within a part, faces meeting at more than this angle keep a sharp edge in the GLB's normals.
SMOOTH_ANGLE_DEG = 30.0


def _smooth_split(
    part: MeshPart,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.int64]]:
    """``part``'s surface with a normal per vertex: positions, unit normals and faces.

    Each face corner gets the angle-weighted mean of the normals of the faces round its vertex
    that lie within :data:`SMOOTH_ANGLE_DEG` of its own face's; a vertex whose corners get
    different normals (an edge sharper than that) is split into one vertex per normal. Faces
    keep their order and winding; vertices no face uses are left out."""
    v, f = part.vertices, part.faces
    if len(f) == 0:
        return v, np.tile([0.0, 0.0, 1.0], (len(v), 1)), np.zeros((0, 3), dtype=np.int64)
    tri = v[f]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(cross, axis=1, keepdims=True)
    face_n = np.divide(cross, length, out=np.zeros_like(cross), where=length > 0)
    angles = np.empty(f.shape)
    for k in range(3):
        a = tri[:, (k + 1) % 3] - tri[:, k]
        b = tri[:, (k + 2) % 3] - tri[:, k]
        angles[:, k] = np.arctan2(np.linalg.norm(np.cross(a, b), axis=1), (a * b).sum(1))
    corner_v = f.reshape(-1)
    corner_f = np.repeat(np.arange(len(f)), 3)
    corner_w = angles.reshape(-1)
    # Every pair of corners at the same vertex (each corner with itself included).
    order = np.argsort(corner_v, kind="stable")
    _, start, count = np.unique(corner_v[order], return_index=True, return_counts=True)
    group = np.repeat(np.arange(len(start)), count)
    reps = count[group]
    i = np.repeat(np.arange(len(order)), reps)
    first = np.repeat(np.cumsum(reps) - reps, reps)
    j = np.repeat(start[group], reps) + (np.arange(len(i)) - first)
    ci, cj = order[i], order[j]
    near = (face_n[corner_f[ci]] * face_n[corner_f[cj]]).sum(1) >= np.cos(
        np.radians(SMOOTH_ANGLE_DEG)
    )
    acc = np.zeros((len(corner_v), 3))
    np.add.at(acc, ci[near], face_n[corner_f[cj[near]]] * corner_w[cj[near], None])
    norm = np.linalg.norm(acc, axis=1)
    bad = norm == 0  # corners of zero-area faces: the mean of all faces round the vertex
    if bad.any():
        whole = np.zeros((len(v), 3))
        np.add.at(whole, corner_v, face_n[corner_f] * corner_w[:, None])
        acc[bad] = whole[corner_v[bad]]
        norm = np.linalg.norm(acc, axis=1)
        acc[norm == 0] = (0.0, 0.0, 1.0)
        norm[norm == 0] = 1.0
    corner_n = (acc / norm[:, None]).astype("<f4")
    # One output vertex per (vertex, float32 normal), in order of the vertex, then first use.
    key = np.concatenate([corner_v[:, None].astype("<f8"), corner_n.astype("<f8")], axis=1)
    _, first_use, inverse = np.unique(key, axis=0, return_index=True, return_inverse=True)
    rank = np.lexsort((first_use, corner_v[first_use]))
    new_index = np.empty(len(rank), dtype=np.int64)
    new_index[rank] = np.arange(len(rank))
    faces = new_index[inverse.reshape(-1)].reshape(-1, 3)
    chosen = first_use[rank]
    normals = corner_n[chosen].astype(np.float64)
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    return v[corner_v[chosen]], normals, faces


def glb_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """Binary glTF 2.0 of ``parts``: a root node named ``device_id`` scaled by 0.001 (glTF's
    unit is the metre; the buffers keep mm), with one child node and mesh per part named
    ``family.label``, each one triangle primitive with a material for its kind and per-vertex
    normals (:func:`_smooth_split`: smooth across edges up to :data:`SMOOTH_ANGLE_DEG`, sharp
    beyond, so vertices on a sharp edge appear once per side)."""
    if not parts:
        raise ValueError("a glTF file needs at least one part")
    split = [_smooth_split(p) for p in parts]
    largest = max(len(s[0]) for s in split)
    index_dtype = "<u2" if largest <= 0xFFFF else "<u4"
    index_component = 5123 if index_dtype == "<u2" else 5125
    material = family.material_of
    kinds = [k for k in family.kinds if any(material(p) == k for p in parts)]
    blob = bytearray()
    views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = [
        {"name": device_id, "scale": [0.001, 0.001, 0.001], "children": []}
    ]

    def view(data: bytes, target: int) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        views[-1]["target"] = target
        blob.extend(data)
        return len(views) - 1

    for part, (vertices, normals, faces) in zip(parts, split, strict=True):
        positions = np.ascontiguousarray(vertices, dtype="<f4")
        accessors.append(
            {
                "bufferView": view(positions.tobytes(), 34962),
                "componentType": 5126,
                "count": len(positions),
                "type": "VEC3",
                "min": [float(v) for v in positions.min(axis=0)],
                "max": [float(v) for v in positions.max(axis=0)],
            }
        )
        accessors.append(
            {
                "bufferView": view(np.ascontiguousarray(normals, dtype="<f4").tobytes(), 34962),
                "componentType": 5126,
                "count": len(normals),
                "type": "VEC3",
            }
        )
        indices = np.ascontiguousarray(faces, dtype=index_dtype).reshape(-1)
        accessors.append(
            {
                "bufferView": view(indices.tobytes(), 34963),
                "componentType": index_component,
                "count": len(indices),
                "type": "SCALAR",
            }
        )
        primitive = {
            "attributes": {"POSITION": len(accessors) - 3, "NORMAL": len(accessors) - 2},
            "indices": len(accessors) - 1,
            "material": kinds.index(material(part)),
            "mode": 4,
        }
        meshes.append({"name": family.label(part), "primitives": [primitive]})
        nodes[0]["children"].append(len(nodes))
        nodes.append({"name": family.label(part), "mesh": len(meshes) - 1})
    materials = []
    for kind in kinds:
        colour, metallic, roughness = family.materials[kind]
        materials.append(
            {
                "name": kind,
                "pbrMetallicRoughness": {
                    "baseColorFactor": list(colour),
                    "metallicFactor": metallic,
                    "roughnessFactor": roughness,
                },
            }
        )
    document: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": f"neurodevices {__version__}"},
        "scene": 0,
        "scenes": [{"name": device_id, "nodes": [0]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    json_chunk = _pad(json.dumps(document, separators=(",", ":")).encode("utf-8"), 4, b" ")
    bin_chunk = _pad(bytes(blob), 4, b"\0")
    chunks = (
        struct.pack("<II", len(json_chunk), 0x4E4F534A)
        + json_chunk
        + struct.pack("<II", len(bin_chunk), 0x004E4942)
        + bin_chunk
    )
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def srgb(linear: float) -> float:
    """A linear colour component (glTF's ``baseColorFactor``) as sRGB, for formats whose
    colours viewers show as given (GIFTI labels)."""
    if linear <= 0.0031308:
        return 12.92 * linear
    return float(1.055 * linear ** (1.0 / 2.4) - 0.055)


def _floats(values: NDArray[np.float32]) -> NDArray[np.str_]:
    """Each float32 as the shortest of ``%.6g`` .. ``%.9g`` that reads back to the same float32
    (``%.9g`` always does)."""
    flat = np.ascontiguousarray(values, dtype="<f4").reshape(-1)
    text = np.char.mod("%.9g", flat)
    for digits in (8, 7, 6):
        shorter = np.char.mod(f"%.{digits}g", flat)
        same = shorter.astype("<f4") == flat
        text = np.where(same, shorter, text)
    return text.reshape(values.shape)


def obj_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """Wavefront OBJ of ``parts``: ``mtllib <device_id>.mtl``, then per part an object and a group
    of the same name, ``o <kind>_<index>`` and ``g <kind>_<index>`` (``family.ident``), its
    vertices (``v``, float32 precision), ``usemtl <material>`` (``family.material_of``) and its
    triangles (``f``, 1-based indices over the whole file)."""
    noun = family.noun
    lines = [
        f"# neurodevices {__version__} {noun} {device_id}, mm, the {noun}'s own frame",
        f"mtllib {device_id}.mtl",
    ]
    offset = 1
    material = family.material_of
    for part in parts:
        name = family.ident(part)
        lines += [f"o {name}", f"g {name}"]
        lines += [" ".join(("v", *row)) for row in _floats(_positions(part)).tolist()]
        lines.append(f"usemtl {material(part)}")
        faces = (part.faces + offset).tolist()
        lines += [f"f {a} {b} {c}" for a, b, c in faces]
        offset += len(part.vertices)
    return ("\n".join(lines) + "\n").encode("ascii")


def mtl_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """The material library :func:`obj_bytes` names: one material per material present, with
    ``family.materials``' base colour as ``Kd`` (the same numbers; Blender reads ``Kd`` as
    linear, as glTF's base colour is) and its metallic and roughness as the PBR extension's
    ``Pm`` and ``Pr``."""
    lines = [f"# neurodevices {__version__} {family.noun} {device_id}: materials by part kind"]
    material = family.material_of
    for kind in family.kinds:
        if not any(material(p) == kind for p in parts):
            continue
        (r, g, b, _), metallic, roughness = family.materials[kind]
        lines += [
            "",
            f"newmtl {kind}",
            "Kd " + " ".join(f"{c:.4f}" for c in (r, g, b)),
            "Ka 0.0000 0.0000 0.0000",
            "d 1",
            "illum 2",
            f"Pm {metallic:.4f}",
            f"Pr {roughness:.4f}",
        ]
    return ("\n".join(lines) + "\n").encode("ascii")


def _vtk_array(name: str | None, vtk_type: str, values: NDArray[Any], components: int = 1) -> str:
    """A ``DataArray`` in VTK's inline ``binary`` format: base64 of a ``UInt32`` byte count and
    the little-endian values."""
    raw = np.ascontiguousarray(values).tobytes()
    data = base64.b64encode(struct.pack("<I", len(raw)) + raw).decode("ascii")
    named = f' Name="{name}"' if name else ""
    return (
        f'<DataArray type="{vtk_type}"{named} NumberOfComponents="{components}" '
        f'format="binary">{data}</DataArray>'
    )


def _vtk_strings(name: str, values: Sequence[str]) -> str:
    """A ``String`` array in VTK's ``ascii`` format: each value's bytes as numbers, ended by 0."""
    codes = " ".join(" ".join([*(str(b) for b in v.encode("ascii")), "0"]) for v in values)
    return (
        f'<Array type="String" Name="{name}" NumberOfTuples="{len(values)}" format="ascii">'
        f"{codes}</Array>"
    )


def vtp_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """VTK XML PolyData (``.vtp``) of ``parts``: points (float32), triangles as ``Polys``, and
    per-cell ``Int32`` arrays ``part`` (the part's place in ``parts``, 0-based), ``kind``
    (the material's place in ``family.kinds``), ``index``
    (the part's index within its kind) and ``UInt8`` ``outer`` (1 for a triangle on the
    device's outer surface); field data ``kind_names`` (``family.kind_names``) says what each
    ``kind`` code means."""
    positions = np.concatenate([_positions(p) for p in parts]) if parts else np.zeros((0, 3))
    offsets = np.cumsum([0] + [len(p.vertices) for p in parts])
    connectivity = np.concatenate(
        [p.faces + offsets[n] for n, p in enumerate(parts)] or [np.zeros((0, 3))]
    ).astype("<i4")
    count = len(connectivity)
    material = family.material_of
    codes = {kind: code for code, kind in enumerate(family.kinds)}
    columns: dict[str, list[NDArray[Any]]] = {"part": [], "kind": [], "index": [], "outer": []}
    for n, p in enumerate(parts):
        size = len(p.faces)
        columns["part"].append(np.full(size, n, "<i4"))
        columns["kind"].append(np.full(size, codes[material(p)], "<i4"))
        columns["index"].append(np.full(size, p.index, "<i4"))
        outer = np.zeros(size, "u1")
        outer[: p.outer_count] = 1
        columns["outer"].append(outer)
    names = " ".join(f"{n}={family.ident(p)}" for n, p in enumerate(parts))
    meaning = ", ".join(f"{code} {name}" for code, name in enumerate(family.kind_names))
    noun = family.noun
    cell_arrays = [
        _vtk_array(name, "UInt8" if name == "outer" else "Int32", np.concatenate(chunks))
        for name, chunks in columns.items()
    ]
    lines = [
        '<?xml version="1.0"?>',
        f"<!-- neurodevices {__version__} {noun} {device_id}, mm, the {noun}'s own frame. "
        f"kind: {meaning}. part: {names} -->",
        '<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian" header_type="UInt32">',
        "<PolyData>",
        "<FieldData>",
        _vtk_strings("kind_names", family.kind_names),
        "</FieldData>",
        f'<Piece NumberOfPoints="{len(positions)}" NumberOfVerts="0" NumberOfLines="0" '
        f'NumberOfStrips="0" NumberOfPolys="{count}">',
        "<Points>",
        _vtk_array("Points", "Float32", positions.astype("<f4"), 3),
        "</Points>",
        "<Polys>",
        _vtk_array("connectivity", "Int32", connectivity.reshape(-1)),
        _vtk_array("offsets", "Int32", np.arange(3, 3 * count + 1, 3, dtype="<i4")),
        "</Polys>",
        '<CellData Scalars="part">',
        *cell_arrays,
        "</CellData>",
        "</Piece>",
        "</PolyData>",
        "</VTKFile>",
    ]
    return ("\n".join(lines) + "\n").encode("ascii")


_GIFTI_HEAD = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE GIFTI SYSTEM "http://www.nitrc.org/frs/download.php/115/gifti.dtd">\n'
)
_IDENTITY = "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"


def _gifti_meta(entries: Sequence[tuple[str, str]]) -> str:
    items = "".join(
        f"<MD><Name><![CDATA[{name}]]></Name><Value><![CDATA[{value}]]></Value></MD>"
        for name, value in entries
    )
    return f"<MetaData>{items}</MetaData>"


def _gifti_array(intent: str, data_type: str, values: NDArray[Any], transform: bool) -> str:
    dims = "".join(f' Dim{i}="{n}"' for i, n in enumerate(values.shape))
    xform = (
        "<CoordinateSystemTransformMatrix><DataSpace><![CDATA[NIFTI_XFORM_UNKNOWN]]></DataSpace>"
        "<TransformedSpace><![CDATA[NIFTI_XFORM_UNKNOWN]]></TransformedSpace>"
        f"<MatrixData>{_IDENTITY}</MatrixData></CoordinateSystemTransformMatrix>"
        if transform
        else ""
    )
    data = base64.b64encode(np.ascontiguousarray(values).tobytes()).decode("ascii")
    return (
        f'<DataArray Intent="{intent}" DataType="{data_type}" ArrayIndexingOrder="RowMajorOrder" '
        f'Dimensionality="{values.ndim}"{dims} Encoding="Base64Binary" Endian="LittleEndian" '
        f'ExternalFileName="" ExternalFileOffset="">\n<MetaData/>\n{xform}'
        f"<Data>{data}</Data>\n</DataArray>\n"
    )


def gifti_surface_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """A GIFTI surface (``.surf.gii``) of ``parts``: one ``NIFTI_INTENT_POINTSET`` array
    (float32, mm, the device's frame, transform unknown) and one ``NIFTI_INTENT_TRIANGLE`` array
    (int32, 0-based over all parts). Which part a vertex belongs to is in
    :func:`gifti_label_bytes`' file: parts share no vertices."""
    positions = np.concatenate([_positions(p) for p in parts]).astype("<f4")
    offsets = np.cumsum([0] + [len(p.vertices) for p in parts])
    triangles = np.concatenate([p.faces + offsets[n] for n, p in enumerate(parts)]).astype("<i4")
    meta = _gifti_meta(
        [("generator", f"neurodevices {__version__}"), (family.noun, device_id), ("units", "mm")]
    )
    return (
        _GIFTI_HEAD
        + f'<GIFTI Version="1.0" NumberOfDataArrays="2">\n{meta}\n<LabelTable/>\n'
        + _gifti_array("NIFTI_INTENT_POINTSET", "NIFTI_TYPE_FLOAT32", positions, True)
        + _gifti_array("NIFTI_INTENT_TRIANGLE", "NIFTI_TYPE_INT32", triangles, False)
        + "</GIFTI>\n"
    ).encode("utf-8")


def gifti_label_bytes(device_id: str, parts: Sequence[MeshPart], *, family: MeshFamily) -> bytes:
    """A GIFTI label file (``.label.gii``) for :func:`gifti_surface_bytes`' surface: one
    ``NIFTI_INTENT_LABEL`` int32 value per vertex, the key of its part. Key 0 is ``???``
    (no vertex has it); key ``n + 1`` is part ``n`` of ``parts``, named ``family.label``, in its
    kind's colour (sRGB)."""
    keys = np.concatenate([np.full(len(p.vertices), n + 1, "<i4") for n, p in enumerate(parts)])
    labels = ['<Label Key="0" Red="0" Green="0" Blue="0" Alpha="0"><![CDATA[???]]></Label>']
    for n, part in enumerate(parts):
        material = family.material_of(part)
        (r, g, b, a), _, _ = family.materials[material]
        name = family.label(part) + family.label_notes.get(material, "")
        rgb = " ".join(
            f'{c}="{srgb(v):.4f}"' for c, v in zip(("Red", "Green", "Blue"), (r, g, b), strict=True)
        )
        labels.append(f'<Label Key="{n + 1}" {rgb} Alpha="{a:.4f}"><![CDATA[{name}]]></Label>')
    meta = _gifti_meta(
        [("generator", f"neurodevices {__version__}"), (family.noun, device_id), ("units", "mm")]
    )
    table = "<LabelTable>\n" + "\n".join(labels) + "\n</LabelTable>"
    return (
        _GIFTI_HEAD
        + f'<GIFTI Version="1.0" NumberOfDataArrays="1">\n{meta}\n{table}\n'
        + _gifti_array("NIFTI_INTENT_LABEL", "NIFTI_TYPE_INT32", keys, False)
        + "</GIFTI>\n"
    ).encode("utf-8")
