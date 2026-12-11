"""A lead's dimension drawing as SVG: :func:`drawing_svg`.

The drawing shows the distal end to scale, the tip at the left: a side view seen from ``+y``
(the marker side of a directional lead, with ``+x`` up), dimensioned in mm; for a directional
lead also the surface developed about the axis (height against azimuth, to the same scale) and a
section through the first segmented level, seen from the proximal end. A table lists the main
values. Every number printed is a value of the lead file or computed from it; each carries a
``data-key`` naming it (``docs/formats.md``, "Drawings"). Standard library only.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape

from neurodevices import __version__
from neurodevices._svg import (
    ARROW,
    FONT,
    INK,
    INSULATION,
    METAL,
    SMALL,
    THIN,
    Label,
    Page,
    drawing_scale,
    format_number,
    mm,
    place,
)
from neurodevices.leads._layout import contact_spans, levels_of, segment_azimuths
from neurodevices.leads.geometry import section_diameters
from neurodevices.leads.spec import Lead, MarkerPiece

__all__ = ["drawing_svg"]

#: The longest a side view may be drawn, in mm on the page.
_MAX_VIEW = 280.0
#: Section views are drawn at most this wide.
_MAX_SECTION = 34.0

_MARKER = "#c39a4e"  # a muted brass (DECISIONS.md, D4)
_EPS = 1e-9


# --- the lead's sections -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Section:
    z0: float
    z1: float
    radius: float
    #: "tip" (inactive), "level", "gap" or "body".
    kind: str
    #: The 0-based level of a "level" section.
    level: int | None
    domed: bool


def _sections(lead: Lead, end: float) -> list[_Section]:
    """The axial sections from the tip to ``end``, as :mod:`~neurodevices.leads.mesh` lays
    them out."""
    d = section_diameters(lead)
    spans = contact_spans(lead)
    levels = levels_of(lead)
    out: list[_Section] = []
    if not lead.tip_is_contact and lead.tip_length > _EPS:
        out.append(_Section(0.0, lead.tip_length, d.tip / 2.0, "tip", None, True))
    for i, (z0, z1) in enumerate(spans):
        tip_contact = i == 0 and lead.tip_is_contact
        radius = (d.tip if tip_contact else d.contact) / 2.0
        domed = not out and z0 < _EPS and len(levels[i]) == 1
        out.append(_Section(z0, z1, radius, "level", i, domed))
        if i + 1 < len(spans) and spans[i + 1][0] - z1 > _EPS:
            out.append(_Section(z1, spans[i + 1][0], d.gap / 2.0, "gap", None, False))
    out.append(_Section(spans[-1][1], end, d.body / 2.0, "body", None, False))
    return out


def _view_end(lead: Lead) -> tuple[float, float]:
    """The highest drawn feature (contact, finite marker end, an open piece's start, the marker
    position) and where the drawn shaft is broken off."""
    top = max(contact_spans(lead)[-1][1], lead.marker_position or 0.0)
    for piece in lead.marker:
        top = max(top, piece.z1 if math.isfinite(piece.z1) else piece.z0)
    return top, top + max(1.5 * lead.lead_diameter, 0.12 * top)


def _strips(
    z0: float,
    z1: float,
    span_at: Callable[[float], tuple[float, float]],
    window: tuple[float, float],
    samples: int,
) -> list[list[tuple[float, float, float]]]:
    """Where a piece covering ``span_at(z)`` degrees lies within ``window`` degrees: runs of
    ``(z, start, end)`` over ``z0..z1``, one per turn the piece and the window share."""
    zs = [z0 + (z1 - z0) * i / samples for i in range(samples + 1)]
    runs: list[list[tuple[float, float, float]]] = []
    for turn in (-360.0, 0.0, 360.0):
        run: list[tuple[float, float, float]] = []
        for z in zs:
            a, b = span_at(z)
            lo, hi = max(a + turn, window[0]), min(b + turn, window[1])
            if hi >= lo - _EPS and b + turn > window[0] + _EPS and a + turn < window[1] - _EPS:
                run.append((z, lo, max(lo, hi)))
            elif run:
                runs.append(run)
                run = []
        if len(run) > 1 or (run and z1 == z0):
            runs.append(run)
    return [r for r in runs if len(r) > 1]


def _fixed(start: float, end: float) -> Callable[[float], tuple[float, float]]:
    """A span that does not change along the axis."""
    return lambda z: (start, end)


def _piece_span(piece: MarkerPiece, centre: float | None) -> Callable[[float], tuple[float, float]]:
    if centre is None:
        return _fixed(0.0, 360.0)
    return lambda z: piece.span_at(centre, z)


# --- dimensions --------------------------------------------------------------------------------


def _data(key: str, index: int | None = None) -> str:
    return f' data-key="{key}"' + ("" if index is None else f' data-index="{index}"')


def _dim_h(
    page: Page,
    x0: float,
    x1: float,
    y: float,
    from0: float,
    from1: float,
    value: str,
    key: str,
    index: int | None = None,
    first: bool = False,
) -> Label:
    """A horizontal dimension from ``x0`` to ``x1`` on the line ``y``, its extension lines
    starting near ``from0`` and ``from1`` (the outline); returns its value to place."""
    data = _data(key, index)
    for x, start in ((x0, from0), (x1, from1)):
        direction = 1.0 if y > start else -1.0
        page.line(x, start + 0.6 * direction, x, y + 1.2 * direction)
    page.line(x0, y, x1, y, extra=f' data-role="dim-line"{data}')
    if x1 - x0 >= 2 * ARROW + 0.4:
        page.arrow(x0, y, -1.0, 0.0)
        page.arrow(x1, y, 1.0, 0.0)
    else:
        page.line(x0 - 2.6, y, x0, y)
        page.line(x1, y, x1 + 2.6, y)
        page.arrow(x0, y, 1.0, 0.0)
        page.arrow(x1, y, -1.0, 0.0)
    return Label(x0, x1, y, value, data, first)


def _dim_v(
    page: Page,
    x: float,
    y0: float,
    y1: float,
    from_x: float,
    value: str,
    key: str,
    right: bool = True,
) -> None:
    """A vertical dimension from ``y0`` (top) to ``y1`` at ``x``, its extension lines from
    ``from_x``, the value beside it."""
    data = _data(key)
    sign = 1.0 if right else -1.0
    for y in (y0, y1):
        page.line(from_x + 0.6 * sign, y, x + 1.2 * sign, y)
    page.line(x, y0, x, y1, extra=f' data-role="dim-line"{data}')
    if y1 - y0 >= 2 * ARROW + 0.4:
        page.arrow(x, y0, 0.0, -1.0)
        page.arrow(x, y1, 0.0, 1.0)
    else:
        page.line(x, y0 - 2.6, x, y0)
        page.line(x, y1, x, y1 + 2.6)
        page.arrow(x, y0, 0.0, 1.0)
        page.arrow(x, y1, 0.0, -1.0)
    page.text(
        x + 1.0 * sign,
        (y0 + y1) / 2.0 + FONT * 0.35,
        value,
        anchor="start" if right else "end",
        cls="v",
        data=data,
    )


def _leader(page: Page, x: float, y: float, value: str, key: str) -> None:
    """A leader from the outline point ``(x, y)`` up and to the right to ``value``."""
    ex, ey = x + 4.0, y - 5.0
    page.line(x, y, ex, ey)
    page.line(ex, ey, ex + 1.5, ey)
    page.arrow(x, y, x - ex, y - ey)
    page.text(ex + 2.0, ey + FONT * 0.35, value, anchor="start", cls="v", data=_data(key))


# --- the drawing -------------------------------------------------------------------------------


def _runs(values: Sequence[float]) -> str:
    """``1.5 ×4, 9, 1.5 ×4``: runs of equal values."""
    out: list[str] = []
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and values[j + 1] == values[i]:
            j += 1
        count = j - i + 1
        out.append(format_number(values[i]) + (f" ×{count}" if count > 1 else ""))
        i = j + 1
    return ", ".join(out)


def _gaps(lead: Lead) -> list[float]:
    """The file's edge-to-edge gap after each level but the last."""
    spacing = lead.contact_spacing
    levels = levels_of(lead)[:-1]
    if not isinstance(spacing, tuple):
        return [spacing] * len(levels)
    return [spacing[level[-1] - 1] for level in levels]


