"""A TMS coil's data sheet as SVG: :func:`drawing_svg`.

A schematic, not a field model. For a coil with a drawing (:attr:`Coil.geometry`), two views to
scale, in mm:

- the top view onto the head side (``-z`` towards the viewer is the casing's back): ``+x``
  right, ``+y`` up (away from the handle). The casing's outline and each wing's winding as a
  ring (a ``<circle data-wing="n" data-d="outer|inner">`` each, at the wing's centre). A bent
  coil's wings are shown unfolded flat; the section shows the bend. Dimensioned: the casing's
  length and width (or diameter), the rings' outer and inner diameter, the wings' spacing;
- the section ``y = 0`` seen from ``-y``: ``+x`` right, ``+z`` (the head) up. The casing, the
  rings' cross-sections, the casing's thickness, the winding height and its depth.

Then, for every coil, the table of every value of the file, one row per statement:
conflicting values are rows of the same key, side by side, never merged; the rows the drawing
uses are marked. Then the field-model pointers, the frame and the drawing's conventions. A coil
without a drawing gets the sheet without views and the reason (``data-no-geometry``).

A value the file gives as drawn (``[drawing]``, :attr:`Coil.drawn`) is drawn with a dashed
dimension line and an italic value marked ``*``; the legend lists each convention. Each
dimension's line and value carry ``data-key`` (and ``data-drawn="1"`` when drawn), and the page
gives the coil frame's origin (``data-origin-top``, ``data-origin-section``) and the scale
(``data-scale``), so a reader maps the page back to the coil frame. Standard library only.
"""

from __future__ import annotations

from collections.abc import Sequence
from xml.sax.saxutils import escape

from neurodevices import __version__
from neurodevices._svg import (
    DASH,
    FONT,
    INSULATION,
    METAL,
    OUTLINE,
    SMALL,
    Label,
    Mark,
    Page,
    drawing_scale,
    format_number,
    hdim,
    mark,
    mm,
    place,
    text_width,
    vdim,
    wrap,
)
from neurodevices.coils.frame import FRAME_AXES, FRAME_ORIGIN
from neurodevices.coils.spec import Coil, Geometry, Statement, Wing

__all__ = ["SCHEMATIC_NOTE", "drawing_svg"]

#: Printed at the top of every sheet.
SCHEMATIC_NOTE = (
    "Schematic, not a field model: casing outline and windings as rings, where a manufacturer "
    "document states them. Turns, conductor and field are not drawn."
)
_MAX_VIEW = 230.0
_ROW = 3.3
_EPS = 1e-9


def _mark(coil: Coil, key: str) -> Mark:
    return mark(key, key in coil.drawn)


# --- the views ---------------------------------------------------------------------------------


