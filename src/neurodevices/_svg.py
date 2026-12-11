"""The drawing kit every family's SVG drawing uses: a page in mm, its styles, dimensions and
their values. Standard library only.

Lines and text use a dark ink as presentation attributes, so a file prints and opens the same in
every SVG program; a ``prefers-color-scheme: dark`` rule (:data:`STYLE`) switches them to a
light ink where CSS applies.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape

#: The scales a view may take, largest first (drawing mm per device mm).
DRAWING_SCALES: tuple[float, ...] = (200.0, 100.0, 50.0, 20.0, 10.0, 5.0, 2.0, 1.0)

INK = "#1b1b1b"
INSULATION = "#e9ebee"
METAL = "#b9bec4"
STYLE = (
    "@media (prefers-color-scheme: dark){"
    ".k{stroke:#e6e6e6}.f{fill:#e6e6e6}.ins{fill:#2b2f36}.met{fill:#656c75}"
    ".mrk{fill:#a8823f}}"
)
#: A dimension line of a drawn value (not stated by the manufacturer).
DASH = ' stroke-dasharray="1.2 0.8"'

FONT = 2.5
SMALL = 2.1
ARROW = 1.6
THIN = 0.13
OUTLINE = 0.25
_EPS = 1e-9


def format_number(value: float) -> str:
    """``value`` with at most 4 decimals and no trailing zeros: ``1.5``, ``0.1125``, ``12``."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def mm(value: float) -> str:
    """A page coordinate in mm."""
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def text_width(text: str, size: float) -> float:
    narrow = sum(ch in ".,:;°1()il -" for ch in text)
    return size * (0.53 * (len(text) - narrow) + 0.3 * narrow)


def wrap(text: str, limit: float, size: float) -> list[str]:
    """``text`` broken into lines at most ``limit`` mm wide."""
    lines: list[str] = []
    for word in text.split():
        if lines and text_width(lines[-1] + " " + word, size) <= limit:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines


def drawing_scale(length: float, limit: float) -> float:
    """The largest of :data:`DRAWING_SCALES` that draws ``length`` mm at most ``limit`` long."""
    for scale in DRAWING_SCALES:
        if length * scale <= limit + _EPS:
            return scale
    return DRAWING_SCALES[-1]


def _scale_text(scale: float) -> str:
    return f"{format_number(scale)}:1" if scale >= 1.0 else f"1:{format_number(1.0 / scale)}"


