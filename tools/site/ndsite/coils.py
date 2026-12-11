"""The TMS coils' part of the site: their cards and section of the index, and their pages.

A coil file is a list of statements, each a value as one document states it; the page shows
them one row each, as ``coil_values.csv`` holds them, statements of one key side by side and
differing numbers marked (:func:`ndsite.evidence.differing`). The schematic drawing, its
pictures and 3D view are shown only for a coil that has one, each with the caption that says it
is a schematic, not a field model; for a coil without one the page gives the file's reason.
Published field models are pointed to, never copied: their addresses are links in the text.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from neurodevices.coils import KEYS, Coil, Document, FieldModel, Statement
from neurodevices.coils.frame import FRAME
from neurodevices.coils.spec import Geometry

from . import md
from .common import (
    YES_NO,
    card_data,
    catalog_section,
    chip,
    device_page,
    downloads,
    e,
    evidence_chip,
    glance,
    hero,
    level_line,
    num,
    open_questions,
    reason_html,
    report_link,
    search_text,
    select_filter,
    svg_inline,
    themed_img,
    viewer,
    views,
)
from .data import COILS, Catalogue, CoilEntry
from .evidence import COIL_LEVELS, differing, section_coils
from .pictures import LeadPictures

__all__ = [
    "COIL_PY_EXAMPLES",
    "SCHEMATIC",
    "coil_page",
    "coil_section",
    "document_href",
    "field_model_hrefs",
    "frame_hrefs",
    "general_questions",
]

#: What every coil picture, 3D view and drawing is; on the cards, where the render's own
#: caption is too long.
SCHEMATIC = "Schematic, not a field model"

SHAPES = {
    "figure-of-eight": "Figure-of-eight",
    "circular": "Circular",
    "double-cone": "Double cone",
    "parabolic": "Parabolic",
    "racetrack": "Racetrack",
    "h-coil": "H-coil",
    "twin": "Twin",
}
COOLINGS = {"none": "None", "static": "Heat sink", "liquid": "Liquid", "air": "Air (fans)",
            "": "Not stated"}  # fmt: skip
CLASSES = {
    "manufacturer": "Manufacturer",
    "regulatory": "Regulatory (FDA)",
    "measured": "Measured",
    "compiled": "Compiled",
}
STATUS = {
    "current": "In a current catalogue or on the web site",
    "legacy": "In an earlier catalogue only",
    "unknown": "No manufacturer document found",
}
#: A key's unit as the page prints it (``coil_values.csv`` holds the plain-text unit).
UNITS = {"deg": "°", "mm^2": "mm²", "uH": "µH", "us": "µs", "A/us": "A/µs"}
#: The values tables: group, caption; a key's group is its first part (``face`` keys go with
#: the casing's), :func:`_group_of`.
GROUPS = (
    ("casing", "Casing and face"),
    ("winding", "Winding"),
    ("other", "Other values"),
)
_DRAWN_LABELS = {"wing_spacing": "Wing spacing (centre to centre)",
                 "winding_depth": "Depth of the winding's mid-plane"}  # fmt: skip


def unit_text(unit: str) -> str:
    return UNITS.get(unit, unit)


def _cooling(coil: Coil) -> str:
    return coil.cooling or ""


def _summary(entry: CoilEntry) -> str:
    c = entry.coil
    n = len(c.statements)
    docs = len({s.source for s in c.statements})
    return f"{n} statement{'s' if n != 1 else ''} from {docs} document{'s' if docs != 1 else ''}"


# -- index ----------------------------------------------------------------------------------------


def _card_attrs(entry: CoilEntry) -> dict[str, str]:
    c = entry.coil
    names = [c.name, c.id, c.vendor, *c.models, *c.catalogue_numbers, *entry.keys]
    names.append(SHAPES[c.shape])
    return {
        "id": c.id,
        "name": c.name,
        "vendor": c.vendor,
        "shape": c.shape,
        "cooling": _cooling(c),
        "drawn": "yes" if c.geometry is not None else "no",
        "classes": " ".join(c.source_classes),
        "statements": str(len(c.statements)),
        "ev": entry.evidence.level,
        "oq": "yes" if entry.evidence.open_questions else "no",
        "search": search_text(names),
    }


def _card(entry: CoilEntry, pics: LeadPictures | None) -> str:
    c = entry.coil
    img = themed_img(pics, "thumb", "", f"{c.name}, schematic rendered", "", "card-img")
    if img:
        img += f'<span class="card-schematic">{SCHEMATIC}</span>'
    else:
        none = "No schematic drawing" if c.geometry is None else "No render yet"
        img = f'<span class="card-noimg card-noimg-coil">{none}</span>'
    drawn = chip("Schematic drawing", "kind") if c.geometry is not None else ""
    return (
        f'<li class="card" {card_data(_card_attrs(entry))}><a class="card-link" '
        f'href="{e(entry.page)}"><span class="card-figure">{img}</span>'
        f'<span class="card-body"><span class="card-name">{e(c.name)}</span>'
        f'<span class="card-vendor">{e(c.vendor)}</span>'
        f'<span class="card-meta">{e(SHAPES[c.shape])} · {e(_summary(entry))}</span>'
        f'<span class="card-chips">{drawn}{evidence_chip(entry)}</span></span></a></li>'
    )


def coil_section(cat: Catalogue, pictures: dict[str, LeadPictures]) -> str:
    """The coils' part of the index: facets vendor, type, cooling, drawing, source classes,
    evidence, open question."""
    entries = sorted(cat.coils, key=lambda x: x.name.lower())
    vendors = sorted({x.vendor for x in entries}, key=str.lower)
    shapes = [k for k in SHAPES if any(x.coil.shape == k for x in entries)]
    coolings = [k for k in COOLINGS if any(_cooling(x.coil) == k for x in entries)]
    classes = [k for k in CLASSES if any(k in x.coil.source_classes for x in entries)]
    attrs = [_card_attrs(x) for x in entries]

    def select(
        name: str, label: str, options: Sequence[tuple[str, str]], multi: bool = False
    ) -> str:
        return select_filter(name, label, options, attrs, multi=multi)

    filters = "".join(
        [
            select("vendor", "Manufacturer", [(v, v) for v in vendors]),
            select("shape", "Type", [(k, SHAPES[k]) for k in shapes]),
            select("cooling", "Cooling", [(k, COOLINGS[k]) for k in coolings]),
            select("drawn", "Schematic drawing", YES_NO),
            select("classes", "Source class present", [(k, CLASSES[k]) for k in classes], True),
            select("ev", "Evidence", [(k, v[0]) for k, v in COIL_LEVELS.items()]),
            select("oq", "Open question", YES_NO),
        ]
    )
    sorts = [
        ("name", "Name"),
        ("vendor", "Manufacturer"),
        ("statements", "Statements"),
        ("ev", "Evidence"),
    ]
    n_drawn = sum(x.coil.geometry is not None for x in entries)
    stats = (
        f"<span>{len(entries)} coils</span><span>{len(vendors)} manufacturers</span>"
        f"<span>{n_drawn} with a schematic drawing</span></p>"
        f'<p class="stats levels">{level_line(entries, COIL_LEVELS, COILS)}'
    )
    cards = "".join(_card(x, pictures.get(x.id)) for x in entries)
    return catalog_section(
        COILS, len(entries), stats, filters, sorts, cards, "Name, model or part number…"
    )


# -- links ----------------------------------------------------------------------------------------

_URL_RE = re.compile(r"https?://[^\s,;)]+[^\s,;).:]")


def document_href(doc: Document) -> str | None:
    """Where a document was read, as a link: its URL, a DOI's address; None for a path."""
    if doc.url.startswith(("https://", "http://")):
        return doc.url
    if doc.url.startswith("doi:"):
        return f"https://doi.org/{doc.url[4:]}"
    return None


