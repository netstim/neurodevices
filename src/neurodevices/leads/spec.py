"""Lead specifications: the dataclasses and the validating loader for ``devices/leads/<id>.toml``.

``devices/leads/SCHEMA.md`` is the field reference. Everything here is standard library only.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, cast

from neurodevices._loader import Reader, SpecError, check_header, device_files, read_toml
from neurodevices._names import (
    index_by_key,
    name_keys,
    normalize_name,
    parse_vendor_renames,
    rename_vendors,
    vendor_renames,
)
from neurodevices._sources import source_kind
from neurodevices.leads._layout import azimuth_deg, contact_spans, levels_of, shaft_top

__all__ = [
    "KNOWN_KEYS",
    "SCHEMA_VERSION",
    "Lead",
    "LeadSpecError",
    "MarkerPiece",
    "Taper",
    "TemplateGeometry",
    "azimuth_deg",
    "build_name_index",
    "find_lead",
    "get_lead",
    "lead_from_toml",
    "leads",
    "leads_dir",
    "load_leads",
    "lookup_keys",
    "name_index",
    "normalize_name",
    "parse_vendor_renames",
    "rename_vendors",
    "vendor_renames",
]

#: The schema version every lead file states (``schema_version``).
SCHEMA_VERSION = 1

Vec3 = tuple[float, float, float]
#: How a tapered marker piece's width changes between its ends (``SCHEMA.md``, "Marker").
Taper = Literal["linear", "plane"]


class LeadSpecError(SpecError):
    """A lead file or consumer table that does not follow the schema."""


@dataclass(frozen=True)
class TemplateGeometry:
    """A lead's contact centres and its four marker points, in mm, in the lead's own frame.

    The axis is ``x = y = 0``, the tip near ``z = 0``, ``z`` growing proximally, and ``+y`` faces
    the orientation marker. Stored in the device file, never derived from the design keys for a
    directional lead: segmented contacts are chiral and vendors wind them opposite ways.
    """

    #: One ``(x, y, z)`` contact centre per contact, contact 1 first.
    coords_mm: tuple[Vec3, ...]
    #: The four points a placement fits to a reconstruction's markers.
    head_position: Vec3
    tail_position: Vec3
    x_position: Vec3
    y_position: Vec3


@dataclass(frozen=True)
class MarkerPiece:
    """One piece of a directional lead's orientation marker, in the lead's own frame.

    The piece covers ``z0..z1`` along the axis and ``arc`` degrees of the circumference, centred
    on the azimuth of contact ``facing`` (read from ``coords_mm``). A full ring (``arc = 360``)
    faces no contact. A tapered piece has ``arc = (width at z0, width at z1)`` and one straight
    edge at ``edge`` degrees from the facing contact's azimuth; it lies on the facing contact's
    side of that edge. In between, the width changes linearly (``taper = "linear"``), or its free
    edge is a plane cut through the lead (``taper = "plane"``): ``1 - cos(width)`` changes
    linearly along the axis.
    """

    z0: float
    #: ``math.inf``: up to the end of the drawn shaft.
    z1: float
    #: The 1-based segmented contact the piece is centred on; ``None`` for a full ring.
    facing: int | None = None
    arc: float | tuple[float, float] = 360.0
    #: A stripe printed on the insulation rather than a metal band; it does not show on CT.
    stripe: bool = False
    #: A tapered piece's straight edge, in degrees from the facing contact's azimuth (positive
    #: counterclockwise seen from the proximal end); ``None`` for a piece of constant width.
    edge: float | None = None
    #: How a tapered piece's width changes between its ends; ``None`` for a piece of constant
    #: width.
    taper: Taper | None = None

    def arc_at(self, z: float) -> float:
        """The angular width in degrees at height ``z`` (clamped to the piece)."""
        if not isinstance(self.arc, tuple):
            return self.arc
        start, end = self.arc
        t = min(max((z - self.z0) / (self.z1 - self.z0), 0.0), 1.0)
        if self.taper == "plane":
            c0, c1 = (1.0 - math.cos(math.radians(a)) for a in (start, end))
            return math.degrees(math.acos(min(max(1.0 - (c0 + (c1 - c0) * t), -1.0), 1.0)))
        return start + (end - start) * t

    def z_at(self, width: float) -> float:
        """The height at which a tapered piece is ``width`` degrees wide (``width`` between its
        two end widths); the inverse of :meth:`arc_at`."""
        assert isinstance(self.arc, tuple)
        start, end = self.arc
        if self.taper == "plane":
            start, end, width = (1.0 - math.cos(math.radians(a)) for a in (start, end, width))
        return self.z0 + (self.z1 - self.z0) * (width - start) / (end - start)

    def span_at(self, facing_deg: float, z: float) -> tuple[float, float]:
        """The ``(start, end)`` azimuths in degrees, ``start <= end``, the piece covers at height
        ``z`` when its facing contact is at ``facing_deg``."""
        width = self.arc_at(z)
        if self.edge is None:
            return facing_deg - width / 2.0, facing_deg + width / 2.0
        edge = facing_deg + self.edge
        return (edge - width, edge) if self.edge > 0.0 else (edge, edge + width)


@dataclass(frozen=True)
class Lead:
    """One lead model. All lengths are millimetres."""

    #: The file stem of ``devices/leads/<id>.toml``.
    id: str
    #: The display name (``"Medtronic 3389"``).
    name: str
    #: The manufacturer, as the docs group models.
    vendor: str
    #: The finer group the model belongs to (``"Medtronic (non-directional)"``).
    group: str
    num_contacts: int
    #: The gap between adjacent contacts; a tuple has one gap per adjacent pair.
    contact_spacing: float | tuple[float, ...]
    contact_length: float
    lead_diameter: float
    #: Axial length of the tip: contact 1 if ``tip_is_contact``, else the inactive part below it.
    tip_length: float
    template: TemplateGeometry
    #: ``None``: same as ``lead_diameter``.
    contact_diameter: float | None = None
    #: ``None``: same as ``lead_diameter``. Applies whether or not the tip is a contact.
    tip_diameter: float | None = None
    #: Diameter of the insulation between contacts; ``None``: same as ``lead_diameter``.
    gap_diameter: float | None = None
    directional: bool = False
    tip_is_contact: bool = False
    #: Tip-to-orientation-marker distance; set exactly on directional leads.
    marker_position: float | None = None
    #: 1-based contacts grouped into levels; ``None``: one contact per level.
    levels: tuple[tuple[int, ...], ...] | None = None
    #: Where the geometry comes from (``SCHEMA.md``, "Sources"). Empty: none recorded.
    source: tuple[str, ...] = ()
    #: One short sentence for users: what the model leaves out or which variants it covers.
    note: str | None = None
    #: Angular width, in degrees, of each segmented contact; set exactly on directional leads.
    segment_arc: float | None = None
    #: The orientation marker's pieces, distal first; set exactly on directional leads.
    marker: tuple[MarkerPiece, ...] = ()
    #: Where the marker's shape comes from; set exactly when ``marker`` is.
    marker_source: str | None = None


_REQUIRED = frozenset(
    {
        "schema_version",
        "family",
        "name",
        "vendor",
        "group",
        "num_contacts",
        "contact_spacing",
        "contact_length",
        "lead_diameter",
        "tip_length",
        "directional",
        "tip_is_contact",
        "coords_mm",
        "head_position",
        "tail_position",
        "x_position",
        "y_position",
    }
)
_OPTIONAL = frozenset(
    {
        "source",
        "note",
        "contact_diameter",
        "tip_diameter",
        "gap_diameter",
        "marker_position",
        "levels",
        "segment_arc",
        "marker",
        "marker_source",
    }
)
#: Every key a lead file may carry. Anything else is a typo, and a typo'd optional key would
#: otherwise load silently with the field defaulted: wrong geometry, no error.
KNOWN_KEYS = _REQUIRED | _OPTIONAL


class _Reader(Reader):
    """Typed access to one parsed lead file; every error names the file."""

    def __init__(self, lead_id: str, data: Mapping[str, Any]) -> None:
        super().__init__(f"{lead_id}.toml", LeadSpecError)
        self.data = data

    def flag(self, key: str) -> bool:
        # bool("false") is True: a quoted value must fail, not flip the flag.
        value = self.data[key]
        if not isinstance(value, bool):
            raise self.fail(f"{key} must be true or false, not {value!r}")
        return value

    def optional_number(self, key: str) -> float | None:
        return self.number(key, self.data[key]) if key in self.data else None

    def optional_positive(self, key: str) -> float | None:
        return self.positive(key, self.data[key]) if key in self.data else None

    def vec3(self, key: str, value: Any) -> Vec3:
        if not isinstance(value, list) or len(value) != 3:
            raise self.fail(f"{key} must be [x, y, z], not {value!r}")
        x, y, z = (self.number(key, v) for v in value)
        return (x, y, z)


def lead_from_toml(lead_id: str, data: Mapping[str, Any]) -> Lead:
    """Build and validate a :class:`Lead` from one parsed lead file.

    Raises :class:`LeadSpecError` naming the file and the field for anything ``SCHEMA.md`` does
    not allow.
    """
    r = _Reader(lead_id, data)
    check_header(r, lead_id, data, (_REQUIRED, _OPTIONAL), "lead", SCHEMA_VERSION)

    num_contacts = r.integer("num_contacts", data["num_contacts"])
    if num_contacts < 1:
        raise r.fail(f"num_contacts must be at least 1, not {num_contacts}")
    spacing_raw = data["contact_spacing"]
    contact_spacing: float | tuple[float, ...]
    if isinstance(spacing_raw, list):
        contact_spacing = tuple(r.non_negative("contact_spacing", v) for v in spacing_raw)
        if len(contact_spacing) != num_contacts - 1:
            raise r.fail(
                f"contact_spacing has {len(contact_spacing)} gaps for {num_contacts} contacts; "
                "a spacing vector needs one per adjacent pair"
            )
    else:
        contact_spacing = r.non_negative("contact_spacing", spacing_raw)

    levels: tuple[tuple[int, ...], ...] | None = None
    if "levels" in data:
        raw = data["levels"]
        if not isinstance(raw, list) or not all(isinstance(lv, list) and lv for lv in raw):
            raise r.fail(f"levels must be a list of non-empty lists, not {raw!r}")
        levels = tuple(tuple(r.integer("levels", i) for i in level) for level in raw)
        if [i for level in levels for i in level] != list(range(1, num_contacts + 1)):
            raise r.fail(f"levels {raw} must list each contact 1..{num_contacts} once, in order")

    directional = r.flag("directional")
    marker_position = r.optional_number("marker_position")
    if (marker_position is not None) != directional:
        raise r.fail("marker_position is set on a directional lead and only there")

    coords_raw = data["coords_mm"]
    if not isinstance(coords_raw, list) or len(coords_raw) != num_contacts:
        raise r.fail(f"coords_mm must be {num_contacts} rows of [x, y, z]")
    template = TemplateGeometry(
        coords_mm=tuple(r.vec3("coords_mm", row) for row in coords_raw),
        head_position=r.vec3("head_position", data["head_position"]),
        tail_position=r.vec3("tail_position", data["tail_position"]),
        x_position=r.vec3("x_position", data["x_position"]),
        y_position=r.vec3("y_position", data["y_position"]),
    )

    source: tuple[str, ...] = ()
    if "source" in data:
        raw = data["source"]
        if (
            not isinstance(raw, list)
            or not raw
            or not all(isinstance(item, str) and item.strip() for item in raw)
        ):
            raise r.fail("source must be a non-empty list of non-empty strings")
        for item in raw:
            try:
                source_kind(item)
            except ValueError as exc:
                raise r.fail(str(exc)) from exc
        source = tuple(raw)

    segment_arc = r.optional_number("segment_arc")
    marker = _marker_pieces(r, data["marker"]) if "marker" in data else ()
    marker_source = (
        r.text("marker_source", data["marker_source"]) if "marker_source" in data else None
    )
    if (segment_arc is not None) != directional or bool(marker) != directional:
        raise r.fail("segment_arc and marker are set on a directional lead and only there")
    if bool(marker) != (marker_source is not None):
        raise r.fail("marker_source is set exactly when marker is")

    lead = Lead(
        id=lead_id,
        name=r.text("name", data["name"]),
        vendor=r.text("vendor", data["vendor"]),
        group=r.text("group", data["group"]),
        num_contacts=num_contacts,
        contact_spacing=contact_spacing,
        # 0.0 on the two one-contact rodent leads: the tip is the contact.
        contact_length=r.non_negative("contact_length", data["contact_length"]),
        lead_diameter=r.positive("lead_diameter", data["lead_diameter"]),
        tip_length=r.non_negative("tip_length", data["tip_length"]),
        template=template,
        contact_diameter=r.optional_positive("contact_diameter"),
        tip_diameter=r.optional_positive("tip_diameter"),
        gap_diameter=r.optional_positive("gap_diameter"),
        directional=directional,
        tip_is_contact=r.flag("tip_is_contact"),
        marker_position=marker_position,
        levels=levels,
        source=source,
        note=r.text("note", data["note"]) if "note" in data else None,
        segment_arc=segment_arc,
        marker=marker,
        marker_source=marker_source,
    )
    if directional:
        _check_shape(r, lead)
    _check_anchors(r, lead)
    return lead


_MARKER_KEYS = frozenset({"z", "facing", "arc", "edge", "taper", "stripe"})
_TAPERS: tuple[Taper, ...] = ("linear", "plane")


def _marker_pieces(r: _Reader, raw: Any) -> tuple[MarkerPiece, ...]:
    """``marker``: a non-empty list of ``{z = [z0, z1], facing, arc, edge, taper, stripe}``
    tables."""
    if not isinstance(raw, list) or not raw or not all(isinstance(p, dict) for p in raw):
        raise r.fail("marker must be a non-empty list of tables")
    pieces: list[MarkerPiece] = []
    for i, piece in enumerate(raw, start=1):
        where = f"marker piece {i}"
        if unknown := sorted(set(piece) - _MARKER_KEYS):
            raise r.fail(f"{where}: unknown key(s) {unknown}")
        z = piece.get("z")
        if not isinstance(z, list) or len(z) != 2:
            raise r.fail(f"{where}: z must be [z0, z1], not {z!r}")
        z0 = r.number(f"{where} z0", z[0])
        # z1 may be inf: the piece runs to the end of the drawn shaft.
        z1 = z[1] if isinstance(z[1], float) and z[1] == math.inf else r.number(f"{where} z1", z[1])
        if not 0.0 <= z0 < z1:
            raise r.fail(f"{where}: z must be 0 <= z0 < z1, not {z!r}")
        arc_raw = piece.get("arc", 360.0)
        arc: float | tuple[float, float]
        edge: float | None = None
        taper: Taper | None = None
        if isinstance(arc_raw, list):
            arc = _taper(r, where, arc_raw, z1)
            if "edge" not in piece:
                raise r.fail(f"{where}: a tapered piece (arc = [at z0, at z1]) needs an edge")
            edge = r.number(f"{where} edge", piece["edge"])
            if not 0.0 < abs(edge) <= max(arc):
                raise r.fail(
                    f"{where}: edge must be non-zero and at most the widest arc from the facing "
                    f"contact, so the piece covers it at its wide end; not {edge!r}"
                )
            taper_raw = piece.get("taper", "linear")
            if taper_raw not in _TAPERS:
                raise r.fail(f"{where}: taper must be one of {_TAPERS}, not {taper_raw!r}")
            taper = cast(Taper, taper_raw)
            if taper == "plane" and max(arc) > 180.0:
                raise r.fail(f"{where}: a plane taper is at most 180 deg wide, not {max(arc)!r}")
        else:
            arc = r.number(f"{where} arc", arc_raw)
            if not 0.0 < arc <= 360.0:
                raise r.fail(f"{where}: arc must be in (0, 360], not {arc!r}")
            for key in ("edge", "taper"):
                if key in piece:
                    raise r.fail(
                        f"{where}: {key} is set on a tapered piece (arc = [at z0, at z1]) only"
                    )
        facing = piece.get("facing")
        if (facing is None) != (arc == 360.0):
            raise r.fail(f"{where}: a piece narrower than a full ring faces a contact, a ring none")
        stripe = piece.get("stripe", False)
        if not isinstance(stripe, bool):
            raise r.fail(f"{where}: stripe must be true or false, not {stripe!r}")
        pieces.append(
            MarkerPiece(
                z0=z0,
                z1=z1,
                facing=None if facing is None else r.integer(f"{where} facing", facing),
                arc=arc,
                stripe=stripe,
                edge=edge,
                taper=taper,
            )
        )
    for a, b in zip(pieces, pieces[1:], strict=False):
        if b.z0 < a.z1:
            raise r.fail("marker pieces must be listed distal first and must not overlap in z")
    return tuple(pieces)


def _taper(r: _Reader, where: str, raw: list[Any], z1: float) -> tuple[float, float]:
    """A tapered piece's ``arc = [width at z0, width at z1]``."""
    if len(raw) != 2:
        raise r.fail(f"{where}: a tapered arc is [at z0, at z1], not {raw!r}")
    start, end = (r.number(f"{where} arc", v) for v in raw)
    if not (0.0 <= start < 360.0 and 0.0 <= end < 360.0) or start == end:
        raise r.fail(f"{where}: a tapered arc has two different widths in [0, 360), not {raw!r}")
    if not math.isfinite(z1):
        raise r.fail(f"{where}: a tapered piece needs a finite z1")
    return start, end