def _top_view(page: Page, coil: Coil, g: Geometry, k: float, ox: float, top: float) -> float:
    """The view onto the head side; returns the page ``y`` below it."""
    c = g.casing
    half_y = max(
        (c.width or 0.0) / 2.0
        if c and c.form == "box"
        else (c.diameter or 0.0) / 2.0
        if c
        else 0.0,
        (g.outer_diameter or 0.0) / 2.0,
    )
    oy = top + (26.0 if g.has_rings else 6.0) + half_y * k  # room for the dimension rows
    page.items.append(f'<g data-view="top" data-origin-top="{mm(ox)} {mm(oy)}" data-scale="{k}">')

    def px(x: float) -> float:
        return ox + x * k

    def py(y: float) -> float:
        return oy - y * k

    labels: list[Label] = []
    bottom = oy + half_y * k
    if c is not None and c.form == "box":
        hx, hy = (c.length or 0.0) / 2.0, (c.width or 0.0) / 2.0
        page.polygon(
            [(px(-hx), py(hy)), (px(hx), py(hy)), (px(hx), py(-hy)), (px(-hx), py(-hy))],
            "ins",
            INSULATION,
            data=' data-part="casing"',
        )
        y_dim = py(-hy) + 8.0
        labels.append(
            hdim(
                page,
                px(-hx),
                px(hx),
                y_dim,
                py(-hy),
                py(-hy),
                c.length or 0.0,
                _mark(coil, "casing.length"),
            )
        )
        vdim(
            page,
            px(hx) + 8.0,
            py(hy),
            py(-hy),
            px(hx),
            px(hx),
            c.width or 0.0,
            _mark(coil, "casing.width"),
        )
        bottom = y_dim
    elif c is not None:
        r = (c.diameter or 0.0) / 2.0
        for wing in g.wings:
            label = f' data-part="casing" data-wing="{wing.index}"'
            page.circle(px(wing.offset), py(0.0), r * k, "ins", INSULATION, label, width=OUTLINE)
        first = g.wings[0]
        key = "casing.diameter" if len(g.wings) == 1 else "casing.wing_diameter"
        y_dim = py(-r) + 8.0
        labels.append(
            hdim(
                page,
                px(first.offset - r),
                px(first.offset + r),
                y_dim,
                py(0.0),
                py(0.0),
                2 * r,
                _mark(coil, key),
                prefix="ø",
            )
        )
        bottom = y_dim
    if g.has_rings:
        ro, ri = (g.outer_diameter or 0.0) / 2.0, (g.inner_diameter or 0.0) / 2.0
        for wing in g.wings:
            for d, r, cls, fill in (
                ("outer", ro, "met", METAL),
                ("inner", ri, "ins", INSULATION),
            ):
                data = f' data-part="winding" data-wing="{wing.index}" data-d="{d}"'
                page.circle(px(wing.offset), py(0.0), r * k, cls, fill, data, width=OUTLINE)
            page.line(px(wing.offset) - 1.5, py(0.0), px(wing.offset) + 1.5, py(0.0))
            page.line(px(wing.offset), py(0.0) - 1.5, px(wing.offset), py(0.0) + 1.5)
        w = g.wings[0]
        y_top = oy - half_y * k
        labels.append(
            hdim(
                page,
                px(w.offset - ro),
                px(w.offset + ro),
                y_top - 7.0,
                py(0.0),
                py(0.0),
                2 * ro,
                _mark(coil, "winding.outer_diameter"),
                prefix="ø",
            )
        )
        labels.append(
            hdim(
                page,
                px(w.offset - ri),
                px(w.offset + ri),
                y_top - 14.0,
                py(0.0),
                py(0.0),
                2 * ri,
                _mark(coil, "winding.inner_diameter"),
                prefix="ø",
            )
        )
        if len(g.wings) == 2:
            a, b = g.wings
            key = "wing_spacing" if "wing_spacing" in coil.drawn else "winding.wing_centre_distance"
            labels.append(
                hdim(
                    page,
                    px(a.offset),
                    px(b.offset),
                    y_top - 21.0,
                    py(0.0),
                    py(0.0),
                    b.offset - a.offset,
                    _mark(coil, key),
                )
            )
    place(page, labels)
    # the axes
    ax, ay = page.min_x - 8.0, oy
    page.line(ax, ay, ax + 10.0, ay, width=0.2)
    page.arrow(ax + 10.0, ay, 1.0, 0.0)
    page.line(ax, ay, ax, ay - 10.0, width=0.2)
    page.arrow(ax, ay - 10.0, 0.0, -1.0)
    page.text(ax + 11.5, ay + 0.9, "x", size=SMALL, anchor="start")
    page.text(ax, ay - 11.5, "y", size=SMALL)
    page.text(ax - 1.2, ay + 3.2, "z (to the viewer)", size=SMALL * 0.85, anchor="start")
    page.items.append("</g>")
    return bottom + 6.0


def _rect_in(
    wing: Wing | None, x0: float, x1: float, z0: float, z1: float
) -> list[tuple[float, float]]:
    corners = [(x0, z1), (x1, z1), (x1, z0), (x0, z0)]
    if wing is None:
        return corners
    out = []
    for x, z in corners:
        cx, _, cz = wing.to_coil(x, 0.0, z)
        out.append((cx, cz))
    return out


