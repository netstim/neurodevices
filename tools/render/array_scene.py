"""The render job of a cortical array, computed from its file: where the array lies, what each
view frames, and the meshes handed to Blender. numpy only; ``blender_scene.py`` builds and
renders it.

World frame (Blender's, as for the leads in ``scene.py``): ground at ``z = 0``. The flat array
lies above it with its contact side up: the array frame turned half a turn about ``x`` (the
contact faces, ``z = 0`` facing ``-z``, then face ``+z``), the outline's centre over the world
origin, the sheet's underside :data:`LIFT_MM` above the ground. The camera's ``azimuth`` and
``elevation`` are those of ``scene.camera_matrix``. All lengths are mm.

The conformed view draws the array bent over a sphere of :data:`SPHERE_RADIUS_MM`
(``neurodevices.grids.place.conform_array`` through synthetic contact positions on it), turned
so the contact side, the concave one, faces up. The sphere is not drawn.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scene import SENSOR_WIDTH_MM, ViewSpec, fit_camera

from neurodevices.grids import CorticalArray
from neurodevices.grids.export import glb_bytes
from neurodevices.grids.mesh import Part, outline_polygon
from neurodevices.grids.place import conform_array

__all__ = [
    "ARRAY_VIEWS",
    "CONFORMED_NOTE",
    "LIFT_MM",
    "SPHERE_RADIUS_MM",
    "array_job",
    "array_matrix",
    "array_specs",
    "conformed_parts",
    "detail_contacts",
    "parts_glb",
    "metal",
    "render_parts",
    "sphere_positions",
    "two_sided",
]

Array = NDArray[np.float64]

#: The sheet's underside floats this far above the ground: a soft shadow, no contact line.
LIFT_MM = 1.5
#: The radius of the sphere the conformed view bends the array over.
SPHERE_RADIUS_MM = 70.0
#: What ``render.json`` says about the conformed picture.
CONFORMED_NOTE = f"bent over a sphere of {SPHERE_RADIUS_MM:g} mm radius"
#: The contacts a detail view frames: this many neighbours in the row nearest the camera.
DETAIL_CONTACTS = 2
#: Facets round a contact's circle in the pictures: no facet shows in a detail view.
RESOLUTION = 128
#: The bent sheet's longest triangle edge, mm: the bend reads smooth.
CONFORMED_EDGE_MM = 1.0

#: The array views. ``size`` and ``samples`` are overridden from the command line; ``roll`` is
#: unused. The turntable is rendered for a two-sided array only.
ARRAY_VIEWS: dict[str, ViewSpec] = {
    "hero": ViewSpec("hero", "still", 38.0, -28.0, 0.0, 0.0, 100.0, 0.08, (3200, 2000), 128),
    "detail": ViewSpec("detail", "still", 24.0, -16.0, 0.0, 0.0, 135.0, 0.05, (1600, 1000), 128),
    "conformed": ViewSpec(
        "conformed", "still", 32.0, -30.0, 0.0, 0.0, 85.0, 0.08, (3200, 2000), 128
    ),
    "turntable": ViewSpec(
        "turntable", "turntable", 20.0, 0.0, 0.0, 0.0, 100.0, 0.1, (960, 360), 48, 72
    ),
}


def two_sided(array: CorticalArray) -> bool:
    return bool(array.layout.back)


def array_specs(array: CorticalArray, specs: Sequence[ViewSpec]) -> list[ViewSpec]:
    """The views an array gets: the turntable only on a two-sided array (it shows both faces;
    a one-sided array turning shows its bare back half the time)."""
    return [s for s in specs if s.kind != "turntable" or two_sided(array)]


def metal(array: CorticalArray) -> str:
    """``"stainless"`` or ``"platinum"`` (platinum and its alloys): the contacts' material."""
    return "stainless" if "stainless" in array.contact.material.lower() else "platinum"


def _flip() -> Array:
    """The half turn about ``x``: the contact side up."""
    return np.diag([1.0, -1.0, -1.0])


def array_matrix(array: CorticalArray, lift: float = LIFT_MM) -> Array:
    """4x4 world-from-array: contact side up, the outline's centre over the origin, the sheet's
    underside ``lift`` above the ground."""
    x0, x1, y0, y1 = array.outline.bounds
    matrix = np.eye(4)
    matrix[:3, :3] = _flip()
    matrix[:3, 3] = [-(x0 + x1) / 2.0, (y0 + y1) / 2.0, array.sheet.thickness + lift]
    return matrix