#: How far an anchor or contact may stray from where ``SCHEMA.md`` puts it, in mm.
_TOLERANCE = 1e-6


def _check_anchors(r: _Reader, lead: Lead) -> None:
    """The placement anchors, each contact's height and the marker position against
    ``SCHEMA.md``."""
    t = lead.template
    head, tail, x, y = t.head_position, t.tail_position, t.x_position, t.y_position
    for key, p in (("head_position", head), ("tail_position", tail)):
        if abs(p[0]) > _TOLERANCE or abs(p[1]) > _TOLERANCE:
            raise r.fail(f"{key} must be on the axis (x = y = 0), not {list(p)}")
    if tail[2] <= head[2]:
        raise r.fail(f"tail_position must lie above head_position, not at z {tail[2]}")
    for key, p in (("x_position", x), ("y_position", y)):
        if abs(p[2] - head[2]) > _TOLERANCE:
            raise r.fail(f"{key} must be at head_position's height {head[2]}, not at z {p[2]}")
        if math.hypot(p[0], p[1]) <= _TOLERANCE:
            raise r.fail(f"{key} must lie off the axis, not at {list(p)}")
    if abs(x[0] * y[1] - x[1] * y[0]) <= _TOLERANCE:
        raise r.fail("x_position and y_position must not lie in one plane with the axis")
    if lead.directional and y[1] <= _TOLERANCE:
        raise r.fail(f"y_position must lie on the marker side (+y), not at {list(y)}")
    for level, (z0, z1) in zip(levels_of(lead), contact_spans(lead), strict=True):
        for k in level:
            z = t.coords_mm[k - 1][2]
            if not z0 - _TOLERANCE <= z <= z1 + _TOLERANCE:
                raise r.fail(f"coords_mm row {k} lies at z {z}, outside its contact ({z0}..{z1})")
    top = shaft_top(lead)
    if lead.marker_position is not None and not 0.0 <= lead.marker_position <= top:
        raise r.fail(f"marker_position must be in [0, {top}], not {lead.marker_position!r}")


