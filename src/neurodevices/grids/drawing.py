"""A cortical array's dimension drawing as SVG: :func:`drawing_svg`.

Two views and a table, to scale, in mm:

- view A, the array seen from the contact side (the brain side, ``-z``): ``+x`` right, ``+y``
  down, contact 1 at the origin. The sheet's outline, each contact's exposed metal (filled) and
  the disc under the sheet's rim (dashed: hidden), the contacts numbered as the device numbers
  them; a contact on the back of a two-sided array is hidden from this side (dashed, its
  number in brackets). Dimensioned: the pitch along contact 1's row and from it to the next
  row, where contact 1 sits in the outline, the outline's width and length, the corner radii;
- section B-B through contact 1 along its row (``y = 0``), seen from ``-y``: ``+x`` right,
  ``+z`` up, the brain side down. The sheet's thickness, the exposed and the disc diameter,
  the disc's thickness and the cover over its rim;
- a table of the main values.

The text on the drawing says which side view A shows. Every number printed is a value of the
array file or computed from it. A value the file gives as drawn, not stated by the manufacturer
(``CorticalArray.drawn``), and every dimension that depends on one, is drawn with a dashed
dimension line and an italic value marked ``*``; a legend lists each drawn value's convention.
Each dimension's line and value carry ``data-key`` (and ``data-drawn="1"`` when drawn); each
contact's exposed face is a ``<circle data-contact="n">`` at its centre, so a reader maps the
page back to the array frame through the scale (``data-scale``).

Lines and text use a dark ink as presentation attributes; a ``prefers-color-scheme: dark``
rule switches them where CSS applies, as on the lead drawings. Standard library only.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from xml.sax.saxutils import escape

from neurodevices import __version__
from neurodevices._svg import (
    DASH,
    FONT,
    INK,
    INSULATION,
    METAL,
    SMALL,
    THIN,
    Label,
    Mark,
    Page,
    drawing_scale,
    format_number,
    hdim,
    mark,
    mm,
    place,
    shown,
    text_width,
    vdim,
    wrap,
)
from neurodevices.grids.spec import CorticalArray

__all__ = ["drawing_svg", "drawn_keys_of"]

#: The largest the top view may be drawn, in mm on the page.
_MAX_VIEW = 170.0
#: The section's width and its sheet's thickness on the page, at most.
_MAX_SECTION = 150.0
_MAX_SECTION_HEIGHT = 24.0
_HIDDEN = ' stroke-dasharray="0.8 0.5"'
_EPS = 1e-9
#: Maps a point of the array frame (``x, y``) to the page.
ToPage = Callable[[float, float], tuple[float, float]]

#: Which drawn keys each dimension or table value depends on.
_DEPENDS: dict[str, tuple[str, ...]] = {
    "pitch": ("layout.positions",),
    "row_pitch": ("layout.row_pitch", "layout.positions"),
    "next_row": ("layout.next_row", "layout.positions"),
    "layout": ("layout.positions",),
    "offset_x": ("sheet.margin", "sheet.size", "sheet.centre", "sheet.outline", "layout.positions"),
    "offset_y": ("sheet.margin", "sheet.size", "sheet.centre", "sheet.outline", "layout.positions"),
    "sheet_width": ("sheet.margin", "sheet.size", "sheet.outline", "layout.positions"),
    "sheet_length": ("sheet.margin", "sheet.size", "sheet.outline", "layout.positions"),
    "sheet_area": ("sheet.margin", "sheet.size", "sheet.outline", "sheet.corner_radius"),
    "corner_radius": ("sheet.corner_radius",),
    "exposed_diameter": ("contact.exposed_diameter",),
    "exposed_area": ("contact.exposed_diameter",),
    "disc_diameter": ("contact.exposed_diameter",),  # the exposed one when no disc is stated
    "contact_thickness": ("contact.thickness",),
    "cover": ("contact.cover",),
    "sheet_thickness": ("sheet.thickness",),
}


def drawn_keys_of(array: CorticalArray, quantity: str) -> list[str]:
    """The drawn keys of ``array`` (``CorticalArray.drawn``) a printed ``quantity`` (a
    ``data-key`` of the drawing) depends on; empty when it is stated."""
    keys = list(_DEPENDS.get(quantity, ()))
    if quantity == "disc_diameter" and array.contact.diameter is not None:
        keys = []
    if quantity == "exposed_area" and array.contact.exposed_area is not None:
        keys = []
    return [k for k in keys if k in array.drawn]


def _mark(array: CorticalArray, key: str) -> Mark:
    return mark(key, bool(drawn_keys_of(array, key)))


def _outline_path(array: CorticalArray, to_page: ToPage) -> str:
    """The outline as an SVG path in page mm (``to_page`` maps array ``x, y`` to the page)."""
    outline = array.outline
    if outline.polygon is not None:
        pts = [to_page(x, y) for x, y in outline.polygon]
        return "M" + "L".join(f"{mm(px)} {mm(py)}" for px, py in pts) + "Z"
    d = ""
    for k, (cx, cy, r) in enumerate(outline.corners()):
        start = math.pi + k * math.pi / 2.0
        a = to_page(cx + r * math.cos(start), cy + r * math.sin(start))
        b = to_page(cx + r * math.cos(start + math.pi / 2), cy + r * math.sin(start + math.pi / 2))
        d += ("M" if not d else "L") + f"{mm(a[0])} {mm(a[1])}"
        if r > _EPS:
            pr = abs(b[0] - a[0])  # the radius on the page
            # Counterclockwise in the array frame is clockwise on the page (y points down):
            # SVG's sweep flag 1.
            d += f"A{mm(pr)} {mm(pr)} 0 0 1 {mm(b[0])} {mm(b[1])}"
    return d + "Z"


def drawing_svg(array: CorticalArray) -> str:
    """The dimension drawing of ``array`` (module docstring; ``docs/formats.md``)."""
    x0, x1, y0, y1 = array.outline.bounds
    width, length = x1 - x0, y1 - y0
    k = drawing_scale(max(width, length), _MAX_VIEW)
    margin = 10.0
    page = Page()
    page.text(
        margin, margin + 4.0, array.name, size=4.4, anchor="start", cls="title", weight="bold"
    )
    models = f" · {', '.join(array.models)}" if array.models else ""
    page.text(
        margin,
        margin + 9.0,
        f"{array.vendor} · {array.id}{models}",
        size=FONT,
        anchor="start",
        cls="title",
    )
    page.text(
        margin,
        margin + 13.5,
        "Dimensions in mm. View A: seen from the contact side (the brain side, -z), "
        "+x right, +y down, scale ",
        size=SMALL,
        anchor="start",
        cls="meta",
        scale=k,
    )

    # View A: the outline's top left corner (x0, y0) at (left, top) on the page.
    left, top = margin + 26.0, margin + 33.0

    def at(x: float, y: float) -> tuple[float, float]:
        return left + (x - x0) * k, top + (y - y0) * k

    page.group("top")
    page.grow(*at(x0, y0), *at(x1, y1))
    page.shape(_outline_path(array, at), "ins", INSULATION, data=' data-role="outline"')
    hole = array.contact.exposed_diameter / 2.0 * k
    disc = array.contact.disc_diameter / 2.0 * k
    places: dict[tuple[float, float], list[int]] = {}
    for n, (x, y, _) in enumerate(array.coords_mm, start=1):
        places.setdefault((x, y), []).append(n)
        px, py = at(x, y)
        front = not array.faces_back(n)
        if front:
            if disc > hole + _EPS:
                page.circle(px, py, disc, "", "none", _HIDDEN + ' data-role="disc"')
            page.circle(px, py, hole, "met", METAL, f' data-contact="{n}"')
        else:
            page.circle(px, py, hole, "", "none", _HIDDEN + f' data-contact="{n}" data-back="1"')
    for (x, y), numbers in places.items():
        px, py = at(x, y)
        text = " ".join(str(n) if not array.faces_back(n) else f"({n})" for n in numbers)
        size = SMALL
        inside = len(numbers) == 1 and 1.4 * text_width(text, size) + 0.6 < 2.0 * hole
        inside = inside and size < 2.0 * hole - 0.6
        reach = max(hole, disc) * 0.71 + 0.4  # past the hidden disc's circle, up and right
        lx, ly = (px, py + size * 0.35) if inside else (px + reach, py - reach - 0.3)
        page.text(
            lx,
            ly,
            text,
            size=size,
            anchor="middle" if inside else "start",
            cls="contact",
            data=f' data-contact-label="{",".join(str(n) for n in numbers)}"',
        )
    # Section mark B-B at both ends of contact 1's row, just outside the outline, arrows looking
    # towards +y, the letter below each arrow.
    ya = at(0.0, 0.0)[1]
    for xm, outside in ((at(x0, 0.0)[0] - 3.0, -1.0), (at(x1, 0.0)[0] + 3.0, 1.0)):
        page.line(xm - 2.5 * outside, ya, xm + 1.5 * outside, ya, width=0.45)
        page.line(xm, ya, xm, ya + 3.0, width=0.45)
        page.arrow(xm, ya + 3.2, 0.0, 1.0)
        page.text(xm, ya + 6.4, "B", size=SMALL, cls="label")
    page.text(
        at(x0, 0.0)[0],
        at(0.0, y1)[1] + 5.0,
        "View A: the contact side, which faces the brain",
        size=SMALL,
        anchor="start",
        cls="label",
    )

    labels: list[Label] = []
    xa, ya_top = at(x0, y0)
    xb, yb = at(x1, y1)
    row = [c for c in array.coords_mm if abs(c[1]) < _EPS and not array.faces_back(1)]
    row = sorted((c for c in row if c[2] == array.coords_mm[0][2]), key=lambda c: c[0])
    following = [c for c in row if c[0] > _EPS]
    y_dim = ya_top - 7.0
    c1x, c1y = at(0.0, 0.0)
    labels.append(
        hdim(page, xa, c1x, y_dim, ya_top, c1y - hole, -x0, _mark(array, "offset_x"), first=True)
    )
    if following:
        cx2 = at(following[0][0], 0.0)[0]
        labels.append(
            hdim(
                page,
                c1x,
                cx2,
                y_dim,
                c1y - hole,
                c1y - hole,
                following[0][0],
                _mark(array, "pitch"),
            )
        )
    labels.append(
        hdim(page, xa, xb, y_dim - 7.0, ya_top, ya_top, width, _mark(array, "sheet_width"))
    )
    place(page, labels)
    # Vertical dimensions left of the outline: contact 1's row from the outline's -y edge, the
    # next row, the whole length.
    x_dim = xa - 7.0
    vdim(page, x_dim, ya_top, c1y, xa, c1x - hole, -y0, _mark(array, "offset_y"), right=False)
    others = sorted(
        {c[1] for n, c in enumerate(array.coords_mm, start=1) if not array.faces_back(n)} - {0.0},
        key=abs,
    )
    if others:
        yn = others[0]
        py0, py1 = sorted((c1y, at(0.0, yn)[1]))
        xs = [c[0] for c in array.coords_mm if c[1] == yn]
        from_x = at(min(xs, key=abs), yn)[0] - hole
        row_pitch = _mark(array, "row_pitch")
        vdim(page, x_dim - 9.0, py0, py1, c1x - hole, from_x, abs(yn), row_pitch, right=False)
    vdim(page, x_dim - 18.0, ya_top, yb, xa, xa, length, _mark(array, "sheet_length"), right=False)
    _corner_radii(page, array, at)
    _triad(page, array, at)
    page.group(None)

    y_next = page.max_y + 8.0
    y_next = _section(page, array, margin, y_next)
    y_next = _table(page, array, margin, y_next + 8.0)
    y_next = _legend(page, array, margin, y_next + 4.0)
    page.text(
        margin,
        y_next + 5.0,
        f"neurodevices {__version__}, devices/grids/{array.id}.toml",
        size=1.8,
        anchor="start",
        cls="meta",
    )
    return page.document(f"{array.name}: dimension drawing", f'data-array="{escape(array.id)}"')


def _corner_radii(page: Page, array: CorticalArray, at: ToPage) -> None:
    """A leader to each rounded corner with its radius; one leader, ``R1 ×4``, when every
    corner has the same radius."""
    outline = array.outline
    if outline.polygon is not None:
        return
    rounded = [(k, c) for k, c in enumerate(outline.corners()) if c[2] > _EPS]
    if not rounded:
        return
    same = len(rounded) == 4 and len({round(c[2], 9) for _, c in rounded}) == 1
    if same:
        rounded = rounded[3:]  # the (x0, y1) corner: bottom left on the page
    data, drawn = _mark(array, "corner_radius")
    for k, (cx, cy, r) in rounded:
        a = math.pi + k * math.pi / 2.0 + math.pi / 4.0  # the corner's middle, outwards
        px, py = at(cx + r * math.cos(a), cy + r * math.sin(a))
        dx, dy = math.cos(a), math.sin(a)  # y points down on the page, as in the frame
        ex, ey = px + 5.0 * dx, py + 5.0 * dy
        page.line(px, py, ex, ey)
        page.arrow(px, py, -dx, -dy)
        page.text(
            ex + (1.0 if dx >= 0 else -1.0),
            ey + (2.4 if dy > 0 else -0.6),
            shown(r, drawn, "R") + (" ×4" if same else ""),
            size=SMALL,
            anchor="start" if dx >= 0 else "end",
            cls="v",
            data=data,
        )


def _triad(page: Page, array: CorticalArray, at: ToPage) -> None:
    """The frame's axes at contact 1, outside the outline at its -x, -y corner."""
    x0, _, y0, _ = array.outline.bounds
    ox, oy = at(x0, y0)
    ox, oy = ox - 20.0, oy - 13.0
    page.line(ox, oy, ox + 7.0, oy, width=0.2)
    page.arrow(ox + 7.5, oy, 1.0, 0.0)
    page.line(ox, oy, ox, oy + 7.0, width=0.2)
    page.arrow(ox, oy + 7.5, 0.0, 1.0)
    page.text(ox + 8.4, oy + SMALL * 0.35, "+x", size=SMALL, anchor="start", cls="label")
    page.text(ox + 1.0, oy + 9.6, "+y", size=SMALL, anchor="start", cls="label")
    # +z points away from the viewer: a circle with a cross.
    page.circle(ox, oy, 1.0, "", "none", ' data-role="z"')
    d = 0.7
    page.line(ox - d, oy - d, ox + d, oy + d)
    page.line(ox - d, oy + d, ox + d, oy - d)
    page.text(ox - 1.6, oy + SMALL * 0.35, "+z", size=SMALL, anchor="end", cls="label")