def _section(page: Page, coil: Coil, g: Geometry, k: float, ox: float, top: float) -> float:
    """The section ``y = 0`` seen from ``-y``; returns the page ``y`` below it."""
    c = g.casing
    zs = [0.0]
    pieces: list[tuple[str, int, list[tuple[float, float]]]] = []
    if c is not None and c.form == "box":
        h = (c.length or 0.0) / 2.0
        pieces.append(("casing", 1, _rect_in(None, -h, h, -c.thickness, 0.0)))
    elif c is not None:
        r = (c.diameter or 0.0) / 2.0
        for wing in g.wings:
            pieces.append(("casing", wing.index, _rect_in(wing, -r, r, -c.thickness, 0.0)))
    if g.has_rings:
        ro, ri = (g.outer_diameter or 0.0) / 2.0, (g.inner_diameter or 0.0) / 2.0
        z0 = -(g.depth or 0.0) - (g.height or 0.0) / 2.0
        z1 = z0 + (g.height or 0.0)
        for wing in g.wings:
            for a, b in ((-ro, -ri), (ri, ro)):
                pieces.append(("winding", wing.index, _rect_in(wing, a, b, z0, z1)))
    for _, _, pts in pieces:
        zs += [z for _, z in pts]
    z_top = max(zs)
    oy = top + 8.0 + z_top * k
    page.items.append(
        f'<g data-view="section" data-origin-section="{mm(ox)} {mm(oy)}" data-scale="{k}">'
    )

    def p(x: float, z: float) -> tuple[float, float]:
        return ox + x * k, oy - z * k

    for kind, index, pts in pieces:
        cls, fill = ("ins", INSULATION) if kind == "casing" else ("met", METAL)
        page.polygon(
            [p(x, z) for x, z in pts], cls, fill, data=f' data-part="{kind}" data-wing="{index}"'
        )
    tilted = any(w.tilt for w in g.wings)
    right = page.max_x
    if c is not None and not tilted:
        x_edge = (c.length or 0.0) / 2.0 if c.form == "box" else (c.diameter or 0.0) / 2.0
        if c.form == "disc" and g.wings:
            x_edge += g.wings[-1].offset
        vdim(
            page,
            ox + x_edge * k + 8.0,
            oy,
            oy + c.thickness * k,
            ox + x_edge * k,
            ox + x_edge * k,
            c.thickness,
            _mark(coil, "casing.thickness"),
        )
    if g.has_rings and not tilted:
        w = g.wings[0]
        ro = (g.outer_diameter or 0.0) / 2.0
        z0 = -(g.depth or 0.0) - (g.height or 0.0) / 2.0
        xl = ox + (w.offset - ro) * k
        vdim(
            page,
            xl - 24.0,
            oy - (z0 + (g.height or 0.0)) * k,
            oy - z0 * k,
            xl,
            xl,
            g.height or 0.0,
            _mark(coil, "winding.height"),
            right=False,
        )
        mid = oy + (g.depth or 0.0) * k
        vdim(
            page,
            xl - 8.0,
            oy,
            mid,
            xl,
            xl,
            g.depth or 0.0,
            _mark(coil, "winding_depth"),
            right=False,
        )
    if tilted:
        stated = [s for s in coil.values("face.angle") if coil.used(s)]
        angle = float(stated[0].value) if stated else 180.0 - 2.0 * g.wings[0].tilt
        data, _ = _mark(coil, "face.angle")
        below = page.max_y + 5.0
        page.text(
            ox, below, f"{format_number(angle)}° between the wings' head-side faces", data=data
        )
        page.text(
            ox,
            below + _ROW,
            f"each wing turned {format_number(g.wings[0].tilt)}° about y at x = 0, z = 0",
            size=SMALL,
        )
    # the head side
    hx = right + 14.0
    page.line(hx, oy, hx, oy - 10.0, width=0.2)
    page.arrow(hx, oy - 10.0, 0.0, -1.0)
    page.text(hx, oy - 11.5, "z: the head", size=SMALL)
    page.line(ox - 1.5, oy, ox + 1.5, oy, width=0.2)
    page.line(ox, oy - 1.5, ox, oy + 1.5, width=0.2)
    page.items.append("</g>")
    return page.max_y + 6.0


# --- the text ----------------------------------------------------------------------------------


def _value_text(s: Statement) -> str:
    if isinstance(s.value, str):
        return s.value
    unit = {"us": "µs", "uH": "µH", "A/us": "A/µs", "mm^2": "mm²", "deg": "°"}.get(s.unit, s.unit)
    return f"{format_number(float(s.value))} {unit}".strip()


