"""TMS coil specifications: the dataclasses and the validating loader for
``devices/coils/<id>.toml`` and the shared list of documents, ``devices/coils/_documents.toml``.

``devices/coils/SCHEMA.md`` is the field reference. Every value a coil file holds is a
statement: a key, the value, the class of its source (:data:`SOURCE_CLASSES`), the document and
the words it was read from. Two documents that disagree give two statements; nothing is merged.
The schematic drawing (:attr:`Coil.geometry`) takes the values of one document, named in the
file's ``[drawing]`` table, and what that document leaves out as drawn values with a convention.
Everything here is standard library only.
"""

from __future__ import annotations

import functools
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, cast

from neurodevices._loader import Reader, SpecError, check_header, device_files, read_toml
from neurodevices._names import index_by_key, name_keys, normalize_name, vendor_renames

__all__ = [
    "CASING_FORMS",
    "COOLINGS",
    "CORES",
    "DOCUMENTS_FILE",
    "DRAWN_KEYS",
    "FACES",
    "HANDLES",
    "KEYS",
    "KNOWN_KEYS",
    "SCHEMA_VERSION",
    "SHAMS",
    "SHAPES",
    "SOURCE_CLASSES",
    "STATUSES",
    "Casing",
    "Coil",
    "CoilSpecError",
    "Document",
    "FieldModel",
    "Geometry",
    "KeyInfo",
    "Statement",
    "Wing",
    "all_coils",
    "coil_from_toml",
    "coils_dir",
    "documents",
    "documents_from_toml",
    "find_coil",
    "get_coil",
    "load_coils",
    "lookup_keys",
]

#: The schema version every coil file and the documents file state (``schema_version``).
SCHEMA_VERSION = 1
#: The shared list of documents in a coil folder; not a coil (an id never starts with ``_``).
DOCUMENTS_FILE = "_documents.toml"

Vec3 = tuple[float, float, float]
SourceClass = Literal["manufacturer", "regulatory", "measured", "compiled"]
#: Where a value comes from: the manufacturer's own document; a regulator's record (an FDA
#: 510(k) summary, whoever wrote it); a third party's measurement of a unit; a table compiled
#: from the literature.
SOURCE_CLASSES: tuple[SourceClass, ...] = ("manufacturer", "regulatory", "measured", "compiled")
STATUSES = ("current", "legacy", "unknown")
SHAPES = (
    "figure-of-eight",
    "circular",
    "double-cone",
    "parabolic",
    "racetrack",
    "h-coil",
    "twin",
)
COOLINGS = ("none", "static", "liquid", "air")
SHAMS = ("none", "placebo")
FACES = ("flat", "bent", "concave")
HANDLES = ("in-plane", "orthogonal")
CORES = ("air", "ferromagnetic")
CASING_FORMS = ("box", "disc")

#: The descriptive keys of a coil file that need a source in ``[sources]`` when present.
_SOURCED = (
    "models",
    "catalogue_numbers",
    "status",
    "shape",
    "cooling",
    "sham",
    "face",
    "handle",
    "core",
    "stimulators",
)


#: Number keys for which a stated 0 is a value (no overlap); every other number is positive.
_ZERO_ALLOWED = frozenset({"winding.overlap"})


@dataclass(frozen=True)
class KeyInfo:
    """What a value key holds."""

    #: ``"number"``, ``"integer"`` or ``"text"`` (as printed).
    type: Literal["number", "integer", "text"]
    #: The unit of a number; empty for a count or text.
    unit: str
    meaning: str


def _k(kind: str, unit: str, meaning: str) -> KeyInfo:
    return KeyInfo(cast(Literal["number", "integer", "text"], kind), unit, meaning)