def _world(matrix: Array, local: Array) -> Array:
    out: Array = local @ matrix[:3, :3].T + matrix[:3, 3]
    return out


def outline_points(array: CorticalArray) -> Array:
    """The outline at the sheet's two faces, in the array frame."""
    ring = outline_polygon(array.outline, 64)
    t = array.sheet.thickness
    return np.vstack([np.c_[ring, np.zeros(len(ring))], np.c_[ring, np.full(len(ring), t)]])


def _circle(centre: Sequence[float], radius: float, n: int = 24) -> Array:
    a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    out: Array = np.c_[centre[0] + radius * np.cos(a), centre[1] + radius * np.sin(a), np.zeros(n)]
    return out


def detail_contacts(array: CorticalArray, matrix: Array) -> list[int]:
    """The contacts a detail view frames: up to :data:`DETAIL_CONTACTS` neighbours along the
    front row (the contact-side row nearest the camera, which looks from world ``-y``), from its
    low-``x`` end."""
    front = [k for k in range(1, array.num_contacts + 1) if not array.faces_back(k)]
    world = _world(matrix, np.asarray([array.coords_mm[k - 1] for k in front]))
    nearest = world[:, 1].min()
    row = [k for k, p in zip(front, world, strict=True) if p[1] <= nearest + 1e-6]
    row.sort(key=lambda k: float(_world(matrix, np.asarray([array.coords_mm[k - 1]]))[0, 0]))
    return row[:DETAIL_CONTACTS]


def detail_points(array: CorticalArray, contacts: Sequence[int], matrix: Array) -> Array:
    """What a detail view must show, in the world: the contacts' discs and the stretch of the
    sheet's edge in front of them (towards world ``-y``), at both faces."""
    r = array.contact.disc_diameter / 2.0
    centres = np.asarray([array.coords_mm[k - 1] for k in contacts])
    discs = _world(matrix, np.vstack([_circle(c, r) for c in centres]))
    edge = _world(matrix, outline_points(array))
    lo, hi = discs[:, 0].min(), discs[:, 0].max()
    keep = (edge[:, 1] <= discs[:, 1].min()) & (edge[:, 0] >= lo) & (edge[:, 0] <= hi)
    return np.vstack([discs, edge[keep]])


def sphere_positions(array: CorticalArray, radius: float = SPHERE_RADIUS_MM) -> tuple[Array, Array]:
    """Synthetic positions of the front contacts on a sphere of ``radius`` touching the flat
    array's contact face at the outline's centre, distances from that point kept along great
    circles; and the sphere's centre, on the contact side (``-z``)."""
    x0, x1, y0, y1 = array.outline.bounds
    middle = np.array([(x0 + x1) / 2.0, (y0 + y1) / 2.0])
    centre = np.array([middle[0], middle[1], -radius])
    flat = np.asarray(array.coords_mm)[:, :2] - middle
    d = np.linalg.norm(flat, axis=1)
    angle = d / radius
    with np.errstate(invalid="ignore", divide="ignore"):
        direction = np.where(d[:, None] > 0, flat / d[:, None], 0.0)
    points = np.c_[
        middle + radius * np.sin(angle)[:, None] * direction, -radius + radius * np.cos(angle)
    ]
    return points, centre


def conformed_parts(array: CorticalArray, resolution: int = RESOLUTION) -> list[Part]:
    """The array bent over the sphere (:func:`sphere_positions`) by ``conform_array`` through
    its front contacts."""
    front = [k for k in range(1, array.num_contacts + 1) if not array.faces_back(k)]
    points, centre = sphere_positions(array)
    bent = conform_array(
        array,
        points[np.asarray(front) - 1],
        front,
        toward=centre,
        resolution=resolution,
        max_edge_mm=CONFORMED_EDGE_MM,
    )
    return bent.parts


def render_parts(parts: Sequence[Part]) -> list[Part]:
    """What Blender draws: each contact whole (its disc under the sheet's rim shows through the
    translucent silicone), the sheet's outer skin only (no walls inside it against the metal)."""
    out = []
    for p in parts:
        if p.kind == "sheet":
            p = Part(p.kind, p.index, p.vertices, p.faces[: p.outer_count], p.outer_count)
        out.append(p)
    return out