class _View:
    """A side view of the lead from the tip to ``end`` at scale ``k``, the tip at ``left`` and
    the axis at ``axis`` on the page, seen from ``+y`` with ``+x`` up."""

    def __init__(self, lead: Lead, k: float, left: float, axis: float, end: float) -> None:
        self.lead, self.k, self.left, self.axis, self.end = lead, k, left, axis, end
        sections = [s for s in _sections(lead, _view_end(lead)[1]) if s.z0 < end - _EPS]
        last = sections[-1]
        sections[-1] = _Section(last.z0, end, last.radius, last.kind, last.level, last.domed)
        self.sections = sections
        self.r_max = max(s.radius for s in sections)

    def x(self, z: float) -> float:
        return self.left + z * self.k

    def y(self, x: float) -> float:
        return self.axis - x * self.k

    def edge_above(self, z: float) -> float:
        """The outline's top at ``z`` (the wider section at a boundary)."""
        return self.y(max(s.radius for s in self.sections if s.z0 - _EPS <= z <= s.z1 + _EPS))

    def edge_below(self, z: float) -> float:
        if z < _EPS and self.sections[0].domed:
            return self.axis  # the dome's point
        return 2 * self.axis - self.edge_above(z)

    def draw(self, page: Page, *, labels: bool = True) -> None:
        """The outline, contacts and marker, the centre line and the ring contacts' numbers;
        the drawn end is broken off."""
        lead, levels = self.lead, levels_of(self.lead)
        azimuths = segment_azimuths(lead)
        x, y = self.x, self.y
        for n, s in enumerate(self.sections):
            x0, x1 = x(s.z0), x(s.z1)
            yt, yb = y(s.radius), y(-s.radius)
            metal = s.kind == "level" and len(levels[s.level or 0]) == 1
            cls, fill = ("met", METAL) if metal else ("ins", INSULATION)
            if s.domed:
                height = min(s.radius, s.z1 - s.z0)
                sphere = (s.radius**2 + height**2) / (2.0 * height) * self.k
                xh = x(s.z0 + height)
                start = f"M{mm(x1)} {mm(yt)}L{mm(xh)} {mm(yt)}"
                start += f"A{mm(sphere)} {mm(sphere)} 0 0 0 {mm(x(0.0))} {mm(self.axis)}"
                start += f"A{mm(sphere)} {mm(sphere)} 0 0 0 {mm(xh)} {mm(yb)}"
            else:
                start = f"M{mm(x1)} {mm(yt)}L{mm(x0)} {mm(yt)}L{mm(x0)} {mm(yb)}"
            if n == len(self.sections) - 1:  # broken off
                h = yb - yt
                close = (
                    f"L{mm(x1)} {mm(yb)}"
                    f"C{mm(x1 - 1.6)} {mm(yb - h * 0.2)} {mm(x1 + 1.6)} {mm(yb - h * 0.3)} "
                    f"{mm(x1)} {mm(yb - h * 0.5)}"
                    f"C{mm(x1 - 1.6)} {mm(yb - h * 0.7)} {mm(x1 + 1.6)} {mm(yb - h * 0.8)} "
                    f"{mm(x1)} {mm(yt)}Z"
                )
                page.grow(x1 + 1.6, yt, x1 + 1.6, yb)
            else:
                close = f"L{mm(x1)} {mm(yb)}Z"
            page.grow(x0, yt, x1, yb)
            page.shape(start + close, cls, fill)
            if s.kind == "level" and not metal:
                assert lead.segment_arc is not None
                half = lead.segment_arc / 2.0
                for c in levels[s.level or 0]:
                    span = (azimuths[c] - half, azimuths[c] + half)
                    _side_piece(
                        page,
                        s.z0,
                        s.z1,
                        _fixed(*span),
                        s.radius,
                        x,
                        y,
                        1,
                        "met",
                        METAL,
                        label=str(c) if labels else None,
                    )
        for piece, centre in (
            (p, None if p.facing is None else azimuths[p.facing]) for p in lead.marker
        ):
            z0, z1 = piece.z0, min(piece.z1, self.end)
            if z0 >= self.end - _EPS:
                continue
            mid = (z0 + z1) / 2.0
            radius = max(s.radius for s in self.sections if s.z0 - _EPS <= mid <= s.z1 + _EPS)
            _side_piece(
                page,
                z0,
                z1,
                _piece_span(piece, centre),
                radius,
                x,
                y,
                24 if piece.edge is not None else 1,
                "mrk",
                _MARKER,
                stripe=piece.stripe,
            )
        page.line(
            x(0.0) - 3.0,
            self.axis,
            x(self.end) + 3.0,
            self.axis,
            extra=' stroke-dasharray="4 1 0.6 1"',
        )
        spans = contact_spans(lead)
        for i, level in enumerate(levels):
            zc = sum(spans[i]) / 2.0
            if len(level) == 1 and zc < self.end and labels:
                page.text(
                    x(zc),
                    self.edge_above(zc) - 1.6,
                    str(level[0]),
                    size=SMALL,
                    cls="contact",
                    data=f' data-contact="{level[0]}"',
                )

    def chain(self, page: Page, y_row: float, *, first_items: bool, changes: bool) -> list[Label]:
        """The axial dimensions below the lead on the line ``y_row``: the tip, the first
        contact and the first gap (``first_items``), and every gap that differs from the one
        before (``changes``)."""
        lead, spans = self.lead, contact_spans(self.lead)
        items: list[tuple[float, float, str, str, int | None]] = []
        if first_items and lead.tip_length > _EPS:
            items.append((0.0, lead.tip_length, format_number(lead.tip_length), "tip_length", None))
        plain = 1 if lead.tip_is_contact else 0
        if first_items and plain < len(spans) and lead.contact_length > _EPS:
            z0, z1 = spans[plain]
            items.append((z0, z1, format_number(lead.contact_length), "contact_length", None))
        gaps = _gaps(lead)
        for i, gap in enumerate(gaps):
            wanted = first_items if i == 0 else changes and gap != gaps[i - 1]
            if gap > _EPS and wanted and spans[i + 1][0] < self.end:
                items.append(
                    (spans[i][1], spans[i + 1][0], format_number(gap), "contact_spacing", i + 1)
                )
        items.sort()
        return [
            _dim_h(
                page,
                self.x(z0),
                self.x(z1),
                y_row,
                self.edge_below(z0),
                self.edge_below(z1),
                value,
                key,
                index,
                first=n == 0,
            )
            for n, (z0, z1, value, key, index) in enumerate(items)
        ]

    def diameters(self, page: Page) -> None:
        """The body's diameter right of the broken end; a stepped lead's other diameters."""
        d = section_diameters(self.lead)
        x_end = self.x(self.end)
        _dim_v(
            page,
            x_end + 5.0,
            self.y(d.body / 2.0),
            self.y(-d.body / 2.0),
            x_end + 1.6,
            "Ø" + format_number(d.body),
            "lead_diameter",
        )
        if d.tip != d.body:
            tip = self.sections[0]
            _dim_v(
                page,
                self.x(0.0) - 5.0,
                self.y(tip.radius),
                self.y(-tip.radius),
                self.x(min(tip.radius, tip.z1)),
                "Ø" + format_number(d.tip),
                "tip_diameter",
                right=False,
            )
        for kind, value, key in (
            ("level", d.contact, "contact_diameter"),
            ("gap", d.gap, "gap_diameter"),
        ):
            if value == d.body:
                continue
            for s in self.sections:
                if s.kind == kind and not (s.level == 0 and self.lead.tip_is_contact):
                    _leader(
                        page,
                        self.x(s.z0 + 0.3 * (s.z1 - s.z0)),
                        self.y(s.radius),
                        "Ø" + format_number(value),
                        key,
                    )
                    break


