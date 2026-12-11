"""The generated leads against the 40 Lead-DBS 3.2.1 lead meshes that Lead-DBS 4.0 bundled.

The 3.2.1 meshes are measured once, by ``tools/measure_leaddbs3_meshes.py``, into
``fixtures/leaddbs3_mesh_shapes.json``: each mesh taken into the device file's frame with the
model's correction (``consumers/leads/leaddbs3.toml``, ``tools/v3meshes/mesh.py``), then every
contact and marker piece measured (``tools/v3meshes/shapes.py``): axial extent, outer radius,
and, for a piece narrower than a ring, the azimuth it is centred on and its angular width. The
generated lead is measured the same way here and compared with the fixture, so the comparison runs
in a plain checkout. With ``NEURODEVICES_LEADDBS3_MESHES`` set to the folder of the
``<matfname>.mat`` files (a 3.2.1 checkout's ``templates/electrode_models``), one more test
checks the fixture against a fresh measurement.

The placed leg puts both leads onto the same saved markers, each its own way: the generated lead
with :func:`~neurodevices.leads.place.place_lead`, 3.2.1's pieces with the four-point affine of
3.2.1's own anchors (:func:`~neurodevices.leads.place.fit_four_point_affine`, as 3.2.1 places
them), and compares where the pieces land, read in the frame the saved markers span.

3.2.1 draws a marker band with a window cut by an insulation piece; its metal is the band less
the window, taken where the window lies on the band's surface (its ends bevel inwards). Aleva's
marker is a 30 degree insulation piece in 3.2.1 (insulation 23).
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from _resources import skip
from _tree import REPO, this_tree_env
from measure_leaddbs3_meshes import first_difference, frame
from neurodevices.leads import Lead, MarkerPiece, get_lead, leads
from neurodevices.leads.consumers import leaddbs3
from neurodevices.leads.mesh import lead_mesh
from neurodevices.leads.place import (
    apply,
    fit_four_point_affine,
    place_lead,
    reconstruction_anchors,
    template_anchors,
)
from v3meshes.shapes import BUNDLED, Shape, measure, slice_span, taper_heights, wrap

ENV = "NEURODEVICES_LEADDBS3_MESHES"
FIXTURE = Path(__file__).parent / "fixtures" / "leaddbs3_mesh_shapes.json"
V3: dict[str, Any] = json.loads(FIXTURE.read_text("utf-8"))["leads"]

#: Largest allowed difference: mm for ``z`` and ``radius``, degrees for ``azimuth`` and ``arc``.
TOLERANCE = {"z": 0.05, "radius": 0.01, "azimuth": 2.0, "arc": 3.0}

#: The known exceptions (el97 plan, item 6). ``z``: the tolerance for that model's contacts.
#: ``arc``: (generated, 3.2.1) segment widths, each checked against its own value with the arc
#: tolerance: the manufacturer's width is drawn, 3.2.1's mesh has another. ``radius``: the same
#: for the contacts' radius. ``marker z``: (generated, 3.2.1) ``z`` extents of the marker
#: pieces, each side checked against its own with the ``z`` tolerance, and on the placed leg the
#: difference between where the two land against the difference of the two.
EXCEPTIONS: dict[str, dict[str, Any]] = {
    # The rat electrode's one contact is centred on the tip's top in 3.2.1's template, and
    # 3.2.1's mesh draws it as a 5 um stub of radius 0.0056 mm, where the file's contact is the
    # whole 0.125 mm wide, 0.25 mm long tip.
    "fhc_wu_rat_electrode": {"z": 0.25, "radius": (0.0625, 0.0056)},
    # 3.2.1 puts contact 1 0.031 mm below the tip + contact layout, and draws 84.9 deg oval
    # contacts; a 1.0 mm contact on the 1.4 mm lead is 81.9 deg.
    "aleva_directstim_directed": {"z": 0.035, "arc": (81.9, 84.9)},
    # Boston's segments are 90 deg; 3.2.1's mesh draws 100. Boston's to-scale drawings put the
    # marker's band at 6.0 mm with 0.5 mm rings; 3.2.1's mesh draws 3.0 mm with 0.2 mm rings,
    # from the same start.
    "boston_vercise_cartesia_x": {
        "arc": (90.0, 100.0),
        "marker z": (
            [(14.5, 15.0), (15.0, 20.0), (20.0, 20.5)],
            [(14.5, 14.7), (14.7, 17.3), (17.3, 17.5)],
        ),
    },
    "boston_vercise_cartesia_hx": {
        "arc": (90.0, 100.0),
        "marker z": (
            [(18.5, 19.0), (19.0, 24.0), (24.0, 24.5)],
            [(18.5, 18.7), (18.7, 21.3), (21.3, 21.5)],
        ),
    },
    # Abbott's segments cover 103.9 deg (FDA SSED P140009/S039's contact areas); 3.2.1's mesh
    # draws 90.
    "abbott_directed_05": {"arc": (103.9, 90.0)},
    "abbott_directed_15": {"arc": (103.9, 90.0)},
}


@dataclass
class Comparison:
    """The generated lead's and 3.2.1's measured pieces, both in the generated lead's frame."""

    new_contacts: list[Shape]
    old_contacts: list[Shape]
    new_markers: list[Shape]
    old_markers: list[Shape]
    #: The generated marker pieces that run to the shaft's end: their ``z1`` is not compared.
    open_ended: list[bool]
    #: Per tapered piece and level (:data:`TAPER_LEVELS`): the piece, the height, and the
    #: generated and 3.2.1 ``(start, width)`` there.
    tapers: list[tuple[MarkerPiece, float, tuple[float, float], tuple[float, float]]]