class Page:
    """Collects SVG elements in page mm and tracks the occupied box."""

    def __init__(self) -> None:
        self.items: list[str] = []
        self.min_x = self.min_y = math.inf
        self.max_x = self.max_y = -math.inf

    def group(self, view: str | None) -> None:
        """Open a group of the elements of ``view``; ``None`` closes it."""
        self.items.append("</g>" if view is None else f'<g data-view="{view}">')

    def grow(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.min_x, self.max_x = min(self.min_x, x0, x1), max(self.max_x, x0, x1)
        self.min_y, self.max_y = min(self.min_y, y0, y1), max(self.max_y, y0, y1)

    def line(
        self, x0: float, y0: float, x1: float, y1: float, width: float = THIN, extra: str = ""
    ) -> None:
        self.grow(x0, y0, x1, y1)
        self.items.append(
            f'<line class="k" x1="{mm(x0)}" y1="{mm(y0)}" x2="{mm(x1)}" y2="{mm(y1)}" '
            f'stroke="{INK}" stroke-width="{mm(width)}"{extra}/>'
        )

    def shape(
        self,
        d: str,
        fill_class: str,
        fill: str,
        *,
        dashed: bool = False,
        opacity: float = 1.0,
        data: str = "",
    ) -> None:
        dash = ' stroke-dasharray="0.8 0.5"' if dashed else ""
        alpha = f' fill-opacity="{mm(opacity)}"' if opacity < 1.0 else ""
        self.items.append(
            f'<path class="{fill_class} k" d="{d}" fill="{fill}"{alpha} stroke="{INK}" '
            f'stroke-width="{mm(OUTLINE)}" stroke-linejoin="round"{dash}{data}/>'
        )

    def polygon(
        self,
        points: Sequence[tuple[float, float]],
        fill_class: str,
        fill: str,
        *,
        dashed: bool = False,
        opacity: float = 1.0,
        data: str = "",
    ) -> None:
        for x, y in points:
            self.grow(x, y, x, y)
        d = "M" + "L".join(f"{mm(x)} {mm(y)}" for x, y in points) + "Z"
        self.shape(d, fill_class, fill, dashed=dashed, opacity=opacity, data=data)

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        fill_class: str,
        fill: str,
        extra: str,
        width: float = THIN,
    ) -> None:
        self.grow(cx - r, cy - r, cx + r, cy + r)
        self.items.append(
            f'<circle class="{fill_class} k" cx="{mm(cx)}" cy="{mm(cy)}" r="{mm(r)}" '
            f'fill="{fill}" stroke="{INK}" stroke-width="{mm(width)}"{extra}/>'
        )

    def arrow(self, x: float, y: float, dx: float, dy: float) -> None:
        """A filled arrowhead with its point at ``(x, y)``, pointing along ``(dx, dy)``."""
        n = math.hypot(dx, dy)
        ux, uy = dx / n, dy / n
        bx, by = x - ux * ARROW, y - uy * ARROW
        w = ARROW * 0.3
        self.items.append(
            f'<path class="f" d="M{mm(x)} {mm(y)}L{mm(bx - uy * w)} {mm(by + ux * w)}'
            f'L{mm(bx + uy * w)} {mm(by - ux * w)}Z" fill="{INK}"/>'
        )

    def arrows(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """Arrowheads at both ends of the line ``(x0, y0)``-``(x1, y1)``: inside when it is long
        enough, else outside with a short tail."""
        length = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        if length >= 2 * ARROW + 0.4:
            self.arrow(x0, y0, -ux, -uy)
            self.arrow(x1, y1, ux, uy)
            return
        self.line(x0 - 2.6 * ux, y0 - 2.6 * uy, x0, y0)
        self.line(x1, y1, x1 + 2.6 * ux, y1 + 2.6 * uy)
        self.arrow(x0, y0, ux, uy)
        self.arrow(x1, y1, -ux, -uy)

    def text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        size: float = FONT,
        anchor: str = "middle",
        cls: str = "",
        data: str = "",
        weight: str = "",
        scale: float | None = None,
    ) -> None:
        """A line of text; with ``scale``, followed by the scale (``10:1``) in a ``tspan`` of
        class ``scale``."""
        body = escape(text)
        if scale is not None:
            shown = _scale_text(scale)
            body += f'<tspan class="scale" data-scale="{scale}">{shown}</tspan>'
            text += shown
        width = text_width(text, size)
        left = {"start": x, "middle": x - width / 2.0, "end": x - width}[anchor]
        self.grow(left, y - size * 0.8, left + width, y + size * 0.25)
        bold = f' font-weight="{weight}"' if weight else ""
        klass = f"f {cls}".strip()
        self.items.append(
            f'<text class="{klass}" x="{mm(x)}" y="{mm(y)}" font-size="{mm(size)}" '
            f'text-anchor="{anchor}" fill="{INK}"{bold}{data}>{body}</text>'
        )

    def document(self, title: str, device: str, *, frame: bool = False) -> str:
        """The page as an SVG file, 6 mm of margin around what is drawn. ``device`` is the
        root's ``data-*`` attribute naming the device; ``frame`` adds an unfilled rectangle
        over the whole page."""
        pad = 6.0
        x0, y0 = min(0.0, self.min_x - pad), min(0.0, self.min_y - pad)
        w, h = self.max_x + pad - x0, self.max_y + pad - y0
        rect = f'<rect x="{mm(x0)}" y="{mm(y0)}" width="{mm(w)}" height="{mm(h)}" fill="none"/>\n'
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{mm(w)}mm" height="{mm(h)}mm" '
            f'viewBox="{mm(x0)} {mm(y0)} {mm(w)} {mm(h)}" font-family="sans-serif" '
            f"{device}>\n"
            f"<title>{escape(title)}</title>\n"
            + (rect if frame else "")
            + f"<style>{STYLE}</style>\n"
            + "\n".join(self.items)
            + "\n</svg>\n"
        )


@dataclass(frozen=True)
class Label:
    """A dimension's value, placed once every dimension of the view is drawn."""

    x0: float
    x1: float
    y: float
    value: str
    data: str
    #: Put the value left of the dimension first when it does not fit between the arrows.
    first: bool


