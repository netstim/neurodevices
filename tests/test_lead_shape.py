"""The shape keys of a directional lead: ``segment_arc``, ``marker`` and ``marker_source``."""

from __future__ import annotations

import math
from typing import Any

import pytest

from neurodevices.leads import (
    LeadSpecError,
    MarkerPiece,
    azimuth_deg,
    contact_spans,
    get_lead,
    lead_from_toml,
    leads,
)
from neurodevices.leads.consumers import leaddbs4

#: A directional lead in the shape of a Vercise Directed: tip contact, 1-3-3-1.
DIRECTED: dict[str, Any] = {
    "schema_version": 1,
    "family": "lead",
    "name": "Synthetic Directed",
    "vendor": "Nobody",
    "group": "Synthetic",
    "num_contacts": 8,
    "contact_spacing": 0.5,
    "contact_length": 1.5,
    "lead_diameter": 1.3,
    "tip_length": 1.5,
    "directional": True,
    "tip_is_contact": True,
    "marker_position": 11.0,
    "levels": [[1], [2, 3, 4], [5, 6, 7], [8]],
    "coords_mm": [
        [0.0, 0.0, 0.75],
        [0.0, 0.65, 2.75],
        [-0.5629165124598852, -0.325, 2.75],
        [0.5629165124598852, -0.325, 2.75],
        [0.0, 0.65, 4.75],
        [-0.5629165124598852, -0.325, 4.75],
        [0.5629165124598852, -0.325, 4.75],
        [0.0, 0.0, 6.75],
    ],
    "head_position": [0.0, 0.0, 0.75],
    "tail_position": [0.0, 0.0, 6.75],
    "x_position": [0.65, 0.0, 0.75],
    "y_position": [0.0, 0.65, 0.75],
    "segment_arc": 90.0,
    "marker": [{"z": [9.5, 12.5], "facing": 2, "arc": 150.0}],
    "marker_source": "Synthetic",
}

DIRECTIONAL = [lead for lead in leads() if lead.directional]


def directed(**change: Any) -> Any:
    return lead_from_toml("synthetic_directed", {**DIRECTED, **change})


def test_a_valid_directional_file_loads() -> None:
    lead = directed()
    assert lead.segment_arc == 90.0
    assert lead.marker == (MarkerPiece(9.5, 12.5, facing=2, arc=150.0),)


def test_an_open_ended_stripe_loads() -> None:
    lead = directed(marker=[{"z": [8.0, math.inf], "facing": 2, "arc": 30.0, "stripe": True}])
    assert lead.marker[0].z1 == math.inf and lead.marker[0].stripe


def test_a_tapered_piece_loads_and_spans_from_its_straight_edge() -> None:
    lead = directed(marker=[{"z": [9.5, 12.5], "facing": 2, "arc": [90.0, 0.0], "edge": 45.0}])
    (piece,) = lead.marker
    assert piece == MarkerPiece(9.5, 12.5, facing=2, arc=(90.0, 0.0), edge=45.0, taper="linear")
    assert piece.arc_at(11.0) == 45.0 and piece.arc_at(20.0) == 0.0
    assert piece.z_at(45.0) == 11.0
    assert piece.span_at(90.0, 9.5) == (45.0, 135.0)
    assert piece.span_at(90.0, 11.0) == (90.0, 135.0)
    left = MarkerPiece(9.5, 12.5, facing=2, arc=(0.0, 90.0), edge=-45.0)
    assert left.span_at(90.0, 12.5) == (45.0, 135.0)
    assert left.span_at(90.0, 9.5) == (45.0, 45.0)


def test_a_plane_taper_changes_one_minus_cos_of_its_width_linearly() -> None:
    """3.2.1's SenSight markers: the free edge is a plane cut through the lead."""
    lead = directed(marker=[{**TAPER, "taper": "plane"}])
    (piece,) = lead.marker
    assert piece.taper == "plane"
    for t in (0.0, 0.25, 0.5, 0.9, 1.0):
        z = 9.5 + 3.0 * t
        assert 1.0 - math.cos(math.radians(piece.arc_at(z))) == pytest.approx(1.0 - t)
        assert piece.z_at(piece.arc_at(z)) == pytest.approx(z)
    assert piece.arc_at(11.0) == pytest.approx(60.0)  # 1 - cos(60) = 0.5
    assert piece.span_at(90.0, 9.5) == pytest.approx((45.0, 135.0))