#: Every key a statement may have, with its type, unit and meaning (``SCHEMA.md``, "Keys").
KEYS: Mapping[str, KeyInfo] = MappingProxyType(
    {
        "casing.outline": _k("text", "", "the casing's dimensions as printed"),
        "casing.length": _k("number", "mm", "the casing's longer extent in its plane"),
        "casing.width": _k("number", "mm", "the casing's shorter extent in its plane"),
        "casing.diameter": _k("number", "mm", "a round casing's diameter"),
        "casing.wing_diameter": _k("number", "mm", "the diameter of each wing's round casing"),
        "casing.thickness": _k("number", "mm", "the casing's thickness, where one is printed"),
        "casing.thickness_min": _k("number", "mm", "the smaller of two printed thicknesses"),
        "casing.thickness_max": _k("number", "mm", "the larger of two printed thicknesses"),
        "casing.head_side_wall": _k("number", "mm", "the casing wall on the head side"),
        "casing.weight": _k("number", "kg", "weight of the coil head (transducer head)"),
        "casing.cable_length": _k("number", "m", "length of the cable"),
        "face.angle": _k("number", "deg", "the angle between the two halves of a bent face"),
        "winding.inner_diameter": _k("number", "mm", "inner diameter of a round winding"),
        "winding.outer_diameter": _k("number", "mm", "outer diameter of a round winding"),
        "winding.diameter": _k("text", "", "a winding diameter as printed, its meaning unstated"),
        "winding.inner_loop": _k("text", "", "a non-round winding's inner size as printed"),
        "winding.outer_loop": _k("text", "", "a non-round winding's outer size as printed"),
        "winding.height": _k("number", "mm", "height of the winding pack"),
        "winding.turns": _k("text", "", "the number of windings as printed"),
        "winding.turns_per_wing": _k("integer", "", "turns per wing"),
        "winding.layers": _k("integer", "", "layers of a wing's winding"),
        "winding.wing_centre_distance": _k("number", "mm", "distance between the wings' centres"),
        "winding.wing_gap": _k("number", "mm", "distance between the wings' windings"),
        "winding.overlap": _k("number", "mm", "how far the two wings' windings overlap"),
        "winding.surface_gap": _k("number", "mm", "from the winding pack to the head-side surface"),
        "winding.wing_angle": _k("text", "", "the angle of the wings' windings, as printed"),
        "winding.conductor": _k("text", "", "the conductor, as printed"),
        "winding.conductor_area": _k("number", "mm^2", "the conductor's cross-section"),
        "winding.area": _k("number", "mm^2", "an area stated for the winding"),
        "winding.inductance": _k("number", "uH", "inductance"),
        "performance.dbdt_near_surface": _k(
            "number", "kT/s", "maximum initial dB/dt near the coil surface"
        ),
        "performance.dbdt_at_surface": _k(
            "number", "kT/s", "magnetic field gradient (dB/dt) at the coil surface"
        ),
        "performance.gradient_20mm": _k("number", "kT/s", "magnetic field gradient at 20 mm"),
        "performance.peak_b_at_surface": _k("number", "T", "peak magnetic field at the surface"),
        "performance.field_strength": _k("number", "T", "a field strength as stated"),
        "performance.peak_e_20mm": _k(
            "number", "V/m", "peak electric field 20 mm from the coil surface"
        ),
        "performance.penetration_depth": _k(
            "number", "mm", "depth at which the field falls to 70 V/m"
        ),
        "performance.pulse_width": _k("number", "us", "pulse width (or pulse length)"),
        "performance.didt_max": _k("number", "A/us", "maximum dI/dt with the stimulator used"),
        "performance.pulses_before_warmup": _k(
            "text", "", "stimuli before the coil warms up, with the conditions as printed"
        ),
    }
)

#: The values the ``[drawing]`` table may give as drawn, not stated.
DRAWN_KEYS = frozenset({"wing_spacing", "winding_depth"})


class CoilSpecError(SpecError):
    """A coil file or documents file that does not follow the schema."""


@dataclass(frozen=True)
class Document:
    """One source document, in ``_documents.toml``."""

    id: str
    #: Every statement read from it has this class.
    source_class: SourceClass
    #: Title, issuer, revision and date, as a citation.
    title: str
    #: Where it was read: a URL, a DOI (``doi:10.…``) or a repository path.
    url: str
    #: The day it was read, ``YYYY-MM-DD``.
    accessed: str
    #: The sha256 of the copy read; ``None`` when not recorded.
    sha256: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class Statement:
    """One value as one document states it."""

    key: str
    value: float | int | str
    source_class: SourceClass
    #: The document's id (:class:`Document`).
    source: str
    #: Where in the document: a page, a table, a column.
    where: str
    #: The words the value was read from, verbatim.
    quote: str
    #: The model the value is stated for, when the file covers several and it differs.
    variant: str | None = None
    note: str | None = None

    @property
    def unit(self) -> str:
        return KEYS[self.key].unit