def _doi_href(reference: str | None) -> str | None:
    if reference and reference.startswith("doi:"):
        return f"https://doi.org/{reference[4:]}"
    return None


def field_model_hrefs(f: FieldModel) -> dict[str, str]:
    """The links a field-model pointer gives: the repository, the file at the commit the
    pointer was read at (GitHub repositories), the reference's DOI."""
    out = {"repository": f.repository}
    if f.commit and f.repository.startswith("https://github.com/"):
        out["file"] = f"{f.repository}/blob/{f.commit}/{f.path}"
    if (doi := _doi_href(f.reference)) is not None:
        out["reference"] = doi
    return out


def frame_hrefs() -> set[str]:
    """The addresses the frame's sources name (SimNIBS's files), each a link on the page."""
    texts = [str(FRAME["axes_source"])] + [str(c["source"]) for c in FRAME["conversions"]]
    return {m.group(0) for t in texts for m in _URL_RE.finditer(t)}


def _link(href: str, text: str | None = None) -> str:
    return f'<a href="{e(href)}" rel="noopener noreferrer">{e(text or href)}</a>'


def _linkify(text: str) -> str:
    """Plain text as HTML, each web address in it a link."""
    out, pos = [], 0
    for m in _URL_RE.finditer(text):
        out.append(e(text[pos : m.start()]))
        out.append(_link(m.group(0)))
        pos = m.end()
    out.append(e(text[pos:]))
    return "".join(out)


