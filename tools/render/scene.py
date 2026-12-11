"""The render job of a lead, computed from its file: what to frame, where the camera and lights
go, and the mesh handed to Blender. numpy only; ``blender_scene.py`` builds and renders it.

World frame (Blender's): ground at ``z = 0``, the lead lying on it along ``+x`` with its tip at
the origin, its axis at the height of its widest radius. A view turns the lead about its axis
(``roll``, degrees; at 0 the marker side, the lead's ``+y``, points up) and puts the camera at
an ``azimuth`` (degrees about the world ``z`` from ``-y``; negative moves it towards the tip) and
an ``elevation`` above the ground, at the distance that fits the framed stretch of the lead into
the picture. All lengths are mm.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from neurodevices.leads import Lead, contact_spans, levels_of, section_diameters
from neurodevices.leads.export import glb_bytes
from neurodevices.leads.mesh import Part, lead_mesh, marker_arcs, segment_azimuths

__all__ = [
    "SENSOR_WIDTH_MM",
    "VIEWS",
    "Camera",
    "ViewKind",
    "ViewSpec",
    "array_top",
    "camera_matrix",
    "choose_roll",
    "column_visibility",
    "detail_top",
    "fit_camera",
    "lead_matrix",
    "outer_glb",
    "project",
    "receding",
    "sample_points",
    "view_job",
]

Array = NDArray[np.float64]
ViewKind = Literal["still", "turntable"]

#: The camera's sensor width; the lens is given against it (35 mm film).
SENSOR_WIDTH_MM = 36.0
#: The hero frames at least this much of the lead, so a short array shows some shaft.
HERO_MIN_SPAN_MM = 16.0
#: ... but no more than this many diameters of a thin wire (a rat electrode is 0.1 mm thick).
HERO_MIN_DIAMETERS = 60.0
#: The detail and turntable frame at least this many diameters (a single tiny contact).
DETAIL_MIN_DIAMETERS = 6.0
#: A detail view frames the tip and up to this many levels (all levels on a directional lead),
#: no further than :data:`DETAIL_MAX_MM` unless that leaves fewer than two levels.
DETAIL_LEVELS = 4
DETAIL_MAX_MM = 16.0
#: The lead floats this many of its radii above the ground: a soft shadow, no contact line.
LIFT = 1.5
#: How far past an open-ended marker's start a view frames (Aleva's stripe runs to the shaft
#: top).
OPEN_MARKER_SHOWN_MM = 2.0
#: A hero of a ring array longer than this many of its diameters looks along the lead from beside
#: its tip (:data:`RECEDING`): sEEG leads with eight or more contacts and the long thin Ad-Tech
#: leads (32 and more); thick long leads (3391, L303, NeuroPace 10 mm, Ad-Tech BF08R SP05X/SP21X:
#: 20 to 30) keep the normal hero.
LONG_ARRAY_DIAMETERS = 31.0
#: ... and frames the tip and this many diameters of the lead; the rest of the array runs out of
#: the picture, so the first contacts stay large.
RECEDING_DIAMETERS = 30.0
#: A roll that shows two segment columns keeps at least this share of the best marker score.
MARKER_KEEP = 0.5


@dataclass(frozen=True)
class ViewSpec:
    """How one view looks at a lead; the framed stretch comes from the lead."""

    name: str
    kind: ViewKind
    elevation: float
    azimuth: float
    #: The camera's turn about its own view axis, degrees: tilts the lead in the picture.
    tilt: float
    #: The lead's turn about its axis away from marker-up, degrees, towards the camera; on a
    #: lead with a marker that is not a full ring, where :func:`choose_roll` starts looking.
    roll: float
    #: Focal length against :data:`SENSOR_WIDTH_MM`.
    lens: float
    #: The share of the picture's half-width and half-height kept free around the framed stretch.
    margin: float
    size: tuple[int, int]
    samples: int
    frames: int = 1


#: The default views. ``size`` and ``samples`` are overridden from the command line.
VIEWS: dict[str, ViewSpec] = {
    "hero": ViewSpec("hero", "still", 20.0, -30.0, -9.0, 55.0, 135.0, 0.10, (3200, 2000), 64),
    "detail": ViewSpec("detail", "still", 12.0, -10.0, 0.0, 35.0, 135.0, 0.08, (1600, 1000), 64),
    "turntable": ViewSpec(
        "turntable", "turntable", 12.0, 0.0, 0.0, 0.0, 135.0, 0.1, (960, 360), 48, 72
    ),
}
#: The hero of a long array (:data:`LONG_ARRAY_DIAMETERS`): a normal lens beside the tip, looking
#: up the lead, so the first contacts are in front and the array recedes, the near end about 2.4
#: times as thick on screen as the far end.
RECEDING = ViewSpec("hero", "still", 10.0, -55.0, -10.0, 55.0, 50.0, 0.06, (3200, 2000), 64)


def receding(lead: Lead) -> bool:
    """Whether the lead's hero is :data:`RECEDING`: a ring array longer than
    :data:`LONG_ARRAY_DIAMETERS` of the lead's diameter."""
    return not lead.directional and array_top(lead) > LONG_ARRAY_DIAMETERS * 2.0 * max_radius(lead)


