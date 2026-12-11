"""What every page of the site shares: the layout, numbers, pictures, downloads, the 3D view,
the evidence box and the open questions of a device. Every link is relative to the page."""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from neurodevices.leads import source_kind

from . import md
from .data import FAMILIES, PAGE_FOLDERS, Catalogue, Entry, Family, release_path
from .evidence import reader_text
from .pictures import LeadPictures

e = html.escape


SITE_NAME = "NeuroDevices"


SITE_SUB = "Device catalogue"


NAV = (
    ("index.html", "Catalogue"),
    ("formats.html", "Formats"),
    ("evidence.html", "Evidence"),
    ("python.html", "Python"),
    ("about.html", "About"),
)


def num(value: Any, places: int | None = None) -> str:
    """A number as the site prints it: the shortest text that reads back to the same double
    (Python's ``repr``, as the CSV tables write it), without a trailing ``.0``; ``places`` rounds
    instead, for prose only. A minus is printed as U+2212."""
    if value is None or value == "":
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str):
        return value
    if isinstance(value, list | tuple):
        return ", ".join(num(v, places) for v in value)
    if value == float("inf"):
        return "up the shaft"
    if places is None:
        text = repr(value) if isinstance(value, int) else repr(float(value))
        text = text.removesuffix(".0")
    else:
        text = f"{value:.{places}f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text.replace("-", "−")


def size(nbytes: int) -> str:
    if nbytes < 1000:
        return f"{nbytes} B"
    if nbytes < 1_000_000:
        return f"{nbytes / 1000:.0f} kB"
    return f"{nbytes / 1_000_000:.1f} MB"


def source_link(item: str) -> tuple[str, str | None]:
    """A ``source`` item's kind label and the address that resolves it (None: a citation)."""
    kind, value = source_kind(item)
    if kind == "gudid":
        return "FDA GUDID", f"https://accessgudid.nlm.nih.gov/devices/{value}"
    if kind == "510k":
        return (
            "FDA 510(k)",
            f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpmn/pmn.cfm?ID={value}",
        )
    if kind == "pma":
        return (
            "FDA PMA",
            f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpma/pma.cfm?id={value}",
        )
    if kind == "doi":
        return "DOI", f"https://doi.org/{value}"
    if kind == "hal":
        return "HAL", f"https://hal.science/{value}"
    if kind == "url":
        return "Web archive", value
    return "Document", None


def chip(text: str, cls: str, title: str | None = None) -> str:
    t = f' title="{e(title)}"' if title else ""
    return f'<span class="chip {cls}"{t}>{e(text)}</span>'


def evidence_chip(entry: Entry) -> str:
    ev = entry.evidence
    out = chip(ev.label, f"ev ev-{ev.level}", ev.meaning)
    if ev.open_questions:
        out += chip("Open question", "ev ev-oq", "; ".join(ev.open_questions))
    return out


def _srcset(sized: list[tuple[str, int]], root: str, sizes: str) -> str:
    known = [(p, w) for p, w in sized if w]
    if len(known) < 2:
        return ""
    srcset = ", ".join(f"{root}{p} {w}w" for p, w in sorted(known, key=lambda pw: pw[1]))
    return f' srcset="{e(srcset)}" sizes="{e(sizes)}"'


def themed_img(
    pics: LeadPictures | None,
    view: str,
    root: str,
    alt: str,
    sizes: str,
    cls: str = "",
    lazy: bool = True,
) -> str:
    """One ``<img>`` per theme; CSS shows the one of the page's theme."""
    if pics is None:
        return ""
    found = [(t, v[view]) for t, v in pics.themes.items() if view in v]
    if not found:
        return ""
    out = []
    for theme, sized in found:
        only = f" only-{theme}" if len(found) > 1 else ""
        loading = ' loading="lazy"' if lazy else ' fetchpriority="high"'
        out.append(
            f'<img class="{cls}{only}" src="{e(root + sized[0][0])}"'
            f'{_srcset(sized, root, sizes)} alt="{e(alt)}"{loading} decoding="async">'
        )
    return "".join(out)