def _section(page: Page, array: CorticalArray, x: float, y: float) -> float:
    """Section B-B through contact 1 along its row, seen from ``-y``: ``+x`` right, ``+z`` up,
    the brain side down. Returns the lowest page ``y`` it uses."""
    contact = array.contact
    t = array.sheet.thickness
    hole, disc = contact.exposed_diameter / 2.0, contact.disc_diameter / 2.0
    cover = contact.cover or 0.0
    x0, x1, _, _ = array.outline.bounds
    # The window: the outline's -x edge when it is near, else broken off; on the +x side halfway
    # to the next contact, or the outline's edge.
    reach = max(3.0 * disc, 1.5)
    row = sorted(c[0] for c in array.coords_mm if abs(c[1]) < _EPS and c[0] > _EPS)
    right_end = min(row[0] / 2.0, reach) if row else min(x1, reach)
    right_edge = not row and x1 <= reach
    left_edge = -x0 <= reach
    left_end = x0 if left_edge else -reach
    span = right_end - left_end
    ks = min(drawing_scale(span, _MAX_SECTION), drawing_scale(t, _MAX_SECTION_HEIGHT))
    base = y + 16.0 + t * ks  # the page y of z = 0
    lx = x + 14.0

    def at(px: float, pz: float) -> tuple[float, float]:
        return lx + (px - left_end) * ks, base - pz * ks

    page.group("section")
    page.text(
        x,
        y + 4.0,
        "Section B–B through contact 1, seen from -y: +x right, +z up, the brain side down, scale ",
        size=SMALL,
        anchor="start",
        cls="label",
        scale=ks,
    )
    # The sheet around the metal, then the metal: front contact 1, and a back contact behind it.
    a, b = at(left_end, 0.0), at(right_end, t)
    page.polygon([a, (b[0], a[1]), b, (a[0], b[1])], "ins", INSULATION)
    profiles = [False] + [True for n in _behind(array) if n]
    for back in profiles:
        rows = [(hole, 0.0, cover), (disc, cover, contact.depth)] if cover > 0 else []
        rows = rows or [(hole, 0.0, contact.depth)]
        pts: list[tuple[float, float]] = []
        for r, z0, z1 in rows:
            pts += [(-r, z0), (-r, z1)]
        for r, z0, z1 in reversed(rows):
            pts += [(r, z1), (r, z0)]
        if back:
            pts = [(px, t - pz) for px, pz in pts]
        page.polygon([at(px, pz) for px, pz in pts], "met", METAL)
    # Break lines where the window cuts the sheet.
    for edge, end in ((left_edge, left_end), (right_edge, right_end)):
        if not edge:
            bx = at(end, 0.0)[0]
            zig = [
                (bx, base + 1.5),
                (bx, base - t * ks * 0.35),
                (bx - 1.0, base - t * ks * 0.45),
                (bx + 1.0, base - t * ks * 0.55),
                (bx, base - t * ks * 0.65),
                (bx, base - t * ks - 1.5),
            ]
            page.items.append(
                f'<polyline class="k" fill="none" stroke="{INK}" stroke-width="{mm(THIN)}" '
                f'points="{" ".join(f"{mm(p)},{mm(q)}" for p, q in zig)}"/>'
            )
    centre = at(0.0, 0.0)[0]
    page.line(
        centre, base + 3.0, centre, base - t * ks - 3.0, extra=' stroke-dasharray="4 1 0.6 1"'
    )
    page.text(
        at(left_end, 0.0)[0],
        base + 4.2,
        "brain side (contact face, z = 0)",
        size=SMALL,
        anchor="start",
        cls="label",
    )
    # Diameters below (exposed) and above (disc), thicknesses at the right.
    labels = [
        hdim(
            page,
            at(-hole, 0.0)[0],
            at(hole, 0.0)[0],
            base + 10.0,
            base,
            base,
            2.0 * hole,
            _mark(array, "exposed_diameter"),
        )
    ]
    place(page, labels)
    ytop = base - t * ks
    if disc > hole + _EPS:
        dz = at(0.0, contact.depth)[1]
        place(
            page,
            [
                hdim(
                    page,
                    at(-disc, 0.0)[0],
                    at(disc, 0.0)[0],
                    ytop - 7.0,
                    dz,
                    dz,
                    2.0 * disc,
                    _mark(array, "disc_diameter"),
                )
            ],
        )
    right = at(right_end, 0.0)[0]
    metal = at(disc, 0.0)[0]
    # The sheet's thickness left of the window, the metal's right of it.
    leftmost = at(left_end, 0.0)[0]
    thickness = _mark(array, "sheet_thickness")
    vdim(page, leftmost - 9.0, ytop, base, leftmost, leftmost, t, thickness, right=False)
    z_disc = at(0.0, cover)[1]
    z_top = at(0.0, contact.depth)[1]
    metal_thickness = _mark(array, "contact_thickness")
    vdim(page, right + 9.0, z_top, z_disc, metal, metal, contact.thickness, metal_thickness)
    if cover > 0.0:  # left of the sheet's thickness, from the disc's left edge
        rim = at(-disc, 0.0)[0]
        vdim(
            page,
            leftmost - 22.0,
            z_disc,
            base,
            rim,
            leftmost,
            cover,
            _mark(array, "cover"),
            right=False,
        )
    page.group(None)
    return page.max_y


