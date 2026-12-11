"""The cortical arrays' part of the site: their cards and section of the index, and their pages.

Every value shown comes from the array file, as ``neurodevices.grids.tables`` writes it into
``arrays.csv`` and ``array_contacts.csv``. Each dimension says where it comes from: stated, with
the file's sources for it; drawn, not stated, with the convention the file names; or computed
from the values above it (``neurodevices.grids.drawing.drawn_keys_of`` says which drawn values a
dimension depends on).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from neurodevices.grids import CorticalArray
from neurodevices.grids.drawing import drawn_keys_of

from .common import (
    YES_NO,
    card_data,
    catalog_section,
    chip,
    device_page,
    downloads,
    drawing,
    e,
    evidence_chip,
    glance,
    hero,
    level_line,
    num,
    num_cell,
    open_questions,
    reason_html,
    report_link,
    search_text,
    select_filter,
    source_items,
    themed_img,
    viewer,
    views,
)
from .data import ARRAYS, ArrayEntry, Catalogue
from .evidence import ARRAY_LEVELS, DRAWN_LABELS
from .pictures import LeadPictures

__all__ = ["ARRAY_PY_EXAMPLES", "array_page", "array_section"]

KINDS = {"strip": "Strip", "grid": "Grid"}


def contacts_text(entry: ArrayEntry) -> str:
    a = entry.array
    n = a.num_contacts
    text = f"{n} contact{'s' if n != 1 else ''}"
    if a.layout.rows > 1 or a.layout.back:
        text += f", {a.layout.rows} × {a.layout.cols}"
        if a.layout.back:
            text += " per face"
    return text


# -- index ----------------------------------------------------------------------------------------


def _card_attrs(entry: ArrayEntry) -> dict[str, str]:
    a = entry.array
    names = [a.name, a.id, a.vendor, *a.models, *entry.keys, KINDS[a.kind]]
    return {
        "id": a.id,
        "name": a.name,
        "vendor": a.vendor,
        "kind": a.kind,
        "contacts": str(a.num_contacts),
        "pitch": repr(float(a.layout.pitch)),
        "ev": entry.evidence.level,
        "oq": "yes" if entry.evidence.open_questions else "no",
        "search": search_text(names),
    }


def _card(entry: ArrayEntry, pics: LeadPictures | None) -> str:
    a = entry.array
    img = themed_img(pics, "thumb", "", f"{a.name}, rendered", "", "card-img")
    if not img:
        img = '<span class="card-noimg card-noimg-array" aria-hidden="true"></span>'
    return (
        f'<li class="card" {card_data(_card_attrs(entry))}><a class="card-link" '
        f'href="{e(entry.page)}"><span class="card-figure">{img}</span>'
        f'<span class="card-body"><span class="card-name">{e(a.name)}</span>'
        f'<span class="card-vendor">{e(a.vendor)}</span>'
        f'<span class="card-meta">{e(contacts_text(entry))} · {num(a.layout.pitch)} mm '
        "pitch</span>"
        f'<span class="card-chips">{chip(KINDS[a.kind], "kind")}{evidence_chip(entry)}'
        "</span></span></a></li>"
    )


def array_section(cat: Catalogue, pictures: dict[str, LeadPictures]) -> str:
    """The arrays' part of the index: facets vendor, kind, contacts, pitch, evidence."""
    entries = sorted(cat.arrays, key=lambda x: x.name.lower())
    vendors = sorted({x.vendor for x in entries}, key=str.lower)
    counts = sorted({x.array.num_contacts for x in entries})
    pitches = sorted({x.array.layout.pitch for x in entries})
    attrs = [_card_attrs(x) for x in entries]

    def select(name: str, label: str, options: Sequence[tuple[str, str]]) -> str:
        return select_filter(name, label, options, attrs)

    filters = "".join(
        [
            select("vendor", "Manufacturer", [(v, v) for v in vendors]),
            select("kind", "Kind", list(KINDS.items())),
            select("contacts", "Contacts", [(str(c), str(c)) for c in counts]),
            select("pitch", "Pitch", [(repr(float(p)), f"{num(p)} mm") for p in pitches]),
            select("ev", "Evidence", [(k, v[0]) for k, v in ARRAY_LEVELS.items()]),
            select("oq", "Open question", YES_NO),
        ]
    )
    sorts = [
        ("name", "Name"),
        ("vendor", "Manufacturer"),
        ("contacts", "Contacts"),
        ("pitch", "Pitch"),
        ("ev", "Evidence"),
    ]
    n_strip = sum(x.array.kind == "strip" for x in entries)
    stats = (
        f"<span>{len(entries)} arrays</span><span>{len(vendors)} manufacturers</span>"
        f"<span>{n_strip} strips, {len(entries) - n_strip} grids</span></p>"
        f'<p class="stats levels">{level_line(entries, ARRAY_LEVELS, ARRAYS)}'
    )
    cards = "".join(_card(x, pictures.get(x.id)) for x in entries)
    return catalog_section(
        ARRAYS, len(entries), stats, filters, sorts, cards, "Name or model number…"
    )


