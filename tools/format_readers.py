"""Readers for the mesh files the build writes, written from ``docs/formats.md`` and the format
specifications, not from the writers, so a test that reads back what was written checks the
files a third party would see. ``tools/build_hashes.py compare`` reads two builds with them."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray


@dataclass
class ReadPart:
    name: str
    vertices: NDArray[np.float64]
    faces: NDArray[np.int64]
    #: ``outer_triangle_count`` of a leadmesh part; ``None`` where the format has none.
    outer_count: int | None = None


def read_leadmesh(data: bytes) -> tuple[dict[str, Any], list[ReadPart]]:
    """The header and the parts of a ``neurodevices.leadmesh`` file."""
    return _read_mesh(data, b"NDLM")


def read_arraymesh(data: bytes) -> tuple[dict[str, Any], list[ReadPart]]:
    """The header and the parts of a ``neurodevices.arraymesh`` file: a leadmesh's layout with
    the magic ``NDAM``."""
    return _read_mesh(data, b"NDAM")


def _read_mesh(data: bytes, magic: bytes) -> tuple[dict[str, Any], list[ReadPart]]:
    assert data[:4] == magic
    version, length = struct.unpack_from("<II", data, 4)
    assert version == 1 and length % 4 == 0
    header: dict[str, Any] = json.loads(data[12 : 12 + length].decode("utf-8"))
    body = 12 + length
    dtype = {"uint16": "<u2", "uint32": "<u4"}[header["index_type"]]
    positions = np.frombuffer(
        data, "<f4", header["vertex_count"] * 3, body + header["positions_offset"]
    ).reshape(-1, 3)
    triangles = np.frombuffer(
        data, dtype, header["triangle_count"] * 3, body + header["triangles_offset"]
    ).reshape(-1, 3)
    end = body + header["triangles_offset"] + triangles.nbytes
    assert end == len(data), "trailing bytes"
    parts = []
    for p in header["parts"]:
        v = positions[p["first_vertex"] : p["first_vertex"] + p["vertex_count"]]
        f = triangles[p["first_triangle"] : p["first_triangle"] + p["triangle_count"]]
        outer = p["outer_triangle_count"]
        assert 0 <= outer <= p["triangle_count"]
        parts.append(ReadPart(p["name"], v.astype(np.float64), f.astype(np.int64), outer))
    return header, parts


def read_ply(data: bytes) -> tuple[list[str], NDArray[np.float64], NDArray[np.int64], NDArray[Any]]:
    """Comments, vertices, faces and each face's ``part`` of a binary PLY as written."""
    end = data.index(b"end_header\n") + len(b"end_header\n")
    lines = data[:end].decode("ascii").splitlines()
    assert lines[:2] == ["ply", "format binary_little_endian 1.0"]
    comments = [line[len("comment ") :] for line in lines if line.startswith("comment ")]
    counts = {
        line.split()[1]: int(line.split()[2]) for line in lines if line.startswith("element ")
    }
    props = [line for line in lines if line.startswith("property ")]
    assert props == [
        "property float x",
        "property float y",
        "property float z",
        "property list uchar uint vertex_indices",
        "property ushort part",
    ]
    nv, nf = counts["vertex"], counts["face"]
    vertices = np.frombuffer(data, "<f4", nv * 3, end).reshape(-1, 3)
    face_type = np.dtype([("n", "u1"), ("v", "<u4", (3,)), ("part", "<u2")])
    faces = np.frombuffer(data, face_type, nf, end + vertices.nbytes)
    assert end + vertices.nbytes + faces.nbytes == len(data)
    assert (faces["n"] == 3).all()
    return (
        comments,
        vertices.astype(np.float64),
        faces["v"].astype(np.int64),
        faces["part"],
    )


def read_stl(data: bytes) -> tuple[bytes, NDArray[np.float64], NDArray[np.float64]]:
    """Header, normals ``(T, 3)`` and corners ``(T, 3, 3)`` of a binary STL."""
    (count,) = struct.unpack_from("<I", data, 80)
    assert len(data) == 84 + 50 * count
    record = np.dtype([("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attr", "<u2")])
    rows = np.frombuffer(data, record, count, 84)
    return data[:80], rows["normal"].astype(np.float64), rows["corners"].astype(np.float64)


def read_glb(data: bytes) -> tuple[dict[str, Any], bytes]:
    """The JSON and the BIN chunk of a GLB, checking the container (glTF 2.0, section 4.4)."""
    magic, version, length = struct.unpack_from("<III", data, 0)
    assert (magic, version, length) == (0x46546C67, 2, len(data))
    json_length, json_type = struct.unpack_from("<II", data, 12)
    assert json_type == 0x4E4F534A and json_length % 4 == 0
    document: dict[str, Any] = json.loads(data[20 : 20 + json_length].decode("utf-8"))
    at = 20 + json_length
    bin_length, bin_type = struct.unpack_from("<II", data, at)
    assert bin_type == 0x004E4942 and bin_length % 4 == 0
    assert at + 8 + bin_length == len(data)
    return document, data[at + 8 : at + 8 + bin_length]


def glb_parts(document: dict[str, Any], blob: bytes) -> list[ReadPart]:
    """Each mesh's single triangle primitive, by the accessors and buffer views."""
    sizes = {5123: "<u2", 5125: "<u4", 5126: "<f4"}
    width = {"SCALAR": 1, "VEC3": 3}

    def accessor(i: int) -> NDArray[Any]:
        a = document["accessors"][i]
        view = document["bufferViews"][a["bufferView"]]
        assert view["byteOffset"] % 4 == 0
        n = a["count"] * width[a["type"]]
        values = np.frombuffer(blob, sizes[a["componentType"]], n, view["byteOffset"])
        assert values.nbytes == view["byteLength"]
        return values.reshape(a["count"], width[a["type"]])

    parts = []
    for mesh in document["meshes"]:
        (primitive,) = mesh["primitives"]
        assert primitive["mode"] == 4
        vertices = accessor(primitive["attributes"]["POSITION"]).astype(np.float64)
        faces = accessor(primitive["indices"]).reshape(-1, 3).astype(np.int64)
        parts.append(ReadPart(mesh["name"], vertices, faces))
    return parts


def glb_normals(document: dict[str, Any], blob: bytes) -> list[NDArray[np.float64]]:
    """Each mesh's ``NORMAL`` attribute, one row per vertex."""
    out = []
    for mesh in document["meshes"]:
        (primitive,) = mesh["primitives"]
        a = document["accessors"][primitive["attributes"]["NORMAL"]]
        assert (a["componentType"], a["type"]) == (5126, "VEC3")
        view = document["bufferViews"][a["bufferView"]]
        assert view["byteOffset"] % 4 == 0 and view["byteLength"] == 12 * a["count"]
        values = np.frombuffer(blob, "<f4", 3 * a["count"], view["byteOffset"])
        out.append(values.reshape(-1, 3).astype(np.float64))
    return out


def read_mtl(data: bytes) -> dict[str, dict[str, list[str]]]:
    """Each ``newmtl`` of a Wavefront material library, with its statements' arguments."""
    materials: dict[str, dict[str, list[str]]] = {}
    current: dict[str, list[str]] | None = None
    for line in data.decode("ascii").splitlines():
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        if fields[0] == "newmtl":
            current = materials.setdefault(fields[1], {})
        else:
            assert current is not None, line
            current[fields[0]] = fields[1:]
    return materials