# -- coil page ------------------------------------------------------------------------------------


def _label(key: str) -> str:
    meaning = KEYS[key].meaning
    return meaning[0].upper() + meaning[1:]


def _value_html(value: Any) -> str:
    if isinstance(value, float | int) and not isinstance(value, bool):
        return num(value)
    return e(str(value))


def _ordered(entry: CoilEntry, group: str) -> list[dict[str, Any]]:
    """The rows of ``coil_values.csv`` of a group's keys: each key's statements together, keys
    in the order the file first gives them, within a key each variant's together, file order
    otherwise."""
    rows = [r for r in entry.values if _group_of(r["key"]) == group]
    first: dict[str, int] = {}
    variant_first: dict[tuple[str, str | None], int] = {}
    for n, r in enumerate(rows):
        first.setdefault(r["key"], n)
        variant_first.setdefault((r["key"], r["variant"]), n)
    order = sorted(
        range(len(rows)),
        key=lambda n: (
            first[rows[n]["key"]],
            variant_first[(rows[n]["key"], rows[n]["variant"])],
            n,
        ),
    )
    return [rows[n] for n in order]


def _group_of(key: str) -> str:
    head = key.split(".", 1)[0]
    head = "casing" if head == "face" else head
    return head if head in ("casing", "winding", "performance") else "other"