TAPER = {"z": [9.5, 12.5], "facing": 2, "arc": [90.0, 0.0], "edge": 45.0}


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"segment_arc": None}, "segment_arc and marker are set on a directional lead"),
        ({"marker": None}, "segment_arc and marker are set on a directional lead"),
        ({"marker_source": None}, "marker_source is set exactly when marker is"),
        ({"segment_arc": 0.0}, r"segment_arc must be in \(0, 360\)"),
        ({"segment_arc": 121.0}, "overlaps the segments of level"),
        ({"marker": []}, "non-empty list of tables"),
        ({"marker": [{"z": [9.5]}]}, r"z must be \[z0, z1\]"),
        ({"marker": [{"z": [12.5, 9.5]}]}, "0 <= z0 < z1"),
        ({"marker": [{"z": [math.inf, math.inf]}]}, "z0 must be finite"),
        ({"marker": [{"z": [9.5, 12.5], "facing": 2, "arc": 0.0}]}, r"arc must be in \(0, 360\]"),
        ({"marker": [{"z": [9.5, 12.5], "facing": 2, "arc": 361.0}]}, r"arc must be in \(0, 360\]"),
        ({"marker": [{"z": [9.5, 12.5], "arc": 150.0}]}, "faces a contact, a ring none"),
        ({"marker": [{"z": [9.5, 12.5], "facing": 2}]}, "faces a contact, a ring none"),
        ({"marker": [{"z": [9.5, 12.5], "facing": 1, "arc": 90.0}]}, "not a segmented one"),
        ({"marker": [{"z": [9.5, 12.5], "facing": 9, "arc": 90.0}]}, "not a segmented one"),
        ({"marker": [{"z": [9.5, 12.5], "facing": 2.0, "arc": 90.0}]}, "must be an integer"),
        ({"marker": [{"z": [6.5, 12.5], "facing": 2, "arc": 90.0}]}, "overlaps a contact"),
        ({"marker": [{"z": [9.5, 12.5], "stripe": "yes"}]}, "stripe must be true or false"),
        ({"marker": [{"z": [9.5, 12.5], "color": "red"}]}, r"unknown key\(s\) \['color'\]"),
        ({"marker": [{"z": [9.5, 11.0]}, {"z": [10.5, 12.5]}]}, "must not overlap in z"),
        ({"marker": [{"z": [11.0, 12.5]}, {"z": [9.5, 11.0]}]}, "distal first"),
        ({"marker": [{k: v for k, v in TAPER.items() if k != "edge"}]}, "needs an edge"),
        ({"marker": [{**TAPER, "arc": 90.0}]}, "edge is set on a tapered piece"),
        ({"marker": [{**TAPER, "arc": [90.0]}]}, r"a tapered arc is \[at z0, at z1\]"),
        ({"marker": [{**TAPER, "arc": [90.0, 90.0]}]}, "two different widths"),
        ({"marker": [{**TAPER, "arc": [360.0, 0.0]}]}, "two different widths"),
        ({"marker": [{**TAPER, "arc": [-1.0, 90.0]}]}, "two different widths"),
        ({"marker": [{**TAPER, "z": [9.5, math.inf]}]}, "needs a finite z1"),
        ({"marker": [{**TAPER, "edge": 0.0}]}, "edge must be non-zero"),
        ({"marker": [{**TAPER, "edge": 91.0}]}, "edge must be non-zero"),
        ({"marker": [{**TAPER, "edge": "left"}]}, "must be a number"),
        ({"marker": [{**TAPER, "taper": "curved"}]}, "taper must be one of"),
        (
            {"marker": [{"z": [9.5, 12.5], "facing": 2, "arc": 90.0, "taper": "plane"}]},
            "taper is set on a tapered",
        ),
        (
            {"marker": [{**TAPER, "arc": [200.0, 0.0], "edge": 100.0, "taper": "plane"}]},
            "a plane taper is at most 180 deg wide",
        ),
        ({"marker": [{k: v for k, v in TAPER.items() if k != "facing"}]}, "faces a contact"),
    ],
)
def test_an_invalid_shape_is_refused(change: dict[str, Any], match: str) -> None:
    spec = {**DIRECTED, **change}
    for key, value in change.items():
        if value is None:
            del spec[key]
    with pytest.raises(LeadSpecError, match=match) as exc:
        lead_from_toml("synthetic_directed", spec)
    assert "synthetic_directed" in str(exc.value)


def test_a_marker_is_refused_on_an_inactive_tip() -> None:
    with pytest.raises(LeadSpecError, match="overlaps a contact or tip"):
        directed(
            tip_is_contact=False,
            marker=[{"z": [0.5, 1.0]}],
        )


@pytest.mark.parametrize("key", ["segment_arc", "marker", "marker_source"])
def test_a_non_directional_lead_takes_no_shape_keys(key: str) -> None:
    rings = {k: v for k, v in DIRECTED.items() if k not in ("segment_arc", "marker", "levels")}
    del rings["marker_source"], rings["marker_position"]
    rings.update(directional=False, coords_mm=[[0.0, 0.0, z] for z in (0.75, 2.75, 4.75, 6.75)])
    rings.update(num_contacts=4)
    lead_from_toml("synthetic_lead", rings)  # valid without them
    with pytest.raises(LeadSpecError, match="set on a directional lead|exactly when marker is"):
        lead_from_toml("synthetic_lead", {**rings, key: DIRECTED[key]})