# -- array page -----------------------------------------------------------------------------------

#: The dimension table: ``arrays.csv`` column, label, unit. A row whose value is empty is left
#: out (``row_pitch`` on a strip, ``cover`` where the disc is not wider than its opening).
DIMENSION_ROWS: tuple[tuple[str, str, str], ...] = (
    ("num_contacts", "Contacts", ""),
    ("num_back", "Of them on the sheet's back", ""),
    ("rows", "Rows", ""),
    ("cols", "Places per row", ""),
    ("pitch", "Pitch along a row", "mm"),
    ("row_pitch", "Pitch between rows", "mm"),
    ("order", "Numbering order", ""),
    ("next_row", "Next row towards", ""),
    ("exposed_diameter", "Exposed diameter", "mm"),
    ("disc_diameter", "Disc diameter", "mm"),
    ("exposed_area", "Exposed area", "mm²"),
    ("contact_thickness", "Disc thickness", "mm"),
    ("cover", "Cover over the disc's rim", "mm"),
    ("contact_material", "Contact material", ""),
    ("sheet_thickness", "Sheet thickness", "mm"),
    ("sheet_material", "Sheet material", ""),
    ("width", "Outline width (x)", "mm"),
    ("length", "Outline length (y)", "mm"),
    ("corner_radius", "Corner radii", "mm"),
    ("outline_area", "Outline area", "mm²"),
)

#: ``arrays.csv`` column -> the quantity of the drawing (``drawn_keys_of``) it is.
_QUANTITY = {
    "pitch": "pitch",
    "row_pitch": "row_pitch",
    "order": "layout",
    "next_row": "next_row",
    "exposed_diameter": "exposed_diameter",
    "disc_diameter": "disc_diameter",
    "exposed_area": "exposed_area",
    "contact_thickness": "contact_thickness",
    "cover": "cover",
    "sheet_thickness": "sheet_thickness",
    "width": "sheet_width",
    "length": "sheet_length",
    "corner_radius": "corner_radius",
    "outline_area": "sheet_area",
}


def _file_key(a: CorticalArray, column: str) -> str | None:
    """The array file's key whose sources back the column; None for a computed value."""
    outline = (
        "sheet.size" if a.sheet.size is not None else "sheet.outline" if a.sheet.outline else None
    )
    keys: dict[str, str | None] = {
        "num_contacts": "layout.rows",
        "num_back": "layout.back",
        "rows": "layout.rows",
        "cols": "layout.cols",
        "pitch": "layout.pitch",
        "row_pitch": "layout.row_pitch",
        "order": "layout.order",
        "next_row": "layout.next_row",
        "exposed_diameter": "contact.exposed_diameter",
        "disc_diameter": "contact.diameter" if a.contact.diameter is not None else None,
        "exposed_area": "contact.exposed_area" if a.contact.exposed_area is not None else None,
        "contact_thickness": "contact.thickness",
        "cover": "contact.cover",
        "contact_material": "contact.material",
        "sheet_thickness": "sheet.thickness",
        "sheet_material": "sheet.material",
        "width": outline,
        "length": outline,
        "corner_radius": "sheet.corner_radius" if a.sheet.corner_radius is not None else None,
        "outline_area": None,
    }
    return keys[column]


def _computed(a: CorticalArray, column: str) -> str:
    """How a value the file does not give is computed."""
    if column == "disc_diameter":
        return "The exposed diameter: no disc diameter is stated."
    if column == "exposed_area":
        return "A disc of the exposed diameter."
    if column == "outline_area":
        return "From the outline; rounded corners as quarter circles."
    if column in ("width", "length"):
        return "From the stated margin round the contacts."
    if column == "corner_radius":
        return "The file gives no radius: square corners."
    return "Computed from the values above."


def _refs(items: Sequence[str], numbers: dict[str, int]) -> str:
    return " ".join(f'<a href="#src-{numbers[i]}">[{numbers[i]}]</a>' for i in items)


def _bound_text(a: CorticalArray, key: str) -> str:
    low, high = a.bounds.get(key, (None, None))
    parts = [
        f"at least {num(low)} mm" if low is not None else "",
        f"at most {num(high)} mm" if high is not None else "",
    ]
    return ", ".join(p for p in parts if p)