def _values_table(entry: CoilEntry, group: str, caption: str) -> str:
    c = entry.coil
    rows = _ordered(entry, group)
    if not rows:
        return ""
    # coil_values.csv's rows are the file's statements, in order.
    statement: dict[int, Statement] = {
        id(r): s for r, s in zip(entry.values, c.statements, strict=True)
    }
    differ = differing(c)
    body = []
    previous = None
    for r in rows:
        s = statement[id(r)]
        key = r["key"]
        marks = []
        cls = ["stmt"]
        if key != previous:
            cls.append("key-start")
        else:
            cls.append("key-cont")
        previous = key
        group_values = differ.get((key, r["variant"]))
        if group_values is not None:
            cls.append("differs")
            others = ", ".join(
                f"{num(x.value)} {unit_text(x.unit)} ({x.source})" for x in group_values
            )
            marks.append(
                f'<span class="mark differs" title="{e("Stated values: " + others)}">'
                "Sources differ</span>"
            )
        if r["drawing"]:
            cls.append("used")
            marks.append('<span class="mark used" data-col="drawing">Drawing uses this</span>')
        variant = (
            f'<span class="variant">For <span data-col="variant">{e(r["variant"])}</span></span>'
            if r["variant"]
            else ""
        )
        note = f'<span class="note" data-col="note">{e(r["note"])}</span>' if r["note"] else ""
        unit = r["unit"]
        body.append(
            f'<tr class="{" ".join(cls)}" data-key="{e(key)}">'
            f'<th scope="row" class="key"><span class="key-label">{e(_label(key))}</span> '
            f'<code data-col="key">{e(key)}</code></th>'
            f'<td class="value{" num" if KEYS[key].type != "text" else " text"}">'
            f'<span data-col="value">{_value_html(r["value"])}</span>'
            f'{" " if unit else ""}<span class="unit" data-col="unit" data-unit="{e(unit)}">'
            f"{e(unit_text(unit))}</span></td>"
            f'<td class="cls"><span class="cls-{e(s.source_class)}" data-col="source_class">'
            f"{e(r['source_class'])}</span></td>"
            f'<td class="doc"><a href="#doc-{e(r["source"])}" data-col="source">'
            f'{e(r["source"])}</a>, <span data-col="where">{e(r["where"])}</span>'
            f'<q data-col="quote">{e(r["quote"])}</q></td>'
            f'<td class="about">{variant}{note}{"".join(marks)}</td></tr>'
        )
    head = (
        "<thead><tr><th scope=col>Value of</th><th scope=col class=num>Stated</th>"
        "<th scope=col>Source class</th><th scope=col>Document, place, words</th>"
        "<th scope=col>Variant, note</th></tr></thead>"
    )
    return (
        f'<div class="table-wrap"><table class="coil-values coil-{group}">'
        f"<caption>{e(caption)}</caption>{head}<tbody>{''.join(body)}</tbody></table></div>"
    )


def _values(entry: CoilEntry, cat: Catalogue, root: str) -> str:
    c = entry.coil
    used = sum(bool(r["drawing"]) for r in entry.values)
    differ = differing(c)
    intro = (
        '<p class="small">One row per statement: each value as one document states it, with the '
        "class of its source, the place and the words it was read from, as "
        "<code>coil_values.csv</code> holds them. Statements of one value stand together; where "
        "two give different numbers, both stay and the rows are marked <em>Sources differ</em>"
        f"{' (here: ' + str(len(differ)) + ')' if differ else ''}; nothing is merged or averaged."
    )
    if c.geometry is not None:
        intro += f" <em>Drawing uses this</em> marks the {used} values the schematic is drawn from."
    intro += "</p>"
    tables = "".join(_values_table(entry, g, label) for g, label in GROUPS)
    perf = _values_table(entry, "performance", "Performance, as each source states it")
    if perf:
        caveat = cat.coil_texts.get("performance") or (
            "performance values are as each source states them, with its own reference point, "
            "pulse and stimulator: not comparable across vendors"
        )
        perf = (
            '<h3 id="performance">Performance</h3><p class="caveat"><strong>Not comparable '
            f"across vendors.</strong> {e(caveat[0].upper() + caveat[1:])}"
            f"{'' if caveat.endswith('.') else '.'}</p>{perf}"
        )
    return (
        '<section class="block" aria-labelledby="h-values"><h2 id="h-values">Values</h2>'
        f"{intro}{tables}{perf}</section>"
    )


def _sources_html(refs: Sequence[str]) -> str:
    out = []
    for ref in refs:
        doc, _, where = ref.partition(":")
        doc = doc.strip()
        place = f", {e(where.strip())}" if where.strip() else ""
        out.append(f'<a href="#doc-{e(doc)}">{e(doc)}</a>{place}')
    return "; ".join(out)