# --- the packaged leads ----------------------------------------------------------------------


def test_eight_leads_are_directional_and_each_has_its_shape() -> None:
    assert len(DIRECTIONAL) == 8
    for lead in DIRECTIONAL:
        assert lead.segment_arc is not None and lead.marker and lead.marker_source, lead.id
    assert all(not lead.marker for lead in leads() if not lead.directional)


#: The segment arcs from the manufacturers (Abbott's from the FDA SSED's contact areas).
SEGMENT_ARCS = {
    "boston_vercise_directed": 90.0,
    "boston_vercise_cartesia_x": 90.0,
    "boston_vercise_cartesia_hx": 90.0,
    "abbott_directed_05": 103.9,
    "abbott_directed_15": 103.9,
    "medtronic_b33005": 90.0,
    "medtronic_b33015": 90.0,
    "aleva_directstim_directed": 81.9,
}


def test_the_segment_arcs_follow_the_manufacturers() -> None:
    assert {lead.id: lead.segment_arc for lead in DIRECTIONAL} == SEGMENT_ARCS


#: Leads whose ``marker_position`` is not the middle of the drawn marker, with the reason
#: (``SCHEMA.md``, "Marker").
MARKER_POSITION_OFF_CENTRE = {
    "boston_vercise_cartesia_x": "3.2.1's value, kept until checked on a CT",
    "boston_vercise_cartesia_hx": "3.2.1's value, kept until checked on a CT",
}


@pytest.mark.parametrize("lead_id", sorted(leaddbs4().diode_solver))
def test_the_marker_position_lies_in_the_marker(lead_id: str) -> None:
    """DiODe reads ``marker_position`` as the marker's centre: it lies within the marker and, but
    for the listed leads, in its middle."""
    lead = get_lead(lead_id)
    assert lead.marker_position is not None
    z0, z1 = lead.marker[0].z0, lead.marker[-1].z1
    assert z0 < lead.marker_position < z1
    if lead_id not in MARKER_POSITION_OFF_CENTRE:
        assert (z0 + z1) / 2.0 == pytest.approx(lead.marker_position, abs=0.01)


def test_the_off_centre_marker_positions_are_off_centre() -> None:
    """Each listed lead has a DiODe solver and needs its entry."""
    for lead_id in MARKER_POSITION_OFF_CENTRE:
        lead = get_lead(lead_id)
        assert lead_id in leaddbs4().diode_solver and lead.marker_position is not None
        middle = (lead.marker[0].z0 + lead.marker[-1].z1) / 2.0
        assert abs(middle - lead.marker_position) > 0.01, lead_id


@pytest.mark.parametrize("lead", DIRECTIONAL, ids=lambda lead: lead.id)
def test_every_marker_faces_the_y_side(lead: Any) -> None:
    """``+y`` faces the orientation marker (``SCHEMA.md``, "Frame and units"): the piece that
    faces a contact the manufacturer aligns with the marker is centred on ``+y``; SenSight's
    second, distal piece faces its 1b."""
    faced = [p for p in lead.marker if p.facing is not None]
    assert azimuth_deg(lead.template.coords_mm[faced[-1].facing - 1]) == pytest.approx(90.0)
    assert azimuth_deg(lead.template.y_position) == pytest.approx(90.0)


def test_sensights_distal_marker_faces_1b() -> None:
    for lead_id in ("medtronic_b33005", "medtronic_b33015"):
        distal = get_lead(lead_id).marker[0]
        assert distal.facing == 3
        coords = get_lead(lead_id).template.coords_mm
        assert azimuth_deg(coords[2]) == pytest.approx(-150.0)


def test_sensights_markers_taper_towards_each_other() -> None:
    """Medtronic's manual figures: each marker is full width at the end away from the other,
    with its straight edge 45 deg past 1b (distal) or 45 deg short of 1a (proximal); the free
    edge is a plane cut, as 3.2.1's mesh draws it."""
    for lead_id in ("medtronic_b33005", "medtronic_b33015"):
        distal, proximal = get_lead(lead_id).marker
        assert distal.arc == (90.0, 0.0) and distal.edge == 45.0
        assert proximal.arc == (0.0, 89.1) and proximal.edge == -45.0
        assert distal.taper == proximal.taper == "plane"
    assert all(p.edge is None for lead in DIRECTIONAL for p in lead.marker if "b330" not in lead.id)


def test_markers_sit_above_the_contacts() -> None:
    for lead in DIRECTIONAL:
        top = contact_spans(lead)[-1][1]
        assert lead.marker[0].z0 > top, lead.id