def _behind(array: CorticalArray) -> list[int]:
    """The back contacts at contact 1's place."""
    x, y, _ = array.coords_mm[0]
    return [
        n
        for n, c in enumerate(array.coords_mm, start=1)
        if array.faces_back(n) and abs(c[0] - x) < _EPS and abs(c[1] - y) < _EPS
    ]


_ORDER_TEXT = {
    "rows": "along each row, row after row",
    "rows-serpentine": "along row 1, back along row 2, ...",
    "columns": "down each column, column after column",
    "columns-serpentine": "down column 1, up column 2, ...",
}


def _table_rows(array: CorticalArray) -> list[tuple[str, str, str]]:
    """``(label, value, key)`` of each table row; a value depending on a drawn one ends in
    ``*``."""
    layout, contact, sheet = array.layout, array.contact, array.sheet

    def value(key: str, number: float, prefix: str = "", suffix: str = "") -> str:
        return shown(number, bool(drawn_keys_of(array, key)), prefix) + suffix

    back = len(layout.back)
    count = str(array.num_contacts)
    if back:
        count += f" ({array.num_contacts - back} front, {back} back)"
    rows = [("Contacts", count, "num_contacts")]
    places = f"{layout.rows} × {layout.cols}" + (" per face" if back else "")
    rows.append(("Rows × places per row", places, "layout"))
    if layout.order is not None:
        numbering = _ORDER_TEXT[layout.order]
        if layout.next_row is not None:
            numbering += f"; next row to {layout.next_row}"
            if "layout.next_row" in array.drawn:
                numbering += "*"
        rows.append(("Numbering", numbering, "numbering"))
    else:
        rows.append(
            (
                "Numbering",
                "as listed (positions)" + ("*" if "layout.positions" in array.drawn else ""),
                "numbering",
            )
        )
    # The file's own pitches: layout.pitch is never drawn, layout.row_pitch only when the file
    # says so (drawn positions do not make a stated pitch drawn).
    rows.append(("Pitch along a row", shown(layout.pitch, False), "pitch"))
    if layout.row_pitch is not None:
        drawn = "layout.row_pitch" in array.drawn
        rows.append(("Pitch between rows", shown(layout.row_pitch, drawn), "row_pitch"))
    rows.append(
        (
            "Exposed diameter",
            value("exposed_diameter", contact.exposed_diameter, "Ø"),
            "exposed_diameter",
        )
    )
    if contact.diameter is not None:
        rows.append(
            ("Disc diameter", value("disc_diameter", contact.diameter, "Ø"), "disc_diameter")
        )
    area = "stated" if contact.exposed_area is not None else "from the diameter"
    rows.append(
        (
            f"Exposed area ({area})",
            value("exposed_area", contact.exposed_area_mm2, suffix=" mm²"),
            "exposed_area",
        )
    )
    rows.append(
        ("Contact thickness", value("contact_thickness", contact.thickness), "contact_thickness")
    )
    if contact.cover is not None:
        rows.append(("Cover over the disc's rim", value("cover", contact.cover), "cover"))
    rows.append(("Contact material", contact.material, "contact_material"))
    thickness = value("sheet_thickness", sheet.thickness)
    bound = array.bounds.get("sheet.thickness")
    if bound is not None:
        low, high = bound
        stated = [
            f"at least {format_number(low)}" if low is not None else "",
            f"at most {format_number(high)}" if high is not None else "",
        ]
        thickness += f" (stated: {', '.join(s for s in stated if s)})"
    rows.append(("Sheet thickness", thickness, "sheet_thickness"))
    if sheet.material is not None:
        rows.append(("Sheet material", sheet.material, "sheet_material"))
    x0, x1, y0, y1 = array.outline.bounds
    size = value("sheet_width", x1 - x0) + " × " + value("sheet_length", y1 - y0)
    rows.append(("Outline, x × y", size, "sheet_size"))
    rows.append(
        ("Outline area", value("sheet_area", array.outline.area_mm2, suffix=" mm²"), "sheet_area")
    )
    return rows