@dataclass(frozen=True)
class FieldModel:
    """A pointer to a published field model of the coil; the model itself is not part of this
    collection (``SCHEMA.md``, "Field models")."""

    project: str
    #: The file's format: ``ccd``, ``tcd``, ``nifti``.
    format: str
    #: The licence the file is published under, as found.
    licence: str
    repository: str
    path: str
    commit: str | None = None
    sha256: str | None = None
    bytes: int | None = None
    #: The publication that describes the model.
    reference: str | None = None
    #: The coil unit the model was measured on, as the reference names it.
    unit: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class Wing:
    """One wing of the drawing: a round winding (and a round casing, :class:`Casing` ``disc``)
    centred at ``offset`` along ``x`` of the flat layout, then turned about the ``y`` axis by
    ``tilt`` degrees, its outer side towards ``+z`` (the head)."""

    index: int
    offset: float
    tilt: float

    def to_coil(self, x: float, y: float, z: float) -> Vec3:
        """A point given in the wing's own frame (origin at its centre on the head-side surface
        ``z = 0``) in the coil frame."""
        px = self.offset + x
        a = math.radians(self.tilt) * (1.0 if self.offset >= 0.0 else -1.0)
        c, s = math.cos(a), math.sin(a)
        return (c * px - s * z, y, s * px + c * z)


@dataclass(frozen=True)
class Casing:
    """The casing as drawn: a box of ``length`` (along ``x``) by ``width`` by ``thickness``
    centred on the origin, or a disc of ``diameter`` per wing; from ``z = -thickness`` to the
    head-side surface ``z = 0``."""

    form: Literal["box", "disc"]
    thickness: float
    length: float | None = None
    width: float | None = None
    diameter: float | None = None


@dataclass(frozen=True)
class Geometry:
    """What the schematic drawing draws (``SCHEMA.md``, "Drawing")."""

    #: One wing for a circular coil, two for the others; none when only the casing is drawn.
    wings: tuple[Wing, ...]
    #: The winding of each wing as a ring; ``None`` and the rings are not drawn.
    inner_diameter: float | None
    outer_diameter: float | None
    height: float | None
    #: Depth of a ring's mid-plane below the head-side surface, in its wing's frame.
    depth: float | None
    casing: Casing | None

    @property
    def has_rings(self) -> bool:
        return self.outer_diameter is not None


@dataclass(frozen=True)
class Coil:
    """One TMS coil model, as its file describes it."""

    id: str
    name: str
    vendor: str
    models: tuple[str, ...]
    status: str
    shape: str
    statements: tuple[Statement, ...]
    #: Each descriptive key's sources (``"mv2024: pdf p. 13"``), by key.
    sources: Mapping[str, tuple[str, ...]]
    catalogue_numbers: tuple[str, ...] = ()
    cooling: str | None = None
    sham: str | None = None
    face: str | None = None
    handle: str | None = None
    core: str | None = None
    stimulators: tuple[str, ...] = ()
    note: str | None = None
    field_models: tuple[FieldModel, ...] = ()
    #: The document whose values the drawing uses; ``None`` when the coil has no drawing.
    drawing_source: str | None = None
    #: Why the drawing uses that document, or why there is no drawing.
    drawing_reason: str = ""
    geometry: Geometry | None = None
    #: Each drawn value of ``[drawing]`` with its convention, by key.
    drawn: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    #: The drawn values themselves, by key.
    drawn_values: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))

    def values(self, key: str) -> tuple[Statement, ...]:
        """Every statement of ``key``, in file order."""
        return tuple(s for s in self.statements if s.key == key)

    @property
    def keys(self) -> tuple[str, ...]:
        """The keys stated at least once, in file order."""
        return tuple(dict.fromkeys(s.key for s in self.statements))

    @property
    def source_classes(self) -> tuple[SourceClass, ...]:
        """The classes of the statements, in :data:`SOURCE_CLASSES` order."""
        found = {s.source_class for s in self.statements}
        return tuple(c for c in SOURCE_CLASSES if c in found)

    @property
    def no_geometry(self) -> str | None:
        """Why the coil has no drawing; ``None`` when it has one."""
        return None if self.geometry is not None else self.drawing_reason

    def used(self, statement: Statement) -> bool:
        """Whether the drawing takes ``statement``'s value."""
        return (
            self.geometry is not None
            and statement.source == self.drawing_source
            and statement.variant is None
            and statement.key in _drawing_keys(self.shape)
        )