def _identity(entry: CoilEntry) -> str:
    c = entry.coil
    fields: list[tuple[str, str, str]] = [
        ("models", "Models", ", ".join(c.models)),
        ("catalogue_numbers", "Part numbers", ", ".join(c.catalogue_numbers)),
        ("status", "Status", f"{c.status}: {STATUS[c.status].lower()}"),
        ("shape", "Type", SHAPES[c.shape]),
        ("cooling", "Cooling", COOLINGS[c.cooling] if c.cooling else ""),
        ("sham", "Sham", c.sham or ""),
        ("face", "Head side", c.face or ""),
        ("handle", "Handle", c.handle or ""),
        ("core", "Core", c.core or ""),
        ("stimulators", "Stimulators", ", ".join(c.stimulators)),
    ]
    rows = []
    for key, label, value in fields:
        refs = c.sources.get(key, ())
        shown = e(value) if value else '<span class="small">not stated</span>'
        rows.append(
            f'<tr><th scope="row">{e(label)}</th><td>{shown}</td>'
            f'<td class="small">{_sources_html(refs)}</td></tr>'
        )
    return (
        '<section class="block" aria-labelledby="h-identity"><h2 id="h-identity">What it is</h2>'
        '<div class="table-wrap"><table class="coil-identity"><thead><tr><th scope=col>Field'
        "</th><th scope=col>As stated</th><th scope=col>Source</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
        + (f'<p class="prose">{e(c.note)}</p>' if c.note else "")
        + "</section>"
    )


def _drawing(entry: CoilEntry, cat: Catalogue, svg_text: str | None, root: str) -> str:
    """The schematic: what it is drawn from and by which conventions, and the data sheet; for a
    coil without one, the reason, and the data sheet."""
    c = entry.coil
    svg_dl = next((d for d in entry.downloads if d.folder == "svg"), None)
    link = f' <a href="{root}data/{e(svg_dl.files[0][0])}">Open the SVG</a>.' if svg_dl else ""
    sheet = ""
    if svg_text:
        sheet = f'<div class="drawing">{svg_inline(svg_text, c.name)}</div>'
    if c.geometry is None:
        reason = c.no_geometry or ""
        body = (
            f'<p class="no-geometry"><strong>No schematic drawing.</strong> {e(reason)}'
            f"{'' if reason.endswith('.') else '.'} Nothing is drawn from an estimate; the "
            "values below are all there is.</p>"
        )
        if sheet:
            body += (
                '<details class="sheet"><summary>Data sheet (SVG): the values, field-model '
                f"pointers and frame on one page</summary>{sheet}</details>"
                f'<p class="small">{link.strip()}</p>'
            )
        return (
            '<section class="block" aria-labelledby="h-drawing"><h2 id="h-drawing">Drawing'
            f"</h2>{body}</section>"
        )
    what = cat.coil_texts.get("drawing") or ""
    doc = entry.documents.get(c.drawing_source or "")
    source = (
        f'<a href="#doc-{e(doc.id)}">{e(doc.id)}</a> ({e(doc.title)})'
        if doc
        else e(str(c.drawing_source))
    )
    drawn = "".join(
        f"<li><strong>{e(_DRAWN_LABELS.get(k, k))}: {num(c.drawn_values[k])} mm</strong>, drawn, "
        f"not stated: {reason_html(c.drawn[k], root)}</li>"
        for k in sorted(c.drawn)
    )
    reason = c.drawing_reason
    body = (
        f'<p class="schematic-caption">{SCHEMATIC}'
        f"{': ' + e(what.split(':', 1)[1].strip()) if ':' in what else '.'}</p>"
        f"<p>Drawn from {source}: {e(reason)}{'' if reason.endswith('.') else '.'}</p>"
        + (f'<ul class="drawn">{drawn}</ul>' if drawn else "")
    )
    if sheet:
        body += (
            f'{sheet}<p class="small">The data sheet: top view onto the head side and the section '
            "y = 0 to scale, in mm; a dashed dimension with an italic value and * is drawn, not "
            f"stated.{link}</p>"
        )
    return (
        '<section class="block" aria-labelledby="h-drawing"><h2 id="h-drawing">Schematic '
        f"drawing</h2>{body}</section>"
    )


def _matrix(m: Sequence[Sequence[float]]) -> str:
    rows = "".join("<tr>" + "".join(f"<td>{num(v)}</td>" for v in row) + "</tr>" for row in m)
    return f'<table class="matrix">{rows}</table>'


