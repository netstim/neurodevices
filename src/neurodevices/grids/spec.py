"""Cortical array specifications: the dataclasses and the validating loader for
``devices/grids/<id>.toml``.

``devices/grids/SCHEMA.md`` is the field reference. Everything here is standard library only.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, cast

from neurodevices._loader import Reader, SpecError, check_header, device_files, read_toml
from neurodevices._names import index_by_key, name_keys, normalize_name, vendor_renames
from neurodevices._sources import source_kind

__all__ = [
    "DRAWABLE",
    "EDGES",
    "KNOWN_KEYS",
    "ORDERS",
    "SCHEMA_VERSION",
    "ArraySpecError",
    "Contact",
    "CorticalArray",
    "Edge",
    "Layout",
    "Order",
    "Outline",
    "Sheet",
    "Tail",
    "all_arrays",
    "array_from_toml",
    "arrays_dir",
    "find_array",
    "get_array",
    "grid_cells",
    "load_arrays",
    "lookup_keys",
]

#: The schema version every array file states (``schema_version``).
SCHEMA_VERSION = 1

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
#: How contact numbers run over a regular layout (``SCHEMA.md``, "Numbering").
Order = Literal["rows", "rows-serpentine", "columns", "columns-serpentine"]
ORDERS: tuple[Order, ...] = ("rows", "rows-serpentine", "columns", "columns-serpentine")
#: Where a tail leaves the sheet: a side, as the direction of the array frame it faces, or
#: ``+z``, square out of the sheet's back.
Edge = Literal["-x", "+x", "-y", "+y", "+z"]
EDGES: tuple[Edge, ...] = ("-x", "+x", "-y", "+y", "+z")

#: The values a file may give as drawn, not stated (``{ drawn = ..., convention = "..." }``):
#: what a drawing needs and a manufacturer may leave out. The pitch along a row, the contact
#: material and every count are never drawn.
DRAWABLE = frozenset(
    {
        "layout.row_pitch",
        "layout.next_row",
        "layout.positions",
        "contact.exposed_diameter",
        "contact.thickness",
        "contact.cover",
        "sheet.thickness",
        "sheet.margin",
        "sheet.size",
        "sheet.centre",
        "sheet.corner_radius",
        "sheet.outline",
        "tails.edge",
        "tails.at",
    }
)


class ArraySpecError(SpecError):
    """An array file that does not follow the schema."""


@dataclass(frozen=True)
class Layout:
    """Where the contacts are, in the array frame (``SCHEMA.md``, "Frame and units")."""

    #: Rows of contacts; a row runs along ``x``.
    rows: int
    #: Places per row.
    cols: int
    #: Centre-to-centre distance along a row (``x``).
    pitch: float
    #: Centre-to-centre distance between rows (``y``); ``None`` on a strip, and with ``positions``
    #: when the file gives none.
    row_pitch: float | None
    #: How the numbers run over a regular layout; ``None`` when ``positions`` lists the contacts.
    order: Order | None
    #: The side of contact 1's row the next row lies on, in the right-handed array frame;
    #: ``None`` on a strip and with ``positions``.
    next_row: Literal["+y", "-y"] | None
    #: Explicit ``(x, y)`` contact centres, contact 1 first; ``None`` for a regular layout.
    positions: tuple[Vec2, ...] | None = None
    #: The contacts on the sheet's back (``z = sheet.thickness``, facing ``+z``) of a two-sided
    #: array; empty: every contact faces ``-z``.
    back: tuple[int, ...] = ()


@dataclass(frozen=True)
class Contact:
    """One contact; every contact of an array is the same."""

    #: Diameter of the metal the opening in the sheet leaves exposed.
    exposed_diameter: float
    material: str
    #: Thickness of the metal disc.
    thickness: float
    #: Diameter of the metal disc; ``None``: not stated, drawn as ``exposed_diameter``.
    diameter: float | None = None
    #: Thickness of the sheet over the disc's rim (the depth of the opening); set exactly when
    #: the disc is wider than its opening.
    cover: float | None = None
    #: The exposed area as the manufacturer states it, mm^2; ``None``: not stated.
    exposed_area: float | None = None

    @property
    def disc_diameter(self) -> float:
        """The metal disc's diameter as drawn: ``diameter``, else ``exposed_diameter``."""
        return self.exposed_diameter if self.diameter is None else self.diameter

    @property
    def exposed_area_mm2(self) -> float:
        """The exposed metal area: ``exposed_area`` when stated, else
        ``pi * exposed_diameter**2 / 4``, mm^2."""
        if self.exposed_area is not None:
            return self.exposed_area
        return math.pi * self.exposed_diameter**2 / 4.0

    @property
    def depth(self) -> float:
        """How far the metal reaches into the sheet from its contact face: ``cover`` (the
        filled opening) plus ``thickness``."""
        return (self.cover or 0.0) + self.thickness