def _other_data_banner(cat: Catalogue) -> str:
    """With ``--allow-other-data``: the installed package's data digest and each other one."""
    if not cat.other_data:
        return ""
    import neurodevices

    package = [(f"{f.many}, this package", neurodevices.data_digest(f.name)) for f in cat.families]
    rows = "".join(
        f"<li>{e(what)}: <code>{e(d)}</code></li>" for what, d in [*package, *cat.other_data]
    )
    return (
        '<div class="banner" role="note"><p><strong>Made from other device data.</strong> Some '
        "files or pictures of this site were made from device files other than this "
        f"package's; their values may differ from the tables.</p><ul>{rows}</ul></div>"
    )


def layout(
    title: str,
    body: str,
    root: str,
    current: str,
    cat: Catalogue,
    description: str = "",
    scripts: Sequence[str] = (),
) -> str:
    nav = "".join(
        f'<a href="{root}{href}"{" aria-current=page" if href == current else ""}>{e(label)}</a>'
        for href, label in NAV
    )
    info = cat.build_info
    digests = " · ".join(
        f'{e(f.many)} <span title="{e(str(d))}">{e(str(d)[:12])}</span>'
        for f in cat.families
        for d in [cat.family_info.get(f.name, {}).get("data_digest")]
    )
    script_tags = "".join(f'<script src="{root}{s}" defer></script>' for s in scripts)
    desc = f'<meta name="description" content="{e(description)}">' if description else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{e(title)}</title>
{desc}
<link rel="icon" href="{root}assets/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{root}assets/style.css">
<script>document.documentElement.className="js";try{{var t=localStorage.getItem("nd-theme");
if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}}catch(_){{}}</script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="site-header">
<div class="wrap header-row">
<a class="brand" href="{root}index.html"><span class="brand-mark" aria-hidden="true"></span><span
class="brand-name">{SITE_NAME}</span><span class="brand-sub">{SITE_SUB}</span></a>
<nav class="site-nav" aria-label="Site">{nav}</nav>
<button class="theme-toggle" type="button" aria-label="Colour theme" title="Colour theme"><span
class="theme-label">Auto</span></button>
</div>
</header>
<main id="main" class="wrap">
{_other_data_banner(cat)}{body}
</main>
<footer class="site-footer">
<div class="wrap footer-row">
<p>Research and education only, not for clinical use. Product names are trademarks of their
owners; this collection is not affiliated with any manufacturer. © 2026 Network Stimulation
Laboratory (netstim), BSD 3-Clause licence. <a href="{root}about.html">About</a></p>
<p class="mono small">NeuroDevices {e(str(info.get("neurodevices_version")))} · data digest
{digests}</p>
</div>
</footer>
<script src="{root}assets/site.js" defer></script>
{script_tags}
</body>
</html>
"""


def search_text(names: Sequence[str]) -> str:
    """The words a card is found by: lowercase letters and digits, one space between runs, and
    each name once more with its runs joined (``b33005`` finds ``B-33005``). The index's script
    splits a query the same way and wants every part found."""
    words: list[str] = []
    for name in names:
        runs = re.findall(r"[a-z0-9]+", name.lower())
        words += runs
        if len(runs) > 1:
            words.append("".join(runs))
    return " ".join(dict.fromkeys(words))


def _select(
    name: str,
    label: str,
    options: Sequence[tuple[str, str]],
    counts: Counter[str],
    multi: bool = False,
) -> str:
    opts = '<option value="">All</option>' + "".join(
        f'<option value="{e(v)}" data-label="{e(t)}">{e(t)} ({counts.get(v, 0)})</option>'
        for v, t in options
    )
    many = " data-multi" if multi else ""
    return (
        f'<label class="filter"><span>{e(label)}</span>'
        f'<select name="{e(name)}" data-filter="{e(name)}"{many}>{opts}</select></label>'
    )


def num_cell(value: Any) -> str:
    """A numeric table cell. A value whose exact text is long is shown to four decimals, with
    the exact text in ``data-exact`` and as the tooltip; the CSV tables hold it exactly."""
    exact = num(value)
    if len(exact) <= 8 or isinstance(value, str) or value is None:
        return f"<td class=num>{exact}</td>"
    return f'<td class=num data-exact="{exact}" title="{exact}">{num(value, 4)}</td>'


REPORT_FORM = "wrong-or-missing-value.yml"


NEW_DEVICE_FORM = "new-device.yml"


def issue_form(cat: Catalogue, form: str, **fields: str) -> str:
    """The address of a new issue with ``form``, its fields filled in."""
    query = "".join(f"&{k}={quote(v, safe='')}" for k, v in fields.items())
    return f"{cat.repo_url}/issues/new?template={form}{query}"


def _file_li(href: str, name: str, nbytes: int, local: bool) -> str:
    download = " download" if local else ""
    return (
        f'<li><a href="{e(href)}"{download}>{e(name)}</a><span class="size">{size(nbytes)}</span>'
        "</li>"
    )


def download_href(cat: Catalogue, rel: str, root: str) -> str | None:
    """Where the page links a build file: into the site (``data/``) when the site holds it, to
    ``--download-base`` in ``link`` mode, None when the site offers it nowhere."""
    if cat.downloads == "copy" or _folder(rel) in PAGE_FOLDERS:
        return f"{root}data/{rel}"
    if cat.downloads == "link" and cat.download_base:
        return f"{cat.download_base}/{release_path(rel)}"
    return None


def _folder(rel: str) -> str:
    """A build file's format folder (``glb``), whatever its family."""
    parts = release_path(rel).split("/")
    if parts[0] in {f.root.rstrip("/") for f in FAMILIES.values() if f.root}:
        parts = parts[1:]
    return parts[0] if len(parts) > 1 else ""