def _frame(root: str) -> str:
    conversions = "".join(
        f"<li><p><strong>To {e(str(cv['to']))}</strong></p>{_matrix(cv['matrix'])}"
        f'<p class="small">As SimNIBS states it: <code>{e(str(cv["quote"]))}</code>; '
        f"{_linkify(str(cv['source']))}.</p>"
        + (f'<p class="small">{_linkify(str(cv["note"]))}</p>' if cv.get("note") else "")
        + "</li>"
        for cv in FRAME["conversions"]
    )
    origin = reason_html(str(FRAME["origin"]), root)
    return f"""
<section class="block" aria-labelledby="h-frame"><h2 id="h-frame">Coil frame</h2>
<p class="prose">{e(str(FRAME["axes"]))} Lengths in mm. Origin: {origin}</p>
<p class="small">Axes as SimNIBS defines them: {_linkify(str(FRAME["axes_source"]))}.</p>
<details class="frame-conversions"><summary>Conversions to neuronavigation frames, as SimNIBS
states them</summary><ul class="conversions">{conversions}</ul></details>
</section>"""


def _field_models(entry: CoilEntry) -> str:
    c = entry.coil
    intro = (
        '<p class="not-ours"><strong>Not part of this collection.</strong> Pointers to field '
        "models others published, with the file's hash as they publish it. No field model is "
        "copied, converted or traced here, and no drawing is derived from one; each is under "
        "its own licence.</p>"
    )
    if not c.field_models:
        return (
            '<section class="block" aria-labelledby="h-fields"><h2 id="h-fields">Published field '
            'models</h2><p class="small">The file points to no published field model of this '
            "coil.</p></section>"
        )
    items = []
    for f in c.field_models:
        hrefs = field_model_hrefs(f)
        rows: list[tuple[str, str]] = [
            ("Format", e(f.format)),
            ("Licence", e(f.licence)),
            ("Repository", _link(hrefs["repository"])),
            (
                "File",
                f"<code>{e(f.path)}</code>"
                + (f" ({_link(hrefs['file'], 'at the commit read')})" if "file" in hrefs else ""),
            ),
        ]
        if f.commit:
            rows.append(("Commit", f"<code>{e(f.commit)}</code>"))
        if f.sha256:
            rows.append(("sha256", f'<code class="digest">{e(f.sha256)}</code>'))
        if f.bytes:
            rows.append(("Size", f"{f.bytes:,} bytes".replace(",", " ")))
        if f.reference:
            ref = hrefs.get("reference")
            rows.append(("Reference", _link(ref, f.reference) if ref else e(f.reference)))
        if f.unit:
            rows.append(("Unit modelled", e(f.unit)))
        if f.note:
            rows.append(("Note", e(f.note)))
        dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
        items.append(f'<li><p class="fm-project">{e(f.project)}</p><dl class="kv">{dl}</dl></li>')
    return (
        '<section class="block" aria-labelledby="h-fields"><h2 id="h-fields">Published field '
        f'models</h2>{intro}<ul class="field-models">{"".join(items)}</ul></section>'
    )


def _documents(entry: CoilEntry, cat: Catalogue) -> str:
    items = []
    for doc in entry.documents.values():
        href = document_href(doc)
        where = _link(href, doc.url) if href else f"<code>{e(doc.url)}</code>"
        sha = (
            f'<br><span class="small">sha256 of the copy read: <code class="digest">'
            f"{e(doc.sha256)}</code></span>"
            if doc.sha256
            else ""
        )
        note = f'<br><span class="small">{e(doc.note)}</span>' if doc.note else ""
        items.append(
            f'<li id="doc-{e(doc.id)}"><span class="src-kind"><span class="src-n">{e(doc.id)}'
            f"</span> {e(CLASSES[doc.source_class])}</span><span>{e(doc.title)}<br>{where}, "
            f"read {e(doc.accessed)}{sha}{note}</span></li>"
        )
    return (
        '<section class="block" aria-labelledby="h-sources"><h2 id="h-sources">Documents</h2>'
        '<p class="small">Every document the file cites, by its id in the tables. The documents '
        "are cited, not stored here.</p>"
        f'<ol class="sources documents">{"".join(items)}</ol>{report_link(cat, entry)}</section>'
    )