@dataclass(frozen=True)
class Outline:
    """The sheet's outline in the array frame: a rectangle with rounded corners
    (``polygon is None``) or a convex polygon, counterclockwise seen from ``+z``."""

    #: ``(x0, x1, y0, y1)``: the rectangle, or the polygon's bounding box.
    bounds: tuple[float, float, float, float]
    #: The rectangle's corner radii, counterclockwise from the ``(x0, y0)`` corner; zeros for a
    #: polygon.
    corner_radii: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    polygon: tuple[Vec2, ...] | None = None

    def corners(self) -> tuple[tuple[float, float, float], ...]:
        """The rectangle's corners as ``(cx, cy, radius)``: each rounded corner's centre,
        counterclockwise from ``(x0, y0)``."""
        x0, x1, y0, y1 = self.bounds
        r = self.corner_radii
        return (
            (x0 + r[0], y0 + r[0], r[0]),
            (x1 - r[1], y0 + r[1], r[1]),
            (x1 - r[2], y1 - r[2], r[2]),
            (x0 + r[3], y1 - r[3], r[3]),
        )

    @property
    def area_mm2(self) -> float:
        """The outline's exact area (a rounded corner as a quarter circle)."""
        if self.polygon is not None:
            return _shoelace(self.polygon)
        x0, x1, y0, y1 = self.bounds
        return (x1 - x0) * (y1 - y0) - (1.0 - math.pi / 4.0) * sum(r * r for r in self.corner_radii)

    def clearance(self, x: float, y: float) -> float:
        """The distance from ``(x, y)`` inside the outline to its edge (negative outside)."""
        if self.polygon is not None:
            pts = self.polygon
            return min(
                _edge_distance(a, b, (x, y)) for a, b in zip(pts, pts[1:] + pts[:1], strict=True)
            )
        x0, x1, y0, y1 = self.bounds
        for k, (cx, cy, r) in enumerate(self.corners()):
            sx = -1.0 if k in (0, 3) else 1.0
            sy = -1.0 if k in (0, 1) else 1.0
            if r > 0.0 and (x - cx) * sx > 0.0 and (y - cy) * sy > 0.0:  # beside a rounded corner
                return r - math.hypot(x - cx, y - cy)
        return min(x - x0, x1 - x, y - y0, y1 - y)


def _shoelace(points: tuple[Vec2, ...]) -> float:
    return 0.5 * sum(
        a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1], strict=True)
    )


