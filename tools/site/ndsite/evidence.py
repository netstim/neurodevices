"""How well a device's numbers are backed, from what the repository records.

Leads, cortical arrays and TMS coils have their own levels (:data:`LEVELS`, :data:`ARRAY_LEVELS`,
:data:`COIL_LEVELS`): a lead file names its sources in prose, an array file marks each value it
draws without a source, a coil file is a list of statements, each with its document and the
document's source class.

A lead's level is derived from the lead file's ``source``, ``note`` and ``marker_source`` and from
``OPEN-QUESTIONS.md``; it reads words, it does not check values one by one:

- ``none-recorded`` ("No secondary origin recorded"): the file names at least one source, none
  of ``source``, ``note`` and ``marker_source`` names a secondary origin (:data:`SECONDARY`), and
  no open question concerns the lead;
- ``partial``: the file names sources, but one of those fields names a secondary origin, or an
  open question concerns the lead. A text match cannot tell a value taken from 3.2.1 from a mere
  mention of it, so every mention counts (the conservative reading);
- ``leaddbs3``: the file names no source; SCHEMA.md: "a model Lead-DBS 3.2.1 has and no source
  names takes its geometry from 3.2.1".

An array's level (:func:`array_evidence`) is read from its file's ``drawn`` values, the values
the manufacturer does not state and the file draws by a named convention:

- ``stated``: the file draws no value;
- ``shape-drawn``: contact positions, numbering and exposed contact size are stated; the
  outline, its corners, a thickness, the cover over a disc's rim or a tail is drawn;
- ``contact-drawn``: the exposed contact face's size is drawn (from a stated disc or area);
- ``layout-drawn``: where contacts sit or which way the numbers run is drawn
  (``layout.row_pitch``, ``layout.next_row``, ``layout.positions``).

The worst that applies wins. An open question does not change an array's level (the level says
what is drawn, not how sure a stated value is); it is shown beside it, as for leads.

A coil's level (:func:`coil_evidence`) is read from the source classes of its statements and
from whether they differ (:func:`differing`):

- ``manufacturer``: a manufacturer's document states values of the coil, and no two
  manufacturer or FDA statements of one dimension (a ``casing``, ``face`` or ``winding`` number
  of one variant) differ;
- ``sources-differ``: as above, but two such statements differ (editions of a catalogue, a
  catalogue and an FDA summary). Both stay listed, side by side;
- ``regulatory``: no manufacturer's document; FDA 510(k) summaries state values;
- ``third-party``: only measurements of one unit and compiled tables state values.

A measured or compiled value that differs from a stated one is shown beside it and named among
the reasons; it does not change the level (one unit measured is not the product's
specification). Performance values (``performance.*``) are never compared: each source states
them with its own reference point, pulse and stimulator. Nor are texts as printed.

A device's open questions are the sections of ``OPEN-QUESTIONS.md`` about it. Each section names
its leads in a line ``Leads: `id`, `id` ...``, its arrays in a line ``Arrays: `id` ...`` or its
coils in a line ``Coils: `id` ...`` under its heading; the generator stops when a section has
none of them or names an unknown id. A ``Coils:`` line that names no id (``every coil``, ``none
in the collection``) puts the section on the Evidence page only; every coil page links to it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from neurodevices.coils import KEYS, Coil, Statement
from neurodevices.grids import CorticalArray
from neurodevices.leads import Lead

__all__ = [
    "ARRAY_LEVELS",
    "COIL_LEVELS",
    "DRAWN_LABELS",
    "LEVELS",
    "SECONDARY",
    "Evidence",
    "array_evidence",
    "coil_evidence",
    "differing",
    "evidence",
    "about_coils",
    "open_questions_by_array",
    "open_questions_by_coil",
    "open_questions_by_lead",
    "reader_text",
    "section_arrays",
    "section_coils",
    "section_leads",
]

#: Level id -> (short label, one-line meaning). Best first.
LEVELS: dict[str, tuple[str, str]] = {
    "none-recorded": (
        "No secondary origin recorded",
        "The record names sources and, in its wording, no secondary origin, and no open "
        "question concerns the lead. Derived from the record's words, not checked value by value.",
    ),
    "partial": (
        "Partly secondary",
        "Sources are named, but the record names Lead-DBS, OSS-DBS, a mesh or a personal "
        "communication as an origin, or an open question concerns the lead.",
    ),
    "leaddbs3": (
        "Lead-DBS 3.2.1 only",
        "No source recorded: the geometry is Lead-DBS 3.2.1's.",
    ),
}

#: Array level id -> (short label, one-line meaning). Best first.
ARRAY_LEVELS: dict[str, tuple[str, str]] = {
    "stated": (
        "Every dimension stated",
        "The manufacturer's documents state every value the drawing and the 3D model use; the "
        "file draws nothing by convention.",
    ),
    "shape-drawn": (
        "Layout stated; outline or thickness drawn",
        "Contact positions, numbering and the exposed contact size are stated. The outline, its "
        "corners, a thickness or the cover over a disc's rim is not stated and is drawn by a "
        "named convention.",
    ),
    "contact-drawn": (
        "Layout stated; contact face drawn",
        "Contact positions and numbering are stated. The size of the exposed contact face is "
        "not stated: it is drawn by a named convention from a stated disc or area, and so may "
        "be the outline or a thickness.",
    ),
    "layout-drawn": (
        "Layout partly drawn",
        "Where some contacts sit, or which way the numbering runs, is not stated and is drawn "
        "by a named convention.",
    ),
}

#: Coil level id -> (short label, one-line meaning). Best first.
COIL_LEVELS: dict[str, tuple[str, str]] = {
    "manufacturer": (
        "Manufacturer-stated",
        "A manufacturer's document states values of the coil, and its documents and FDA "
        "summaries agree on every dimension they share.",
    ),
    "sources-differ": (
        "Manufacturer-stated; documents differ",
        "A manufacturer's document states values of the coil, but two manufacturer or FDA "
        "documents state different numbers for one dimension. Both are listed, side by side.",
    ),
    "regulatory": (
        "FDA summaries; no manufacturer document",
        "No manufacturer document found states a value of the coil; its values come from FDA "
        "510(k) summaries, written by the applicant, and maybe from measurements or compiled "
        "tables.",
    ),
    "third-party": (
        "Third-party only",
        "Neither the manufacturer nor an FDA summary states a value of the coil; its values "
        "come from measurements of one unit or from tables compiled from the literature.",
    ),
}
#: Source classes whose documents specify the product (compared with each other for a coil's
#: level); measured and compiled values describe one unit or another author's table.
_SPEC_CLASSES = frozenset({"manufacturer", "regulatory"})

#: A drawable key of an array file (``neurodevices.grids.DRAWABLE``) in words.
DRAWN_LABELS: dict[str, str] = {
    "layout.row_pitch": "Pitch between rows",
    "layout.next_row": "Side the next row lies on",
    "layout.positions": "Contact positions",
    "contact.exposed_diameter": "Exposed diameter",
    "contact.thickness": "Disc thickness",
    "contact.cover": "Cover over the disc's rim",
    "sheet.thickness": "Sheet thickness",
    "sheet.margin": "Outline (margin round the contacts)",
    "sheet.size": "Outline size",
    "sheet.centre": "Where the contacts sit in the outline",
    "sheet.corner_radius": "Corner radii",
    "sheet.outline": "Outline",
    "tails.edge": "Edge a tail leaves from",
    "tails.at": "Where a tail leaves",
}
_LAYOUT_DRAWN = frozenset({"layout.row_pitch", "layout.next_row", "layout.positions"})
_CONTACT_DRAWN = frozenset({"contact.exposed_diameter"})

_LEADS_LINE_RE = re.compile(r"^Leads:(.*)$", re.MULTILINE)
#: A section about cortical arrays names them in an ``Arrays:`` line instead; the lead pages
#: leave it out.
_ARRAYS_LINE_RE = re.compile(r"^Arrays:(.*)$", re.MULTILINE)
#: A section about TMS coils names them on a ``Coils:`` line.
_COILS_LINE_RE = re.compile(r"^Coils:(.*)$", re.MULTILINE)
_ID_RE = re.compile(r"`([^`]+)`")

#: Words that name a secondary origin of a value, in any letter case: Lead-DBS (any spelling),
#: OSS-DBS, a mesh, a personal communication.
SECONDARY = (
    r"Lead-?DBS(?: 3\.2\.1)?",
    r"OSS-?DBS",
    r"\bmesh(?:es)?\b",
    r"personal communication",
    r"pers\. ?comm\.?",
)
_SECONDARY_RE = re.compile("|".join(SECONDARY), re.IGNORECASE)


@dataclass(frozen=True)
class Evidence:
    level: str
    #: Why, one plain sentence per finding, quoting the field it comes from.
    reasons: tuple[str, ...]
    #: Headings of the OPEN-QUESTIONS.md sections about the lead.
    open_questions: tuple[str, ...]

    @property
    def label(self) -> str:
        return level_text(self.level)[0]

    @property
    def meaning(self) -> str:
        return level_text(self.level)[1]


def level_text(level: str) -> tuple[str, str]:
    """A lead, array or coil level's (label, meaning)."""
    for levels in (LEVELS, ARRAY_LEVELS, COIL_LEVELS):
        if level in levels:
            return levels[level]
    raise KeyError(level)