def place(page: Page, labels: Sequence[Label]) -> None:
    """Each dimension's value: centred above its line where it fits between the arrows, else
    beside the dimension, else raised above it. Values that fit are placed first, so the
    others keep clear of them."""
    taken: dict[float, list[tuple[float, float]]] = {}

    def free(y: float, a: float, b: float) -> bool:
        return all(b < u - 0.8 or a > v + 0.8 for u, v in taken.get(round(y, 3), []))

    def put(label: Label, x: float, y: float, anchor: str) -> None:
        width = text_width(label.value, FONT)
        left = {"start": x, "middle": x - width / 2.0, "end": x - width}[anchor]
        taken.setdefault(round(y, 3), []).append((left, left + width))
        page.text(x, y, label.value, anchor=anchor, cls="v", data=label.data)

    fits = [lb for lb in labels if lb.x1 - lb.x0 >= text_width(lb.value, FONT) + 0.8]
    for label in fits:
        put(label, (label.x0 + label.x1) / 2.0, label.y - 0.7, "middle")
    for label in labels:
        if label in fits:
            continue
        width = text_width(label.value, FONT)
        y = label.y - 0.7
        sides = [
            (label.x0 - 3.0, "end", label.x0 - 3.0 - width, label.x0 - 3.0),
            (label.x1 + 3.0, "start", label.x1 + 3.0, label.x1 + 3.0 + width),
        ]
        others = [o for o in labels if o is not label and abs(o.y - label.y) < _EPS]
        for x, anchor, a, b in sides if label.first else sides[::-1]:
            if free(y, a, b) and all(b < o.x0 or a > o.x1 for o in others):
                put(label, x, y, anchor)
                break
        else:
            put(label, (label.x0 + label.x1) / 2.0, y - FONT - 0.3, "middle")


# --- dimensions of a value that may be drawn ---------------------------------------------------

#: A dimension's ``data-*`` attributes and whether its value is drawn (:func:`mark`).
Mark = tuple[str, bool]


def mark(key: str, drawn: bool) -> Mark:
    """The attributes of the dimension ``key``: a drawn value's are marked and set in italics."""
    extra = ' data-drawn="1" font-style="italic"' if drawn else ""
    return f' data-key="{escape(key)}"{extra}', drawn


def shown(value: float, drawn: bool, prefix: str = "") -> str:
    """``value`` as printed, ``*`` after a drawn one."""
    return prefix + format_number(value) + ("*" if drawn else "")


def hdim(
    page: Page,
    x0: float,
    x1: float,
    y: float,
    from0: float,
    from1: float,
    value: float,
    marked: Mark,
    *,
    prefix: str = "",
    first: bool = False,
) -> Label:
    """A horizontal dimension from ``x0`` to ``x1`` on the line ``y``, its extension lines
    starting near ``from0`` and ``from1``, dashed when drawn; returns its value to
    :func:`place`."""
    data, drawn = marked
    for x, start in ((x0, from0), (x1, from1)):
        direction = 1.0 if y > start else -1.0
        page.line(x, start + 0.6 * direction, x, y + 1.2 * direction)
    page.line(x0, y, x1, y, extra=f' data-role="dim-line"{data}{DASH if drawn else ""}')
    page.arrows(x0, y, x1, y)
    return Label(x0, x1, y, shown(value, drawn, prefix), data, first)


def vdim(
    page: Page,
    x: float,
    y0: float,
    y1: float,
    from0: float,
    from1: float,
    value: float,
    marked: Mark,
    *,
    right: bool = True,
) -> None:
    """A vertical dimension from ``y0`` (top) to ``y1`` at ``x``, its extension lines from
    ``from0`` and ``from1``, dashed when drawn, its value beside it (right of it with
    ``right``)."""
    data, drawn = marked
    for yy, start in ((y0, from0), (y1, from1)):
        direction = 1.0 if x > start else -1.0
        page.line(start + 0.6 * direction, yy, x + 1.2 * direction, yy)
    page.line(x, y0, x, y1, extra=f' data-role="dim-line"{data}{DASH if drawn else ""}')
    page.arrows(x, y0, x, y1)
    side = 1.0 if right else -1.0
    gap = 1.0 if y1 - y0 >= FONT + 0.6 else 2.2  # clear of the extension lines
    page.text(
        x + gap * side,
        (y0 + y1) / 2.0 + FONT * 0.35,
        shown(value, drawn),
        anchor="start" if right else "end",
        cls="v",
        data=data,
    )