_DOC_ID_RE = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SHA_RE = re.compile(r"[0-9a-f]{64}")

_REQUIRED = frozenset(
    {
        "schema_version",
        "family",
        "name",
        "vendor",
        "models",
        "status",
        "shape",
        "sources",
        "drawing",
    }
)
_OPTIONAL = frozenset(
    {
        "catalogue_numbers",
        "cooling",
        "sham",
        "face",
        "handle",
        "core",
        "stimulators",
        "note",
        "values",
        "field_models",
    }
)
#: Every top-level key a coil file may carry.
KNOWN_KEYS = _REQUIRED | _OPTIONAL
_STATEMENT_KEYS = (
    frozenset({"key", "value", "class", "source", "where", "quote"}),
    frozenset({"variant", "note"}),
)
_FIELD_MODEL_KEYS = (
    frozenset({"project", "format", "licence", "repository", "path"}),
    frozenset({"commit", "sha256", "bytes", "reference", "unit", "note"}),
)
_DOCUMENT_KEYS = (
    frozenset({"class", "title", "url", "accessed"}),
    frozenset({"sha256", "note"}),
)
_DRAWING_KEYS: tuple[frozenset[str], frozenset[str]] = (
    frozenset(),
    frozenset({"source", "reason", "none", *DRAWN_KEYS}),
)


def _drawing_keys(shape: str) -> frozenset[str]:
    """The value keys the drawing of a coil of ``shape`` reads from its document."""
    winding = {"winding.inner_diameter", "winding.outer_diameter", "winding.height"}
    if shape == "circular":
        return frozenset({*winding, "casing.diameter", "casing.thickness"})
    return frozenset(
        {
            *winding,
            "casing.length",
            "casing.width",
            "casing.wing_diameter",
            "casing.thickness",
            "face.angle",
            "winding.wing_centre_distance",
        }
    )


class _Reader(Reader):
    """Typed access to one parsed file; every error names the file and the key."""

    def __init__(self, name: str) -> None:
        super().__init__(name, CoilSpecError)

    def text(self, key: str, raw: Any) -> str:
        value = super().text(key, raw)
        if value != value.strip():
            raise self.fail(f"{key} has leading or trailing blanks")
        return value

    def texts(self, key: str, raw: Any) -> tuple[str, ...]:
        if not isinstance(raw, list) or not raw:
            raise self.fail(f"{key} must be a non-empty list of strings")
        items = tuple(self.text(key, v) for v in raw)
        if len(set(items)) != len(items):
            raise self.fail(f"{key} lists an item twice")
        return items


def documents_from_toml(data: Mapping[str, Any]) -> dict[str, Document]:
    """Validate ``_documents.toml``'s content: ``schema_version`` and one table per document,
    keyed by its id."""
    r = _Reader(DOCUMENTS_FILE)
    r.schema_version(data, SCHEMA_VERSION)
    found: dict[str, Document] = {}
    for doc_id, raw in data.items():
        if doc_id == "schema_version":
            continue
        if _DOC_ID_RE.fullmatch(doc_id) is None:
            raise r.fail(f"{doc_id!r}: a document id is lowercase letters, digits, '-', '_', '.'")
        t = r.table(doc_id, raw, _DOCUMENT_KEYS)
        accessed = r.text(f"{doc_id}.accessed", t["accessed"])
        if _DATE_RE.fullmatch(accessed) is None:
            raise r.fail(f"{doc_id}.accessed must be YYYY-MM-DD, not {accessed!r}")
        sha = r.text(f"{doc_id}.sha256", t["sha256"]) if "sha256" in t else None
        if sha is not None and _SHA_RE.fullmatch(sha) is None:
            raise r.fail(f"{doc_id}.sha256 must be 64 lowercase hex digits")
        found[doc_id] = Document(
            id=doc_id,
            source_class=cast(SourceClass, r.choice(f"{doc_id}.class", t["class"], SOURCE_CLASSES)),
            title=r.text(f"{doc_id}.title", t["title"]),
            url=r.text(f"{doc_id}.url", t["url"]),
            accessed=accessed,
            sha256=sha,
            note=r.text(f"{doc_id}.note", t["note"]) if "note" in t else None,
        )
    return found


def _ref_document(ref: str) -> str:
    """The document id of a source reference ``"<id>"`` or ``"<id>: <where>"``."""
    return ref.split(":", 1)[0].strip()