def basis(a: CorticalArray, column: str, numbers: dict[str, int], root: str) -> tuple[str, str]:
    """Where a dimension comes from: (``stated``, ``drawn`` or ``computed``, HTML)."""
    quantity = _QUANTITY.get(column)
    drawn = drawn_keys_of(a, quantity) if quantity else []
    if drawn:
        notes = []
        for key in drawn:
            text = f"{DRAWN_LABELS.get(key, key)}: {a.drawn[key]}"
            note = reason_html(text if text.endswith(".") else text + ".", root)
            if bound := _bound_text(a, key):
                note += f" Stated: {e(bound)} {_refs(a.sources_of(key), numbers)}."
            notes.append(note)
        return "drawn", (
            '<span class="basis-tag drawn">Drawn, not stated</span> ' + " ".join(notes)
        )
    stated = _file_key(a, column)
    if stated is None:
        return "computed", f'<span class="basis-tag">Computed</span> {e(_computed(a, column))}'
    sources = a.sources_of(stated)
    if not sources:
        return "computed", '<span class="basis-tag">No source recorded</span>'
    return "stated", f'<span class="basis-tag stated">Stated</span> {_refs(sources, numbers)}'


def _value(column: str, value: Any) -> str:
    if column == "corner_radius":
        return num(list(value))
    return num(value)


def _dimension_table(entry: ArrayEntry, numbers: dict[str, int], root: str) -> str:
    a = entry.array
    rows = []
    for column, label, unit in DIMENSION_ROWS:
        value = entry.row.get(column)
        if value is None or value == "" or (column == "num_back" and not value):
            continue
        kind, how = basis(a, column, numbers, root)
        unit_html = f' <span class="unit">{unit}</span>' if unit else ""
        mark = "*" if kind == "drawn" else ""
        exact = _value(column, value)
        shown, exact_attr = exact, ""
        if isinstance(value, float) and len(exact) > 8:  # as num_cell: four decimals shown
            shown, exact_attr = num(value, 4), f' data-exact="{exact}" title="{exact}"'
        rows.append(
            f'<tr class="basis-{kind}"><th scope="row">{e(label)}</th>'
            f'<td class="num"{exact_attr}>{shown}{mark}{unit_html}</td>'
            f'<td class="basis">{how}</td></tr>'
        )
    head = (
        "<thead><tr><th scope=col>Dimension</th><th scope=col class=num>Value</th>"
        "<th scope=col>Where it comes from</th></tr></thead>"
    )
    return (
        f'<div class="table-wrap"><table class="spec array-spec">{head}<tbody>{"".join(rows)}'
        "</tbody></table></div>"
    )


#: ``array_contacts.csv`` column -> the contact table's header.
CONTACT_COLUMNS = (
    ("contact", "Contact", ""),
    ("row", "Row", ""),
    ("col", "Column", ""),
    ("x", "x", "mm"),
    ("y", "y", "mm"),
    ("z", "z", "mm"),
    ("face", "Face", ""),
    ("tail", "Tail", ""),
)


