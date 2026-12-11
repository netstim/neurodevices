"""The site's HTML, written as strings. Every link is relative to the page."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from . import md
from .arrays import ARRAY_PY_EXAMPLES, array_page, array_section
from .coils import COIL_PY_EXAMPLES, SCHEMATIC, coil_page, coil_section
from .common import (
    NEW_DEVICE_FORM,
    REPORT_FORM,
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
    issue_form,
    layout,
    level_line,
    num,
    num_cell,
    open_questions,
    report_link,
    search_text,
    select_filter,
    size,
    source_items,
    source_link,
    themed_img,
    viewer,
    views,
)
from .data import (
    ARRAYS,
    COILS,
    FORMAT_ORDER,
    LEADS,
    Catalogue,
    Entry,
    Family,
    LeadEntry,
    _format_folder,
    family_formats,
    missing_devices,
    release_path,
    written_for,
)
from .evidence import ARRAY_LEVELS, COIL_LEVELS, LEVELS, reader_text
from .pictures import LeadPictures, picture_folder
from .release import archive_name, group_of

__all__ = [
    "about_page",
    "array_page",
    "coil_page",
    "evidence_page",
    "formats_page",
    "index_page",
    "lead_page",
    "python_page",
    "search_text",
    "size",
    "source_link",
]


# -- helpers ------------------------------------------------------------------------------------


def contacts_text(entry: LeadEntry) -> str:
    n = entry.lead.num_contacts
    levels = entry.row.get("num_levels")
    text = f"{n} contact{'s' if n != 1 else ''}"
    if entry.lead.directional and levels:
        text += f" on {levels} levels"
    return text


# -- index ----------------------------------------------------------------------------------------


def _card_attrs(entry: LeadEntry) -> dict[str, str]:
    lead = entry.lead
    row = entry.row
    v3 = entry.leaddbs3
    names = [lead.name, lead.id, lead.vendor, lead.group, *entry.keys, entry.ossdbs_name or ""]
    names += [v3["matfname"] if v3["in_3_2_1"] else "", v3["name_3_2_1"] or ""]
    names += [entry.diode_solver or ""]
    search = search_text(names)
    attrs: dict[str, str] = {
        "id": lead.id,
        "name": lead.name,
        "vendor": lead.vendor,
        "group": lead.group,
        "contacts": str(lead.num_contacts),
        "dir": "yes" if lead.directional else "no",
        "oss": "yes" if entry.ossdbs_name else "no",
        "v3": "yes" if entry.leaddbs3["in_3_2_1"] else "no",
        "ev": entry.evidence.level,
        "oq": "yes" if entry.evidence.open_questions else "no",
        "diam": repr(float(row["lead_diameter"])),
        "span": repr(float(row["array_span"])),
        "search": search,
    }
    return attrs


def _card(entry: LeadEntry, pics: LeadPictures | None) -> str:
    lead = entry.lead
    row = entry.row
    img = themed_img(pics, "thumb", "", f"{lead.name}, rendered", "", "card-img")
    if not img:
        img = '<span class="card-noimg" aria-hidden="true"></span>'
    badges = chip("Directional", "dir") if lead.directional else ""
    return (
        f'<li class="card" {card_data(_card_attrs(entry))}><a class="card-link" '
        f'href="{e(entry.page)}"><span class="card-figure">{img}</span>'
        f'<span class="card-body"><span class="card-name">{e(lead.name)}</span>'
        f'<span class="card-vendor">{e(lead.vendor)}</span>'
        f'<span class="card-meta">{e(contacts_text(entry))}'
        f" · ⌀ {num(row['lead_diameter'])} mm</span>"
        f'<span class="card-chips">{badges}{evidence_chip(entry)}</span></span></a></li>'
    )


def _lead_section(cat: Catalogue, pictures: dict[str, LeadPictures]) -> str:
    entries = sorted(cat.entries, key=lambda x: x.lead.name.lower())
    vendors = sorted({x.lead.vendor for x in entries}, key=str.lower)
    groups = sorted({x.lead.group for x in entries}, key=str.lower)
    counts = sorted({x.lead.num_contacts for x in entries})
    n_dir = sum(x.lead.directional for x in entries)
    attrs = [_card_attrs(x) for x in entries]

    def select(name: str, label: str, options: Sequence[tuple[str, str]]) -> str:
        return select_filter(name, label, options, attrs)

    filters = "".join(
        [
            select("vendor", "Manufacturer", [(v, v) for v in vendors]),
            select("group", "Group", [(g, g) for g in groups]),
            select("contacts", "Contacts", [(str(c), str(c)) for c in counts]),
            select("dir", "Directional", YES_NO),
            select("oss", "OSS-DBS class", YES_NO),
            select("v3", "In Lead-DBS 3.2.1", YES_NO),
            select("ev", "Evidence", [(k, v[0]) for k, v in LEVELS.items()]),
            select("oq", "Open question", YES_NO),
        ]
    )
    sorts = [
        ("name", "Name"),
        ("vendor", "Manufacturer"),
        ("contacts", "Contacts"),
        ("diam", "Diameter"),
        ("span", "Array length"),
        ("ev", "Evidence"),
    ]
    stats = (
        f"<span>{len(entries)} leads</span><span>{len(vendors)} manufacturers</span>"
        f"<span>{n_dir} directional</span></p>"
        f'<p class="stats levels">{level_line(entries, LEVELS, LEADS)}'
    )
    cards = "".join(_card(x, pictures.get(x.id)) for x in entries)
    return catalog_section(
        LEADS, len(entries), stats, filters, sorts, cards, "Name or model number…"
    )


def index_page(cat: Catalogue, pictures: dict[str, LeadPictures]) -> str:
    """The catalogue: one section per family, a switch between them (with scripts; without,
    the sections follow each other and the switch jumps to them)."""
    sections = {
        LEADS: lambda: _lead_section(cat, pictures),
        ARRAYS: lambda: array_section(cat, pictures),
        COILS: lambda: coil_section(cat, pictures),
    }
    parts = [sections[f]() for f in cat.families]
    n = {f.name: len(cat.of(f)) for f in cat.families}
    switch = ""
    if len(cat.families) > 1:
        links = "".join(
            f'<a href="#{f.pages}" data-family="{f.pages}">{e(f.label)} '
            f'<span class="n">{n[f.name]}</span></a>'
            for f in cat.families
        )
        switch = f'<nav class="family-switch" aria-label="Device family">{links}</nav>'
    what = family_counts(cat)
    coils = (
        " A TMS coil's file lists every value with its document; where the manufacturer states "
        "the casing and the winding, a schematic is drawn from them, not a field model."
        if COILS in cat.families
        else ""
    )
    body = f"""