def coil_from_toml(coil_id: str, data: Mapping[str, Any], docs: Mapping[str, Document]) -> Coil:
    """Build and validate a :class:`Coil` from one parsed coil file and the documents it cites.

    Raises :class:`CoilSpecError` naming the file and the key for anything ``SCHEMA.md`` does
    not allow.
    """
    r = _Reader(f"{coil_id}.toml")
    if "drawing" not in data:
        raise r.fail("missing key(s) ['drawing']: name the document the drawing uses, or why none")
    check_header(r, coil_id, data, (_REQUIRED, _OPTIONAL), "coil", SCHEMA_VERSION)

    def optional(key: str, choices: tuple[str, ...]) -> str | None:
        return r.choice(key, data[key], choices) if key in data else None

    def optional_texts(key: str) -> tuple[str, ...]:
        return r.texts(key, data[key]) if key in data else ()

    shape = r.choice("shape", data["shape"], SHAPES)
    statements = _statements(r, data.get("values", []), docs)
    sources = _sources(r, data, docs)
    field_models = _field_models(r, data.get("field_models", []))
    coil = Coil(
        id=coil_id,
        name=r.text("name", data["name"]),
        vendor=r.text("vendor", data["vendor"]),
        models=r.texts("models", data["models"]),
        status=r.choice("status", data["status"], STATUSES),
        shape=shape,
        statements=statements,
        sources=MappingProxyType(sources),
        catalogue_numbers=optional_texts("catalogue_numbers"),
        cooling=optional("cooling", COOLINGS),
        sham=optional("sham", SHAMS),
        face=optional("face", FACES),
        handle=optional("handle", HANDLES),
        core=optional("core", CORES),
        stimulators=optional_texts("stimulators"),
        note=r.text("note", data["note"]) if "note" in data else None,
        field_models=field_models,
    )
    return _with_drawing(r, coil, data["drawing"], docs)


def _statements(r: _Reader, raw: Any, docs: Mapping[str, Document]) -> tuple[Statement, ...]:
    if not isinstance(raw, list):
        raise r.fail("values must be a list of tables ([[values]])")
    found: list[Statement] = []
    for n, item in enumerate(raw, start=1):
        where = f"values[{n}]"
        t = r.table(where, item, _STATEMENT_KEYS)
        key = r.text(f"{where}.key", t["key"])
        info = KEYS.get(key)
        if info is None:
            raise r.fail(f"{where}: unknown key {key!r}; known: {sorted(KEYS)}")
        where = f"values[{n}] ({key})"
        raw_value = t["value"]
        value: float | int | str
        if info.type == "number" and key in _ZERO_ALLOWED:
            value = r.number(f"{where}.value", raw_value)
            if value < 0.0:
                raise r.fail(f"{where}.value must not be negative, not {value!r}")
        elif info.type == "number":
            value = r.positive(f"{where}.value", raw_value)
        elif info.type == "integer":
            if isinstance(raw_value, bool) or not isinstance(raw_value, int) or raw_value < 1:
                raise r.fail(f"{where}.value must be a positive integer, not {raw_value!r}")
            value = raw_value
        else:
            value = r.text(f"{where}.value", raw_value)
        source = r.text(f"{where}.source", t["source"])
        doc = docs.get(source)
        if doc is None:
            raise r.fail(f"{where}: source {source!r} is not in {DOCUMENTS_FILE}")
        source_class = r.choice(f"{where}.class", t["class"], SOURCE_CLASSES)
        if source_class != doc.source_class:
            raise r.fail(
                f"{where}: class {source_class!r}, but {source!r} is a {doc.source_class!r} "
                "document"
            )
        statement = Statement(
            key=key,
            value=value,
            source_class=source_class,
            source=source,
            where=r.text(f"{where}.where", t["where"]),
            quote=r.text(f"{where}.quote", t["quote"]),
            variant=r.text(f"{where}.variant", t["variant"]) if "variant" in t else None,
            note=r.text(f"{where}.note", t["note"]) if "note" in t else None,
        )
        same = (statement.key, statement.source, statement.variant, statement.value)
        if any((s.key, s.source, s.variant, s.value) == same for s in found):
            raise r.fail(f"{where}: the same value from the same document twice")
        found.append(statement)
    return tuple(found)