def parts_glb(array: CorticalArray, parts: Sequence[Part]) -> bytes:
    """The GLB Blender reads: :func:`render_parts` of ``parts``."""
    return glb_bytes(array.id, render_parts(parts))


def conformed_matrix(parts: Sequence[Part], lift: float = LIFT_MM) -> Array:
    """4x4 world-from-bent-array: contact side (concave) up, centred over the origin, its
    lowest point ``lift`` above the ground."""
    v = np.vstack([p.vertices for p in parts]) @ _flip().T
    matrix = np.eye(4)
    matrix[:3, :3] = _flip()
    lo, hi = v.min(axis=0), v.max(axis=0)
    matrix[:3, 3] = [-(lo[0] + hi[0]) / 2.0, -(lo[1] + hi[1]) / 2.0, lift - lo[2]]
    return matrix


def view_job(
    array: CorticalArray, spec: ViewSpec, bent: Sequence[Part] | None = None
) -> dict[str, Any]:
    """One view's entry in the Blender job: the array and camera matrices and settings."""
    extra: dict[str, Any] = {}
    if spec.name == "conformed":
        if bent is None:
            raise ValueError("the conformed view needs the bent parts")
        matrix = conformed_matrix(bent)
        world = _world(matrix, np.vstack([p.vertices for p in bent if p.kind == "sheet"]))
        extra["illustration"] = CONFORMED_NOTE
    elif spec.kind == "turntable":
        # Turning about world x through the sheet's middle, high enough to clear the ground.
        _, _, y0, y1 = array.outline.bounds
        height = (y1 - y0) / 2.0 + LIFT_MM + array.sheet.thickness
        matrix = array_matrix(array, lift=height - array.sheet.thickness / 2.0)
        world = _turn_points(array, matrix, height)
        extra["axis_height"] = height
    elif spec.name == "detail":
        matrix = array_matrix(array)
        contacts = detail_contacts(array, matrix)
        world = detail_points(array, contacts, matrix)
        extra["contacts"] = contacts
    else:
        matrix = array_matrix(array)
        world = _world(matrix, outline_points(array))
    camera = fit_camera(
        world,
        elevation=spec.elevation,
        azimuth=spec.azimuth,
        tilt=spec.tilt,
        lens=spec.lens,
        size=spec.size,
        margin=spec.margin,
    )
    return {
        "name": spec.name,
        "kind": spec.kind,
        "size": list(spec.size),
        "samples": spec.samples,
        "frames": spec.frames,
        "lead_matrix": matrix.tolist(),
        "camera_matrix": camera.matrix.tolist(),
        "lens": spec.lens,
        "shift": list(camera.shift),
        "sensor_width": SENSOR_WIDTH_MM,
        "target": camera.extra["target"],
        # Lights and ground follow the whole array's size, also in a close view (soft shadows).
        "scale": max(float(np.ptp(world, axis=0).max()), _extent(array)),
        "axis_height": extra.pop("axis_height", float(matrix[2, 3])),
        "radius": array.sheet.thickness,
        **extra,
    }


def _extent(array: CorticalArray) -> float:
    x0, x1, y0, y1 = array.outline.bounds
    return max(x1 - x0, y1 - y0)


def _turn_points(array: CorticalArray, matrix: Array, axis_z: float) -> Array:
    """Points bounding the array as it turns about world ``x`` at height ``axis_z``."""
    world = _world(matrix, outline_points(array))
    reach = float(np.hypot(world[:, 1], world[:, 2] - axis_z).max())
    a = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
    xs = np.linspace(world[:, 0].min(), world[:, 0].max(), 24)
    return np.array([[x, reach * math.cos(t), axis_z + reach * math.sin(t)] for x in xs for t in a])


def array_job(
    array: CorticalArray, specs: Sequence[ViewSpec], mesh: str, bent_mesh: str | None = None,
    bent: Sequence[Part] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """An array's entry in the Blender job: its meshes, the contacts' metal and its views."""
    views = []
    for spec in array_specs(array, specs):
        view = view_job(array, spec, bent)
        view["mesh"] = bent_mesh if spec.name == "conformed" else mesh
        views.append(view)
    return {"id": array.id, "family": "grids", "metal": metal(array), "views": views}
