"""The geometry hash of a render: a sha256 of exactly what Blender is handed to draw a device.
numpy and the standard library only, so it can be computed with an older checkout's meshes.

``geometry_hash(meta, [parts, ...])`` hashes ``meta`` (a JSON-able dict: the family, the id and
whatever else the scene takes from the file, e.g. an array's contact metal) and each part's
kind, index, vertices (rounded to 1e-6 mm, so the last bit of a float does not count) and
triangles, in order. Two renders with the same hash drew the same geometry; the pictures differ
only where the render code or settings differ (``render.json`` records those).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Protocol

import numpy as np

__all__ = ["HASH_NAME", "geometry_hash"]

#: The ``render.json`` key of the hash (top level and per view).
HASH_NAME = "geometry_hash"


class _Part(Protocol):
    @property
    def kind(self) -> str: ...
    @property
    def index(self) -> int: ...
    @property
    def vertices(self) -> Any: ...
    @property
    def faces(self) -> Any: ...


def geometry_hash(meta: Mapping[str, Any], meshes: Iterable[Sequence[_Part]]) -> str:
    h = hashlib.sha256(json.dumps(dict(meta), sort_keys=True).encode())
    for parts in meshes:
        h.update(b"mesh")
        for p in parts:
            h.update(f"{p.kind} {p.index}".encode())
            v = np.round(np.asarray(p.vertices, dtype=np.float64) * 1e6).astype("<i8")
            h.update(np.ascontiguousarray(v).tobytes())
            h.update(np.ascontiguousarray(np.asarray(p.faces, dtype="<i8")).tobytes())
    return h.hexdigest()