def _sources(
    r: _Reader, data: Mapping[str, Any], docs: Mapping[str, Document]
) -> dict[str, tuple[str, ...]]:
    raw = data["sources"]
    if not isinstance(raw, dict):
        raise r.fail("sources must be a table")
    sources: dict[str, tuple[str, ...]] = {}
    for key, refs in raw.items():
        if key not in _SOURCED:
            raise r.fail(f"sources: {key!r} is not a key that takes a source; {list(_SOURCED)}")
        if key not in data:
            raise r.fail(f"sources names {key!r}, which the file does not give")
        items = r.texts(f"sources.{key}", refs)
        for ref in items:
            if _ref_document(ref) not in docs:
                raise r.fail(f"sources.{key}: {ref!r} names no document of {DOCUMENTS_FILE}")
        sources[key] = items
    if missing := [k for k in _SOURCED if k in data and k not in sources]:
        raise r.fail(f"sources: no source for {missing}")
    return sources


def _field_models(r: _Reader, raw: Any) -> tuple[FieldModel, ...]:
    if not isinstance(raw, list):
        raise r.fail("field_models must be a list of tables ([[field_models]])")
    found = []
    for n, item in enumerate(raw, start=1):
        where = f"field_models[{n}]"
        t = r.table(where, item, _FIELD_MODEL_KEYS)
        sha = r.text(f"{where}.sha256", t["sha256"]) if "sha256" in t else None
        if sha is not None and _SHA_RE.fullmatch(sha) is None:
            raise r.fail(f"{where}.sha256 must be 64 lowercase hex digits")
        size = t.get("bytes")
        if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 1):
            raise r.fail(f"{where}.bytes must be a positive integer")

        def opt(key: str, t: Mapping[str, Any] = t, where: str = where) -> str | None:
            return r.text(f"{where}.{key}", t[key]) if key in t else None

        found.append(
            FieldModel(
                project=r.text(f"{where}.project", t["project"]),
                format=r.text(f"{where}.format", t["format"]),
                licence=r.text(f"{where}.licence", t["licence"]),
                repository=r.text(f"{where}.repository", t["repository"]),
                path=r.text(f"{where}.path", t["path"]),
                commit=opt("commit"),
                sha256=sha,
                bytes=size,
                reference=opt("reference"),
                unit=opt("unit"),
                note=opt("note"),
            )
        )
    return tuple(found)


def _drawn(r: _Reader, key: str, raw: Any) -> tuple[float, str]:
    where = f"drawing.{key}"
    if not isinstance(raw, dict) or set(raw) != {"drawn", "convention"}:
        raise r.fail(f"{where} is {{ drawn = <number>, convention = '...' }}")
    return r.number(where, raw["drawn"]), r.text(f"{where}.convention", raw["convention"])


def _with_drawing(r: _Reader, coil: Coil, raw: Any, docs: Mapping[str, Document]) -> Coil:
    t = r.table("drawing", raw, _DRAWING_KEYS)
    if "none" in t:
        if set(t) != {"none"}:
            raise r.fail("drawing: 'none' (why there is no drawing) stands alone")
        return replace(coil, drawing_reason=r.text("drawing.none", t["none"]))
    if "source" not in t or "reason" not in t:
        raise r.fail("drawing needs 'source' and 'reason', or 'none'")
    source = r.text("drawing.source", t["source"])
    if source not in docs:
        raise r.fail(f"drawing.source {source!r} is not in {DOCUMENTS_FILE}")
    if docs[source].source_class != "manufacturer":
        raise r.fail("drawing.source must be a manufacturer's document")
    drawn: dict[str, str] = {}
    drawn_values: dict[str, float] = {}
    for key in sorted(DRAWN_KEYS & set(t)):
        drawn_values[key], drawn[key] = _drawn(r, key, t[key])
    coil = replace(
        coil,
        drawing_source=source,
        drawing_reason=r.text("drawing.reason", t["reason"]),
        drawn=MappingProxyType(drawn),
        drawn_values=MappingProxyType(drawn_values),
    )
    return replace(coil, geometry=_geometry(r, coil))


def _one(r: _Reader, coil: Coil, key: str) -> float | None:
    """The drawing document's single value of ``key`` (no variant); ``None`` when it states
    none."""
    found = [
        s.value
        for s in coil.statements
        if s.key == key and s.source == coil.drawing_source and s.variant is None
    ]
    if len(found) > 1:
        raise r.fail(f"drawing: {coil.drawing_source!r} states {key} {len(found)} times")
    if not found:
        return None
    return float(found[0])