def drawing_svg(lead: Lead) -> str:
    """The dimension drawing of ``lead`` (``docs/formats.md``, "Drawings")."""
    spans = contact_spans(lead)
    levels = levels_of(lead)
    _, end = _view_end(lead)
    k = drawing_scale(end, _MAX_VIEW)
    segmented = [i for i, level in enumerate(levels) if len(level) > 1]
    # Detail B: the tip and the first two levels at a larger scale, when the side view draws
    # the lead thinner than 7 mm and the detail can be drawn larger.
    cut = spans[min(2, len(spans) - 1)][0] if len(spans) > 2 else end
    cut = min(end, cut + 0.5 * (lead.contact_length or lead.tip_length))
    kd = min(drawing_scale(cut, 160.0), drawing_scale(lead.lead_diameter, 16.0))
    thin = lead.lead_diameter * k < 7.0 and kd > k

    page = Page()
    margin = 10.0
    page.text(margin, margin + 4.0, lead.name, size=4.4, anchor="start", cls="title", weight="bold")
    page.text(
        margin, margin + 9.0, f"{lead.vendor} · {lead.id}", size=FONT, anchor="start", cls="title"
    )
    page.text(
        margin,
        margin + 13.5,
        "Dimensions in mm. Side view seen from +y, tip at the left, scale ",
        size=SMALL,
        anchor="start",
        cls="meta",
        scale=k,
    )

    r_max = max(s.radius for s in _sections(lead, end))
    above = 9.0 if any(math.isfinite(p.z1) for p in lead.marker) else 4.5
    view = _View(lead, k, margin + 14.0, margin + 20.0 + above + r_max * k, end)
    page.group("side")
    view.draw(page)
    x, ya = view.x, view.axis

    if segmented:  # section mark A-A at the first segmented level
        zc = sum(spans[segmented[0]]) / 2.0
        for y, sign in ((view.edge_above(zc), -1.0), (view.edge_below(zc), 1.0)):
            page.line(x(zc), y + 0.6 * sign, x(zc), y + 3.2 * sign, width=0.45)
            page.text(
                x(zc) + 1.2,
                y + (2.6 if sign > 0 else -0.8),
                "A",
                size=SMALL,
                anchor="start",
                cls="label",
            )

    labels: list[Label] = []
    y_row = ya + r_max * k + 7.0
    chain = view.chain(page, y_row, first_items=not thin, changes=True)
    labels += chain
    if chain:
        y_row += 7.0
    if len(spans) > 1:
        z0, z1 = spans[0][0], spans[-1][1]
        labels.append(
            _dim_h(
                page,
                x(z0),
                x(z1),
                y_row,
                view.edge_below(z0),
                view.edge_below(z1),
                format_number(z1 - z0),
                "array_span",
            )
        )
        y_row += 7.0
    if lead.marker_position is not None:
        mp = lead.marker_position
        page.line(
            x(mp),
            view.edge_above(mp) - 4.0,
            x(mp),
            view.edge_below(mp) + 0.6,
            extra=' stroke-dasharray="4 1 0.6 1"',
        )
        labels.append(
            _dim_h(
                page,
                x(0.0),
                x(mp),
                y_row,
                ya,
                view.edge_below(mp),
                format_number(mp),
                "marker_position",
                first=True,
            )
        )
        y_row += 7.0
    if lead.marker:
        z0 = lead.marker[0].z0
        labels.append(
            _dim_h(
                page,
                x(0.0),
                x(z0),
                y_row,
                ya,
                view.edge_below(z0),
                format_number(z0),
                "marker_start",
                first=True,
            )
        )
        y_row += 7.0
    if lead.marker:  # the pieces and the gaps between them, above the lead
        y_up = ya - r_max * k - 6.0
        pieces = lead.marker
        marks: list[tuple[float, float, str, int]] = []
        for i, piece in enumerate(pieces, start=1):
            if math.isfinite(piece.z1):
                marks.append((piece.z0, piece.z1, "marker_piece", i))
            if i < len(pieces) and pieces[i].z0 - piece.z1 > _EPS:
                marks.append((piece.z1, pieces[i].z0, "marker_gap", i))
        for n, (z0, z1, key, index) in enumerate(marks):
            labels.append(
                _dim_h(
                    page,
                    x(z0),
                    x(z1),
                    y_up,
                    view.edge_above(z0),
                    view.edge_above(z1),
                    format_number(z1 - z0),
                    key,
                    index,
                    first=n == 0,
                )
            )
    place(page, labels)
    if not thin:
        view.diameters(page)
    page.group(None)
    y_next = max(page.max_y, y_row - 3.0)

    if thin:
        box = (x(0.0) - 1.5, ya - 5.5, x(cut) + 1.5, ya + 3.0)
        page.polygon(
            [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])],
            "",
            "none",
            dashed=True,
        )
        page.text(box[0] - 1.0, box[1] - 0.6, "B", size=SMALL, anchor="end", cls="label")
        rd = max(s.radius for s in _sections(lead, cut))
        page.text(
            margin,
            y_next + 6.0,
            "Detail B, scale ",
            size=SMALL,
            anchor="start",
            cls="label",
            scale=kd,
        )
        detail = _View(lead, kd, margin + 14.0, y_next + 14.0 + rd * kd, cut)
        page.group("detail")
        detail.draw(page)
        detail_labels = detail.chain(
            page, detail.axis + rd * kd + 7.0, first_items=True, changes=False
        )
        place(page, detail_labels)
        detail.diameters(page)
        page.group(None)
        y_next = page.max_y

    if segmented:
        y_next = _developed(page, lead, view, y_next + 2.0)
    _table(page, lead, margin, y_next + 6.0)
    page.text(
        margin,
        page.max_y + 6.0,
        f"neurodevices {__version__}, devices/leads/{lead.id}.toml",
        size=1.8,
        anchor="start",
        cls="meta",
    )
    return page.document(f"{lead.name}: dimension drawing", f'data-lead="{escape(lead.id)}"')