def compare(lead_id: str) -> Comparison:
    """The generated lead measured here against the fixture's 3.2.1 mesh, in the lead's frame."""
    lead = get_lead(lead_id)
    old = V3[lead_id]
    parts = lead_mesh(lead)
    new_markers = [p for p in parts if p.kind == "marker"]
    tapers = []
    for i, z in taper_heights(lead):
        (cut,) = [t for t in old["tapers"] if t["piece"] == i and t["z"] == z]
        new_cut = slice_span(new_markers[i].vertices, new_markers[i].faces, z)
        tapers.append((lead.marker[i], z, new_cut, (cut["start"], cut["width"])))
    assert len(tapers) == len(old["tapers"]), "the fixture's taper heights are not the lead's"
    return Comparison(
        tapers=tapers,
        new_contacts=[measure(p.vertices) for p in parts if p.kind == "contact"],
        old_contacts=[Shape.from_record(r) for r in old["contacts"]],
        new_markers=[measure(p.vertices) for p in new_markers],
        old_markers=[Shape.from_record(r) for r in old["markers"]],
        open_ended=[not math.isfinite(p.z1) for p in lead.marker],
    )


def worst(c: Comparison, lead_id: str) -> dict[str, float]:
    """The largest difference per measure, contacts and marker pieces apart; segment arcs with
    an ``arc`` exception are measured against the exception's values."""
    arc_exception = EXCEPTIONS.get(lead_id, {}).get("arc")
    radius_exception = EXCEPTIONS.get(lead_id, {}).get("radius")
    marker_z = EXCEPTIONS.get(lead_id, {}).get("marker z")
    out = dict.fromkeys(
        ("z", "radius", "azimuth", "arc", "marker z", "marker azimuth", "marker arc"), 0.0
    )
    for new, old in zip(c.new_contacts, c.old_contacts, strict=True):
        out["z"] = max(out["z"], abs(new.z0 - old.z0), abs(new.z1 - old.z1))
        if radius_exception is None:
            out["radius"] = max(out["radius"], abs(new.radius - old.radius))
        else:
            want_new, want_old = radius_exception
            out["radius"] = max(
                out["radius"], abs(new.radius - want_new), abs(old.radius - want_old)
            )
        assert (new.centre is None) == (old.centre is None), "ring against segment"
        if new.centre is not None and old.centre is not None:
            out["azimuth"] = max(out["azimuth"], abs(wrap(new.centre - old.centre)))
            if arc_exception is None:
                out["arc"] = max(out["arc"], abs(new.arc - old.arc))
            else:
                want_new, want_old = arc_exception
                out["arc"] = max(out["arc"], abs(new.arc - want_new), abs(old.arc - want_old))
    assert len(c.new_markers) == len(c.old_markers), "marker piece count"
    for i, (new, old, open_ended) in enumerate(
        zip(c.new_markers, c.old_markers, c.open_ended, strict=True)
    ):
        if marker_z is not None:
            (n0, n1), (o0, o1) = marker_z[0][i], marker_z[1][i]
            dz = max(abs(new.z0 - n0), abs(new.z1 - n1), abs(old.z0 - o0), abs(old.z1 - o1))
        elif open_ended:
            dz = abs(new.z0 - old.z0)
        else:
            dz = max(abs(new.z0 - old.z0), abs(new.z1 - old.z1))
        out["marker z"] = max(out["marker z"], dz)
        assert (new.centre is None) == (old.centre is None), "ring against arc"
        if new.centre is not None and old.centre is not None:
            out["marker azimuth"] = max(out["marker azimuth"], abs(wrap(new.centre - old.centre)))
            out["marker arc"] = max(out["marker arc"], abs(new.arc - old.arc))
    for piece, _z, (new_start, new_width), (old_start, old_width) in c.tapers:
        assert piece.edge is not None
        if piece.edge > 0.0:  # the straight edge is the span's end, else its start
            new_start, old_start = new_start + new_width, old_start + old_width
        out["marker azimuth"] = max(out["marker azimuth"], abs(wrap(new_start - old_start)))
        out["marker arc"] = max(out["marker arc"], abs(new_width - old_width))
    return out