def _geometry(r: _Reader, coil: Coil) -> Geometry:
    """The drawing of ``coil`` from its drawing document's values and its drawn values."""
    if coil.shape not in ("circular", "figure-of-eight", "double-cone"):
        raise r.fail(f"drawing: a {coil.shape} coil is not drawn; give drawing.none")
    if coil.face == "concave":
        raise r.fail("drawing: a concave face is not drawn; give drawing.none")
    v = {key: _one(r, coil, key) for key in _drawing_keys(coil.shape)}
    if coil.shape != "circular" and None not in (v["casing.length"], v["casing.wing_diameter"]):
        raise r.fail("drawing: a box casing and round wing casings at once")
    ring = [v["winding.inner_diameter"], v["winding.outer_diameter"], v["winding.height"]]
    if any(x is not None for x in ring) and any(x is None for x in ring):
        raise r.fail(
            "drawing: a ring needs the inner and outer diameter and the height from the "
            "drawing's document"
        )
    has_ring = ring[0] is not None
    inner, outer, height = (cast(float, x) for x in ring) if has_ring else (None, None, None)
    if has_ring and not (cast(float, inner) < cast(float, outer)):
        raise r.fail("drawing: the inner diameter must be less than the outer one")

    depth = coil.drawn_values.get("winding_depth")
    if has_ring and depth is None:
        raise r.fail("drawing: a ring needs drawing.winding_depth")
    if not has_ring and depth is not None:
        raise r.fail("drawing.winding_depth without a ring")

    thickness = v["casing.thickness"]
    casing: Casing | None = None
    if coil.shape == "circular":
        if v["casing.diameter"] is not None and thickness is not None:
            casing = Casing("disc", thickness, diameter=v["casing.diameter"])
    elif v["casing.wing_diameter"] is not None and thickness is not None:
        casing = Casing("disc", thickness, diameter=v["casing.wing_diameter"])
    elif thickness is not None and None not in (v["casing.length"], v["casing.width"]):
        casing = Casing("box", thickness, length=v["casing.length"], width=v["casing.width"])
    if casing is None and not has_ring:
        raise r.fail("drawing: the document states neither a whole casing nor a ring")

    wings: tuple[Wing, ...]
    angle = v.get("face.angle")
    if coil.shape == "circular":
        if "wing_spacing" in coil.drawn_values:
            raise r.fail("drawing.wing_spacing on a coil with one winding")
        wings = (Wing(1, 0.0, 0.0),)
    elif not has_ring and casing is not None and casing.form == "box":
        # Only the casing's outline is stated: no wing is drawn.
        if "wing_spacing" in coil.drawn_values:
            raise r.fail("drawing.wing_spacing without a ring")
        if angle is not None or coil.face == "bent":
            raise r.fail("drawing: a bent coil's box casing is not drawn; give drawing.none")
        wings = ()
    else:
        stated = v["winding.wing_centre_distance"]
        drawn = coil.drawn_values.get("wing_spacing")
        if (stated is None) == (drawn is None):
            raise r.fail(
                "drawing: two wings need their spacing, either stated "
                "(winding.wing_centre_distance) or drawn (drawing.wing_spacing)"
            )
        spacing = cast(float, stated if stated is not None else drawn)
        tilt = 0.0
        if coil.face == "bent":
            if angle is None:
                raise r.fail("drawing: a bent face needs face.angle from the drawing's document")
            if casing is not None and casing.form == "box":
                raise r.fail("drawing: a bent coil's box casing is not drawn; give drawing.none")
            tilt = (180.0 - angle) / 2.0
        elif angle is not None:
            raise r.fail("drawing: face.angle is stated, but face is not 'bent'")
        wings = (Wing(1, -spacing / 2.0, tilt), Wing(2, spacing / 2.0, tilt))
    geometry = Geometry(wings, inner, outer, height, depth, casing)
    _check_fit(r, geometry)
    return geometry