def downloads(entry: Entry, pics: LeadPictures | None, cat: Catalogue, root: str) -> str:
    """A device page's downloads: its files of each format, its pictures as rendered, and
    the formats the build has no file of for it, with the manifest's reason."""
    groups = []
    for d in entry.downloads:
        items = []
        for p, n in d.files:
            href = download_href(cat, p, root)
            if href is not None:
                items.append(_file_li(href, p.rsplit("/", 1)[-1], n, href.startswith(root)))
        if items:
            groups.append(
                f'<li><span class="dl-format">{e(d.label)}</span><ul>{"".join(items)}</ul></li>'
            )
    if pics and pics.originals and cat.downloads != "none":
        if cat.downloads == "copy":
            items = [
                _file_li(root + o.site_path, o.site_path.rsplit("/", 1)[-1], o.nbytes, True)
                for o in pics.originals
            ]
        else:
            items = [
                _file_li(
                    f"{cat.download_base}/{o.release_path}",
                    f"{entry.id}-{o.release_path.rsplit('/', 1)[-1]}",
                    o.nbytes,
                    False,
                )
                for o in pics.originals
            ]
        groups.append(
            f'<li><span class="dl-format">Pictures (PNG)</span><ul>{"".join(items)}</ul></li>'
        )
    missing = "".join(
        f"<li>No {e(entry.family.info(folder)[0])}: {e(reason)}</li>"
        for folder, reason in sorted(entry.missing.items())
    )
    missing_html = f'<ul class="small missing">{missing}</ul>' if missing else ""
    if not groups:
        return (
            f'<p class="small">The build has no files for this {entry.family.one}.</p>'
            f"{missing_html}"
        )
    note = ""
    if cat.downloads == "link":
        note = (
            '<p class="small">The 3D view\'s GLB and the drawing come with this site; the other '
            "files are downloaded from the release (see About).</p>"
        )
    elif cat.downloads == "none" and any(not d.on_page for d in entry.downloads):
        note = '<p class="small">The other formats are not part of this copy of the site.</p>'
    return (
        f'<ul class="downloads">{"".join(groups)}</ul>{missing_html}{note}'
        f'<p class="small"><a href="{root}formats.html">What each format is</a></p>'
    )