def _check_shape(r: _Reader, lead: Lead) -> None:
    """A directional lead's segments and marker against its contacts."""
    assert lead.segment_arc is not None
    if not 0.0 < lead.segment_arc < 360.0:
        raise r.fail(f"segment_arc must be in (0, 360), not {lead.segment_arc!r}")
    coords = lead.template.coords_mm
    segmented = set()
    for level in levels_of(lead):
        if len(level) == 1:
            continue
        segmented.update(level)
        angles = sorted(azimuth_deg(coords[k - 1]) % 360.0 for k in level)
        gaps = [b - a for a, b in zip(angles, [*angles[1:], angles[0] + 360.0], strict=True)]
        if min(gaps) < lead.segment_arc - 1e-9:
            raise r.fail(f"segment_arc {lead.segment_arc} overlaps the segments of level {level}")
    spans = contact_spans(lead)
    bottom = 0.0 if lead.tip_is_contact else lead.tip_length  # no marker on an inactive tip
    for i, piece in enumerate(lead.marker, start=1):
        if piece.facing is not None and piece.facing not in segmented:
            raise r.fail(f"marker piece {i} faces contact {piece.facing}, not a segmented one")
        if piece.z0 < bottom - 1e-9 or any(
            piece.z0 < z1 - 1e-9 and z0 < piece.z1 - 1e-9 for z0, z1 in spans
        ):
            raise r.fail(f"marker piece {i} (z {piece.z0}..{piece.z1}) overlaps a contact or tip")