def _check_fit(r: _Reader, g: Geometry) -> None:
    """Every ring inside the casing, and the wings' rings apart."""
    eps, c = 1e-9, g.casing
    if g.has_rings:
        outer, height, depth = (cast(float, x) for x in (g.outer_diameter, g.height, g.depth))
        if depth - height / 2.0 < -eps:
            raise r.fail("drawing: the ring reaches past the head-side surface")
        if len(g.wings) == 2 and g.wings[1].offset - g.wings[0].offset < outer - eps:
            raise r.fail("drawing: the wings' rings overlap; no overlap is drawn")
        if c is not None:
            if depth + height / 2.0 > c.thickness + eps:
                raise r.fail("drawing: the ring reaches out of the casing's back")
            if c.form == "disc" and outer > cast(float, c.diameter) + eps:
                raise r.fail("drawing: the ring is wider than its casing")
            if c.form == "box":
                half_x = max(abs(w.offset) for w in g.wings) + outer / 2.0
                if half_x > cast(float, c.length) / 2.0 + eps or outer > cast(float, c.width) + eps:
                    raise r.fail("drawing: the rings do not fit in the casing")
    if c is not None and c.form == "box" and cast(float, c.length) < cast(float, c.width):
        raise r.fail("drawing: casing.length is the longer side")
    if (
        c is not None
        and c.form == "disc"
        and len(g.wings) == 2
        and g.wings[1].offset - g.wings[0].offset < cast(float, c.diameter) - eps
    ):
        raise r.fail("drawing: the wings' round casings overlap")


# --- loading ---------------------------------------------------------------------------------


def coils_dir() -> Traversable:
    """The packaged coil folder, ``devices/coils/``."""
    return resources.files("neurodevices").joinpath("devices", "coils")


def load_coils(directory: Traversable | Path) -> tuple[Coil, ...]:
    """Load and validate every ``<id>.toml`` in ``directory`` with its ``_documents.toml``,
    sorted by id; other entries are passed over.

    Raises :class:`CoilSpecError` for an invalid file, a file that is not a coil file, a
    document no coil cites, or two coils that share a lookup key (:func:`lookup_keys`).
    """
    docs = documents_from_toml(read_toml(directory.joinpath(DOCUMENTS_FILE), CoilSpecError))
    found = [
        coil_from_toml(path.name.removesuffix(".toml"), read_toml(path, CoilSpecError), docs)
        for path in device_files(directory, frozenset({DOCUMENTS_FILE}))
    ]
    cited = {s.source for c in found for s in c.statements}
    cited |= {_ref_document(ref) for c in found for refs in c.sources.values() for ref in refs}
    if unused := sorted(set(docs) - cited):
        raise CoilSpecError(f"{DOCUMENTS_FILE}: no coil cites {unused}")
    _build_index(found)  # refuses an ambiguous name
    return tuple(found)


@functools.cache
def documents() -> Mapping[str, Document]:
    """The packaged coils' documents, by id."""
    path = coils_dir().joinpath(DOCUMENTS_FILE)
    return MappingProxyType(documents_from_toml(read_toml(path, CoilSpecError)))


def lookup_keys(coil: Coil, renames: Iterable[tuple[str, str]] | None = None) -> list[str]:
    """The keys :func:`find_coil` finds ``coil`` by: its normalized name, id, model names (alone
    and after the vendor) and catalogue numbers, and its name with each renamed vendor spelled
    the old way (``devices/vendors.toml``)."""
    models = [f"{coil.vendor} {m}" for m in coil.models]
    return name_keys([coil.name, coil.id, *coil.models, *coil.catalogue_numbers, *models], renames)


def _build_index(items: Iterable[Coil]) -> dict[str, Coil]:
    pairs = vendor_renames()
    return index_by_key(items, lambda c: lookup_keys(c, pairs), CoilSpecError, "coils")


@functools.cache
def all_coils() -> tuple[Coil, ...]:
    """Every packaged coil, sorted by id. Loaded and validated once."""
    return load_coils(coils_dir())


@functools.cache
def _index() -> Mapping[str, Coil]:
    return MappingProxyType(_build_index(all_coils()))


def get_coil(coil_id: str, coils: Iterable[Coil] | None = None) -> Coil:
    """The coil with this exact id, among ``coils`` (default: the packaged ones);
    :class:`KeyError` if there is none."""
    for coil in all_coils() if coils is None else coils:
        if coil.id == coil_id:
            return coil
    raise KeyError(f"no coil with id {coil_id!r}")


def find_coil(name: str, coils: Iterable[Coil] | None = None) -> Coil | None:
    """The coil a display name, an id, a model name or a catalogue number names, among
    ``coils`` (default: the packaged ones); ``None`` for none."""
    index = _index() if coils is None else _build_index(coils)
    return index.get(normalize_name(name))