def tolerances(lead_id: str) -> dict[str, float]:
    exception = EXCEPTIONS.get(lead_id, {})
    return {
        "z": exception.get("z", TOLERANCE["z"]),
        "radius": TOLERANCE["radius"],
        "azimuth": TOLERANCE["azimuth"],
        "arc": TOLERANCE["arc"],
        "marker z": TOLERANCE["z"],
        "marker azimuth": TOLERANCE["azimuth"],
        "marker arc": TOLERANCE["arc"],
    }


@pytest.mark.parametrize("lead_id", BUNDLED)
def test_the_generated_lead_matches_the_3_2_1_mesh(lead_id: str) -> None:
    got = worst(compare(lead_id), lead_id)
    limits = tolerances(lead_id)
    over = {k: (round(v, 4), limits[k]) for k, v in got.items() if v > limits[k]}
    assert not over, f"{lead_id}: (deviation, tolerance) {over}"


# --- placed ------------------------------------------------------------------------------------

#: A tilt of the axis (rows orthonormal, determinant +1) and a shift.
TURN = np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])
SHIFT = np.array([12.0, -5.0, 3.0])
#: How far the saved markers stretch the lead along its axis.
STRETCH = 1.1
#: The placements: ``y`` saved on the marker side, or on the other side of the axis.
PLACEMENTS = ("rolled, tilted and stretched", "mirrored")