def _table(page: Page, coil: Coil, x: float, y: float) -> float:
    page.group("values")
    page.text(x, y, "Values, one row per statement", anchor="start", weight="bold")
    y += _ROW + 1.0
    columns = ("key", "value", "class", "source", "where", "variant / note")
    rows: list[tuple[str, ...]] = []
    flags: list[tuple[bool, bool, Statement]] = []
    previous = None
    for key in coil.keys:
        statements = coil.values(key)
        differ = (
            len({(s.value, s.variant) for s in statements}) > 1
            and len({s.value for s in statements}) > 1
        )
        for s in statements:
            extra = " | ".join(t for t in (s.variant, s.note) if t)
            rows.append(
                (
                    key if key != previous else "",
                    _value_text(s),
                    s.source_class,
                    s.source,
                    s.where,
                    extra,
                )
            )
            flags.append((differ, coil.used(s), s))
            previous = key
    widths = [
        max(text_width(r[i], SMALL) for r in (*rows, columns)) + 3.0 for i in range(len(columns))
    ]
    widths[-1] = min(widths[-1], 140.0)
    xs = [x + 4.0]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)
    for i, name in enumerate(columns):
        page.text(xs[i], y, name, size=SMALL, anchor="start", weight="bold")
    page.line(x, y + 1.0, xs[-1] + widths[-1], y + 1.0)
    y += _ROW + 0.4
    for row, (differ, used, s) in zip(rows, flags, strict=True):
        if row[0] and y > page.min_y:
            page.line(x, y - _ROW + 0.6, xs[-1] + widths[-1], y - _ROW + 0.6, width=0.06)
        mark = ("D" if used else "") + ("!" if differ else "")
        if mark:
            page.text(x, y, mark, size=SMALL, anchor="start")
        data = (
            f' data-statement="{escape(s.key)}" data-class="{s.source_class}"'
            + (' data-drawing="1"' if used else "")
            + (' data-differs="1"' if differ else "")
        )
        last = wrap(row[-1], widths[-1] - 2.0, SMALL) or [""]
        for i, cell in enumerate(row[:-1]):
            page.text(xs[i], y, cell, size=SMALL, anchor="start", data=data if i == 1 else "")
        for j, line in enumerate(last):
            page.text(xs[-1], y + j * (_ROW - 0.5), line, size=SMALL, anchor="start")
        y += _ROW + (len(last) - 1) * (_ROW - 0.5)
    y += 1.0
    for line in (
        "D: the drawing uses this value.   !: the sources differ on this key: every value "
        "is listed, none merged.",
        "Classes: manufacturer (catalogue, web page), regulatory (FDA 510(k) summary), measured "
        "(one unit, in a paper), compiled (a table compiled from others).",
        "Performance values are as each source states them, with its own reference point and "
        "stimulator: they are not comparable across vendors.",
    ):
        page.text(x, y, line, size=SMALL, anchor="start", cls="label")
        y += _ROW
    page.group(None)
    return y + 2.0


def _field_models(page: Page, coil: Coil, x: float, y: float) -> float:
    page.group("field-models")
    page.text(
        x,
        y,
        "Published field models (pointers; not part of this collection)",
        anchor="start",
        weight="bold",
    )
    y += _ROW + 0.6
    if not coil.field_models:
        page.text(x, y, "none known", size=SMALL, anchor="start")
        y += _ROW
    for f in coil.field_models:
        head = f"{f.repository} @ {(f.commit or '')[:12]}: {f.path}"
        tail = "; ".join(
            t
            for t in (
                f.format,
                f"sha256 {f.sha256[:16]}…" if f.sha256 else "",
                f.licence,
                f.reference or "",
                f.unit or "",
                f.note or "",
            )
            if t
        )
        page.text(x, y, head, size=SMALL, anchor="start", data=' data-field-model="1"')
        y += _ROW - 0.4
        for line in wrap(tail, 250.0, SMALL):
            page.text(x + 4.0, y, line, size=SMALL, anchor="start", cls="label")
            y += _ROW - 0.4
        y += 0.6
    page.group(None)
    return y + 2.0