def leads_dir() -> Traversable:
    """The packaged ``devices/leads`` folder (in the wheel or the source tree alike)."""
    return resources.files("neurodevices").joinpath("devices", "leads")


def load_leads(directory: Traversable | Path) -> tuple[Lead, ...]:
    """Load and validate every ``<id>.toml`` in ``directory``, sorted by id; other entries are
    passed over, and an empty folder gives ``()``.

    Raises :class:`LeadSpecError` for an invalid file, a file that is not a lead file, or two
    leads that share a lookup key (:func:`lookup_keys`, with the packaged
    :func:`vendor_renames`).
    """
    found = [
        lead_from_toml(path.name.removesuffix(".toml"), read_toml(path, LeadSpecError))
        for path in device_files(directory)
    ]
    build_name_index(found)  # refuses an ambiguous name
    return tuple(found)


def lookup_keys(lead: Lead, renames: Iterable[tuple[str, str]] | None = None) -> list[str]:
    """The keys :func:`find_lead` finds ``lead`` by: its normalized name, its normalized id, and
    its name with each renamed vendor spelled the old way (``"St. Jude ..."`` for
    ``"Abbott ..."``), normalized. ``renames`` defaults to :func:`vendor_renames`."""
    return name_keys([lead.name, lead.id], renames)