def saved_markers(lead: Lead, placement: str) -> dict[str, np.ndarray]:
    """``lead``'s anchors stretched :data:`STRETCH` along the axis, rolled 35 deg about it,
    turned and moved; ``y`` on the other side of the axis for ``"mirrored"``. ``x`` and ``y`` are
    saved at the lead radius, as every reconstruction saves them."""
    anchors = template_anchors(lead)
    head = anchors[0]
    roll = math.radians(35.0)
    rz = np.array(
        [[math.cos(roll), -math.sin(roll), 0.0], [math.sin(roll), math.cos(roll), 0.0], [0, 0, 1]]
    )
    x = head + rz @ (anchors[2] - head)
    y = head + rz @ (anchors[3] - head)
    if placement == "mirrored":
        y = head - (y - head)
    points = {"head": head, "tail": head + STRETCH * (anchors[1] - head), "x": x, "y": y}
    return {k: TURN @ v + SHIFT for k, v in points.items()}


def _surface_point(shape: Shape) -> np.ndarray:
    """The middle of ``shape``'s outer surface: on its centre azimuth for an arc, on ``+x`` for a
    ring."""
    angle = math.radians(shape.centre or 0.0)
    z = (shape.z0 + shape.z1) / 2.0
    return np.array([shape.radius * math.cos(angle), shape.radius * math.sin(angle), z])


def _lead_frame(points: np.ndarray, m: dict[str, np.ndarray], head_z: float) -> np.ndarray:
    """World ``points`` read back in the frame the saved markers span: ``(radius, azimuth in
    degrees, z)``, ``z`` along head-to-tail divided by :data:`STRETCH` from the lead's ``head``
    height, the azimuth from the saved ``x`` towards the side the saved ``y`` is on. Uses neither
    fit, so it judges both."""
    axis = (m["tail"] - m["head"]) / np.linalg.norm(m["tail"] - m["head"])
    ex = m["x"] - m["head"]
    ex = ex - (ex @ axis) * axis
    ex /= np.linalg.norm(ex)
    ey = m["y"] - m["head"]
    ey = ey - (ey @ axis) * axis - (ey @ ex) * ex
    ey /= np.linalg.norm(ey)
    offsets = points - m["head"]
    along = offsets @ axis
    across = offsets - np.outer(along, axis)
    return np.column_stack(
        [
            np.linalg.norm(across, axis=1),
            np.degrees(np.arctan2(across @ ey, across @ ex)),
            head_z + along / STRETCH,
        ]
    )


def _ends(shape: Shape) -> np.ndarray:
    return np.array([[0.0, 0.0, shape.z0], [0.0, 0.0, shape.z1]])


def placed_worst(lead_id: str, placement: str) -> dict[str, float]:
    """The largest difference, per measure, between where the generated pieces and 3.2.1's land
    on the same saved markers, read back in the markers' frame (:func:`_lead_frame`)."""
    lead = get_lead(lead_id)
    m = saved_markers(lead, placement)
    new_fit = place_lead(lead, m["head"], m["tail"], m["x"], m["y"])
    old_anchors = reconstruction_anchors(V3[lead_id]["anchors"], lead.lead_diameter)
    old_fit = fit_four_point_affine(old_anchors, np.vstack([m[k] for k in m]))
    c = compare(lead_id)
    head_z = lead.template.head_position[2]
    out = dict.fromkeys(("z", "radius", "azimuth", "marker z", "marker azimuth"), 0.0)
    kinds = (
        ("", c.new_contacts, c.old_contacts, [False] * len(c.new_contacts)),
        ("marker ", c.new_markers, c.old_markers, c.open_ended),
    )
    marker_z = EXCEPTIONS.get(lead_id, {}).get("marker z")
    for prefix, news, olds, open_ended in kinds:
        for i, (new, old, open_end) in enumerate(zip(news, olds, open_ended, strict=True)):
            new_ends = _lead_frame(apply(new_fit, _ends(new)), m, head_z)[:, 2]
            old_ends = _lead_frame(apply(old_fit, _ends(old)), m, head_z)[:, 2]
            shift = new_ends - old_ends
            if prefix and marker_z is not None:  # the documented difference is expected
                shift -= np.subtract(marker_z[0][i], marker_z[1][i])
            dz = np.abs(shift)
            out[prefix + "z"] = max(out[prefix + "z"], float(dz[0] if open_end else dz.max()))
            if new.centre is None or old.centre is None:
                assert new.centre is None and old.centre is None, "ring against arc"
                continue
            (r_new, a_new, _), (r_old, a_old, _) = (
                _lead_frame(apply(fit, _surface_point(shape)[None]), m, head_z)[0]
                for fit, shape in ((new_fit, new), (old_fit, old))
            )
            out[prefix + "azimuth"] = max(out[prefix + "azimuth"], abs(wrap(a_new - a_old)))
            if not prefix:
                out["radius"] = max(out["radius"], abs(r_new - new.radius), abs(r_old - old.radius))
    return out