def _side_piece(
    page: Page,
    z0: float,
    z1: float,
    span_at: Callable[[float], tuple[float, float]],
    radius: float,
    x_of: Callable[[float], float],
    y_of: Callable[[float], float],
    samples: int,
    cls: str,
    fill: str,
    label: str | None = None,
    stripe: bool = False,
) -> None:
    """The part of a piece covering ``span_at(z)`` that faces the viewer (azimuth 0 to 180),
    projected: ``x = r cos(azimuth)`` is up."""
    for run in _strips(z0, z1, span_at, (0.0, 180.0), samples):
        upper = [(x_of(z), y_of(radius * math.cos(math.radians(a)))) for z, a, _ in run]
        lower = [(x_of(z), y_of(radius * math.cos(math.radians(b)))) for z, _, b in run]
        points = upper + lower[::-1]
        page.polygon(points, cls, fill, dashed=stripe, opacity=0.55 if stripe else 1.0)
        if label is None:
            continue
        ys = [y for _, y in points]
        xs = [x for x, _ in points]
        if max(ys) - min(ys) >= 4.0 and max(xs) - min(xs) >= 2.6:
            # above the centre line when it runs through the middle
            y = (min(ys) + max(ys)) / 2.0 + SMALL * 0.35
            if min(ys) + 3.0 < y_of(0.0) < max(ys) - 0.5:
                y = y_of(0.0) - 0.8
            page.text(
                (min(xs) + max(xs)) / 2.0,
                y,
                label,
                size=SMALL,
                cls="contact",
                data=f' data-contact="{label}"',
            )