def _edge_distance(a: Vec2, b: Vec2, p: Vec2) -> float:
    """The signed distance of ``p`` from the line ``a -> b``, positive on its left."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    return (dx * (p[1] - a[1]) - dy * (p[0] - a[0])) / math.hypot(dx, dy)


@dataclass(frozen=True)
class Sheet:
    """The insulating sheet the contacts sit in, as the file gives it; its outline resolved is
    :attr:`CorticalArray.outline`."""

    thickness: float
    #: ``None``: not stated.
    material: str | None = None
    #: ``(-x, +x, -y, +y)``: from the contact centres' bounding box out to the sheet's edge.
    margin: tuple[float, float, float, float] | None = None
    #: ``(width along x, length along y)`` of the rectangle, and its centre.
    size: Vec2 | None = None
    centre: Vec2 | None = None
    #: Counterclockwise from the ``(-x, -y)`` corner.
    corner_radius: tuple[float, float, float, float] | None = None
    #: An explicit convex outline, counterclockwise seen from ``+z``.
    outline: tuple[Vec2, ...] | None = None


@dataclass(frozen=True)
class Tail:
    """A cable leaving the sheet. Not drawn by :mod:`neurodevices.grids.mesh`."""

    #: Where it leaves the sheet.
    edge: Edge
    #: The point, in the array frame, where it leaves; ``None``: not given.
    at: Vec2 | None = None
    #: The contacts it carries; ``None``: not stated.
    contacts: tuple[int, ...] | None = None
    diameter: float | None = None
    length: float | None = None


@dataclass(frozen=True)
class CorticalArray:
    """One cortical array (strip or grid) model. All lengths are millimetres."""

    #: The file stem of ``devices/grids/<id>.toml``.
    id: str
    name: str
    vendor: str
    kind: Literal["strip", "grid"]
    layout: Layout
    contact: Contact
    sheet: Sheet
    outline: Outline
    #: Contact centres, contact 1 first: ``(x, y, 0)`` on the front, ``(x, y,
    #: sheet.thickness)`` on the back of a two-sided array (each in its contact face's plane).
    coords_mm: tuple[Vec3, ...]
    #: The manufacturer's model or catalogue numbers.
    models: tuple[str, ...] = ()
    note: str | None = None
    tails: tuple[Tail, ...] = ()
    #: Where each stated value comes from: dotted key (or table name) -> source items.
    sources: Mapping[str, tuple[str, ...]] = field(default_factory=lambda: MappingProxyType({}))
    #: The values the file gives as drawn, not stated: dotted key -> the convention used.
    drawn: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    #: Stated bounds of drawn values: dotted key -> ``(at_least, at_most)``, ``None`` where
    #: open.
    bounds: Mapping[str, tuple[float | None, float | None]] = field(
        default_factory=lambda: MappingProxyType({})
    )

    @property
    def num_contacts(self) -> int:
        return len(self.coords_mm)

    @property
    def exposed_area_mm2(self) -> float:
        """Each contact's exposed metal area, mm^2 (:attr:`Contact.exposed_area_mm2`)."""
        return self.contact.exposed_area_mm2

    def faces_back(self, number: int) -> bool:
        """Whether contact ``number`` sits on the sheet's back (faces ``+z``)."""
        return number in self.layout.back

    def sources_of(self, key: str) -> tuple[str, ...]:
        """The source items of a value (``"contact.exposed_diameter"``): its own entry in
        ``sources``, else its table's; empty for a drawn value without stated bounds, or one with
        no source."""
        if key in self.drawn and key not in self.bounds:
            return ()
        while True:
            if key in self.sources:
                return self.sources[key]
            if "." not in key:
                return ()
            key = key.rsplit(".", 1)[0]


def grid_cells(rows: int, cols: int, order: Order) -> tuple[tuple[int, int], ...]:
    """The ``(row, col)`` of each contact, contact 1 first, of a ``rows`` x ``cols`` layout
    numbered in ``order``; contact 1 is at ``(0, 0)``, ``col`` grows along ``+x``."""
    cells = []
    for n in range(rows * cols):
        if order.startswith("rows"):
            row, col = divmod(n, cols)
            if order == "rows-serpentine" and row % 2:
                col = cols - 1 - col
        else:
            col, row = divmod(n, rows)
            if order == "columns-serpentine" and col % 2:
                row = rows - 1 - row
        cells.append((row, col))
    return tuple(cells)


# --- the loader -------------------------------------------------------------------------------

_TABLES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # table: (required, optional)
    "layout": (
        frozenset({"rows", "cols", "pitch"}),
        frozenset({"row_pitch", "order", "next_row", "positions", "back"}),
    ),
    "contact": (
        frozenset({"exposed_diameter", "material", "thickness"}),
        frozenset({"diameter", "cover", "exposed_area"}),
    ),
    "sheet": (
        frozenset({"thickness"}),
        frozenset({"material", "margin", "size", "centre", "corner_radius", "outline"}),
    ),
    "tails": (frozenset({"edge"}), frozenset({"at", "contacts", "diameter", "length"})),
}
_REQUIRED = frozenset(
    {"schema_version", "family", "name", "vendor", "kind", "layout", "contact", "sheet", "sources"}
)
_OPTIONAL = frozenset({"models", "note", "tails"})
#: Every top-level key an array file may carry.
KNOWN_KEYS = _REQUIRED | _OPTIONAL
_DRAWN_KEYS = frozenset({"drawn", "convention", "at_least", "at_most"})