<section class="intro">
<h1>Device catalogue</h1>
<p class="lede">Specifications of {what}, one reviewed file per model with its sources. The
renders, drawings, tables and 3D files are generated from those files.{coils}</p>
{switch}
</section>
{"".join(parts)}
"""
    return layout(
        "Device catalogue – NeuroDevices",
        body,
        "",
        "index.html",
        cat,
        f"Specifications of {what}, with their sources, renders, drawings and 3D files.",
        scripts=("assets/index.js",),
    )


def family_counts(cat: Catalogue) -> str:
    """The families of the site in words, with their counts: "102 deep brain stimulation and
    stereo-EEG leads, 31 cortical strips and grids (ECoG) and 37 TMS coils"."""
    n = {f.name: len(cat.of(f)) for f in cat.families}
    words = {
        "leads": f"{n.get('leads', 0)} deep brain stimulation, stereo-EEG and research leads",
        "grids": f"{n.get('grids', 0)} cortical strips and grids (ECoG)",
        "coils": f"{n.get('coils', 0)} TMS coils",
    }
    items = [words[f.name] for f in cat.families]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# -- lead page ------------------------------------------------------------------------------------

_DIM_ROWS = (
    ("num_contacts", "Contacts", ""),
    ("num_levels", "Levels", ""),
    ("tip_is_contact", "Tip is a contact", ""),
    ("tip_length", "Tip length", "mm"),
    ("contact_length", "Contact length", "mm"),
    ("contact_spacing", "Spacing, edge to edge", "mm"),
    ("lead_diameter", "Lead diameter", "mm"),
    ("contact_diameter", "Contact diameter", "mm"),
    ("tip_diameter", "Tip diameter", "mm"),
    ("gap_diameter", "Diameter between contacts", "mm"),
    ("array_start", "Array start (from tip)", "mm"),
    ("array_end", "Array end (from tip)", "mm"),
    ("array_span", "Array span", "mm"),
    ("segment_arc", "Segment arc", "°"),
    ("marker_position", "Marker position (from tip)", "mm"),
    ("marker_start", "Marker start (from tip)", "mm"),
    ("marker_end", "Marker end (from tip)", "mm"),
)


def _dimension_table(entry: LeadEntry) -> str:
    rows = []
    for key, label, unit in _DIM_ROWS:
        value = entry.row.get(key)
        if value is None or value == "":
            continue
        unit_html = f' <span class="unit">{unit}</span>' if unit else ""
        rows.append(
            f'<tr><th scope="row">{e(label)}</th><td class="num">{num(value)}{unit_html}</td></tr>'
        )
    return f'<table class="spec">{"".join(rows)}</table>'