def _developed(page: Page, lead: Lead, view: _View, y0: float) -> float:
    """The surface developed about the axis below the side view, to its scale and aligned with
    it, and the section A-A beside it; returns the next free height."""
    levels = levels_of(lead)
    spans = contact_spans(lead)
    azimuths = segment_azimuths(lead)
    assert lead.segment_arc is not None
    d = section_diameters(lead)
    x_of, end = view.x, view.end
    height = math.pi * d.contact * view.k
    start = next(s.z1 if s.domed or s.kind == "tip" else s.z0 for s in view.sections)
    y0 += 6.0
    page.group("developed")
    page.text(
        x_of(start),
        y0 - 2.0,
        "Surface developed about the axis, seen from outside (azimuth from +x towards +y)",
        size=SMALL,
        anchor="start",
        cls="label",
    )

    def s_of(azimuth: float) -> float:
        return y0 + (azimuth + 90.0) / 360.0 * height

    page.polygon(
        [(x_of(start), y0), (x_of(end), y0), (x_of(end), y0 + height), (x_of(start), y0 + height)],
        "ins",
        INSULATION,
    )
    for tick in (-90.0, 0.0, 90.0, 180.0, 270.0):
        y = s_of(tick)
        page.line(x_of(start) - 2.0, y, x_of(start), y)
        page.line(x_of(start), y, x_of(end), y, extra=' stroke-dasharray="0.6 1.2"')
        shown = tick % 360.0
        page.text(
            x_of(start) - 2.6,
            y + SMALL * 0.35,
            f"{format_number(shown)}°",
            size=SMALL,
            anchor="end",
            cls="axis",
        )
    page.text(
        x_of(end) + 1.5, s_of(90.0) + SMALL * 0.35, "+y", size=SMALL, anchor="start", cls="label"
    )
    page.text(
        x_of(end) + 1.5, s_of(0.0) + SMALL * 0.35, "+x", size=SMALL, anchor="start", cls="label"
    )

    def piece(
        z0: float,
        z1: float,
        span_at: Callable[[float], tuple[float, float]],
        samples: int,
        cls: str,
        fill: str,
        stripe: bool = False,
    ) -> list[list[tuple[float, float]]]:
        shapes = []
        for run in _strips(z0, z1, span_at, (-90.0, 270.0), samples):
            points = [(x_of(z), s_of(a)) for z, a, _ in run]
            points += [(x_of(z), s_of(b)) for z, _, b in run][::-1]
            page.polygon(points, cls, fill, dashed=stripe, opacity=0.55 if stripe else 1.0)
            shapes.append(points)
        return shapes

    half = lead.segment_arc / 2.0
    dimensioned = False
    for i, level in enumerate(levels):
        z0, z1 = spans[i]
        if z1 <= start + _EPS:
            continue
        if len(level) == 1:
            piece(z0, z1, _fixed(-90.0, 270.0), 1, "met", METAL)
            page.text(
                x_of((z0 + z1) / 2.0),
                s_of(90.0) + SMALL * 0.35,
                str(level[0]),
                size=SMALL,
                cls="contact",
                data=f' data-contact="{level[0]}"',
            )
            continue
        for c in level:
            a = azimuths[c]
            piece(z0, z1, _fixed(a - half, a + half), 1, "met", METAL)
            shown = (a + 90.0) % 360.0 - 90.0
            xc = x_of((z0 + z1) / 2.0)
            page.text(
                xc,
                s_of(shown) + SMALL * 0.35,
                str(c),
                size=SMALL,
                cls="contact",
                data=f' data-contact="{c}"',
            )
            if not dimensioned and c == min(level, key=lambda n: abs(azimuths[n] - 90.0)):
                dimensioned = True
                _arc_dim(
                    page,
                    x_of(z0) + 1.4,
                    s_of(shown - half),
                    s_of(shown + half),
                    format_number(lead.segment_arc) + "°",
                    "segment_arc",
                    below=3.0,
                )
    for n, mp in enumerate(lead.marker, start=1):
        centre = None if mp.facing is None else azimuths[mp.facing]
        z0, z1 = mp.z0, min(mp.z1, end)
        samples = 24 if mp.edge is not None else 1
        shapes = piece(z0, z1, _piece_span(mp, centre), samples, "mrk", _MARKER, mp.stripe)
        if centre is None or not shapes:
            continue
        widths = mp.arc if isinstance(mp.arc, tuple) else (mp.arc, mp.arc)
        at = z0 if widths[0] >= widths[1] else z1
        a, b = mp.span_at(centre, at)
        mid = ((a + b) / 2.0 + 90.0) % 360.0 - 90.0
        lo, hi = mid - (b - a) / 2.0, mid + (b - a) / 2.0
        x = x_of(at) + (1.4 if at == z0 else -1.4)
        if lo >= -90.0 - _EPS and hi <= 270.0 + _EPS:
            _arc_dim(
                page,
                x,
                s_of(lo),
                s_of(hi),
                format_number(max(widths)) + "°",
                "marker_arc",
                n,
                right=at == z0,
            )
    y_end = y0 + height
    page.group(None)
    if any(len(level) > 1 for level in levels):
        _section(page, lead, x_of(end) + 14.0, y0)
    return max(page.max_y, y_end) + 4.0