def _table_keys(table: str) -> frozenset[str]:
    """Every key the table ``table`` (``layout``, ``contact``, ``sheet``, ``tails``) may
    carry."""
    required, optional = _TABLES[table]
    return required | optional


class _Reader(Reader):
    """Typed access to one parsed array file; every error names the file and the key."""

    def __init__(self, array_id: str, data: Mapping[str, Any]) -> None:
        super().__init__(f"{array_id}.toml", ArraySpecError)
        self.data = data
        self.drawn: dict[str, str] = {}
        self.bounds: dict[str, tuple[float | None, float | None]] = {}
        self.stated: list[str] = []

    def value(self, key: str, raw: Any) -> Any:
        """A value as given: a stated one as it is, a drawn one's ``drawn`` value, recorded in
        :attr:`drawn` with its convention (and its stated bounds in :attr:`bounds`)."""
        if not (isinstance(raw, dict) and ("drawn" in raw or "convention" in raw)):
            self.stated.append(key)
            return raw
        if key not in DRAWABLE:
            raise self.fail(f"{key} cannot be drawn: it must be stated, with a source")
        if unknown := sorted(set(raw) - _DRAWN_KEYS):
            raise self.fail(f"{key}: a drawn value has no key(s) {unknown}")
        if "drawn" not in raw or "convention" not in raw:
            raise self.fail(f"{key}: a drawn value is {{ drawn = ..., convention = '...' }}")
        convention = raw["convention"]
        if not isinstance(convention, str) or not convention.strip():
            raise self.fail(f"{key}: convention must be a non-empty string")
        if self.drawn.setdefault(key, convention) != convention:
            raise self.fail(f"{key}: every tail draws it by the same convention")
        if "at_least" in raw or "at_most" in raw:
            value = self.number(key, raw["drawn"])
            low = self.number(f"{key} at_least", raw["at_least"]) if "at_least" in raw else None
            high = self.number(f"{key} at_most", raw["at_most"]) if "at_most" in raw else None
            if (low is not None and value < low) or (high is not None and value > high):
                raise self.fail(f"{key}: drawn {value} lies outside its stated bounds")
            self.bounds[key] = (low, high)
        return raw["drawn"]

    def numbers(self, key: str, raw: Any, count: int, check: Callable[[str, Any], float]) -> Any:
        if not isinstance(raw, list) or len(raw) != count:
            raise self.fail(f"{key} must be a list of {count} numbers, not {raw!r}")
        return tuple(check(key, v) for v in raw)

    def points(self, key: str, raw: Any) -> tuple[Vec2, ...]:
        if not isinstance(raw, list) or not raw:
            raise self.fail(f"{key} must be a non-empty list of [x, y], not {raw!r}")
        return tuple(cast(Vec2, self.numbers(key, row, 2, self.number)) for row in raw)

    def contact_numbers(self, key: str, raw: Any, top: int) -> tuple[int, ...]:
        if not isinstance(raw, list) or not raw:
            raise self.fail(f"{key} must be a non-empty list of contact numbers")
        numbers = tuple(self.integer(key, n, 1) for n in raw)
        if bad := [n for n in numbers if n > top]:
            raise self.fail(f"{key}: there is no contact {bad[0]}")
        if len(set(numbers)) != len(numbers):
            raise self.fail(f"{key} names a contact twice")
        return numbers