def build_name_index(
    items: Iterable[Lead], renames: Iterable[tuple[str, str]] | None = None
) -> dict[str, Lead]:
    """Each lead under every one of its :func:`lookup_keys`.

    Raises :class:`LeadSpecError` when one key would name two leads.
    """
    pairs = tuple(vendor_renames() if renames is None else renames)
    return index_by_key(items, lambda lead: lookup_keys(lead, pairs), LeadSpecError, "leads")


@functools.cache
def leads() -> tuple[Lead, ...]:
    """Every packaged lead, sorted by id. Loaded and validated once."""
    return load_leads(leads_dir())


@functools.cache
def _by_id() -> Mapping[str, Lead]:
    return MappingProxyType({lead.id: lead for lead in leads()})


@functools.cache
def name_index() -> Mapping[str, Lead]:
    """The packaged leads by each of their :func:`lookup_keys`."""
    return MappingProxyType(build_name_index(leads()))


def get_lead(lead_id: str) -> Lead:
    """The packaged lead with this exact id; :class:`KeyError` if there is none."""
    try:
        return _by_id()[lead_id]
    except KeyError:
        raise KeyError(f"no lead with id {lead_id!r}") from None


def find_lead(name: str) -> Lead | None:
    """The packaged lead a display name, an id or an old vendor's name for it names: the lead
    whose :func:`lookup_keys` hold ``normalize_name(name)``; ``None`` for none."""
    return name_index().get(normalize_name(name))