@pytest.mark.parametrize("placement", PLACEMENTS)
@pytest.mark.parametrize("lead_id", BUNDLED)
def test_the_placed_lead_lands_where_3_2_1_places_its_mesh(lead_id: str, placement: str) -> None:
    """Each placed piece's ends along the axis and, for an arc, its azimuth agree within the
    lead-frame tolerances; an arc's radius is its own on both sides (the placement keeps the
    lead's width)."""
    got = placed_worst(lead_id, placement)
    limits = tolerances(lead_id)
    over = {k: (round(v, 4), limits[k]) for k, v in got.items() if v > limits[k]}
    assert not over, f"{lead_id} {placement}: (deviation, tolerance) {over}"


# --- the fixture -------------------------------------------------------------------------------


def test_the_fixture_has_every_bundled_mesh_and_every_directional_lead() -> None:
    assert list(V3) == list(BUNDLED) and len(BUNDLED) == 40
    assert {lead.id for lead in leads() if lead.directional} <= set(BUNDLED)
    assert set(EXCEPTIONS) <= set(BUNDLED)


@pytest.mark.parametrize("lead_id", BUNDLED)
def test_the_fixture_was_measured_in_todays_frame(lead_id: str) -> None:
    """The correction and tip length the measurement used are the lead's now; a change to
    either needs a fresh measurement (``tools/measure_leaddbs3_meshes.py``)."""
    assert V3[lead_id]["frame"] == frame(get_lead(lead_id))


def test_the_fixture_is_a_fresh_measurement_of_the_3_2_1_meshes() -> None:
    folder = os.environ.get(ENV)
    if not folder:
        skip("leaddbs3-meshes")
    stems = [leaddbs3().models[lead_id].matfname for lead_id in BUNDLED]
    missing = [stem for stem in stems if not (Path(folder) / f"{stem}.mat").is_file()]
    assert not missing, f"{folder} lacks {missing}"
    tool = REPO / "tools" / "measure_leaddbs3_meshes.py"
    subprocess.run(
        [sys.executable, str(tool), folder, "--check", "--out", str(FIXTURE)],
        check=True,
        env=this_tree_env(),
    )


def test_check_compares_numbers_within_1e_12() -> None:
    """``--check`` holds a measurement that differs in the last digits only, not a real change."""
    old: dict[str, Any] = {"a": [1.25, 0.0, {"arc": 89.1, "centre": None}], "n": 3, "s": "x"}
    near = {
        "a": [1.25 + 4e-13, 3e-13, {"arc": 89.1 * (1 + 5e-13), "centre": None}],
        "n": 3,
        "s": "x",
    }
    assert first_difference(old, near) is None
    assert (
        first_difference(old, {**old, "a": [1.25 + 1e-9, 0.0, old["a"][2]]})
        == "/a/0: 1.25, now 1.250000001"
    )
    assert first_difference(old, {**old, "s": "y"}) == "/s: 'x', now 'y'"
    assert first_difference(old, {**old, "n": True}) is not None
    assert first_difference(old, {**old, "a": [1.25]}) == "/a: 3 items, now 1"
    assert first_difference(old, {"n": 3, "s": "x"}) is not None