def array_from_toml(array_id: str, data: Mapping[str, Any]) -> CorticalArray:
    """Build and validate a :class:`CorticalArray` from one parsed array file.

    Raises :class:`ArraySpecError` naming the file and the key for anything ``SCHEMA.md`` does
    not allow.
    """
    r = _Reader(array_id, data)
    check_header(r, array_id, data, (_REQUIRED, _OPTIONAL), "grid", SCHEMA_VERSION)
    name = r.text("name", data["name"])
    vendor = r.text("vendor", data["vendor"])
    kind = r.choice("kind", data["kind"], ("strip", "grid"))
    models: tuple[str, ...] = ()
    if "models" in data:
        raw = data["models"]
        if not isinstance(raw, list) or not raw:
            raise r.fail("models must be a non-empty list of strings")
        models = tuple(r.text("models", m) for m in raw)
    note = r.text("note", data["note"]) if "note" in data else None

    layout, coords = _layout(r)
    if (kind == "strip") != (layout.rows == 1):
        raise r.fail(f"kind is 'strip' exactly when layout.rows is 1, not {kind!r}")
    contact = _contact(r)
    sheet = _sheet(r)
    outline = _outline(r, sheet, coords)
    tails = _tails(r, len(coords)) if "tails" in data else ()
    _check_fit(r, layout, contact, sheet, outline, coords)
    sources = _sources(r)
    return CorticalArray(
        id=array_id,
        name=name,
        vendor=vendor,
        kind=cast(Literal["strip", "grid"], kind),
        layout=layout,
        contact=contact,
        sheet=sheet,
        outline=outline,
        coords_mm=tuple(
            (x, y, sheet.thickness if n in layout.back else 0.0)
            for n, (x, y) in enumerate(coords, start=1)
        ),
        models=models,
        note=note,
        tails=tails,
        sources=MappingProxyType(sources),
        drawn=MappingProxyType(dict(sorted(r.drawn.items()))),
        bounds=MappingProxyType(dict(sorted(r.bounds.items()))),
    )


def _layout(r: _Reader) -> tuple[Layout, tuple[Vec2, ...]]:
    t = r.table("layout", r.data["layout"], _TABLES["layout"])

    def get(key: str) -> Any:
        return r.value(f"layout.{key}", t[key])

    rows = r.integer("layout.rows", get("rows"), 1)
    cols = r.integer("layout.cols", get("cols"), 1)
    pitch = r.positive("layout.pitch", get("pitch"))
    if rows > 1 and cols == 1:
        raise r.fail(
            f"layout: one column is a strip; write it as one row along x (rows = 1, cols = {rows})"
        )
    row_pitch = None
    if "row_pitch" in t:
        if rows == 1:
            raise r.fail("layout.row_pitch is set on a grid only, not on a strip (one row)")
        row_pitch = r.positive("layout.row_pitch", get("row_pitch"))
    if "positions" in t:
        for key in ("order", "next_row"):
            if key in t:
                raise r.fail(f"layout.{key} is set on a regular layout only, not with positions")
        coords = r.points("layout.positions", get("positions"))
        if coords[0] != (0.0, 0.0):
            raise r.fail("layout.positions: contact 1 is at the origin, [0.0, 0.0]")
        back: tuple[int, ...] = ()
        if "back" in t:
            back = r.contact_numbers("layout.back", get("back"), len(coords))
            if 1 in back:
                raise r.fail("layout.back: contact 1 is on the front (it fixes the frame)")
        layout = Layout(rows, cols, pitch, row_pitch, None, None, coords, back)
    else:
        if "back" in t:
            raise r.fail("layout.back needs layout.positions: give every contact's centre")
        if "order" not in t:
            raise r.fail("layout.order is required unless layout.positions lists the contacts")
        order = cast(Order, r.choice("layout.order", get("order"), ORDERS))
        next_row: Literal["+y", "-y"] | None = None
        if rows > 1:
            for key in ("row_pitch", "next_row"):
                if key not in t:
                    raise r.fail(f"layout.{key} is required on a grid (more than one row)")
            next_row = cast(
                Literal["+y", "-y"], r.choice("layout.next_row", get("next_row"), ("+y", "-y"))
            )
        elif "next_row" in t:
            raise r.fail("layout.next_row is set on a grid only, not on a strip")
        sign = -1 if next_row == "-y" else 1
        coords = tuple(
            (col * pitch, sign * row * (row_pitch or 0.0))
            for row, col in grid_cells(rows, cols, order)
        )
        layout = Layout(rows, cols, pitch, row_pitch, order, next_row)
    for side in (False, True):
        count = sum((n in layout.back) == side for n in range(1, len(coords) + 1))
        if count > rows * cols:
            raise r.fail(f"layout: {count} contacts on one face of {rows} x {cols} places")
    seen: dict[tuple[Vec2, bool], int] = {}
    for n, point in enumerate(coords, start=1):
        place = (point, n in layout.back)
        if place in seen:
            raise r.fail(f"contacts {seen[place]} and {n} are both at {list(point)} on one face")
        seen[place] = n
    return layout, coords