def array_top(lead: Lead) -> float:
    """The top of the highest contact or marker piece; an open-ended piece counts
    :data:`OPEN_MARKER_SHOWN_MM` past its start."""
    top = contact_spans(lead)[-1][1]
    for piece in lead.marker:
        end = piece.z1 if math.isfinite(piece.z1) else piece.z0 + OPEN_MARKER_SHOWN_MM
        top = max(top, end)
    return top


def detail_top(lead: Lead) -> float:
    """The top of what a detail view frames: the whole array and marker of a directional lead,
    else the first :data:`DETAIL_LEVELS` levels, as many as end within :data:`DETAIL_MAX_MM`
    but at least two (one on a single-contact lead)."""
    if lead.directional:
        return array_top(lead)
    tops = [z1 for _, z1 in contact_spans(lead)][:DETAIL_LEVELS]
    within = [z for z in tops if z <= DETAIL_MAX_MM]
    return within[-1] if len(within) >= 2 else tops[min(1, len(tops) - 1)]


def framed_span(lead: Lead, view: str, is_receding: bool = False) -> tuple[float, float]:
    """The stretch ``(z0, z1)`` of the lead's axis a view fits into its picture: at least
    :data:`HERO_MIN_SPAN_MM` (or :data:`HERO_MIN_DIAMETERS` of a thin wire) for the hero,
    :data:`RECEDING_DIAMETERS` for a receding hero, at least :data:`DETAIL_MIN_DIAMETERS` for
    the others."""
    diameter = 2.0 * max_radius(lead)
    if view == "hero" and is_receding:
        return 0.0, RECEDING_DIAMETERS * diameter
    if view == "hero":
        return 0.0, max(array_top(lead), min(HERO_MIN_SPAN_MM, HERO_MIN_DIAMETERS * diameter))
    return 0.0, max(detail_top(lead), DETAIL_MIN_DIAMETERS * diameter)


def max_radius(lead: Lead) -> float:
    d = section_diameters(lead)
    return max(d.tip, d.contact, d.gap, d.body) / 2.0


def _rot_x(deg: float) -> Array:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def lead_matrix(lead: Lead, roll: float) -> Array:
    """4x4 world-from-lead: the lead's ``+z`` along world ``+x``, its ``+y`` up turned by
    ``roll`` degrees about the axis (positive towards ``-y``, the camera side), its lowest point
    :data:`LIFT` radii above the ground."""
    # Columns: where the lead's x, y, z go at roll 0 (+y, +z, +x: right-handed).
    base = np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    matrix = np.eye(4)
    matrix[:3, :3] = _rot_x(roll) @ base
    matrix[2, 3] = max_radius(lead) * (1.0 + LIFT)
    return matrix


def _back(spec: ViewSpec) -> Array:
    """The unit vector from the framed stretch towards the camera."""
    return camera_matrix(np.zeros(3), spec.elevation, spec.azimuth, spec.tilt, 1.0)[:3, 2]


def marker_visibility(lead: Lead, roll: float, back: Array) -> list[float]:
    """How much of each marker piece faces a far camera in direction ``back`` (world) when the
    lead is turned by ``roll``: the piece's area weighted by the cosine towards the camera, in
    mm². A full ring counts nothing: it looks the same at every roll."""
    view = lead_matrix(lead, roll)[:3, :3].T @ back
    r = max_radius(lead)
    seen = []
    for m in marker_arcs(lead):
        if m.centre_deg is None:
            continue
        zs = np.linspace(m.z0, m.z1, 12)
        total = 0.0
        for z in zs:
            start, end = m.span_at(float(z))
            a = np.radians(np.linspace(start, end, 25))
            facing = np.clip(np.cos(a) * view[0] + np.sin(a) * view[1], 0.0, None)
            total += float(facing.mean()) * math.radians(end - start) * r
        seen.append(total * (m.z1 - m.z0) / len(zs))
    return seen