def _table(page: Page, array: CorticalArray, x: float, y: float) -> float:
    """The main values, two columns of label and value; returns the lowest page ``y``."""
    rows = _table_rows(array)
    half = math.ceil(len(rows) / 2)
    width = max(66.0, max(text_width(lb, SMALL) + text_width(v, SMALL) + 4.0 for lb, v, _ in rows))
    for n, (label, value, key) in enumerate(rows):
        col, row = divmod(n, half)
        tx, ty = x + col * (width + 8.0), y + row * 4.2
        drawn = "*" in value
        extra = ' data-drawn="1" font-style="italic"' if drawn else ""
        page.text(tx, ty, label, size=SMALL, anchor="start", cls="label")
        page.text(
            tx + width,
            ty,
            value,
            size=SMALL,
            anchor="end",
            cls="v",
            data=f' data-key="{key}" data-table="1"{extra}',
        )
        page.line(tx, ty + 1.0, tx + width, ty + 1.0, width=0.08)
    return y + (half - 1) * 4.2 + 1.0


def _legend(page: Page, array: CorticalArray, x: float, y: float) -> float:
    """What a dashed dimension and ``*`` mean, and each drawn value's convention."""
    page.group("legend")
    lines = [
        ("Solid dimension line, upright value: stated by the manufacturer.", ""),
        ("Dashed dimension line, italic value with *: drawn, not stated by the manufacturer.", ""),
    ]
    if not array.drawn:
        lines = lines[:1]
    sample_y = y + 1.5
    for n, (text, _) in enumerate(lines):
        yy = sample_y + n * 4.0
        dash = DASH if n == 1 else ""
        page.line(x, yy - 0.7, x + 10.0, yy - 0.7, extra=dash)
        page.text(x + 12.0, yy, text, size=SMALL, anchor="start", cls="label")
    yy = sample_y + len(lines) * 4.0
    for key, convention in array.drawn.items():
        wrapped = wrap(f"{key}: {convention}", 170.0, SMALL)
        for i, line in enumerate(wrapped):
            page.text(
                x + (12.0 if i else 0.0) + (0.0 if i else 0.0),
                yy,
                ("* " if i == 0 else "  ") + line,
                size=SMALL,
                anchor="start",
                cls="label",
                data=f' data-convention="{escape(key)}"' if i == 0 else "",
            )
            yy += 3.6
    page.group(None)
    return yy