def viewer(
    entry: Entry,
    root: str,
    target_mm: tuple[float, float, float],
    radius_mm: float,
    orbit: str = "-30deg 70deg",
    note: str = "",
    caption: str | None = None,
) -> str:
    """The 3D view of the device's GLB, loaded on request. The GLB is in metres (glTF's unit),
    so the camera's target and distance, given here in mm, are written in metres. ``caption``
    (a coil's "schematic" text) is shown under it, before and after it loads."""
    glb = next((d for d in entry.downloads if d.folder == "glb"), None)
    if glb is None:
        return ""
    path, nbytes = glb.files[0]
    target = " ".join(f"{v / 1000:.6f}m" for v in target_mm)
    extra = f" {note}" if note else ""
    return f"""
<section class="block" aria-labelledby="h-3d">
<h2 id="h-3d">3D view</h2>
<div class="viewer" data-glb="{root}data/{e(path)}"
data-script="{root}vendor/model-viewer/model-viewer-umd.min.js"
 data-target="{target}" data-orbit="{orbit} {radius_mm / 1000:.6f}m"
data-alt="{e(entry.name)}, 3D model">
<button type="button" class="button load-3d">Open the interactive 3D view</button>
<p class="small">Loads the viewer (1.1 MB) and the model ({size(nbytes)}). Drag to turn, scroll or
pinch to zoom.{extra}</p>
</div>{_caption_p(caption)}
</section>"""


def _caption_p(caption: str | None) -> str:
    return f'<p class="schematic-caption">{e(caption)}</p>' if caption else ""


def svg_inline(svg: str, lead_name: str) -> str:
    svg = re.sub(r"<\?xml[^>]*\?>\s*", "", svg)
    svg = re.sub(r"<style>.*?</style>", "", svg, flags=re.S)
    svg = re.sub(r'\swidth="[^"]*mm"\s+height="[^"]*mm"', "", svg, count=1)
    return svg.replace(
        "<svg ", f'<svg role="img" aria-label="{e(lead_name)}: dimension drawing" ', 1
    )


_LOOK_NAMES = {"light": "Light", "dark": "Dark"}


def _turntable(name: str, pics: LeadPictures, root: str) -> str:
    """The turntable as a muted looping video without controls (an animated WebP as an image),
    loaded when it nears the screen; readers who reduce motion see its first frame."""
    tt = [(t, v) for t, v in pics.themes.items() if "turntable" in v]
    out = []
    label = f"{name} turning about its axis"
    for theme, views in tt:
        only = f" only-{theme}" if len(tt) > 1 else ""
        path = views["turntable"][0][0]
        stills = views.get("still") or views.get("hero") or [("", 0)]
        still = min(stills, key=lambda pw: abs(pw[1] - 960))[0]
        if path.endswith(".mp4"):
            out.append(
                f'<video class="turntable{only}" data-src="{e(root + path)}" '
                f'data-poster="{e(root + still)}" muted loop playsinline disablepictureinpicture '
                f'preload="none" aria-label="{e(label)}"></video>'
                f'<noscript><img class="turntable{only}" src="{e(root + still)}" alt="{e(label)}" '
                'loading="lazy"></noscript>'
            )
        else:
            out.append(
                f'<picture class="turntable{only}"><source srcset="{e(root + still)}" '
                f'media="(prefers-reduced-motion: reduce)"><img src="{e(root + path)}" '
                f'alt="{e(label)}" loading="lazy" decoding="async"></picture>'
            )
    return "".join(out)


