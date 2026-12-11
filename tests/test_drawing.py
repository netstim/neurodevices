"""``neurodevices.leads.drawing``: every printed number against the lead file, for every lead.

The SVG is read with the standard library's XML parser; the expected values are computed here
from the :class:`~neurodevices.leads.Lead`, not taken from the drawing module.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from _tree import this_tree_env
from neurodevices.leads import Lead, get_lead, leads, levels_of
from neurodevices.leads.drawing import drawing_svg

NS = "{http://www.w3.org/2000/svg}"
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
#: Printed values carry at most 4 decimals.
PRINTED = 0.5e-4 + 1e-12


def _svg(lead: Lead) -> ET.Element:
    return ET.fromstring(drawing_svg(lead).encode("utf-8"))


#: Drawn minus stored (``coords_mm``) height of the leads whose stored centres are off the
#: layout of their lengths (OPEN-QUESTIONS.md): the drawing follows the layout.
LAYOUT_SHIFT = {
    "aleva_directstim_directed": 0.03,
    "elaine_rat_electrode": -0.05625,
    "fhc_wu_rat_electrode": -0.125,
}


def _z(lead: Lead, contact: int) -> float:
    """Where contact ``contact``'s centre is drawn: its ``coords_mm`` height (shifted only for
    the leads of :data:`LAYOUT_SHIFT`)."""
    return lead.template.coords_mm[contact - 1][2] + LAYOUT_SHIFT.get(lead.id, 0.0)


def _spans(lead: Lead) -> list[tuple[float, float]]:
    """Each level's ``(z0, z1)``: its centre from :func:`_z`, its length from the file."""
    out = []
    for i, level in enumerate(levels_of(lead)):
        zc = _z(lead, level[0])
        half = (lead.tip_length if i == 0 and lead.tip_is_contact else lead.contact_length) / 2
        out.append((zc - half, zc + half))
    return out


def _gaps(lead: Lead) -> list[float]:
    """The edge-to-edge gap after each level but the last, from :func:`_spans`."""
    spans = _spans(lead)
    return [b[0] - a[1] for a, b in zip(spans, spans[1:], strict=False)]


def _azimuth(lead: Lead, contact: int) -> float:
    """Contact ``contact``'s azimuth in degrees, ``atan2(y, x)`` of its ``coords_mm`` row."""
    x, y, _ = lead.template.coords_mm[contact - 1]
    return math.degrees(math.atan2(y, x))


def _turn(angle: float, near: float) -> float:
    """``angle`` plus the whole turn that brings it closest to ``near``."""
    return angle + 360.0 * round((near - angle) / 360.0)


def _expected(lead: Lead, key: str, index: int | None) -> float:
    """The value the drawing must print for ``key`` (and ``index``)."""
    spans = _spans(lead)
    body = lead.lead_diameter
    values: dict[str, Any] = {
        "tip_length": lead.tip_length,
        "contact_length": lead.contact_length,
        "lead_diameter": body,
        "tip_diameter": lead.tip_diameter or body,
        "contact_diameter": lead.contact_diameter or body,
        "gap_diameter": lead.gap_diameter or body,
        "array_span": spans[-1][1] - spans[0][0],
        "marker_position": lead.marker_position,
        "segment_arc": lead.segment_arc,
        "num_contacts": lead.num_contacts,
        "num_levels": len(spans),
    }
    if key in values:
        return float(values[key])
    if key == "contact_spacing":
        assert index is not None
        return _gaps(lead)[index - 1]
    if key == "marker_start":
        return lead.marker[0].z0
    if key == "marker_piece":
        assert index is not None
        piece = lead.marker[index - 1]
        return piece.z1 - piece.z0
    if key == "marker_gap":
        assert index is not None
        return lead.marker[index].z0 - lead.marker[index - 1].z1
    if key == "marker_arc":
        assert index is not None
        arc = lead.marker[index - 1].arc
        return max(arc) if isinstance(arc, tuple) else arc
    if key == "pitch":
        centres = [(a + b) / 2 for a, b in spans]
        return centres[1] - centres[0]
    raise AssertionError(f"unexpected data-key {key!r}")


