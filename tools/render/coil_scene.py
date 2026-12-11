"""The render job of a TMS coil's schematic, computed from its file: where the coil lies, what
each view frames, and the mesh handed to Blender. numpy only; ``blender_scene.py`` builds and
renders it.

The picture shows what ``neurodevices.coils.mesh.coil_mesh`` draws and nothing else: the casing
as the box or disc its stated outer dimensions bound, each wing's winding as a flat ring. No
handle, cable, turns, conductor, logo or field. Only coils with a drawing (``coil.geometry``)
are rendered.

World frame (Blender's, as for the leads in ``scene.py``): ground at ``z = 0``, the coil centred
over the origin, its lowest point :data:`LIFT_MM` above the ground. ``hero`` lies the coil with
its head side up (the coil frame's ``+z``, into the head, is world ``+z``), ``detail`` turned
over (a half turn about ``x``): its back up. All lengths are mm.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scene import SENSOR_WIDTH_MM, ViewSpec, fit_camera

from neurodevices.coils import Coil
from neurodevices.coils.export import glb_bytes
from neurodevices.coils.mesh import Part, coil_mesh

__all__ = [
    "BENT_HERO",
    "COIL_VIEWS",
    "LIFT_MM",
    "RESOLUTION",
    "SCHEMATIC_NOTE",
    "SHOWS",
    "coil_job",
    "coil_matrix",
    "coil_parts",
    "drawn",
    "parts_glb",
    "render_parts",
    "view_job",
]

Array = NDArray[np.float64]

#: The coil's lowest point floats this far above the ground: a soft shadow, no contact line.
LIFT_MM = 4.0
#: Corners of each drawn circle: no facet shows on a ring or a round casing.
RESOLUTION = 256
#: The casing is drawn this much larger on every side than stated, so its faces do not coincide
#: with the rings' (:func:`render_parts`); far below what a picture shows.
CASING_GAP_MM = 0.05
#: What ``render.json`` says about every coil picture (the site's caption).
SCHEMATIC_NOTE = (
    "casing outline and winding rings from manufacturer values; not the real casing shape, "
    "not a field model"
)

#: The coil views: ``hero`` the head side in three-quarter view, ``detail`` the back in
#: three-quarter view (the coil turned over), seen from the other side. ``size`` and
#: ``samples`` are overridden from the command line; ``roll`` is unused.
COIL_VIEWS: dict[str, ViewSpec] = {
    "hero": ViewSpec("hero", "still", 34.0, -32.0, 0.0, 0.0, 85.0, 0.08, (3200, 2000), 128),
    "detail": ViewSpec("detail", "still", 34.0, 148.0, 0.0, 0.0, 85.0, 0.08, (1600, 1000), 128),
}
#: The hero of a bent coil (two wings at an angle): low and nearly along ``y``, so the angle
#: between the wings shows, the head side (inside the angle) towards the camera.
BENT_HERO = ViewSpec("hero", "still", 20.0, -12.0, 0.0, 0.0, 85.0, 0.08, (3200, 2000), 128)
#: What each view shows, for ``render.json``.
SHOWS = {
    "hero": "the head side, three-quarter view",
    "hero-bent": "the head side, seen along the wings' bend: the angle between the wings",
    "detail": "the back (away from the head), three-quarter view",
}


def drawn(coil: Coil) -> bool:
    """Whether the coil has a drawing and so pictures."""
    return coil.geometry is not None


def bent(coil: Coil) -> bool:
    return coil.geometry is not None and any(w.tilt for w in coil.geometry.wings)


def coil_parts(coil: Coil, resolution: int = RESOLUTION) -> list[Part]:
    """What Blender draws: every part of the drawing whole (the rings inside the casing show
    through it)."""
    return coil_mesh(coil, resolution=resolution)


def render_parts(parts: Sequence[Part], gap: float = CASING_GAP_MM) -> list[Part]:
    """``parts`` with each casing ``gap`` larger on every side (about the centre of its box),
    so its faces do not coincide with a ring's face in the head-side surface (D18), which
    would render as speckle."""
    out = []
    for p in parts:
        if p.kind == "casing":
            lo, hi = p.vertices.min(axis=0), p.vertices.max(axis=0)
            centre, half = (lo + hi) / 2.0, (hi - lo) / 2.0
            v = centre + (p.vertices - centre) * (1.0 + gap / half)
            p = Part(p.kind, p.index, v, p.faces, p.outer_count, p.per_wing)
        out.append(p)
    return out


def parts_glb(coil: Coil, parts: Sequence[Part]) -> bytes:
    """The GLB Blender reads: :func:`render_parts` of ``parts``."""
    return glb_bytes(coil.id, render_parts(parts))


def coil_matrix(parts: Sequence[Part], back_up: bool = False, lift: float = LIFT_MM) -> Array:
    """4x4 world-from-coil: head side up (``back_up``: turned over about ``x``), centred over
    the origin, the lowest point ``lift`` above the ground."""
    turn = np.diag([1.0, -1.0, -1.0]) if back_up else np.eye(3)
    v = np.vstack([p.vertices for p in parts]) @ turn.T
    lo, hi = v.min(axis=0), v.max(axis=0)
    matrix = np.eye(4)
    matrix[:3, :3] = turn
    matrix[:3, 3] = [-(lo[0] + hi[0]) / 2.0, -(lo[1] + hi[1]) / 2.0, lift - lo[2]]
    return matrix


def view_spec(coil: Coil, spec: ViewSpec) -> ViewSpec:
    """``spec``, or :data:`BENT_HERO` at its size and samples for a bent coil's hero."""
    if spec.name == "hero" and bent(coil):
        return dataclasses.replace(BENT_HERO, size=spec.size, samples=spec.samples)
    return spec


def view_job(coil: Coil, spec: ViewSpec, parts: Sequence[Part]) -> dict[str, Any]:
    """One view's entry in the Blender job: the coil and camera matrices and settings."""
    spec = view_spec(coil, spec)
    matrix = coil_matrix(parts, back_up=spec.name == "detail")
    local = np.vstack([p.vertices for p in parts])
    world = local @ matrix[:3, :3].T + matrix[:3, 3]
    camera = fit_camera(
        world,
        elevation=spec.elevation,
        azimuth=spec.azimuth,
        tilt=spec.tilt,
        lens=spec.lens,
        size=spec.size,
        margin=spec.margin,
    )
    shows = "hero-bent" if spec.name == "hero" and bent(coil) else spec.name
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
        "scale": float(np.ptp(world, axis=0).max()),
        "axis_height": float(matrix[2, 3]),
        "radius": 0.0,
        "shows": SHOWS[shows],
    }


def coil_job(
    coil: Coil, specs: Sequence[ViewSpec], mesh: str, parts: Sequence[Part]
) -> dict[str, Any]:
    """A coil's entry in the Blender job: its mesh and its views."""
    views = []
    for spec in specs:
        view = view_job(coil, spec, parts)
        view["mesh"] = mesh
        views.append(view)
    return {"id": coil.id, "family": "coils", "views": views}