def section_leads(sections: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """Heading -> the lead ids its ``Leads:`` line names, for every section about leads. A
    section with an ``Arrays:`` line is about cortical arrays, one with a ``Coils:`` line about
    TMS coils, and left out; any other section without the line, or with an empty one, is an
    error."""
    out: dict[str, tuple[str, ...]] = {}
    missing = []
    for heading, text in sections.items():
        m = _LEADS_LINE_RE.search(text)
        if m is None and (_ARRAYS_LINE_RE.search(text) or _COILS_LINE_RE.search(text)):
            continue
        ids = tuple(_ID_RE.findall(m.group(1))) if m else ()
        if not ids:
            missing.append(heading)
        out[heading] = ids
    if missing:
        raise ValueError(
            f"OPEN-QUESTIONS.md sections without a 'Leads: `id`, ...' line: {missing}; name the "
            "leads each section is about under its heading"
        )
    return out


def section_arrays(sections: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """Heading -> the array ids its ``Arrays:`` line names, for every section with one (a
    section about arrays the collection does not hold names none)."""
    out: dict[str, tuple[str, ...]] = {}
    for heading, text in sections.items():
        m = _ARRAYS_LINE_RE.search(text)
        if m is not None:
            out[heading] = tuple(_ID_RE.findall(m.group(1)))
    return out


def section_coils(sections: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """Heading -> the coil ids its ``Coils:`` line names, for every section with one (a section
    about every coil or about coils outside the collection names none)."""
    out: dict[str, tuple[str, ...]] = {}
    for heading, text in sections.items():
        m = _COILS_LINE_RE.search(text)
        if m is not None:
            out[heading] = tuple(_ID_RE.findall(m.group(1)))
    return out


def _by_device(mapped: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for heading, ids in mapped.items():
        for device_id in ids:
            out.setdefault(device_id, []).append(heading)
    return {k: tuple(v) for k, v in out.items()}


def open_questions_by_lead(sections: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """Lead id -> the headings of the ``OPEN-QUESTIONS.md`` sections about it."""
    return _by_device(section_leads(sections))


def open_questions_by_array(sections: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """Array id -> the headings of the ``OPEN-QUESTIONS.md`` sections about it."""
    return _by_device(section_arrays(sections))


def open_questions_by_coil(sections: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """Coil id -> the headings of the ``OPEN-QUESTIONS.md`` sections about it."""
    return _by_device(section_coils(sections))


#: References to the decision log, dropped from what readers see: a clause "; `DECISIONS.md`,
#: D1" or a parenthesis "(`DECISIONS.md`, D1)".
_DECISION_REFS = (
    re.compile(r";\s*`DECISIONS\.md`,\s*D\d+"),
    re.compile(r"\s*\(`DECISIONS\.md`,\s*D\d+\)"),
)


def about_coils(section: str) -> bool:
    """Whether an ``OPEN-QUESTIONS.md`` section is about TMS coils (a ``Coils:`` line); a site
    of a build without coils leaves those out."""
    return _COILS_LINE_RE.search(section) is not None


def reader_text(section: str) -> str:
    """An ``OPEN-QUESTIONS.md`` section as readers see it: no ``Leads:``, ``Arrays:`` or
    ``Coils:`` line, no references to the decision log."""
    text = _COILS_LINE_RE.sub("", _ARRAYS_LINE_RE.sub("", _LEADS_LINE_RE.sub("", section)))
    for pattern in _DECISION_REFS:
        text = pattern.sub("", text)
    return text.strip() + "\n"


def evidence(lead: Lead, open_questions: tuple[str, ...] = ()) -> Evidence:
    reasons: list[str] = []
    if not lead.source:
        level = "leaddbs3"
        reasons.append("The lead file names no source.")
    else:
        level = "none-recorded"
        texts = (
            ("source", "\n".join(lead.source)),
            ("note", lead.note),
            ("marker_source", lead.marker_source),
        )
        for field, text in texts:
            found = sorted({m.group(0) for m in _SECONDARY_RE.finditer(text or "")})
            if found:
                level = "partial"
                quoted = " and ".join(f"“{w}”" for w in found)
                reasons.append(f"Its {field.replace('_', ' ')} names {quoted}.")
        if open_questions:
            level = "partial"
            n = len(open_questions)
            reasons.append(
                f"{n} open question{'s' if n != 1 else ''} concern{'s' if n == 1 else ''} it."
            )
    return Evidence(level, tuple(reasons), open_questions)


def array_evidence(array: CorticalArray, open_questions: tuple[str, ...] = ()) -> Evidence:
    """An array's level from its drawn values (see the module's text); one reason per drawn
    value, with its convention and any stated bound."""
    drawn = set(array.drawn)
    if drawn & _LAYOUT_DRAWN:
        level = "layout-drawn"
    elif drawn & _CONTACT_DRAWN:
        level = "contact-drawn"
    elif drawn:
        level = "shape-drawn"
    else:
        level = "stated"
    reasons = []
    for key, convention in array.drawn.items():
        text = f"{DRAWN_LABELS.get(key, key)} drawn: {convention}"
        low, high = array.bounds.get(key, (None, None))
        stated = [f"at least {low:g} mm" if low is not None else "",
                  f"at most {high:g} mm" if high is not None else ""]  # fmt: skip
        if low is not None or high is not None:
            text += f" (stated: {', '.join(s for s in stated if s)})"
        reasons.append(text if text.endswith(".") else text + ".")
    if open_questions:
        n = len(open_questions)
        reasons.append(
            f"{n} open question{'s' if n != 1 else ''} concern{'s' if n == 1 else ''} it."
        )
    return Evidence(level, tuple(reasons), open_questions)


def _compared(s: Statement) -> bool:
    """Whether statements of ``s``'s key are compared: numbers of the casing, face and winding;
    not performance values (each with its own conditions) nor texts as printed."""
    return KEYS[s.key].type != "text" and not s.key.startswith("performance.")


def differing(coil: Coil) -> dict[tuple[str, str | None], tuple[Statement, ...]]:
    """(key, variant) -> its statements, for every compared key (:func:`_compared`) of which
    the coil's statements of one variant give more than one number."""
    groups: dict[tuple[str, str | None], list[Statement]] = {}
    for s in coil.statements:
        if _compared(s):
            groups.setdefault((s.key, s.variant), []).append(s)
    return {k: tuple(v) for k, v in groups.items() if len({s.value for s in v}) > 1}


def _values_text(statements: Sequence[Statement]) -> str:
    unit = statements[0].unit
    shown = [f"{s.value:g}{' ' + unit if unit else ''} ({s.source})" for s in statements]
    return ", ".join(shown)


def coil_evidence(coil: Coil, open_questions: tuple[str, ...] = ()) -> Evidence:
    """A coil's level from its statements' source classes and differences (see the module's
    text); one reason per difference."""
    classes = set(coil.source_classes)
    reasons: list[str] = []
    spec_differs = False
    for (key, variant), statements in differing(coil).items():
        spec = [s for s in statements if s.source_class in _SPEC_CLASSES]
        of = f"{key}" + (f" ({variant})" if variant else "")
        if len({s.value for s in spec}) > 1:
            spec_differs = True
            reasons.append(f"Documents differ on {of}: {_values_text(spec)}.")
        others = [s for s in statements if s not in spec]
        if others and spec:
            reasons.append(
                f"A measured or compiled {of} differs from the stated one: {_values_text(others)}."
            )
        elif others and not spec:
            reasons.append(f"Measured or compiled values of {of} differ: {_values_text(others)}.")
    if "manufacturer" in classes:
        level = "sources-differ" if spec_differs else "manufacturer"
    elif "regulatory" in classes:
        level = "regulatory"
        reasons.insert(0, "No manufacturer document found states a value of it.")
    else:
        level = "third-party"
        reasons.insert(0, "No manufacturer document or FDA summary found states a value of it.")
    if open_questions:
        n = len(open_questions)
        reasons.append(
            f"{n} open question{'s' if n != 1 else ''} concern{'s' if n == 1 else ''} it."
        )
    return Evidence(level, tuple(reasons), open_questions)