def views(
    name: str,
    pics: LeadPictures | None,
    root: str,
    illustration: str | None = None,
    schematic: str | None = None,
) -> str:
    """The turntable, then a gallery of the detail views and the other look's hero; each opens
    the full-size picture. An array's conformed picture follows, captioned with
    ``illustration`` (``render.json``'s text: it is an illustration, not a measurement). A
    coil's ``schematic`` text is the caption of every picture: under the turntable and each
    tile, and in the full-size view."""
    if pics is None:
        return ""
    tiles = []
    both = len(pics.themes) > 1
    for view, caption in (("detail", "Close-up"), ("hero", "Overview")):
        for theme, views in pics.themes.items():
            if view not in views:
                continue
            # The hero of the page's theme is the large picture above: show the other look's.
            only = ""
            if view == "hero":
                if not both:
                    continue
                only = " only-dark" if theme == "light" else " only-light"
            sized = views[view]
            full = sized[0][0]
            look = f", {_LOOK_NAMES.get(theme, theme)} look" if both else ""
            alt = f"{name}: {caption.lower()}{look}"
            note = f'<span class="schematic-caption">{e(schematic)}</span>' if schematic else ""
            data = f' data-caption="{e(schematic)}"' if schematic else ""
            tiles.append(
                f'<li class="tile{only}"><a class="zoom" href="{e(root + full)}"{data}>'
                f'<img src="{e(root + sized[-1][0])}"{_srcset(sized, root, "12rem")} '
                f'alt="{e(alt)}" loading="lazy" decoding="async"></a>'
                f"<span>{e(caption + look)}</span>{note}</li>"
            )
    turntable = _turntable(name, pics, root)
    conformed = ""
    if illustration:
        img = themed_img(
            pics,
            "conformed",
            root,
            f"{name}, drawn bent: an illustration",
            "(min-width: 48rem) 44rem, 100vw",
            "conformed-img",
        )
        if img:
            conformed = (
                f'<figure class="view conformed">{img}<figcaption>{e(illustration)}'
                "</figcaption></figure>"
            )
    if not tiles and not turntable and not conformed:
        return ""
    figs = ""
    if turntable:
        turning = "Turning about its axis" + (f". {schematic}" if schematic else "")
        figs += (
            f'<figure class="view spin">{turntable}<figcaption>{e(turning)}</figcaption></figure>'
        )
    if tiles:
        figs += f'<ul class="gallery">{"".join(tiles)}</ul>'
    figs += conformed
    return (
        '<section class="block" aria-labelledby="h-views"><h2 id="h-views">Views</h2>'
        f"{figs}"
        '<dialog class="lightbox" aria-label="Picture"><form method="dialog"><button '
        'class="close" aria-label="Close">×</button></form><img alt=""><p '
        'class="lightbox-caption" hidden></p></dialog></section>'
    )


def _hash(value: str) -> str:
    return quote(value, safe="")


def evidence_box(entry: Entry, root: str) -> str:
    ev = entry.evidence
    reasons = "".join(f"<li>{reason_html(r, root)}</li>" for r in ev.reasons)
    if ev.open_questions:
        reasons += "".join(
            f'<li>Open question: <a href="#oq-{md.slug(q)}">{md.inline(q)}</a></li>'
            for q in ev.open_questions
        )
    reasons_html = f"<ul>{reasons}</ul>" if reasons else ""
    return (
        f'<div class="evidence-box ev-{ev.level}"><p class="ev-title">'
        f"{evidence_chip(entry)}</p><p>{e(ev.meaning)}</p>{reasons_html}"
        f'<p class="small"><a href="{root}evidence.html#{e(entry.family.pages)}-levels">How the '
        "level is derived</a></p></div>"
    )


_DECISION_REF_RE = re.compile(r"\(?DECISIONS\.md, (D\d+)\)?")


def reason_html(text: str, root: str) -> str:
    """Plain text as HTML; a reference to an array drawing convention (``DECISIONS.md, D8``)
    becomes a link to it on the Evidence page."""
    out, pos = [], 0
    for m in _DECISION_REF_RE.finditer(text):
        out.append(e(text[pos : m.start()]))
        ref = m.group(1)
        link = f'<a href="{root}evidence.html#{ref.lower()}">convention {ref}</a>'
        out.append(f"({link})" if m.group(0).startswith("(") else link)
        pos = m.end()
    out.append(e(text[pos:]))
    return "".join(out)


def open_questions(entry: Entry, cat: Catalogue) -> str:
    """The sections of ``OPEN-QUESTIONS.md`` about the device, in readers' words."""
    if not entry.evidence.open_questions:
        return ""
    parts = "".join(
        f'<div class="oq" id="oq-{md.slug(q)}"><h3>{md.inline(q)}</h3>'
        f"{md.render(reader_text(cat.open_question_sections[q]), heading_offset=2)}</div>"
        for q in entry.evidence.open_questions
    )
    return (
        '<section class="block" aria-labelledby="h-oq"><h2 id="h-oq">Open questions</h2>'
        '<p class="small">Values stay as they are until a source settles them.</p>'
        f"{parts}</section>"
    )