def _contact_table(entry: LeadEntry) -> str:
    head = (
        "<tr><th scope=col>Contact</th><th scope=col>Level</th><th scope=col>Kind</th>"
        "<th scope=col class=num>From <span class=unit>mm</span></th>"
        "<th scope=col class=num>To <span class=unit>mm</span></th>"
        "<th scope=col class=num>Diameter <span class=unit>mm</span></th>"
        "<th scope=col class=num>Azimuth <span class=unit>°</span></th>"
        "<th scope=col class=num>Arc <span class=unit>°</span></th>"
        "<th scope=col class=num>Area <span class=unit>mm²</span></th>"
        "<th scope=col class=num>x <span class=unit>mm</span></th>"
        "<th scope=col class=num>y <span class=unit>mm</span></th>"
        "<th scope=col class=num>z <span class=unit>mm</span></th></tr>"
    )
    body = []
    for c in entry.contacts:
        cells = "".join(
            num_cell(c[k])
            for k in ("z0", "z1", "diameter", "azimuth", "arc", "area", "x", "y", "z")
        )
        body.append(
            f"<tr><th scope=row>{c['contact']}</th><td>{c['level']}</td><td>{e(c['kind'])}</td>"
            f"{cells}</tr>"
        )
    return (
        '<div class="table-wrap"><table class="contacts"><thead>'
        f"{head}</thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _azimuth_text(entry: LeadEntry) -> str:
    """The one azimuth convention of the page, stated where a segment has one."""
    if not any(c.get("azimuth") not in (None, "") for c in entry.contacts):
        return ""
    return (
        " Azimuth: a segment's centre angle about the axis, from +x towards +y, −180° to 180° "
        "(+y is 90°), as in <code>contacts.csv</code>; the drawing's developed view spans "
        "−90° to 270°, the same angles with those below −90° counted on past 180°."
    )


def _cannula_text(entry: LeadEntry) -> str:
    """A cannula is modelled as a lead: say what its contacts are."""
    if "cannula" not in entry.lead.group.lower():
        return ""
    return (
        '<p class="small">This is an infusion cannula, not an electrode. Its “contacts” are the '
        "cannula's metal sections as the lead file models them, so that tools that read every "
        "lead alike can place it; they do not stimulate or record.</p>"
    )


def _sources(entry: LeadEntry, cat: Catalogue) -> str:
    lead = entry.lead
    if not lead.source:
        items = '<li class="none">The lead file names no source.</li>'
    else:
        items = source_items(lead.source)
    out = f'<ul class="sources">{items}</ul>'
    if lead.marker_source:
        out += f'<h3>Marker</h3><p class="prose">{e(lead.marker_source)}</p>'
    if lead.note:
        out += f'<h3>Note</h3><p class="prose">{e(lead.note)}</p>'
    return out + report_link(cat, entry)


_CHANGE_KEYS = {"z": "z", "facing": "faces contact", "arc": "arc", "edge": "edge",
                "taper": "taper"}  # fmt: skip
_CHANGE_UNITS = {"z": " mm", "arc": "°", "edge": "°"}


def _plain(value: Any, key: str = "") -> str:
    """A value of the change log as plain text: numbers as the site prints them, a z range as
    ``from–to``, with the key's unit."""
    unit = _CHANGE_UNITS.get(key, "")
    if isinstance(value, list | tuple):
        if key == "z" and len(value) == 2:
            return "–".join(_plain(v) for v in value) + unit
        if key == "arc" and len(value) == 2:  # a tapered piece: its arc at z0, at z1
            return " to ".join(_plain(v, key) for v in value)
        return ", ".join(_plain(v, key) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{_CHANGE_KEYS.get(k, k)} {_plain(v, k)}" for k, v in value.items())
    if isinstance(value, int | float) and not isinstance(value, bool):
        return num(value) + unit
    return str(value)


def change_value(value: Any) -> str:
    """A parsed old or new value of a ``data-changes.md`` row as HTML: ``unset``, a text, a number,
    or a list of marker pieces, one line each."""
    if value is None:
        return "<em>unset</em>"
    if isinstance(value, str):
        return f"<q>{e(value)}</q>"
    if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
        lines = "".join(f"<li>{e(_plain(v))}</li>" for v in value)
        return f'<ol class="pieces">{lines}</ol>'
    return e(_plain(value))


def _corrections(entry: LeadEntry) -> str:
    out = []
    corr = entry.leaddbs3["correction"]
    if corr:
        facts = [
            f"Lead diameter: 3.2.1 states {num(corr['v3_lead_diameter'])} mm, "
            f"this file {num(corr['lead_diameter'])} mm."
            if corr["v3_lead_diameter"] != corr["lead_diameter"]
            else None,
            f"3.2.1's mesh is drawn at {num(corr['v3_mesh_diameter'])} mm."
            if "v3_mesh_diameter" in corr
            else None,
            f"Tip {num(corr['shift_mm'])} mm longer than in 3.2.1: every contact, marker point "
            "and the marker position sit that much higher."
            if "shift_mm" in corr
            else None,
            f"Contacts and mesh turned {num(corr['roll_deg'])}° about the axis against 3.2.1's."
            if "roll_deg" in corr
            else None,
            f"3.2.1 states a tip diameter of {num(corr['v3_tip_diameter'])} mm."
            if "v3_tip_diameter" in corr
            else None,
        ]
        lis = "".join(f"<li>{e(t)}</li>" for t in facts if t)
        if "contact_from" in corr:
            pairs = ", ".join(f"{k}←{j}" for k, j in enumerate(corr["contact_from"], start=1))
            lis += (
                "<li>Contacts renumbered (this file's contact ← 3.2.1's): "
                f'<span class="mono">{e(pairs)}</span>.</li>'
            )
        out.append(
            f'<p class="prose">{e(corr["reason"][0].upper() + corr["reason"][1:])}.</p>'
            f"<ul>{lis}</ul>"
        )
    if entry.changes:
        items = "".join(
            f'<li><p class="change-head"><code>{e(r["field"])}</code>'
            f'<span class="small">{e(r["date"])}</span></p>'
            f'<p class="prose">{md.inline(r["reason"])}</p>'
            f'<dl class="change-values"><dt>Before</dt><dd>{change_value(r["old"])}</dd>'
            f"<dt>After</dt><dd>{change_value(r['new'])}</dd></dl></li>"
            for r in entry.changes
        )
        out.append(
            "<h3>Recorded changes</h3><p class=small>From the repository's change log: values "
            "changed on purpose after the import from Lead-DBS 4.0's registry.</p>"
            f'<ul class="changes">{items}</ul>'
        )
    if entry.ossdbs_overrides:
        lis = "".join(
            f"<li><code>{e(p)}</code>: {e(reason)} <span class=small>({e(src)})</span></li>"
            for p, (reason, src) in sorted(entry.ossdbs_overrides.items())
        )
        out.append(f"<h3>Sent to OSS-DBS instead of its default</h3><ul>{lis}</ul>")
    if not out:
        if entry.leaddbs3["in_3_2_1"]:
            return '<p class="prose">The record lists no correction relative to Lead-DBS 3.2.1.</p>'
        return '<p class="prose">Lead-DBS 3.2.1 does not have this model.</p>'
    return "".join(out)


def _names(entry: LeadEntry) -> str:
    lead = entry.lead
    v3 = entry.leaddbs3
    rows = [
        ("Name", e(lead.name)),
        ("Id", f"<code>{e(lead.id)}</code>"),
        ("Lookup keys", " ".join(f"<code>{e(k)}</code>" for k in entry.keys)),
        (
            "OSS-DBS class",
            f"<code>{e(entry.ossdbs_name)}</code>" if entry.ossdbs_name else "none",
        ),
    ]
    if v3["in_3_2_1"]:
        v3_text = f"<code>{e(v3['matfname'])}</code>"
        if v3["name_3_2_1"]:
            v3_text += f", shown as “{e(v3['name_3_2_1'])}”"
        rows.append(("Lead-DBS 3.2.1", v3_text))
    else:
        rows.append(("Lead-DBS 3.2.1", "not in 3.2.1"))
    if entry.diode_solver:
        rows.append(("DiODe solver (Lead-DBS)", f"<code>{e(entry.diode_solver)}</code>"))
    return '<dl class="kv">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"


def lead_page(
    entry: LeadEntry, pics: LeadPictures | None, cat: Catalogue, svg_text: str | None
) -> str:
    lead = entry.lead
    root = "../"
    row = entry.row
    mid = (float(row["array_start"]) + float(row["array_end"])) / 2
    span = max(float(row["array_span"]), 4 * float(row["lead_diameter"]), 4.0)
    badges = chip("Directional", "dir") if lead.directional else ""
    head = (
        f"<h1>{e(lead.name)}</h1>"
        f'<p class="lead-sub">{e(lead.group)} · <code>{e(lead.id)}</code></p>'
        f'<p class="chips">{badges}{evidence_chip(entry)}</p>'
    )
    main = f"""
{views(lead.name, pics, root)}
{viewer(entry, root, (0.0, 0.0, mid), span * 1.6)}
{drawing(entry, svg_text, root, "Dimensions in mm, to the scale printed on the drawing.")}
<section class="block" aria-labelledby="h-dims"><h2
id="h-dims">Dimensions</h2>{_dimension_table(entry)}
<p class="small">Values from the lead file, printed as the tables in the downloads hold
them.</p></section>
<section class="block" aria-labelledby="h-contacts"><h2 id="h-contacts">Contacts</h2>
<p class="small">Numbered as the manufacturer numbers them, distal first. Positions in the lead's
own frame: tip at z = 0, z growing towards the
shaft{", +y towards the orientation marker" if lead.directional else ""}.{_azimuth_text(entry)}
A long value is shown to four decimals; its tooltip and <code>contacts.csv</code> give it
exactly.</p>
{_cannula_text(entry)}{_contact_table(entry)}</section>
<section class="block" aria-labelledby="h-sources"><h2
id="h-sources">Sources</h2>{_sources(entry, cat)}</section>
<section class="block" aria-labelledby="h-corr"><h2 id="h-corr">Corrections relative to Lead-DBS
3.2.1</h2>{_corrections(entry)}</section>
{open_questions(entry, cat)}
<section class="block" aria-labelledby="h-names"><h2 id="h-names">Names in
tools</h2>{_names(entry)}</section>"""
    aside = (
        '<section class="panel" aria-labelledby="h-dl"><h2 id="h-dl">Downloads</h2>'
        f"{downloads(entry, pics, cat, root)}</section>"
    )
    return device_page(
        entry,
        cat,
        head=head,
        hero_html=hero(entry, pics, root, f"{lead.name}: rendered view of the distal end"),
        glance_html=glance(
            [
                ("Contacts", contacts_text(entry)),
                ("Diameter", f"{num(row['lead_diameter'])} mm"),
                ("Contact length", f"{num(row['contact_length'])} mm"),
                ("Array span", f"{num(row['array_span'])} mm"),
            ]
        ),
        main=main,
        aside=aside,
        description=f"{lead.name} ({lead.vendor}): {contacts_text(entry)}, dimensions, drawing "
        "and 3D files.",
    )


# -- other pages --------------------------------------------------------------------------------


def _archives(cat: Catalogue) -> str:
    """In ``link`` mode: the release's archives, per family one per format and one per look of
    pictures."""
    if cat.downloads != "link" or not cat.download_base:
        return ""
    version = str(cat.build_info.get("neurodevices_version"))
    groups = []
    for family in cat.families:
        devices = cat.of(family)
        folders = sorted(
            {group_of(release_path(p)) for x in devices for d in x.downloads for p, _ in d.files}
        )
        index = group_of(family.index)
        looks = sorted(
            {group_of(picture_folder(f.look, family) + "/x") for x in devices for f in x.renders}
        )
        groups += [*folders, index, *looks]
    items = "".join(
        f'<li><a href="{e(cat.download_base)}/{e(archive_name(version, g))}">'
        f"{e(archive_name(version, g))}</a></li>"
        for g in dict.fromkeys(groups)
    )
    arrays = (
        " The cortical arrays' archives are named <code>-grids-…</code>, their files under "
        "<code>grids/</code>; <code>-grids-index</code> holds <code>grids/arrays.json</code>."
        if ARRAYS in cat.families
        else ""
    )
    if COILS in cat.families:
        arrays += (
            " The TMS coils' are named <code>-coils-…</code>, their files under "
            "<code>coils/</code>; <code>-coils-index</code> holds <code>coils/coils.json</code>. "
            "No archive holds a field model: the coil pages only point to them."
        )
    return (
        '<section class="block" id="archives"><h2>Archives</h2><p class="small">Each format, '
        "and the pictures of each look, as one zip archive of the release per device family, "
        f'with <a href="{e(cat.download_base)}/SHA256SUMS">SHA256SUMS</a>. The archive '
        "<code>-index</code> holds <code>leads.json</code>, <code>placement_cases.json</code> "
        f"and <code>manifest.json</code>.{arrays}</p>"
        f'<ul class="collection">{items}</ul></section>'
    )


def _format_rows(cat: Catalogue, family: Family) -> str:
    """One row per format the family's devices have files of, or the manifest names."""
    present = Counter(d.folder for x in cat.of(family) for d in x.downloads)
    folders = [f for f in FORMAT_ORDER if f in present] + sorted(
        f for f in present if f not in FORMAT_ORDER
    )
    status = {_format_folder(f): f for f in cat.manifest.get("formats", [])}
    own = family_formats(family)
    folders += [f for f in FORMAT_ORDER if f in status and f not in folders and f in own]
    undrawn = len(cat.family_info.get(family.name, {}).get("no_geometry") or [])
    rows = []
    for folder in folders:
        label, what, opens = family.info(folder)
        fmt = status.get(folder)
        count = str(present[folder])
        missing = missing_devices(fmt, family) if fmt is not None else {}
        if fmt is not None and not written_for(fmt, family) and not present[folder]:
            note = fmt.get("note") or (
                fmt.get("status") if fmt.get("status") != "written" else f"not for {family.many}"
            )
            count = f"not built: {note}"
        elif missing:
            n = len(missing)
            count += (
                f" ({n} {family.one if n == 1 else family.many} without a file: see their pages)"
            )
        elif undrawn and folder != "svg":
            count += f" ({undrawn} without a schematic drawing have none)"
        rows.append(
            f"<tr><th scope=row>{e(label)}</th><td>{e(what)}</td><td>{e(opens)}</td>"
            f"<td class=num>{e(count)}</td></tr>"
        )
    return "".join(rows)


_FRAMES = {
    "leads": "in the lead's own frame: tip at the origin, axis along +z",
    "grids": "in the array's own frame: contact 1 at the origin, the contact faces in z = 0 "
    "facing −z (the brain), +x along contact 1's row",
    "coils": "in the coil frame: z into the head, y away from the handle, the origin at the "
    "centre of the casing's head-side surface. The mesh formats hold the schematic drawing (a "
    "schematic, not a field model), for a coil that has one; no STEP or Gmsh file is written "
    "for coils",
}


def formats_page(cat: Catalogue) -> str:
    tables = "".join(
        f"""
<section class="block" id="formats-{f.pages}"><h2>Per {e(f.one)}</h2>
<p class="small">Millimetres, {e(_FRAMES[f.name])}.</p>
<div class="table-wrap"><table class="formats"><thead><tr><th>Format</th><th>What it
is</th><th>Opens in</th><th
class=num>{e(f.label)}</th></tr></thead><tbody>{_format_rows(cat, f)}</tbody></table></div>
</section>"""
        for f in cat.families
    )
    known = {p: w for f in cat.families for p, w in f.collection}
    coll = "".join(
        f'<li><a href="data/{e(p)}" download>{e(p)}</a><span class="size">{size(n)}</span>'
        f"<span class=small>{e(known.get(p, what))}</span></li>"
        for p, what, n in cat.collection
    )
    body = f"""
<section class="intro"><h1>Formats</h1>
<p class="lede">Every file is built from the same device files by <code>python -m
neurodevices.build</code>; two builds of the same data are byte-identical. All lengths are
millimetres, each device in its own frame; the GLB files alone are in metres, glTF's
unit.</p></section>
{tables}
<p class="small">Each device's page lists its files with their sizes. The build's
<code>manifest.json</code> says which formats were not built and why; a format missing here was
not asked for.</p>
{_archives(cat)}
<section class="block"><h2>Whole collection</h2><ul class="collection">{coll}</ul></section>
<section class="block spec-doc"><h2>Specification</h2>
<p class="small">The repository's <code>docs/formats.md</code>, as it was when this site was
built.</p>
{md.render(cat.formats_md, heading_offset=1)}</section>
"""
    return layout("Formats – NeuroDevices", body, "", "formats.html", cat, "File formats.")


def _levels(
    entries: Sequence[Entry], levels: dict[str, tuple[str, str]], family: Family, listed: str
) -> str:
    """Each level with its meaning, how many devices have it and (but for ``listed`` levels'
    complement) which."""
    by_level: dict[str, list[Entry]] = {k: [] for k in levels}
    for x in sorted(entries, key=lambda x: x.name.lower()):
        by_level[x.evidence.level].append(x)
    out = []
    for k, (label, meaning) in levels.items():
        n = len(by_level[k])
        names = ", ".join(f'<a href="{e(x.page)}">{e(x.name)}</a>' for x in by_level[k])
        shown = f'<p class="lead-list">{names}</p>' if names and k not in listed else ""
        out.append(
            f'<div class="level ev-{k}"><h4>{chip(label, f"ev ev-{k}")} <span class="count-n">'
            f"{n} {family.one if n == 1 else family.many}</span></h4><p>{e(meaning)}</p>"
            f"{shown}</div>"
        )
    return "".join(out)


def _lead_levels(cat: Catalogue) -> str:
    return f"""
<section class="block" id="leads-levels"><h2>Leads</h2>
<p class="prose">Each lead shows how well its numbers are backed: one of three levels, derived
from the text of its record by the rule below.</p>
{_levels(cat.entries, LEVELS, LEADS, "none-recorded")}
<h3>How the level is derived</h3>
<p class="prose">The level is computed from the text of the lead's record, the same way for every
lead; nobody assigns it by hand. The record's fields read are <code>source</code> (the list of
sources), <code>note</code> and <code>marker_source</code>.</p>
<ol class="prose">
<li><strong>Lead-DBS 3.2.1 only</strong> when <code>source</code> is empty. The record's rule is
then that the geometry is the one Lead-DBS 3.2.1 shipped.</li>
<li>Otherwise <strong>Partly secondary</strong> when <code>source</code>, <code>note</code> or
<code>marker_source</code> contains “Lead-DBS” (also “LeadDBS”), “OSS-DBS”, “mesh”, “personal
communication” or “pers. comm.” (in any letter case), or when an open question below concerns
the lead.</li>
<li>Otherwise <strong>No secondary origin recorded</strong>: <code>source</code> names at least
one source and none of the three fields names another origin.</li>
</ol>
<p class="prose">The rule reads words, not meaning, and nobody has checked the values one by one
against the sources: “No secondary origin recorded” says what the record's wording shows, not
that each value was verified. A note that only mentions Lead-DBS 3.2.1, for example to say a
value differs from it, makes a lead “Partly secondary”, so the level can be stricter than a
reading of the record would be. The lead page lists which field triggered it.</p>
<p class="prose"><strong>Open question</strong>, shown next to the level, names the questions
below that concern the lead.</p></section>"""


def _array_levels(cat: Catalogue) -> str:
    decisions = "".join(
        f'<div class="decision" id="{n.lower()}"><h4>{e(n)}. {e(title)}</h4>'
        f'<p class="prose">{md.inline(text)}</p></div>'
        for n, (title, text) in cat.decisions.items()
    )
    return f"""
<section class="block" id="arrays-levels"><h2>Cortical arrays</h2>
<p class="prose">An array file states each value with its source, or marks it as drawn, not
stated: a value the manufacturer's documents leave out and a drawing or a 3D model needs, given
with the convention used to draw it. Each array's level says what of it is drawn.</p>
{_levels(cat.arrays, ARRAY_LEVELS, ARRAYS, "")}
<h3>How the level is derived</h3>
<p class="prose">The level is computed from the array file's drawn values, the same way for
every array; the worst that applies wins.</p>
<ol class="prose">
<li><strong>Layout partly drawn</strong> when the pitch between rows, the side the next row lies
on (which way the numbers run) or the contact positions are drawn.</li>
<li>Otherwise <strong>Layout stated; contact face drawn</strong> when the exposed contact
diameter is drawn (from a stated disc diameter or a stated area).</li>
<li>Otherwise <strong>Layout stated; outline or thickness drawn</strong> when any other value is
drawn: the outline or where the contacts sit in it, the corner radii, the sheet's or a disc's
thickness, the cover over a disc's rim, a tail.</li>
<li>Otherwise <strong>Every dimension stated</strong>.</li>
</ol>
<p class="prose">A stated value is one the file gives a source for; nobody has checked each
against its source again for this page. Where a manufacturer states only a bound (“&lt; 0.8
mm”), the value is drawn at the bound and the bound is shown. An open question about an array
is shown next to its level and does not change it: the level says what is drawn, the question
what is in doubt (for example two documents that state different thicknesses). Every array's
page lists each drawn value with its convention, and its dimension table marks each value as
stated, with its sources, or drawn.</p>
<h3 id="conventions">Drawing conventions</h3>
<p class="prose">The conventions the array files draw by, chosen once for every manufacturer;
an array's page links each drawn value to its convention.</p>
{decisions}
</section>"""


def _coil_levels(cat: Catalogue) -> str:
    decisions = "".join(
        f'<div class="decision" id="{n.lower()}"><h4>{e(n)}. {e(title)}</h4>'
        f'<p class="prose">{md.inline(text)}</p></div>'
        for n, (title, text) in cat.coil_decisions.items()
    )
    n_differ = sum(1 for x in cat.coils if any("Documents differ" in r for r in x.evidence.reasons))
    return f"""
<section class="block" id="coils-levels"><h2>TMS coils</h2>
<p class="prose">A coil file is a list of statements: each value as one document states it, with
the class of the document. <strong>Manufacturer</strong>: the maker's catalogue, data sheet or
web page. <strong>Regulatory</strong>: an FDA 510(k) summary, written by the applicant.
<strong>Measured</strong>: a paper that measured one unit. <strong>Compiled</strong>: a table
compiled from other sources. Two documents that disagree give two statements, listed side by
side; nothing is merged or averaged. Each coil's level says which classes state its values and
whether the documents that specify the product agree.</p>
{_levels(cat.coils, COIL_LEVELS, COILS, "")}
<h3>How the level is derived</h3>
<p class="prose">The level is computed from the coil file's statements, the same way for every
coil.</p>
<ol class="prose">
<li><strong>Third-party only</strong> when no statement comes from the manufacturer or an FDA
summary.</li>
<li>Otherwise <strong>FDA summaries; no manufacturer document</strong> when none comes from the
manufacturer.</li>
<li>Otherwise <strong>Manufacturer-stated; documents differ</strong> when two manufacturer or
FDA statements give different numbers for one dimension: a number of the casing, the head side
or the winding, of the same model variant ({n_differ} of the coils here).</li>
<li>Otherwise <strong>Manufacturer-stated</strong>.</li>
</ol>
<p class="prose">A measured or compiled value that differs from a stated one is shown next to it,
marked, and named on the coil's page; it does not change the level, since one unit measured is
not the product's specification. Performance values are not compared at all: each source states
them with its own reference point, pulse and stimulator, so they are not comparable across
vendors, and often not across one vendor's catalogues. Texts as printed (an outline, a number of
turns) are listed, not compared. An open question is shown next to the level and does not change
it.</p>
<p class="prose">The schematic drawing takes every value from one manufacturer document, named on
the coil's page; each value no document states is drawn by a convention below and marked as
drawn, not stated. {sum(x.coil.geometry is not None for x in cat.coils)} of the
{len(cat.coils)} coils have a drawing; the others' pages say why not.</p>
<h3 id="coil-conventions">Conventions of the coil drawings</h3>
<p class="prose">Chosen once for every coil; a coil's page links each drawn value to its
convention. The drawing is a schematic, not a field model.</p>
{decisions}
</section>"""


def _oq_devices(cat: Catalogue, heading: str) -> str:
    """Links to the devices an open question concerns."""
    found = [x for x in cat.devices() if heading in x.evidence.open_questions]
    if not found:
        return ""
    links = ", ".join(f'<a href="{e(x.page)}">{e(x.name)}</a>' for x in found)
    return f'<p class="small oq-devices">Concerns: {links}</p>'


def evidence_page(cat: Catalogue) -> str:
    # The sections only: the file's preamble is addressed to contributors.
    oq_sections = "".join(
        f'<h3 id="{md.slug(title)}">{md.inline(title)}</h3>{_oq_devices(cat, title)}'
        f"{md.render(reader_text(text), heading_offset=2)}"
        for title, text in cat.open_question_sections.items()
    )
    parts = {LEADS: _lead_levels, ARRAYS: _array_levels, COILS: _coil_levels}
    sections = "".join(parts[f](cat) for f in cat.families)
    body = f"""
<section class="intro"><h1>Evidence</h1>
<p class="lede">Each device shows how well its numbers are backed: a level derived from its
record by the rule of its family below, the same way for every device.</p></section>
{sections}
<section class="block spec-doc"><h2>Open
questions</h2><p class="small">Values stay as they are until a source settles them.</p>
{oq_sections}</section>
"""
    return layout("Evidence – NeuroDevices", body, "", "evidence.html", cat, "Evidence levels.")


#: The Python page's examples: (heading, text before the code (HTML), code, run). Each one with
#: ``run`` runs as written in a build folder (``tests/test_site.py`` runs them on its build).
PY_EXAMPLES: tuple[tuple[str, str, str, bool], ...] = (
    (
        "Find a lead",
        "",
        """from neurodevices.leads import contact_spans, find_lead
from neurodevices.leads.consumers import ossdbs_names

lead = find_lead("Medtronic 3389")  # by name, id, or an old vendor name
print(lead.template.coords_mm)      # contact centres, mm, in the lead's own frame
print(contact_spans(lead))          # (z0, z1) of each level, mm
print(ossdbs_names()[lead.id])      # Medtronic3389Custom
""",
        True,
    ),
    (
        "Build every format",
        "",
        """python -m neurodevices.build out/            # leads.json, meshes, exports, tables
python -m neurodevices.build out/ --formats glb,svg
python -m neurodevices.build --list-formats
""",
        False,
    ),
    (
        "Without the package",
        "<p><code>leads.json</code> holds every lead's numbers; any JSON reader will do. To find "
        "a lead by a saved name, normalize the name and look it up among the leads' "
        "<code>keys</code>. The examples below run in a build folder; in the release archives "
        "the files lie without the <code>export/</code> folder.</p>",
        """import json
import re

with open("leads.json", encoding="utf-8") as f:
    index = json.load(f)
key = re.sub(r"[^a-z0-9]+", "_", "Medtronic 3389".lower()).strip("_")
lead = next(item for item in index["leads"] if key in item["keys"])
print(lead["id"])
""",
        True,
    ),
    (
        "GLB with trimesh",
        "<p>glTF's unit is the metre: the GLB's root node scales the millimetre coordinates by "
        "0.001, and readers apply it. Scale by 1000 to get millimetres back.</p>",
        """import trimesh

scene = trimesh.load("export/glb/medtronic_3389.glb")  # a Scene, one node per part
mesh = scene.to_geometry()  # all parts in one mesh, in metres
mesh.apply_scale(1000.0)    # metres to millimetres
print(mesh.bounds)          # tip at z = 0, the shaft cut at z = 70
""",
        True,
    ),
    (
        "VTP with VTK",
        "<p>Millimetres; cell arrays <code>part</code>, <code>kind</code>, <code>index</code> "
        'and <code>outer</code> (<a href="formats.html">Formats</a>).</p>',
        """from vtkmodules.vtkIOXML import vtkXMLPolyDataReader

reader = vtkXMLPolyDataReader()
reader.SetFileName("export/vtp/medtronic_3389.vtp")
reader.Update()
poly = reader.GetOutput()
print(poly.GetNumberOfCells(), poly.GetBounds())
part = poly.GetCellData().GetArray("part")  # the part of each triangle
""",
        True,
    ),
    (
        "GIFTI with nibabel, OBJ with meshio",
        "<p>Millimetres. meshio reads the OBJ (one cell block per part); it does not read "
        "VTK's XML PolyData.</p>",
        """import meshio
import nibabel

coords, faces = nibabel.load("export/gifti/medtronic_3389.surf.gii").agg_data()
labels = nibabel.load("export/gifti/medtronic_3389.label.gii").agg_data()
obj = meshio.read("export/obj/medtronic_3389.obj")
print(coords.shape, faces.shape, labels.shape, len(obj.cells))
""",
        True,
    ),
)


def python_page(cat: Catalogue) -> str:
    def blocks(examples: Sequence[tuple[str, str, str, bool]]) -> str:
        return "".join(
            f"<h3>{e(heading)}</h3>{intro}<pre><code>{e(code.rstrip())}</code></pre>"
            for heading, intro, code, _ in examples
        )

    arrays = ""
    if ARRAYS in cat.families:
        arrays = (
            '<section class="block prose" id="arrays"><h2>Cortical arrays</h2>'
            "<p>The array files load the same way, from <code>neurodevices.grids</code>; "
            "placing an array on measured contacts needs numpy.</p>"
            f"{blocks(ARRAY_PY_EXAMPLES)}</section>"
        )
    if COILS in cat.families:
        arrays += (
            '<section class="block prose" id="coils"><h2>TMS coils</h2>'
            "<p>The coil files load from <code>neurodevices.coils</code> (standard library); "
            "the schematic's meshes need numpy.</p>"
            f"{blocks(COIL_PY_EXAMPLES)}</section>"
        )
    body = f"""
<section class="intro"><h1>Using it from Python</h1>
<p class="lede">The device files ship in the <code>neurodevices</code> package with a loader that
needs only the standard library (Python 3.11+).</p></section>
<section class="block prose"><h2>Install</h2>
<p>The package is not on PyPI yet. From a checkout of the repository:</p>
<pre><code>pip install .</code></pre>
</section>
<section class="block prose" id="leads"><h2>Leads</h2>
{blocks(PY_EXAMPLES)}
</section>
{arrays}
<p><a href="formats.html">Formats</a> describes each file.</p>
"""
    return layout("Python – NeuroDevices", body, "", "python.html", cat, "Using the package.")


def published(base: str | None) -> bool:
    """False for a placeholder address: a host under ``.invalid`` (RFC 2606) or ``example.*``."""
    if not base:
        return False
    host = (urlsplit(base).hostname or "").lower()
    return not (host.endswith(".invalid") or host == "invalid" or host.startswith("example."))


def _about_downloads(cat: Catalogue) -> str:
    if cat.downloads == "copy":
        return (
            "<h2>Downloads</h2><p>Every file of the build is part of this copy of the site, "
            'under <code>data/</code>; see <a href="formats.html">Formats</a>.</p>'
        )
    if cat.downloads == "none":
        return (
            "<h2>Downloads</h2><p>This copy of the site holds only the files its pages show "
            "(the 3D models, the drawings and the tables); the other formats are not part of "
            "it.</p>"
        )
    base = cat.download_base or ""
    state = (
        ""
        if published(base)
        else '<p class="placeholder">The release is <strong>not yet published</strong>: the '
        "download links point to a placeholder address and do not work yet.</p>"
    )
    return (
        "<h2>Downloads</h2><p>This site holds the files its pages show (the 3D models, the "
        "drawings and the tables). The other formats are downloaded from the release at "
        f"<code>{e(base)}</code>: each format's files in a folder of its name, and each as "
        'one zip archive (see <a href="formats.html#archives">Formats</a>).</p>' + state
    )


def _about_report(cat: Catalogue) -> str:
    report = issue_form(cat, REPORT_FORM)
    new_device = issue_form(cat, NEW_DEVICE_FORM)
    repo = e(cat.repo_url)
    state = (
        ""
        if published(cat.repo_url)
        else '<p class="placeholder">The repository address is a <strong>placeholder</strong>: '
        "these links do not work yet.</p>"
    )
    return (
        f'<p>Report it in the repository\'s issue tracker with the form <a href="{e(report)}" '
        'rel="noopener noreferrer">Wrong or missing value</a>; ask for a model the collection '
        f'lacks with the form <a href="{e(new_device)}" rel="noopener noreferrer">New device</a>. '
        f'The <a href="{repo}/blob/HEAD/CONTRIBUTING.md" rel="noopener noreferrer">contributing '
        "guide</a> says which sources count. Each device's page links to the form with its id "
        "filled in.</p>" + state
    )


def _about_cite(cat: Catalogue) -> str:
    if cat.doi:
        out = (
            f'<p>DOI: <a href="https://doi.org/{e(cat.doi)}" rel="noopener noreferrer">'
            f"{e(cat.doi)}</a></p>"
        )
    else:
        out = '<p class="placeholder">DOI: <strong>not yet assigned</strong>.</p>'
    return out + (
        f'<p>The repository\'s <a href="{e(cat.repo_url)}/blob/HEAD/CITATION.cff" '
        'rel="noopener noreferrer">CITATION.cff</a> gives the citation in a form reference '
        "managers read.</p>"
    )


def _about_arrays(cat: Catalogue) -> str:
    if ARRAYS not in cat.families:
        return ""
    return """
<h2>Cortical arrays</h2>
<p>Each cortical array (an ECoG strip or grid) is a plain-text file of its contact layout,
contacts and sheet, flat, as the manufacturer's catalogue, instructions for use or FDA summary
state them, each value with its source. Where a document leaves out a value a drawing needs (the
sheet's outline or thickness, a disc's thickness), the file draws it by a named convention and
says so; each array's page marks those values, and its <a
href="evidence.html#arrays-levels">evidence level</a> says what of it is drawn.</p>
<p>What the array pictures, the 3D view and the drawings add:</p>
<ul>
<li>Colours: the contacts in the leads' metal, the sheet in the leads' insulation colour. They
show which part is which, not the product's real colours.</li>
<li>Flat: the array is drawn flat, as the file describes it. On the brain it bends; a picture
drawn bent is marked as an illustration, with a caption that says what it shows.</li>
<li>Outline, corners and thicknesses the manufacturer does not state are drawn by the
conventions on the <a href="evidence.html#conventions">Evidence page</a>.</li>
<li>The exposed contact face is drawn flush with the sheet; no document gives a recess.</li>
<li>The cables (tails), the neck where they leave the sheet, and the print on the sheet are not
drawn.</li>
</ul>"""


def _about_coils(cat: Catalogue) -> str:
    if COILS not in cat.families:
        return ""
    return f"""
<h2>TMS coils</h2>
<p>Each TMS coil is a plain-text file of statements: every value as one document states it,
with the class of the document (manufacturer, FDA summary, a measurement of one unit, a compiled
table), the page and the words it was read from. Documents that disagree are kept side by side,
and performance values, each stated with its own reference point, pulse and stimulator, are not
comparable across vendors. The coil's <a href="evidence.html#coils-levels">evidence level</a>
says which classes state its values and whether they agree.</p>
<p>What the coil pictures, the 3D view and the drawings show is
<strong>{SCHEMATIC.lower()}</strong>:</p>
<ul>
<li>Drawn only where one manufacturer document states the casing and the winding together; a
coil whose documents do not is not drawn, and its page says why.</li>
<li>The casing as the box or disc its stated outer dimensions bound; its real outline, rounded
edges, the handle and the cable are not drawn.</li>
<li>Each wing's winding as a solid ring of the stated inner and outer diameter and height. The
turns, the conductor and the field are not drawn.</li>
<li>Where the wings sit, how deep the winding lies and how a bent coil's wings turn are not
stated by any document: they are drawn by the conventions on the <a
href="evidence.html#coil-conventions">Evidence page</a> and marked as drawn.</li>
<li>Colours: the winding in the lead markers' metal, the casing in the leads' insulation
colour. They show which part is which, not the product's real colours.</li>
</ul>
<p>For a field, use a published field model. Each coil's page points to the ones found
(repository, path, commit, sha256, licence, reference); they are <strong>not part of this
collection</strong> and not covered by its licence: each is under its own, as its publisher
states. The manufacturers' documents are cited, not stored.</p>"""


def about_page(cat: Catalogue) -> str:
    what = family_counts(cat)
    digests = "".join(
        f"<li>{e(f.label)}: <code class=digest>"
        f"{e(str(cat.family_info.get(f.name, {}).get('data_digest')))}</code></li>"
        for f in cat.families
    )
    body = f"""
<section class="intro"><h1>About</h1>
<p class="lede">NeuroDevices is an open, sourced collection of specifications of
neurotechnology devices: {what}, one reviewed file per model.</p></section>
<section class="block prose">
<h2>What it is</h2>
<p>Each lead is a plain-text file of its dimensions, contact layout and orientation marker, with the
sources they come from. Everything on this site, the renders, drawings, tables and 3D files, is
generated from those files by code; nothing is drawn by hand. Each file lists its sources, and
the lead's <a href="evidence.html">evidence level</a> says, from the record's wording, whether it
names a secondary origin such as Lead-DBS 3.2.1.</p>
<p>The files began as the electrode definitions of Lead-DBS; where a file was compared with a
manufacturer document, an FDA record or a publication, it names that source, and corrections
against Lead-DBS 3.2.1 are listed on the lead's page.</p>
<h2>What the lead pictures add</h2>
<p>Some of what the renders, the 3D view and the drawings show is a convention, not a value of
the lead file:</p>
<ul>
<li>Colours: metal contacts, the marker in brass, the insulation in one blue-grey for every lead.
They show which part is which, not the product's real colours.</li>
<li>Length: the lead is cut 70 mm from the tip (or above its highest part); the real lead goes
on.</li>
<li>Tip: a tip is drawn domed, a spherical cap as high as the tip's radius or its length, whichever
is less, then a cylinder; the file gives the tip's length and diameter, not its shape.</li>
<li>The insulation is drawn opaque; the file says nothing of what lies inside it.</li>
</ul>
{_about_arrays(cat)}
{_about_coils(cat)}
{_about_downloads(cat)}
<h2>Reporting an error</h2>
<p>If a value is wrong or a source is missing, tell the maintainers. Please give the device's id
(shown under its name), the value, and a primary source for the right value: the document, its
revision and the page or table.</p>
{_about_report(cat)}
<h2>How to cite</h2>
{_about_cite(cat)}
<p>Licence: © 2026 Network Stimulation Laboratory (netstim). The code, the device data and
everything built from them, the drawings, models, tables and renders, are under the BSD 3-Clause
licence: free to use, including commercially, as long as the copyright notice is kept.
Third-party field models of TMS coils are only pointed to, not part of the collection, and not
under its licence.</p>
<p>Please state the data digest of the version you used, one per device family:</p>
<ul>{digests}</ul>
<h2>Disclaimer</h2>
<p>Research and education only, not for clinical use. NeuroDevices is not a medical device and is
not intended for diagnosis, treatment, surgical planning or programming of any patient. The
manufacturer's documentation is authoritative.</p>
<p>The values are transcribed by hand from datasheets, manuals, papers and measurements; some are
derived from drawings. They may be incomplete, out of date or wrong. Every device file names its
sources: check a value there before relying on it.</p>
<p>The code, the data and everything built from them are provided "as is", without warranty of
any kind, including correctness, completeness and fitness for a particular purpose. To the extent
permitted by law, the authors and the Network Stimulation Laboratory accept no liability for any
damage arising from their use.</p>
<p>Product names and trademarks are the property of their owners. This collection is not affiliated
with, endorsed by or sponsored by any manufacturer.</p>
<h2>Credits</h2>
<p>Renders made with Blender (Cycles). The 3D view uses Google's model-viewer 4.4.0 (Apache License
2.0, bundling three.js, MIT), served from this site: <a href="vendor/model-viewer/NOTICE.md">notice
and licences</a>.</p>
</section>
"""
    return layout("About – NeuroDevices", body, "", "about.html", cat, "About the collection.")


def catalogue_json(cat: Catalogue) -> str:
    """A small machine index of the site (id, name, page), for scripts and link checks."""
    return json.dumps(
        [
            {
                "id": x.id,
                "family": x.family.name,
                "name": x.name,
                "page": x.page,
                "evidence": x.evidence.level,
                "open_questions": list(x.evidence.open_questions),
            }
            for x in cat.devices()
        ],
        indent=1,
    )