def _text(element: ET.Element) -> str:
    return "".join(element.itertext())


def _own_text(element: ET.Element) -> str:
    """The text without the scale (``tspan`` of class ``scale``, checked on its own)."""
    parts = [element.text or ""]
    for child in element:
        if child.get("class") != "scale":
            parts.append(_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _index(element: ET.Element) -> int | None:
    raw = element.get("data-index")
    return None if raw is None else int(raw)


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_every_printed_number_comes_from_the_lead_file(lead: str) -> None:
    spec = get_lead(lead)
    root = _svg(spec)
    assert root.get("font-family") == "sans-serif"
    assert root.get("width", "").endswith("mm") and root.get("data-lead") == lead
    scales = [float(t.get("data-scale", "")) for t in root.iter(f"{NS}tspan")]
    assert scales and all(
        f"{s:g}:1" in _text(t) for s, t in zip(scales, root.iter(f"{NS}tspan"), strict=True)
    )
    seen_keys: set[str] = set()
    for text in root.iter(f"{NS}text"):
        content = _own_text(text)
        classes = set(text.get("class", "").split())
        numbers = NUMBER.findall(content.replace("×", " "))
        if not numbers:
            continue
        if classes & {"title", "meta"}:
            continue  # the name, the id, the version, the scale (checked above)
        if "contact" in classes:
            assert content == text.get("data-contact")
            assert 1 <= int(content) <= spec.num_contacts
            continue
        if "axis" in classes:
            assert content.removesuffix("°") in {"0", "90", "180", "270"}
            continue
        assert "v" in classes, f"{content!r} is printed without a data-key"
        key = text.get("data-key", "")
        seen_keys.add(key)
        if key == "contact_spacing" and text.get("data-table"):
            printed: list[float] = []
            for run in content.split(", "):
                value, _, count = run.partition(" ×")
                printed += [float(value)] * int(count or 1)
            assert printed == pytest.approx(_gaps(spec), abs=PRINTED), content
            continue
        assert len(numbers) == 1, content
        expected = _expected(spec, key, _index(text))
        assert float(numbers[0]) == pytest.approx(expected, abs=PRINTED), (key, content)
    required = {"num_contacts", "lead_diameter"}
    if spec.tip_length > 0:
        required.add("tip_length")
    if len(levels_of(spec)) > 1:
        required |= {"array_span", "contact_spacing"}
    if spec.directional:
        required |= {"segment_arc", "marker_position", "marker_start", "marker_arc"}
    assert required <= seen_keys


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_dimension_lines_are_drawn_to_scale(lead: str) -> None:
    """Each dimension line is its printed value long at one of the drawing's scales."""
    spec = get_lead(lead)
    root = _svg(spec)
    scales = {float(t.get("data-scale", "")) for t in root.iter(f"{NS}tspan")}
    lines = [e for e in root.iter(f"{NS}line") if e.get("data-role") == "dim-line"]
    assert lines
    for line in lines:
        length = math.hypot(
            float(line.get("x2", "")) - float(line.get("x1", "")),
            float(line.get("y2", "")) - float(line.get("y1", "")),
        )
        expected = _expected(spec, line.get("data-key", ""), _index(line))
        assert any(abs(length / k - expected) < 2e-3 / k + 1e-9 for k in scales), (
            line.get("data-key"),
            length,
            expected,
        )


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_every_contact_is_labelled(lead: str) -> None:
    spec = get_lead(lead)
    root = _svg(spec)
    labelled: dict[int, int] = {}
    for text in root.iter(f"{NS}text"):
        if "contact" in text.get("class", "").split():
            number = int(_text(text))
            labelled[number] = labelled.get(number, 0) + 1
    assert set(labelled) == set(range(1, spec.num_contacts + 1))
    segmented = [level for level in levels_of(spec) if len(level) > 1]
    if segmented:  # the first segmented level: on the developed surface and in the section
        assert all(labelled[c] >= 2 for c in segmented[0])


def test_segments_sit_at_their_azimuth_in_the_section() -> None:
    """Contact 2 of Cartesia X faces +y (up in the section); contact 1 sits lower right."""
    root = _svg(get_lead("boston_vercise_cartesia_x"))
    section = [t for t in root.iter(f"{NS}text") if "Section" in _text(t)][0]
    top = float(section.get("y", ""))
    labels = {
        _text(t): (float(t.get("x", "")), float(t.get("y", "")))
        for t in root.iter(f"{NS}text")
        if "contact" in t.get("class", "").split()
        and float(t.get("y", "")) > top
        and float(t.get("x", "")) >= float(section.get("x", ""))
    }
    (x1, y1), (x2, y2), (x3, y3) = labels["1"], labels["2"], labels["3"]
    assert y2 < y1 and y2 < y3  # up
    assert x3 < x2 < x1


def test_the_drawing_is_deterministic_and_has_no_glyph_paths() -> None:
    lead = get_lead("medtronic_b33005")
    assert drawing_svg(lead) == drawing_svg(lead)
    root = _svg(lead)
    assert root.find(f"{NS}style") is not None  # the dark-scheme rule
    assert not list(root.iter(f"{NS}image")) and not list(root.iter(f"{NS}font"))
    assert "font-family" in root.attrib and not list(root.iter(f"{NS}use"))


# --- positions: every label and dimension end maps back to the file's coordinates ------------

#: A page coordinate is printed with 3 decimals.
PAGE = 0.5e-3 + 1e-9
#: Each table row's visible label and the value it names.
TABLE_LABELS = {
    "Contacts": "num_contacts",
    "Levels": "num_levels",
    "Tip length": "tip_length",
    "Tip length, the tip a contact": "tip_length",
    "Contact length": "contact_length",
    "Spacing, edge to edge": "contact_spacing",
    "Spacing, centre to centre": "pitch",
    "Lead diameter": "lead_diameter",
    "Tip diameter": "tip_diameter",
    "Contact diameter": "contact_diameter",
    "Diameter between contacts": "gap_diameter",
    "Array span": "array_span",
    "Segment arc": "segment_arc",
    "Marker position": "marker_position",
}
DIRECTIONAL = [lead.id for lead in leads() if any(len(lv) > 1 for lv in levels_of(lead))]


def _views(root: ET.Element) -> dict[str, ET.Element]:
    return {g.get("data-view", ""): g for g in root.iter(f"{NS}g") if g.get("data-view")}


def _ends(lead: Lead, key: str, index: int | None) -> tuple[float, float] | None:
    """The axial positions a horizontal dimension ``key`` runs between, from the file."""
    spans = _spans(lead)
    marker = lead.marker
    if key == "tip_length":
        return 0.0, lead.tip_length
    if key == "contact_length":
        return spans[1 if lead.tip_is_contact else 0]
    if key == "contact_spacing" and index is not None:
        return spans[index - 1][1], spans[index][0]
    if key == "array_span":
        return spans[0][0], spans[-1][1]
    if key == "marker_position" and lead.marker_position is not None:
        return 0.0, lead.marker_position
    if key == "marker_start":
        return 0.0, marker[0].z0
    if key == "marker_piece" and index is not None:
        return marker[index - 1].z0, marker[index - 1].z1
    if key == "marker_gap" and index is not None:
        return marker[index - 1].z1, marker[index].z0
    return None


def _axial_frame(lead: Lead, view: ET.Element) -> tuple[float, float]:
    """``(x0, k)`` with ``x = x0 + k z`` on the page, fitted to the view's horizontal
    dimension lines; each line's two ends must sit on that line (map back to their edges)."""
    points: list[tuple[float, float]] = []
    for line in view.iter(f"{NS}line"):
        if line.get("data-role") != "dim-line" or line.get("y1") != line.get("y2"):
            continue
        ends = _ends(lead, line.get("data-key", ""), _index(line))
        assert ends is not None, line.attrib
        points += [(ends[0], float(line.get("x1", ""))), (ends[1], float(line.get("x2", "")))]
    zs = {round(z, 6) for z, _ in points}
    assert len(zs) >= 2, f"{lead.id}: too few dimension lines to place the view"
    n = len(points)
    mz = sum(z for z, _ in points) / n
    mx = sum(x for _, x in points) / n
    k = sum((z - mz) * (x - mx) for z, x in points) / sum((z - mz) ** 2 for z, _ in points)
    x0 = mx - k * mz
    for z, x in points:
        assert x == pytest.approx(x0 + k * z, abs=2 * PAGE), (lead.id, z, x)
    return x0, k


def _contact_labels(view: ET.Element) -> list[tuple[int, float, float]]:
    """``(contact, x, y)`` of each contact number, ``y`` the text's middle."""
    return [
        (
            int(_text(t)),
            float(t.get("x", "")),
            float(t.get("y", "")) - 0.35 * float(t.get("font-size", "")),
        )
        for t in view.iter(f"{NS}text")
        if "contact" in t.get("class", "").split()
    ]


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_side_view_labels_and_dimensions_sit_at_the_file_coordinates(lead: str) -> None:
    """Each contact number of the side view (and detail B) is over its contact's centre
    (``coords_mm``); every horizontal dimension line runs between the file's edges, on one
    linear map at one of the drawing's scales."""
    spec = get_lead(lead)
    root = _svg(spec)
    views = _views(root)
    scales = {float(t.get("data-scale", "")) for t in root.iter(f"{NS}tspan")}
    assert "side" in views
    for name in ("side", "detail"):
        if name not in views:
            continue
        x0, k = _axial_frame(spec, views[name])
        assert any(abs(k - s) < 1e-6 for s in scales), (name, k)
        labels = _contact_labels(views[name])
        assert labels or name == "detail"
        for contact, x, _ in labels:
            assert (x - x0) / k == pytest.approx(_z(spec, contact), abs=PAGE / k), (name, contact)


@pytest.mark.parametrize("lead", DIRECTIONAL)
def test_developed_view_labels_sit_at_the_file_azimuths(lead: str) -> None:
    """On the developed surface each segment's number maps back (through the axis ticks) to
    ``atan2(y, x)`` of its contact and (through the side view's scale) to its height; the
    ticks run from +x towards +y downwards, as seen from outside with the tip at the left."""
    spec = get_lead(lead)
    views = _views(_svg(spec))
    x0, k = _axial_frame(spec, views["side"])
    developed = views["developed"]
    ticks = sorted(
        (float(t.get("y", "")), _text(t).removesuffix("°"))
        for t in developed.iter(f"{NS}text")
        if "axis" in t.get("class", "").split()
    )
    assert [v for _, v in ticks] == ["270", "0", "90", "180", "270"]
    angles = [-90.0, 0.0, 90.0, 180.0, 270.0]
    ys = [y for y, _ in ticks]
    per_degree = (ys[-1] - ys[0]) / 360.0
    assert per_degree > 0
    for (y, _), a in zip(ticks, angles, strict=True):
        assert y == pytest.approx(ys[0] + (a + 90.0) * per_degree, abs=2 * PAGE)
    font = 0.35 * float(next(developed.iter(f"{NS}text")).get("font-size", ""))

    def azimuth_of(y: float) -> float:
        """The azimuth at page height ``y`` (the tick texts' baselines are ``font`` lower)."""
        return (y + font - ys[0]) / per_degree - 90.0

    segmented = {c for level in levels_of(spec) if len(level) > 1 for c in level}
    labels = _contact_labels(developed)
    assert {c for c, _, _ in labels} >= segmented
    tolerance = 2 * PAGE / per_degree
    for contact, x, y in labels:
        assert (x - x0) / k == pytest.approx(_z(spec, contact), abs=PAGE / k), contact
        if contact in segmented:
            want = _azimuth(spec, contact)
            assert _turn(azimuth_of(y), want) == pytest.approx(want, abs=tolerance), contact
    # the angular dimensions: their lengths, and the segment arc's ends at a segment's edges
    half = (spec.segment_arc or 0.0) / 2.0
    for line in developed.iter(f"{NS}line"):
        if line.get("data-role") != "arc-line":
            continue
        a, b = (azimuth_of(float(line.get(e, ""))) for e in ("y1", "y2"))
        expected = _expected(spec, line.get("data-key", ""), _index(line))
        assert abs(b - a) == pytest.approx(expected, abs=tolerance)
        if line.get("data-key") == "segment_arc":
            lo = min(a, b)
            assert any(
                _turn(lo, _azimuth(spec, c) - half)
                == pytest.approx(_azimuth(spec, c) - half, abs=tolerance)
                for c in segmented
            )
    # each marker piece with a facing contact: its outline is centred on that azimuth, or a
    # tapered piece's straight edge at ``edge`` from it and its widest end beyond
    for n, piece in enumerate(spec.marker, start=1):
        if piece.facing is None:
            continue
        want = _azimuth(spec, piece.facing)
        found: list[float] = []
        for path in developed.iter(f"{NS}path"):
            if "mrk" not in path.get("class", "").split():
                continue
            values = [float(v) for v in NUMBER.findall(path.get("d", ""))]
            xs, ys_ = values[0::2], values[1::2]
            z_lo, z_hi = (min(xs) - x0) / k, (max(xs) - x0) / k
            if z_lo < piece.z0 - 1e-3 or z_hi > piece.z1 + 1e-3:
                continue
            found += [_turn(azimuth_of(y), want) for y in ys_]
        assert found, (lead, n)
        lo, hi = min(found), max(found)
        if piece.edge is None:
            assert (lo + hi) / 2.0 == pytest.approx(want, abs=tolerance), (lead, n)
            continue
        assert isinstance(piece.arc, tuple)
        width = max(piece.arc)
        straight = want + piece.edge
        span = (straight - width, straight) if piece.edge > 0 else (straight, straight + width)
        assert (lo, hi) == pytest.approx(span, abs=tolerance), (lead, n)


@pytest.mark.parametrize("lead", DIRECTIONAL)
def test_section_labels_sit_at_the_file_azimuths(lead: str) -> None:
    """Section A-A, seen from the proximal end with +x right and +y up: each segment's number
    lies in the direction ``atan2(y, x)`` of its contact from the section's centre."""
    spec = get_lead(lead)
    section = _views(_svg(spec))["section"]
    axes = [e for e in section.iter(f"{NS}line") if e.get("data-role") == "centre-line"]
    (cy,) = {float(e.get("y1", "")) for e in axes if e.get("y1") == e.get("y2")}
    (cx,) = {float(e.get("x1", "")) for e in axes if e.get("x1") == e.get("x2")}
    first = next(level for level in levels_of(spec) if len(level) > 1)
    labels = _contact_labels(section)
    assert sorted(c for c, _, _ in labels) == sorted(first)
    for contact, x, y in labels:
        radius = math.hypot(x - cx, y - cy)
        got = math.degrees(math.atan2(cy - y, x - cx))
        want = _azimuth(spec, contact)
        assert _turn(got, want) == pytest.approx(want, abs=math.degrees(2 * PAGE / radius)), contact


@pytest.mark.parametrize("lead", [lead.id for lead in leads()])
def test_table_values_sit_beside_their_labels(lead: str) -> None:
    root = _svg(get_lead(lead))
    texts = list(root.iter(f"{NS}text"))
    labels = [t for t in texts if "label" in t.get("class", "").split()]
    values = [t for t in texts if t.get("data-table")]
    assert values
    for value in values:
        x, y = float(value.get("x", "")), float(value.get("y", ""))
        row = [t for t in labels if t.get("y") == value.get("y") and float(t.get("x", "")) < x]
        assert row, value.attrib
        label = max(row, key=lambda t: float(t.get("x", "")))
        assert TABLE_LABELS[_text(label)] == value.get("data-key"), (_text(label), y)


def test_the_drawings_need_only_the_standard_library() -> None:
    """Each family's drawing comes without numpy (or any other extra)."""
    code = (
        "import sys; sys.modules['numpy'] = None\n"
        "from neurodevices.coils import all_coils, drawing as c\n"
        "from neurodevices.grids import all_arrays, drawing as g\n"
        "from neurodevices.leads import leads, drawing as l\n"
        "print(len(c.drawing_svg(all_coils()[0]) + g.drawing_svg(all_arrays()[0])"
        " + l.drawing_svg(leads()[0])) > 0)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], env=this_tree_env(), capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True"