def _contact_table(entry: ArrayEntry) -> str:
    """Every contact, cell for cell as ``array_contacts.csv`` holds it; the row, column and
    tail columns only where the file gives them."""
    columns = [
        c
        for c in CONTACT_COLUMNS
        if c[0] not in ("row", "col", "tail") or any(r[c[0]] is not None for r in entry.contacts)
    ]
    head = "".join(
        f"<th scope=col{' class=num' if unit else ''}>{e(label)}"
        + (f" <span class=unit>{unit}</span>" if unit else "")
        + "</th>"
        for _, label, unit in columns
    )
    body = []
    for c in entry.contacts:
        cells = []
        for key, _, unit in columns:
            if key == "contact":
                cells.append(f"<th scope=row>{c[key]}</th>")
            elif unit:
                cells.append(num_cell(c[key]))
            else:
                cells.append(f"<td>{e(num(c[key]))}</td>")
        body.append(f"<tr class=face-{e(str(c['face']))}>{''.join(cells)}</tr>")
    return (
        '<div class="table-wrap"><table class="contacts array-contacts"><thead>'
        f"<tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


_ORDER_TEXT = {
    "rows": "along each row from contact 1's end, row after row",
    "rows-serpentine": "along the first row, back along the second, and so on",
    "columns": "across the rows, one column after the other",
    "columns-serpentine": "down the first column, up the second, and so on",
}


def _numbering(entry: ArrayEntry, root: str) -> str:
    """How the numbers run, the frame, which side the drawing shows."""
    a = entry.array
    lay = a.layout
    if lay.order is not None:
        runs = f"The numbers run {_ORDER_TEXT[lay.order]}"
        if lay.next_row is not None:
            runs += f"; the next row lies towards {lay.next_row.replace('-', '−')}"
        runs += "."
    else:
        runs = "Each contact's position is listed in the file, contact 1 first."
    for key in ("layout.next_row", "layout.positions", "layout.row_pitch"):
        if key in a.drawn:
            runs += f" {DRAWN_LABELS[key]}: drawn, not stated; {reason_html(a.drawn[key], root)}"
            runs += "" if runs.endswith(".") else "."
    back = ""
    if lay.back:
        nums = ", ".join(str(n) for n in lay.back)
        back = (
            f" Contacts {nums} lie on the sheet's back and face +z (z = sheet thickness); the "
            "drawing shows them dashed, their numbers in brackets."
        )
    return (
        f'<p class="small">Numbered as the manufacturer numbers them. {runs}{back} Positions in '
        "the array's own frame, mm: contact 1 at the origin, +x towards the next contact of its "
        "row, the contact faces in z = 0 facing −z (the brain), the sheet towards +z. The "
        "drawing's view A shows the contact side, the side that faces the brain, with +x to the "
        "right and +y down. A long value is shown to four decimals; its tooltip and "
        "<code>array_contacts.csv</code> give it exactly.</p>"
    )


def _sources(entry: ArrayEntry, cat: Catalogue, items: list[str]) -> str:
    a = entry.array
    cites: dict[str, list[str]] = {}
    for key, values in a.sources.items():
        for item in values:
            cites.setdefault(item, []).append(key)
    out = (
        '<p class="small">Numbered as the dimension table cites them; each backs the values '
        "named under it.</p>"
        f'<ol class="sources numbered">{source_items(items, numbered=True)}</ol>'
    )
    backs = "".join(
        f'<li><a href="#src-{n}">[{n}]</a> {", ".join(f"<code>{e(k)}</code>" for k in cites[i])}'
        "</li>"
        for n, i in enumerate(items, start=1)
    )
    out += (
        '<details class="backs"><summary>Which source backs which value</summary>'
        f"<ul>{backs}</ul></details>"
    )
    if a.note:
        out += f'<h3>Note</h3><p class="prose">{e(a.note)}</p>'
    return out + report_link(cat, entry)


def _names(entry: ArrayEntry) -> str:
    a = entry.array
    rows = [
        ("Name", e(a.name)),
        ("Id", f"<code>{e(a.id)}</code>"),
        ("Models", ", ".join(f"<code>{e(m)}</code>" for m in a.models) or "none listed"),
        ("Lookup keys", " ".join(f"<code>{e(k)}</code>" for k in entry.keys)),
    ]
    return '<dl class="kv">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"


def _glance(entry: ArrayEntry) -> list[tuple[str, str]]:
    a = entry.array
    row = entry.row

    def drawn(column: str) -> str:
        return " (drawn)" if drawn_keys_of(a, _QUANTITY[column]) else ""

    return [
        ("Contacts", contacts_text(entry)),
        ("Pitch", f"{num(a.layout.pitch)} mm"),
        ("Exposed contact", f"⌀ {num(row['exposed_diameter'])} mm{drawn('exposed_diameter')}"),
        ("Outline", f"{num(row['width'])} × {num(row['length'])} mm{drawn('width')}"),
    ]


def array_page(
    entry: ArrayEntry, pics: LeadPictures | None, cat: Catalogue, svg_text: str | None
) -> str:
    a = entry.array
    root = "../"
    items = list(dict.fromkeys(i for values in a.sources.values() for i in values))
    numbers = {item: n for n, item in enumerate(items, start=1)}
    x0, x1, y0, y1 = a.outline.bounds
    target = ((x0 + x1) / 2, (y0 + y1) / 2, a.sheet.thickness / 2)
    radius = 1.9 * max(x1 - x0, y1 - y0, 10.0)
    two_sided = chip("Two-sided", "kind") if a.layout.back else ""
    models = f" · {e(', '.join(a.models))}" if a.models else ""
    head = (
        f"<h1>{e(a.name)}</h1>"
        f'<p class="lead-sub">Cortical {e(a.kind)}{models} · <code>{e(a.id)}</code></p>'
        f'<p class="chips">{chip(KINDS[a.kind], "kind")}{two_sided}{evidence_chip(entry)}</p>'
    )
    caption = (
        "Dimensions in mm, to the scale printed on the drawing. View A shows the contact side "
        "(the side that faces the brain); a dashed dimension with an italic value and * is "
        "drawn, not stated, and the legend gives its convention."
    )
    digest = cat.family_info.get(ARRAYS.name, {}).get("data_digest")
    data = (
        '<section class="panel" aria-labelledby="h-data"><h2 id="h-data">Data</h2>'
        '<p class="small">Built from the cortical array files of data digest '
        f'<code class="digest">{e(str(digest))}</code>.</p></section>'
    )
    main = f"""
{views(a.name, pics, root, entry.illustration)}
{viewer(entry, root, target, radius, "200deg 65deg", "It opens on the contact side.")}
{drawing(entry, svg_text, root, caption)}
<section class="block" aria-labelledby="h-dims"><h2 id="h-dims">Dimensions</h2>
<p class="small">Each value as the array file gives it and the tables in the downloads hold it.
A value marked * is not stated by the manufacturer: the file draws it by the convention named
beside it.</p>
{_dimension_table(entry, numbers, root)}</section>
<section class="block" aria-labelledby="h-contacts"><h2 id="h-contacts">Contacts</h2>
{_numbering(entry, root)}{_contact_table(entry)}</section>
<section class="block" aria-labelledby="h-sources"><h2
id="h-sources">Sources</h2>{_sources(entry, cat, items)}</section>
{open_questions(entry, cat)}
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
        hero_html=hero(entry, pics, root, f"{a.name}: rendered view"),
        glance_html=glance(_glance(entry)),
        main=main,
        aside=aside,
        description=f"{a.name} ({a.vendor}): cortical {a.kind}, {contacts_text(entry)}, "
        "dimensions, drawing and 3D files.",
    )


#: The Python page's array examples, as :data:`ndsite.pages.PY_EXAMPLES`: each with ``run``
#: runs as written in a build folder (``tests/test_site.py``).
ARRAY_PY_EXAMPLES: tuple[tuple[str, str, str, bool], ...] = (
    (
        "Find an array",
        "",
        """from neurodevices.grids import find_array

array = find_array("FG20C-SP10X-000")  # by name, id or model number
print(array.id, array.kind, array.num_contacts, array.layout.pitch)
print(array.coords_mm[:2])  # contact centres, mm: contact 1 at the origin
print(dict(array.drawn))    # the values drawn, not stated, with their conventions
""",
        True,
    ),
    (
        "Without the package",
        "<p><code>grids/arrays.json</code> holds every array's numbers; an array is found by "
        "name the way a lead is.</p>",
        """import json
import re

with open("grids/arrays.json", encoding="utf-8") as f:
    index = json.load(f)
key = re.sub(r"[^a-z0-9]+", "_", "FG20C-SP10X-000".lower()).strip("_")
array = next(item for item in index["arrays"] if key in item["keys"])
print(array["id"], array["layout"]["rows"], array["layout"]["cols"])
""",
        True,
    ),
    (
        "Place it on measured contacts",
        "<p><code>fit_array</code> moves the flat array rigidly onto measured contact "
        "positions (any two or more, least squares, never mirrored); <code>conform_array</code> "
        "draws it bent through them. The positions here are made up: the grid laid on a sphere "
        "of 60 mm radius, its contacts facing the sphere's centre.</p>",
        """import numpy as np
from neurodevices.grids import find_array
from neurodevices.grids.place import conform_array, fit_array

array = find_array("FG20C-SP10X-000")
flat = np.asarray(array.coords_mm)
mid = flat.mean(axis=0)
centre = mid - [0.0, 0.0, 60.0]  # contacts face -z, towards the centre
dx, dy = flat[:, 0] - mid[0], flat[:, 1] - mid[1]
measured = flat.copy()
measured[:, 2] = centre[2] + np.sqrt(60.0**2 - dx**2 - dy**2)

fit = fit_array(array, measured)  # every contact, in order
print(f"rigid fit: RMS {fit.rms_mm:.2f} mm, side {fit.side}")
bent = conform_array(array, measured, toward=centre)
print(np.abs(bent.coords_mm - measured).max() < 1e-6)  # each contact where it was measured
print(f"largest stretch between neighbours: {np.abs(bent.stretch).max():.1%}")
""",
        True,
    ),
    (
        "GLB with trimesh",
        "<p>Metres, as every GLB; scale by 1000 for millimetres.</p>",
        """import trimesh

scene = trimesh.load("grids/export/glb/adtech_fg20c_sp10x.glb")  # one node per part
mesh = scene.to_geometry()
mesh.apply_scale(1000.0)  # metres to millimetres
print(mesh.bounds)  # the outline in x and y, the sheet from z = 0 up
""",
        True,
    ),
)