def _contact(r: _Reader) -> Contact:
    t = r.table("contact", r.data["contact"], _TABLES["contact"])

    def get(key: str) -> Any:
        return r.value(f"contact.{key}", t[key])

    exposed = r.positive("contact.exposed_diameter", get("exposed_diameter"))
    diameter = r.positive("contact.diameter", get("diameter")) if "diameter" in t else None
    if diameter is not None and diameter < exposed:
        raise r.fail(
            f"contact.diameter {diameter} is smaller than contact.exposed_diameter {exposed}"
        )
    wider = diameter is not None and diameter > exposed
    if wider != ("cover" in t):
        raise r.fail(
            "contact.cover (the sheet over the disc's rim) is set exactly when contact.diameter "
            "is larger than contact.exposed_diameter"
        )
    area = None
    if "exposed_area" in t:
        area = r.positive("contact.exposed_area", get("exposed_area"))
        circle = math.pi * exposed**2 / 4.0
        if abs(circle / area - 1.0) > 0.1:
            raise r.fail(
                f"contact.exposed_area {area} mm^2 and a disc of contact.exposed_diameter "
                f"{exposed} ({circle:.3g} mm^2) differ by more than 10%"
            )
    return Contact(
        exposed_diameter=exposed,
        material=r.text("contact.material", get("material")),
        thickness=r.positive("contact.thickness", get("thickness")),
        diameter=diameter,
        cover=r.positive("contact.cover", get("cover")) if wider else None,
        exposed_area=area,
    )


def _sheet(r: _Reader) -> Sheet:
    t = r.table("sheet", r.data["sheet"], _TABLES["sheet"])
    forms = [key for key in ("margin", "size", "outline") if key in t]
    if len(forms) != 1:
        raise r.fail(f"sheet: give exactly one of margin, size and outline, not {forms}")
    if ("centre" in t) != ("size" in t):
        raise r.fail("sheet.centre is set exactly when sheet.size is")
    if ("corner_radius" in t) == ("outline" in t):
        raise r.fail("sheet.corner_radius is required with margin or size, and absent with outline")

    def get(key: str) -> Any:
        return r.value(f"sheet.{key}", t[key])

    margin = size = centre = radii = None
    if "margin" in t:
        raw = get("margin")
        if isinstance(raw, list):
            margin = r.numbers("sheet.margin", raw, 4, r.positive)
        else:
            margin = (r.positive("sheet.margin", raw),) * 4
    if "size" in t:
        size = r.numbers("sheet.size", get("size"), 2, r.positive)
        centre = r.numbers("sheet.centre", get("centre"), 2, r.number)
    if "corner_radius" in t:
        raw = get("corner_radius")
        if isinstance(raw, list):
            radii = r.numbers("sheet.corner_radius", raw, 4, r.non_negative)
        else:
            radii = (r.non_negative("sheet.corner_radius", raw),) * 4
    outline = r.points("sheet.outline", get("outline")) if "outline" in t else None
    return Sheet(
        thickness=r.positive("sheet.thickness", get("thickness")),
        material=r.text("sheet.material", get("material")) if "material" in t else None,
        margin=margin,
        size=size,
        centre=centre,
        corner_radius=radii,
        outline=outline,
    )