def index_href(root: str, family: Family, **state: str) -> str:
    """The index, showing ``family`` with ``state`` (``vendor=...``) set; the leads are the
    index's first family and need no ``family=``."""
    parts = [] if family.pages == "leads" else [f"family={family.pages}"]
    parts += [f"{k}={_hash(v)}" for k, v in state.items()]
    return f"{root}index.html" + ("#" + "&".join(parts) if parts else "")


def crumbs(entry: Entry, root: str) -> str:
    """Family / vendor, each a link to the index showing them."""
    fam = entry.family
    return (
        f'<nav class="crumbs" aria-label="Breadcrumb"><a href="{e(index_href(root, fam))}">'
        f'{e(fam.label)}</a><span aria-hidden="true">/</span><a '
        f'href="{e(index_href(root, fam, vendor=entry.vendor))}">{e(entry.vendor)}</a></nav>'
    )


def hero(
    entry: Entry,
    pics: LeadPictures | None,
    root: str,
    alt: str,
    caption: str | None = None,
    none_html: str | None = None,
) -> str:
    """The large picture, or a box that says there is none (``none_html``, or that there is no
    render yet), and why pictures are left out. With ``caption`` (a coil's "schematic" text)
    the picture and its caption form one figure."""
    img = themed_img(
        pics, "hero", root, alt, "(min-width: 72rem) 72rem, 100vw", "hero-img", lazy=False
    )
    note = (
        f'<figcaption class="small render-note">{e(entry.render_note)}</figcaption>'
        if entry.render_note
        else ""
    )
    if img and caption:
        return (
            f'<figure class="hero-figure"><div class="hero">{img}</div><figcaption '
            f'class="schematic-caption">{e(caption)}</figcaption>'
            + note.replace("figcaption", "p")
            + "</figure>"
        )
    none = none_html or f'<div class="hero-none">No render of this {e(entry.family.one)} yet</div>'
    return f'<figure class="hero{"" if img else " hero-empty"}">{img or none}{note}</figure>'


def drawing(entry: Entry, svg_text: str | None, root: str, caption: str) -> str:
    """The dimension drawing inline, with a link to the SVG file; ``caption`` is HTML."""
    if not svg_text:
        return ""
    svg_dl = next((d for d in entry.downloads if d.folder == "svg"), None)
    link = (
        f' <a class="small" href="{root}data/{e(svg_dl.files[0][0])}">Open the SVG</a>'
        if svg_dl
        else ""
    )
    return (
        '<section class="block" aria-labelledby="h-drawing">'
        f'<h2 id="h-drawing">Dimension drawing</h2><div class="drawing">'
        f"{svg_inline(svg_text, entry.name)}</div>"
        f'<p class="small">{caption}{link}</p></section>'
    )


def glance(items: Sequence[tuple[str, str]]) -> str:
    rows = "".join(f"<div><dt>{e(k)}</dt><dd>{e(v)}</dd></div>" for k, v in items)
    return f'<dl class="glance">{rows}</dl>'


def source_items(items: Sequence[str], numbered: bool = False) -> str:
    """Source items, each with its kind and, where one resolves it, a link; ``numbered`` gives
    each an anchor ``src-<n>`` and its number."""
    parts = []
    for n, item in enumerate(items, start=1):
        kind, href = source_link(item)
        text = f'<a href="{e(href)}" rel="noopener noreferrer">{e(item)}</a>' if href else e(item)
        anchor = f' id="src-{n}"' if numbered else ""
        number = f'<span class="src-n">[{n}]</span> ' if numbered else ""
        parts.append(
            f'<li{anchor}><span class="src-kind">{number}{e(kind)}</span><span>{text}</span></li>'
        )
    return "".join(parts)