def column_visibility(lead: Lead, roll: float, back: Array) -> list[float]:
    """How squarely each column of segmented contacts (one azimuth) faces a far camera in
    direction ``back``: the cosine between the column's middle and the camera, at least 0."""
    view = lead_matrix(lead, roll)[:3, :3].T @ back
    across = math.hypot(view[0], view[1]) or 1.0
    azimuths = sorted({round(a, 6) for a in segment_azimuths(lead).values()})
    return [
        max(0.0, (math.cos(math.radians(a)) * view[0] + math.sin(math.radians(a)) * view[1]))
        / across
        for a in azimuths
    ]


def choose_roll(lead: Lead, spec: ViewSpec) -> float:
    """The roll that shows two columns of segments at once (the second best facing one as well as
    it can) while the marker stays readable (at least :data:`MARKER_KEEP` of its best score), the
    one nearest ``spec.roll`` among equals. The marker's score: every piece that is not a full
    ring as much as it can, all of them rather than one fully (the sum of square roots). Without
    segments, the roll that shows the marker best; ``spec.roll`` without either."""
    back = _back(spec)
    rolls = [(spec.roll + 5.0 * ((step + 1) // 2) * (-1) ** step) % 360.0 for step in range(72)]
    markers = [sum(math.sqrt(v) for v in marker_visibility(lead, r, back)) for r in rolls]
    has_segments = bool(segment_azimuths(lead))
    if not has_segments and not any(marker_arcs_with_side(lead)):
        return spec.roll
    floor = MARKER_KEEP * max(markers)
    best, best_score = spec.roll, (-1.0, -1.0)
    for roll, marker in zip(rolls, markers, strict=True):
        if marker < floor - 1e-9:
            continue
        columns = sorted(column_visibility(lead, roll, back), reverse=True)
        second = columns[1] if len(columns) > 1 else 0.0
        score = (round(second, 6), round(marker, 6))
        if score > best_score:
            best, best_score = roll, score
    return best


def marker_arcs_with_side(lead: Lead) -> list[bool]:
    """Per marker piece: whether it is not a full ring (it looks different at each roll)."""
    return [m.centre_deg is not None for m in marker_arcs(lead)]


def sample_points(lead: Lead, z0: float, z1: float, count: int = 48) -> Array:
    """Points on the lead's widest cylinder over ``z0..z1``, in the lead's frame: what a view
    must show."""
    r = max_radius(lead)
    zs = np.linspace(z0, z1, count)
    angles = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
    ring = np.stack([r * np.cos(angles), r * np.sin(angles)], axis=1)
    points = np.empty((count, len(angles), 3))
    points[..., :2] = ring[None]
    points[..., 2] = zs[:, None]
    return points.reshape(-1, 3)


@dataclass(frozen=True)
class Camera:
    """A perspective camera: ``matrix`` is world-from-camera (looking along its ``-z``, up its
    ``+y``), ``lens`` in mm against :data:`SENSOR_WIDTH_MM`, the sensor fitted horizontally."""

    matrix: Array
    lens: float
    size: tuple[int, int]
    #: The lens shift in picture coordinates (:func:`project`): what is there is in the middle.
    shift: tuple[float, float] = (0.0, 0.0)
    extra: dict[str, Any] = field(default_factory=dict)


def camera_matrix(
    target: Array, elevation: float, azimuth: float, tilt: float, distance: float
) -> Array:
    """World-from-camera looking at ``target`` from ``distance``, ``elevation`` above the ground
    and ``azimuth`` about ``z`` from ``-y``, turned ``tilt`` degrees about the view axis."""
    e, a = math.radians(elevation), math.radians(azimuth)
    back = np.array([math.cos(e) * math.sin(a), -math.cos(e) * math.cos(a), math.sin(e)])
    right = np.cross(np.array([0.0, 0.0, 1.0]), back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    t = math.radians(tilt)
    right, up = math.cos(t) * right + math.sin(t) * up, -math.sin(t) * right + math.cos(t) * up
    matrix = np.eye(4)
    matrix[:3, 0], matrix[:3, 1], matrix[:3, 2] = right, up, back
    matrix[:3, 3] = target + distance * back
    return matrix


def project(camera: Camera, points: Array) -> Array:
    """``(N, 2)`` picture coordinates of world ``points``: ``-1..1`` across the width, the
    height in the same unit (``-h/w..h/w``), ``+y`` up. Points behind the camera are ``nan``."""
    inverse = np.linalg.inv(camera.matrix)
    local = points @ inverse[:3, :3].T + inverse[:3, 3]
    depth = -local[:, 2]
    scale = camera.lens / (SENSOR_WIDTH_MM / 2.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        uv = local[:, :2] * (scale / depth)[:, None]
    uv -= np.array(camera.shift)
    uv[depth <= 0] = np.nan
    result: Array = uv
    return result


def _fill(camera: Camera, points: Array) -> tuple[float, Array]:
    """How much of the picture the points' box takes (1: touching its edge) and its centre;
    infinite when a point is behind the camera."""
    uv = project(camera, points)
    if np.isnan(uv).any():
        return math.inf, np.zeros(2)
    aspect = camera.size[1] / camera.size[0]
    lo, hi = uv.min(axis=0), uv.max(axis=0)
    centre = (lo + hi) / 2.0
    half = (hi - lo) / 2.0
    return float(max(half[0], half[1] / aspect)), centre


def fit_camera(
    points: Array,
    *,
    elevation: float,
    azimuth: float,
    tilt: float,
    lens: float,
    size: tuple[int, int],
    margin: float,
) -> Camera:
    """The camera aimed at the mean of world ``points`` that frames them with ``margin`` of the
    picture's half-size free on the tighter side, centred by a lens shift (which keeps the
    perspective). The distance is found by bisection, so deep scenes (a lead seen along its
    length) fit as well as flat ones."""
    target = points.mean(axis=0)
    extent = float(np.ptp(points, axis=0).max())

    def at(distance: float, shift: tuple[float, float] = (0.0, 0.0)) -> Camera:
        matrix = camera_matrix(target, elevation, azimuth, tilt, distance)
        return Camera(matrix, lens, size, shift=shift)

    lo, hi = 1e-3 * extent, 1e3 * extent
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if _fill(at(mid), points)[0] > 1.0 - margin else (lo, mid)
    _, centre = _fill(at(hi), points)
    camera = at(hi, (float(centre[0]), float(centre[1])))
    camera.extra["target"] = target.tolist()
    camera.extra["distance"] = hi
    return camera


def outer_parts(parts: Sequence[Part]) -> list[Part]:
    """Each part with only its faces on the lead's outer surface: Blender gets one closed skin,
    no walls inside it to show through the translucent insulation."""
    return [
        Part(p.kind, p.index, p.vertices, p.faces[: p.outer_count], p.outer_count) for p in parts
    ]


def outer_glb(lead: Lead, resolution: int) -> bytes:
    """The GLB of the lead's outer skin at ``resolution`` facets around."""
    return glb_bytes(lead.id, outer_parts(lead_mesh(lead, resolution=resolution)))


def view_job(lead: Lead, spec: ViewSpec) -> dict[str, Any]:
    """One view's entry in the Blender job: lead and camera matrices, framing and settings. The
    hero of a long array is seen as :data:`RECEDING`, at ``spec``'s size and samples."""
    is_receding = spec.name == "hero" and receding(lead)
    if is_receding:
        spec = dataclasses.replace(RECEDING, size=spec.size, samples=spec.samples)
    z0, z1 = framed_span(lead, spec.name, is_receding)
    roll = choose_roll(lead, spec)
    to_world = lead_matrix(lead, roll)
    local = sample_points(lead, z0, z1)
    world = local @ to_world[:3, :3].T + to_world[:3, 3]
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
        "roll": roll,
        "lead_matrix": to_world.tolist(),
        "camera_matrix": camera.matrix.tolist(),
        "lens": spec.lens,
        "shift": list(camera.shift),
        "receding": is_receding,
        "sensor_width": SENSOR_WIDTH_MM,
        "framed": [z0, z1],
        "target": camera.extra["target"],
        # The scale of the scene around the framed stretch: lights and ground follow it.
        "scale": float(np.ptp(world, axis=0).max()),
        "axis_height": float(to_world[2, 3]),
        "radius": max_radius(lead),
    }


def lead_job(lead: Lead, specs: Sequence[ViewSpec], mesh: str) -> dict[str, Any]:
    """A lead's entry in the Blender job: its mesh file, marker pieces printed rather than metal,
    and its views."""
    return {
        "id": lead.id,
        "mesh": mesh,
        "stripes": [i for i, p in enumerate(lead.marker, start=1) if p.stripe],
        "levels": len(levels_of(lead)),
        "views": [view_job(lead, s) for s in specs],
    }