def _outline(r: _Reader, sheet: Sheet, coords: tuple[Vec2, ...]) -> Outline:
    if sheet.outline is not None:
        pts = sheet.outline
        if len(pts) < 3 or len(set(pts)) != len(pts):
            raise r.fail("sheet.outline needs at least 3 distinct points")
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) <= 0.0:
                raise r.fail(
                    f"sheet.outline must be convex and counterclockwise seen from +z; it turns "
                    f"the wrong way at {list(b)}"
                )
        if _shoelace(pts) <= 0.0 or sum(_turning(pts)) > 2.0 * math.pi + 1e-9:
            raise r.fail("sheet.outline must be a simple convex polygon, counterclockwise")
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return Outline((min(xs), max(xs), min(ys), max(ys)), polygon=pts)
    assert sheet.corner_radius is not None
    if sheet.margin is not None:
        xs, ys = [p[0] for p in coords], [p[1] for p in coords]
        m = sheet.margin
        bounds = (min(xs) - m[0], max(xs) + m[1], min(ys) - m[2], max(ys) + m[3])
    else:
        assert sheet.size is not None and sheet.centre is not None
        (w, h), (cx, cy) = sheet.size, sheet.centre
        bounds = (cx - w / 2.0, cx + w / 2.0, cy - h / 2.0, cy + h / 2.0)
    radii = sheet.corner_radius
    width, height = bounds[1] - bounds[0], bounds[3] - bounds[2]
    for k in range(4):
        side = width if k % 2 == 0 else height  # the side from corner k to corner k + 1
        if radii[k] + radii[(k + 1) % 4] > side + 1e-12:
            raise r.fail(f"sheet.corner_radius {list(radii)}: two corners overlap on one side")
    return Outline(bounds, radii)


def _turning(pts: tuple[Vec2, ...]) -> list[float]:
    """The exterior angle at each corner of a polygon."""
    angles = []
    for i in range(len(pts)):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
        u = math.atan2(b[1] - a[1], b[0] - a[0])
        v = math.atan2(c[1] - b[1], c[0] - b[0])
        angles.append((v - u) % (2.0 * math.pi))
    return angles


def _tails(r: _Reader, num_contacts: int) -> tuple[Tail, ...]:
    raw = r.data["tails"]
    if not isinstance(raw, list) or not raw:
        raise r.fail("tails must be a non-empty list of tables")
    tails = []
    carried: dict[int, int] = {}
    for i, item in enumerate(raw, start=1):
        where = f"tails[{i}]"
        t = r.table(where, item, _TABLES["tails"])

        def get(key: str, t: Mapping[str, Any] = t) -> Any:
            return r.value(f"tails.{key}", t[key])

        edge = cast(Edge, r.choice(f"{where}.edge", get("edge"), EDGES))
        at = cast(Vec2, r.numbers(f"{where}.at", get("at"), 2, r.number)) if "at" in t else None
        contacts = None
        if "contacts" in t:
            contacts = r.contact_numbers(f"{where}.contacts", get("contacts"), num_contacts)
            for n in contacts:
                if n in carried:
                    raise r.fail(f"{where}.contacts: contact {n} is on tail {carried[n]} too")
                carried[n] = i
        tails.append(
            Tail(
                edge=edge,
                at=at,
                contacts=contacts,
                diameter=r.positive(f"{where}.diameter", get("diameter"))
                if "diameter" in t
                else None,
                length=r.positive(f"{where}.length", get("length")) if "length" in t else None,
            )
        )
    return tuple(tails)


def _check_fit(
    r: _Reader,
    layout: Layout,
    contact: Contact,
    sheet: Sheet,
    outline: Outline,
    coords: tuple[Vec2, ...],
) -> None:
    """The contacts fit: their discs apart on each face and inside the outline, their metal
    inside the sheet's thickness."""
    depth = contact.depth * (2.0 if layout.back else 1.0)
    if depth >= sheet.thickness:
        raise r.fail(
            f"the contacts' metal ({contact.depth} mm deep: contact.cover + contact.thickness"
            f"{', from both faces' if layout.back else ''}) must leave sheet.thickness "
            f"{sheet.thickness} between"
        )
    radius = contact.disc_diameter / 2.0
    for n, (x, y) in enumerate(coords, start=1):
        if outline.clearance(x, y) <= radius:
            raise r.fail(f"contact {n}'s disc at {[x, y]} reaches past the sheet's outline")
    for side in (False, True):
        face = [i for i in range(len(coords)) if (i + 1 in layout.back) == side]
        # Neighbours are near in x; sorting by x bounds the pairs compared.
        face.sort(key=lambda i: coords[i])
        for a, i in enumerate(face):
            for j in face[a + 1 :]:
                if coords[j][0] - coords[i][0] > 2.0 * radius:
                    break
                if math.dist(coords[i], coords[j]) <= 2.0 * radius:
                    pair = sorted((i + 1, j + 1))
                    raise r.fail(f"the discs of contacts {pair[0]} and {pair[1]} touch or overlap")