def report_link(cat: Catalogue, entry: Entry) -> str:
    """A link to the repository's form for a wrong or missing value, the device's id filled
    in (the form's field is named ``device``)."""
    report = issue_form(cat, REPORT_FORM, device=entry.id)
    return (
        f'<p class="small"><a href="{e(report)}" rel="noopener noreferrer">Report a wrong or '
        f"missing value</a> of this {e(entry.family.one)}, with its primary source.</p>"
    )


def device_page(
    entry: Entry,
    cat: Catalogue,
    *,
    head: str,
    hero_html: str,
    glance_html: str,
    main: str,
    aside: str,
    description: str,
) -> str:
    """A device page: crumbs, its head, the hero, the facts at a glance, the main column and
    the aside (evidence first, then ``aside``)."""
    root = "../"
    body = f"""
{crumbs(entry, root)}
<header class="lead-head">
{head}
</header>
{hero_html}
{glance_html}
<div class="lead-grid">
<div class="lead-main">
{main}
</div>
<aside class="lead-aside">
<section class="panel" aria-labelledby="h-evidence"><h2
id="h-evidence">Evidence</h2>{evidence_box(entry, root)}</section>
{aside}
</aside>
</div>
"""
    return layout(
        f"{entry.name} – NeuroDevices",
        body,
        root,
        "",
        cat,
        description,
        scripts=("assets/device.js",),
    )


def select_filter(
    name: str,
    label: str,
    options: Sequence[tuple[str, str]],
    attrs: Sequence[dict[str, str]],
    multi: bool = False,
) -> str:
    """A filter of the index: one option per value, each with how many cards it leaves. With
    ``multi`` a card's value is a space-separated list, and an option keeps the cards that list
    it (``data-multi``; the index's script does the same)."""
    if multi:
        return _select(
            name, label, options, Counter(w for a in attrs for w in a[name].split()), True
        )
    return _select(name, label, options, Counter(a[name] for a in attrs))


def card_data(attrs: dict[str, str]) -> str:
    return " ".join(f'data-{k}="{e(v)}"' for k, v in attrs.items())


def catalog_section(
    family: Family,
    count: int,
    stats: str,
    filters: str,
    sorts: Sequence[tuple[str, str]],
    cards: str,
    placeholder: str,
) -> str:
    """One family's part of the index: its numbers, its search, filters and sort (shown when
    scripts run), and its cards, a plain list of links without scripts."""
    fam = family.pages
    sort_opts = "".join(f'<option value="{k}">{e(t)}</option>' for k, t in sorts)
    return f"""
<section class="family" id="{fam}" data-family="{fam}" aria-labelledby="h-{fam}">
<h2 class="family-title" id="h-{fam}">{e(family.label)}</h2>
<p class="stats">{stats}</p>
<div class="catalog">
<form class="controls" role="search" aria-label="Filter {e(family.many)}" onsubmit="return false">
<div class="search-row">
<label class="search"><span class="visually-hidden">Search {e(family.many)}</span><input
type="search" name="q" placeholder="{e(placeholder)}" autocomplete="off"
spellcheck="false"></label>
<label class="filter sort"><span>Sort</span><select name="sort">{sort_opts}</select></label>
</div>
<details class="filters" open><summary>Filters</summary><div
class="filter-grid">{filters}</div></details>
<div class="result-row"><p class="count" role="status" aria-live="polite"><span class="n"
id="count-{fam}">{count}</span> of {count} {e(family.many)}</p><button type="reset"
class="reset">Clear filters</button></div>
</form>
<div class="results"><ul class="cards" id="cards-{fam}">{cards}</ul>
<p class="empty" id="empty-{fam}" hidden>No {e(family.one)} matches. <button type="button"
class="linklike reset">Clear filters</button></p></div>
</div>
</section>"""


YES_NO = [("yes", "Yes"), ("no", "No")]


def level_line(entries: Sequence[Entry], levels: dict[str, tuple[str, str]], family: Family) -> str:
    """How many devices have each level, linked to the Evidence page's levels of the family."""
    counts = Counter(x.evidence.level for x in entries)
    text = " · ".join(f"{counts.get(k, 0)} {v[0]}" for k, v in levels.items())
    return f'<a href="evidence.html#{family.pages}-levels">{e(text)}</a>'