def general_questions(cat: Catalogue) -> list[str]:
    """Headings of the open questions about coils that name no coil (the frame, coils not in
    the collection): on the Evidence page, linked from every coil page."""
    return [h for h, ids in section_coils(cat.open_question_sections).items() if not ids]


def _questions(entry: CoilEntry, cat: Catalogue, root: str) -> str:
    own = open_questions(entry, cat)
    general = general_questions(cat)
    if not general:
        return own
    links = ", ".join(
        f'<a href="{root}evidence.html#{md.slug(h)}">{md.inline(h)}</a>' for h in general
    )
    line = f'<p class="small">Questions about every coil: {links}.</p>'
    if own:
        return own.replace("</section>", f"{line}</section>")
    return (
        '<section class="block" aria-labelledby="h-oq"><h2 id="h-oq">Open questions</h2>'
        f'<p class="small">None concerns this coil alone.</p>{line}</section>'
    )


def _names(entry: CoilEntry) -> str:
    c = entry.coil
    rows = [
        ("Name", e(c.name)),
        ("Id", f"<code>{e(c.id)}</code>"),
        ("Lookup keys", " ".join(f"<code>{e(k)}</code>" for k in entry.keys)),
    ]
    return '<dl class="kv">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"


def _view_box(g: Geometry) -> tuple[tuple[float, float, float], float]:
    """The 3D view's target (the drawing's middle) and distance, mm."""
    c = g.casing
    spans = [0.0]
    if g.outer_diameter is not None:
        spans.append(2 * max((abs(w.offset) for w in g.wings), default=0.0) + g.outer_diameter)
    depth = (g.depth or 0.0) + (g.height or 0.0) / 2
    if c is not None:
        if c.form == "box":
            spans.append(float(c.length or 0.0))
        else:
            spans.append(
                2 * max((abs(w.offset) for w in g.wings), default=0.0) + float(c.diameter or 0.0)
            )
        depth = max(depth, c.thickness)
    return (0.0, 0.0, -depth / 2), 1.9 * max(*spans, 20.0)


def _glance(entry: CoilEntry) -> list[tuple[str, str]]:
    c = entry.coil
    return [
        ("Type", SHAPES[c.shape]),
        ("Cooling", COOLINGS[c.cooling] if c.cooling else "Not stated"),
        ("Statements", _summary(entry)),
        ("Drawing", "Schematic" if c.geometry is not None else "None"),
    ]