def _sources(r: _Reader) -> dict[str, tuple[str, ...]]:
    raw = r.data["sources"]
    if not isinstance(raw, dict) or not raw:
        raise r.fail("sources must be a non-empty table of key = [source, ...]")
    sourced = set(r.stated) | set(r.bounds)
    tables = {key.split(".", 1)[0] for key in sourced}
    sources: dict[str, tuple[str, ...]] = {}
    for key, items in raw.items():
        if key in r.drawn and key not in r.bounds:
            raise r.fail(f"sources.{key}: a drawn value has a convention, not a source")
        if key not in sourced and key not in tables:
            raise r.fail(f"sources names {key!r}, which is not a stated value of this file")
        if not isinstance(items, list) or not items:
            raise r.fail(f"sources.{key} must be a non-empty list of strings")
        for item in items:
            if not isinstance(item, str) or not item.strip():
                raise r.fail(f"sources.{key} must be a non-empty list of strings")
            try:
                source_kind(item)
            except ValueError as exc:
                raise r.fail(f"sources.{key}: {exc}") from exc
        sources[key] = tuple(items)
    for key in sorted(sourced):
        if key not in sources and key.split(".", 1)[0] not in sources:
            what = "a drawn value's bounds are" if key in r.bounds else f"{key} is"
            raise r.fail(f"{what} stated without a source: add {key}, or its table, to sources")
    return dict(sorted(sources.items()))


# --- the packaged arrays ----------------------------------------------------------------------


def arrays_dir() -> Traversable:
    """The packaged ``devices/grids`` folder (in the wheel or the source tree alike)."""
    return resources.files("neurodevices").joinpath("devices", "grids")


def load_arrays(directory: Traversable | Path) -> tuple[CorticalArray, ...]:
    """Load and validate every ``<id>.toml`` in ``directory``, sorted by id; other entries are
    passed over, and an empty folder gives ``()``.

    Raises :class:`ArraySpecError` for an invalid file, a file that is not an array file, or
    two arrays that share a lookup key (:func:`lookup_keys`).
    """
    found = [
        array_from_toml(path.name.removesuffix(".toml"), read_toml(path, ArraySpecError))
        for path in device_files(directory)
    ]
    _build_index(found)  # refuses an ambiguous name
    return tuple(found)


def lookup_keys(
    array: CorticalArray, renames: Iterable[tuple[str, str]] | None = None
) -> list[str]:
    """The keys :func:`find_array` finds ``array`` by: its normalized name, id and model
    numbers, and its name with each renamed vendor spelled the old way (``devices/vendors.toml``,
    as for leads). ``renames`` defaults to the packaged ones."""
    return name_keys([array.name, array.id, *array.models], renames)


def _build_index(items: Iterable[CorticalArray]) -> dict[str, CorticalArray]:
    pairs = vendor_renames()
    return index_by_key(items, lambda a: lookup_keys(a, pairs), ArraySpecError, "arrays")


@functools.cache
def all_arrays() -> tuple[CorticalArray, ...]:
    """Every packaged array, sorted by id. Loaded and validated once."""
    return load_arrays(arrays_dir())


@functools.cache
def _index() -> Mapping[str, CorticalArray]:
    return MappingProxyType(_build_index(all_arrays()))


def get_array(array_id: str, arrays: Iterable[CorticalArray] | None = None) -> CorticalArray:
    """The array with this exact id, among ``arrays`` (default: the packaged ones);
    :class:`KeyError` if there is none."""
    for array in all_arrays() if arrays is None else arrays:
        if array.id == array_id:
            return array
    raise KeyError(f"no array with id {array_id!r}")


def find_array(name: str, arrays: Iterable[CorticalArray] | None = None) -> CorticalArray | None:
    """The array a display name, an id or a model number names, among ``arrays`` (default: the
    packaged ones): the array whose :func:`lookup_keys` hold ``normalize_name(name)``; ``None``
    for none."""
    index = _index() if arrays is None else _build_index(arrays)
    return index.get(normalize_name(name))