def _arc_dim(
    page: Page,
    x: float,
    y0: float,
    y1: float,
    value: str,
    key: str,
    index: int | None = None,
    right: bool = True,
    below: float = 0.0,
) -> None:
    """An angular width on the developed surface: a vertical line between the piece's edges
    with the value beside it, ``below`` mm under its middle."""
    data = _data(key, index)
    page.line(x, y0, x, y1, extra=f' data-role="arc-line"{data}')
    page.arrow(x, y0, 0.0, -1.0)
    page.arrow(x, y1, 0.0, 1.0)
    sign = 1.0 if right else -1.0
    page.text(
        x + 0.8 * sign,
        (y0 + y1) / 2.0 + SMALL * 0.35 + below,
        value,
        size=SMALL,
        anchor="start" if right else "end",
        cls="v",
        data=data,
    )


def _section(page: Page, lead: Lead, x: float, y: float) -> None:
    """Section A-A through the first segmented level, seen from the proximal end: ``+x``
    right, ``+y`` up, azimuth counterclockwise."""
    levels = levels_of(lead)
    azimuths = segment_azimuths(lead)
    assert lead.segment_arc is not None
    d = section_diameters(lead)
    level = next(lv for lv in levels if len(lv) > 1)
    ks = drawing_scale(d.contact, _MAX_SECTION)
    r = d.contact / 2.0 * ks
    cx, cy = x + r + 8.0, y + 12.0 + r
    page.group("section")
    page.text(
        x,
        y + 2.0,
        "Section A–A, seen from the proximal end, scale ",
        size=SMALL,
        anchor="start",
        cls="label",
        scale=ks,
    )
    circle = (
        f"M{mm(cx + r)} {mm(cy)}A{mm(r)} {mm(r)} 0 1 0 {mm(cx - r)} {mm(cy)}"
        f"A{mm(r)} {mm(r)} 0 1 0 {mm(cx + r)} {mm(cy)}Z"
    )
    page.grow(cx - r, cy - r, cx + r, cy + r)
    page.shape(circle, "ins", INSULATION)
    axis = ' stroke-dasharray="4 1 0.6 1" data-role="centre-line"'
    page.line(cx - r - 4.0, cy, cx + r + 4.0, cy, extra=axis)
    page.line(cx, cy + r + 4.0, cx, cy - r - 7.5, extra=axis)
    page.text(cx + r + 4.6, cy + SMALL * 0.35, "+x", size=SMALL, anchor="start", cls="label")
    page.text(cx + 1.0, cy - r - 6.4, "+y", size=SMALL, anchor="start", cls="label")
    half = lead.segment_arc / 2.0

    def point(azimuth: float, radius: float) -> tuple[float, float]:
        a = math.radians(azimuth)
        return cx + radius * math.cos(a), cy - radius * math.sin(a)

    for n, c in enumerate(level):
        a0, a1 = azimuths[c] - half, azimuths[c] + half
        steps = max(2, math.ceil(lead.segment_arc / 5.0))
        outer = [point(a0 + (a1 - a0) * i / steps, r) for i in range(steps + 1)]
        inner = [point(a0 + (a1 - a0) * i / steps, r * 0.86) for i in range(steps + 1)]
        page.polygon(outer + inner[::-1], "met", METAL)
        lx, ly = point(azimuths[c], r + 3.2)
        page.text(
            lx, ly + SMALL * 0.35, str(c), size=SMALL, cls="contact", data=f' data-contact="{c}"'
        )
        for edge in (a0, a1):
            ex, ey = point(edge, r * 0.86)
            page.line(cx, cy, ex, ey, extra=' stroke-dasharray="0.8 0.6"')
        if n == 0:
            ax, ay = point(azimuths[c], r * 0.55)
            steps2 = max(2, math.ceil(lead.segment_arc / 4.0))
            arc = [point(a0 + (a1 - a0) * i / steps2, r * 0.62) for i in range(steps2 + 1)]
            page.items.append(
                '<polyline class="k" fill="none" stroke="'
                + INK
                + '" stroke-width="'
                + mm(THIN)
                + '" points="'
                + " ".join(f"{mm(px)},{mm(py)}" for px, py in arc)
                + '"/>'
            )
            page.text(
                ax,
                ay + SMALL * 0.35,
                format_number(lead.segment_arc) + "°",
                size=SMALL,
                cls="v",
                data=_data("segment_arc"),
            )
    page.group(None)