def coil_page(
    entry: CoilEntry, pics: LeadPictures | None, cat: Catalogue, svg_text: str | None
) -> str:
    c = entry.coil
    root = "../"
    models = f" · {e(', '.join(c.models))}" if c.models else ""
    drawn = (
        chip("Schematic drawing", "kind") if c.geometry is not None else chip("Not drawn", "kind")
    )
    head = (
        f"<h1>{e(c.name)}</h1>"
        f'<p class="lead-sub">TMS coil, {e(SHAPES[c.shape].lower())}{models} · <code>{e(c.id)}'
        "</code></p>"
        f'<p class="chips">{drawn}{evidence_chip(entry)}</p>'
    )
    caption = entry.schematic
    if c.geometry is not None:
        target, radius = _view_box(c.geometry)
        shown = views(c.name, pics, root, schematic=caption) + viewer(
            entry,
            root,
            target,
            radius,
            "20deg 65deg",
            "It opens on the head side (+z points into the head).",
            caption or f"{SCHEMATIC}.",
        )
        hero_html = hero(entry, pics, root, f"{c.name}: rendered schematic", caption)
    else:
        shown = ""
        reason = c.no_geometry or ""
        hero_html = hero(
            entry,
            None,
            root,
            "",
            none_html=f'<div class="hero-none"><strong>No schematic drawing.</strong> {e(reason)}'
            "</div>",
        )
    digest = cat.family_info.get(COILS.name, {}).get("data_digest")
    data = (
        '<section class="panel" aria-labelledby="h-data"><h2 id="h-data">Data</h2>'
        '<p class="small">Built from the TMS coil files of data digest '
        f'<code class="digest">{e(str(digest))}</code>.</p></section>'
    )
    main = f"""
{_identity(entry)}
{shown}
{_drawing(entry, cat, svg_text, root)}
{_values(entry, cat, root)}
{_field_models(entry)}
{_frame(root)}
{_documents(entry, cat)}
{_questions(entry, cat, root)}
<section class="block" aria-labelledby="h-names"><h2 id="h-names">Names</h2>{_names(entry)}
</section>"""
    aside = (
        '<section class="panel" aria-labelledby="h-dl"><h2 id="h-dl">Downloads</h2>'
        f"{downloads(entry, pics, cat, root)}</section>{data}"
    )
    return device_page(
        entry,
        cat,
        head=head,
        hero_html=hero_html,
        glance_html=glance(_glance(entry)),
        main=main,
        aside=aside,
        description=f"{c.name} ({c.vendor}): TMS coil, {SHAPES[c.shape].lower()}; every stated "
        "value with its source"
        + (", a schematic drawing and 3D files." if c.geometry is not None else "."),
    )


#: The Python page's coil examples, as :data:`ndsite.pages.PY_EXAMPLES`: each with ``run``
#: runs as written in a build folder (``tests/test_site.py``).
COIL_PY_EXAMPLES: tuple[tuple[str, str, str, bool], ...] = (
    (
        "Find a coil and list its statements",
        "<p>Every value is a statement of one document; <code>values(key)</code> gives all of a "
        "key's, side by side, and <code>used</code> says which the schematic is drawn from.</p>",
        """from neurodevices.coils import find_coil

coil = find_coil("MagVenture C-B60")  # by name, id, model or part number
print(coil.id, coil.shape, coil.source_classes)
for s in coil.values("winding.height"):  # two documents, two values: both kept
    print(s.value, s.unit, s.source_class, s.source, s.where, repr(s.quote), coil.used(s))
print(find_coil("BrainsWay H1 coil").no_geometry)  # why a coil has no drawing
""",
        True,
    ),
    (
        "Without the package",
        "<p><code>coils/tables/coil_values.csv</code> holds one row per statement.</p>",
        """import csv

with open("coils/tables/coil_values.csv", newline="", encoding="utf-8") as f:
    rows = [r for r in csv.DictReader(f) if r["coil_id"] == "magventure_c_b60"]
for r in rows:
    if r["key"] == "winding.height":
        print(r["value"], r["unit"], r["source_class"], r["source"], r["where"], r["drawing"])
""",
        True,
    ),
    (
        "The schematic as meshes",
        "<p>Needs numpy. Millimetres, in the coil frame: the casing from z = −thickness to the "
        "head-side surface z = 0. A schematic, not a field model.</p>",
        """from neurodevices.coils import find_coil
from neurodevices.coils.mesh import coil_mesh

coil = find_coil("MagVenture C-B60")
for part in coil_mesh(coil):  # the winding rings by wing, then the casing
    print(part.kind, part.index, part.vertices.min(axis=0), part.vertices.max(axis=0))
""",
        True,
    ),
    (
        "GLB with trimesh",
        "<p>Metres, as every GLB; scale by 1000 for millimetres.</p>",
        """import trimesh

scene = trimesh.load("coils/export/glb/magventure_c_b60.glb")  # winding rings and casing
mesh = scene.to_geometry()
mesh.apply_scale(1000.0)  # metres to millimetres
print(mesh.bounds)  # the 165 x 85 mm casing, z from -19 to 0
""",
        True,
    ),
)