def _legend(page: Page, coil: Coil, x: float, y: float) -> float:
    page.group("legend")
    page.text(x, y, "Drawing", anchor="start", weight="bold")
    y += _ROW + 0.6
    lines = [
        f"From {coil.drawing_source}: {coil.drawing_reason}",
        "Solid dimension line, upright value: stated in that document.",
        "The casing is drawn as the box or disc its stated outer dimensions bound, centred on "
        "the windings (DECISIONS.md, D16); its real shape and the handle are not drawn.",
    ]
    if coil.drawn:
        lines.append("Dashed dimension line, italic value with *: drawn, not stated.")
    for n, text in enumerate(lines):
        for i, line in enumerate(wrap(text, 250.0, SMALL)):
            if n == 3 and i == 0:
                page.line(x, y - 0.7, x + 8.0, y - 0.7, extra=DASH)
            page.text(
                x + (10.0 if n == 3 else 0.0), y, line, size=SMALL, anchor="start", cls="label"
            )
            y += _ROW - 0.3
    for key in sorted(coil.drawn):
        text = f"* {key} = {format_number(coil.drawn_values[key])} mm: {coil.drawn[key]}"
        for i, line in enumerate(wrap(text, 250.0, SMALL)):
            page.text(
                x + (3.0 if i else 0.0),
                y,
                line,
                size=SMALL,
                anchor="start",
                cls="label",
                data=f' data-convention="{escape(key)}"' if i == 0 else "",
            )
            y += _ROW - 0.3
    page.group(None)
    return y + 2.0


def _frame(page: Page, x: float, y: float) -> float:
    page.group("frame")
    for line in wrap(f"Coil frame: {FRAME_AXES} Origin: {FRAME_ORIGIN}", 250.0, SMALL):
        page.text(x, y, line, size=SMALL, anchor="start", cls="label")
        y += _ROW - 0.3
    page.group(None)
    return y + 2.0


def drawing_svg(coil: Coil) -> str:
    """The data sheet of ``coil`` as an SVG document (mm)."""
    page = Page()
    page.text(0.0, 0.0, coil.name, size=4.0, anchor="start", weight="bold")
    sub = f"{coil.vendor} · {' / '.join(coil.models)}"
    if coil.catalogue_numbers:
        sub += f" · {', '.join(coil.catalogue_numbers)}"
    sub += f" · {coil.shape} · status {coil.status}"
    page.text(0.0, 5.0, sub, size=SMALL, anchor="start")
    page.text(
        0.0,
        9.5,
        SCHEMATIC_NOTE,
        size=FONT,
        anchor="start",
        weight="bold",
        data=' data-role="schematic"',
    )
    y = 14.0
    g = coil.geometry
    if g is None:
        page.text(
            0.0,
            y,
            f"No drawing: {coil.drawing_reason}",
            anchor="start",
            data=' data-no-geometry="1"',
        )
        y += _ROW + 4.0
    else:
        extent = max(abs(v) for v in _extent(g))
        k = drawing_scale(2.0 * extent, _MAX_VIEW)
        ox = 30.0 + extent * k
        page.text(
            0.0,
            y + 2.0,
            "Top view onto the head side"
            + (" (wings unfolded flat)" if any(w.tilt for w in g.wings) else "")
            + ", scale ",
            anchor="start",
            scale=k,
        )
        y = _top_view(page, coil, g, k, ox, y + 2.0)
        page.text(0.0, y + 2.0, "Section y = 0, seen from -y, scale ", anchor="start", scale=k)
        y = _section(page, coil, g, k, ox, y + 4.0)
    y = _table(page, coil, 0.0, y + 2.0)
    y = _field_models(page, coil, 0.0, y)
    if g is not None:
        y = _legend(page, coil, 0.0, y)
        y = _frame(page, 0.0, y)
    if coil.note:
        for line in wrap(f"Note: {coil.note}", 250.0, SMALL):
            page.text(0.0, y, line, size=SMALL, anchor="start", cls="label")
            y += _ROW - 0.3
    page.text(
        0.0,
        y + 2.0,
        f"neurodevices {__version__} · sources: devices/coils/_documents.toml",
        size=SMALL,
        anchor="start",
        cls="label",
    )
    return page.document(
        f"{coil.name}: schematic data sheet", f'data-coil="{escape(coil.id)}"', frame=True
    )


def _extent(g: Geometry) -> Sequence[float]:
    c = g.casing
    out = [(g.outer_diameter or 0.0) / 2.0 + max((abs(w.offset) for w in g.wings), default=0.0)]
    if c is not None and c.form == "box":
        out += [(c.length or 0.0) / 2.0, (c.width or 0.0) / 2.0]
    elif c is not None:
        out.append((c.diameter or 0.0) / 2.0 + max((abs(w.offset) for w in g.wings), default=0.0))
    return out