def _table(page: Page, lead: Lead, x: float, y: float) -> None:
    """The main values, two columns of label and value."""
    d = section_diameters(lead)
    spans = contact_spans(lead)
    levels = levels_of(lead)
    rows: list[tuple[str, str, str]] = [("Contacts", str(lead.num_contacts), "num_contacts")]
    if len(levels) != lead.num_contacts:
        rows.append(("Levels", str(len(levels)), "num_levels"))
    if lead.tip_is_contact:
        rows.append(("Tip length, the tip a contact", format_number(lead.tip_length), "tip_length"))
    elif lead.tip_length > _EPS:
        rows.append(("Tip length", format_number(lead.tip_length), "tip_length"))
    if len(spans) > (1 if lead.tip_is_contact else 0) and lead.contact_length > _EPS:
        rows.append(("Contact length", format_number(lead.contact_length), "contact_length"))
    gaps = _gaps(lead)
    if gaps:
        rows.append(("Spacing, edge to edge", _runs(gaps), "contact_spacing"))
        centres = [(z0 + z1) / 2.0 for z0, z1 in spans]
        pitches = [round(b - a, 9) for a, b in zip(centres, centres[1:], strict=False)]
        if len(set(pitches)) == 1:
            rows.append(("Spacing, centre to centre", format_number(pitches[0]), "pitch"))
    rows.append(("Lead diameter", "Ø" + format_number(d.body), "lead_diameter"))
    for label, value, key in (
        ("Tip diameter", d.tip, "tip_diameter"),
        ("Contact diameter", d.contact, "contact_diameter"),
        ("Diameter between contacts", d.gap, "gap_diameter"),
    ):
        if value != d.body:
            rows.append((label, "Ø" + format_number(value), key))
    if len(spans) > 1:
        rows.append(("Array span", format_number(spans[-1][1] - spans[0][0]), "array_span"))
    if lead.segment_arc is not None:
        rows.append(("Segment arc", format_number(lead.segment_arc) + "°", "segment_arc"))
    if lead.marker_position is not None:
        rows.append(("Marker position", format_number(lead.marker_position), "marker_position"))
    half = math.ceil(len(rows) / 2)
    width = 62.0
    for n, (label, shown, key) in enumerate(rows):
        col, row = divmod(n, half)
        tx, ty = x + col * (width + 8.0), y + row * 4.2
        page.text(tx, ty, label, size=SMALL, anchor="start", cls="label")
        page.text(
            tx + width,
            ty,
            shown,
            size=SMALL,
            anchor="end",
            cls="v",
            data=f' data-key="{key}" data-table="1"',
        )
        page.line(tx, ty + 1.0, tx + width, ty + 1.0, width=0.08)
