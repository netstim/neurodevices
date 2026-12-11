"""``tools/site``: the catalogue built from a small build (four leads, four cortical arrays,
four TMS coils, placeholder pictures); every link and asset resolves, every page parses, nothing
points off the site but sources, as links."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import build_release
import build_site
import pytest
from ndsite import md
from ndsite.arrays import ARRAY_PY_EXAMPLES
from ndsite.coils import COIL_PY_EXAMPLES
from ndsite.data import (
    REPOSITORY,
    BuildMismatch,
    _change_rows,
    array_decisions,
    scan_renders,
)
from ndsite.evidence import (
    ARRAY_LEVELS,
    array_evidence,
    evidence,
    open_questions_by_array,
    open_questions_by_lead,
    reader_text,
    section_arrays,
    section_leads,
)
from ndsite.pages import PY_EXAMPLES, published, search_text, size, source_link

from _resources import importorskip, skip
from _tree import REPO, this_tree_env
from neurodevices.build import build as write_build
from neurodevices.coils import all_coils, documents, get_coil
from neurodevices.coils.frame import FRAME as COIL_FRAME
from neurodevices.grids import all_arrays, get_array
from neurodevices.leads import get_lead, leads

ROOT = REPO

Image = importorskip("PIL.Image", "render")
if not build_site.MODEL_VIEWER.is_file():
    skip("model-viewer")

IDS = ["medtronic_3389", "medtronic_b33005", "dixi_d08_18am", "adtech_sd10r_sp05x_choi"]
#: A grid with pictures (conformed too), a grid whose conformed picture has no caption, a strip
#: without pictures, a two-sided strip whose pictures are of other data.
ARRAY_IDS = ["adtech_fg20c_sp10x", "pmt_2110tx_16_076", "pmt_2110_04_032", "pmt_2110_12_003"]
#: A drawn coil with pictures and differing documents, a drawn bent coil whose render.json gives
#: no schematic caption, a coil without a drawing that has pictures (not shown) and many
#: differing values, a coil without a drawing and without a manufacturer document.
COIL_IDS = ["magventure_c_b60", "magventure_cool_d_b80", "magventure_mc_b70", "brainsway_h1"]
SCHEMATIC = "Schematic, not a field model: casing outline and winding rings (test caption)."
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
        "track", "wbr"}  # fmt: skip


def _png(path: Path, rgba: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA" if rgba else "RGB", (16, 10), (200, 200, 200, 0) if rgba else (200,) * 3).save(
        path
    )


def _webp(path: Path, frames: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ims = [Image.new("RGB", (16, 6), (20 * i, 0, 0)) for i in range(frames)]
    ims[0].save(path, "WEBP", save_all=frames > 1, append_images=ims[1:], loop=0, duration=40)


def _reseal(build: Path, formats: list[dict[str, object]] | None = None) -> None:
    """Rewrite the manifest of a build the test changed: every file under the checked folders
    listed with its size and sha256, and ``formats`` added."""
    manifest = json.loads((build / "manifest.json").read_text(encoding="utf-8"))
    files = sorted(
        p for root in ("", "grids/", "coils/") for folder in ("meshes", "export", "tables")
        for p in (build / root / folder).rglob("*") if p.is_file()
    )  # fmt: skip
    kept = [build / f["path"] for f in manifest["files"] if (build / f["path"]).is_file()]
    listed = {}
    for p in sorted({*kept, *files}):
        data = p.read_bytes()
        rel = p.relative_to(build).as_posix()
        listed[rel] = {"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    manifest["files"] = [listed[k] for k in sorted(listed)]
    if formats:
        names = {f["name"] for f in formats}
        manifest["formats"] = [f for f in manifest["formats"] if f["name"] not in names] + formats
    (build / "manifest.json").write_text(json.dumps(manifest))


def _render_json(
    renders: Path,
    lead_id: str,
    digest: str,
    views: Sequence[dict[str, str]] = (),
    **extra: str,
) -> None:
    (renders / lead_id / "render.json").write_text(
        json.dumps(
            {"data_digest": digest, "views": [{"lead": lead_id, **v} for v in views], **extra}
        )
    )


@pytest.fixture(scope="module")
def fixture_build(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    tmp = tmp_path_factory.mktemp("site")
    build = tmp / "build"
    # What a release needs (and a STEP stand-in below), coarse: the pages only link and size it.
    write_build(build, resolution=12, export_resolution=12, formats=build_release.REQUIRED)
    for index_path, key, ids in (("leads.json", "leads", IDS),
                                 ("grids/arrays.json", "arrays", ARRAY_IDS),
                                 ("coils/coils.json", "coils", COIL_IDS)):  # fmt: skip
        index = json.loads((build / index_path).read_text(encoding="utf-8"))
        index[key] = [item for item in index[key] if item["id"] in ids]
        (build / index_path).write_text(json.dumps(index))
    for path in [*build.glob("export/*/*"), *build.glob("meshes/*")]:
        if not any(path.name.startswith(i + ".") for i in IDS):
            path.unlink()
    for path in [*build.glob("grids/export/*/*"), *build.glob("grids/meshes/*")]:
        if not any(path.name.startswith(i + ".") for i in ARRAY_IDS):
            path.unlink()
    for path in build.glob("coils/export/*/*"):
        if not any(path.name.startswith(i + ".") for i in COIL_IDS):
            path.unlink()
    (build / "export" / "step").mkdir()
    (build / "export" / "step" / "medtronic_3389.step").write_text("ISO-10303-21;\n")
    (build / "grids" / "export" / "step").mkdir()
    (build / "grids" / "export" / "step" / "adtech_fg20c_sp10x.step").write_text("ISO-10303-21;\n")
    step_missing = [{"id": i, "reason": "test: no solid"} for i in IDS if i != "medtronic_3389"]
    grid_missing = [
        {"id": f"grids/{i}", "reason": "test: no array solid"}
        for i in ARRAY_IDS if i != "adtech_fg20c_sp10x"
    ]  # fmt: skip
    _reseal(
        build,
        [{"name": "step", "folder": "export/step", "status": "partial", "note": None,
          "families": {"leads": {"folder": "export/step", "missing": step_missing},
                       "grids": {"folder": "grids/export/step", "missing": grid_missing}}},
         {"name": "msh", "folder": "export/msh", "status": "skipped",
          "note": "gmsh is not installed", "families": {}}],
    )  # fmt: skip

    renders = tmp / "renders"
    for name in ("hero.png", "detail.png"):
        _png(renders / "medtronic_b33005" / name)
    _png(renders / "medtronic_b33005" / "hero_alpha.png", rgba=True)
    _webp(renders / "medtronic_b33005" / "turntable.webp", 3)
    (renders / "medtronic_b33005" / "turntable.mp4").write_bytes(b"\0\0\0\x18ftypmp42")
    _png(renders / "medtronic_3389" / "hero.png")
    _webp(renders / "medtronic_3389" / "turntable.webp", 1)  # looks the same from every side
    _png(renders / "dixi_d08_18am" / "hero.png")
    _png(renders / "dark" / "dixi_d08_18am" / "hero_alpha.png", rgba=True)
    _png(renders / "dixi_d08_18am" / "thumb_dark@2x.png")
    (renders / "dixi_d08_18am" / "turntable_frames").mkdir()
    _png(renders / "dixi_d08_18am" / "turntable_frames" / "0001.png")
    from neurodevices import data_digest

    for lead_id in ("medtronic_b33005", "medtronic_3389", "dixi_d08_18am"):
        _render_json(renders, lead_id, data_digest())
    # adtech: a picture without render.json, not shown
    _png(renders / "adtech_sd10r_sp05x_choi" / "hero.png")

    # Arrays, under grids/ (tools/render's layout): one look each.
    grids = renders / "grids"
    for name in ("hero.png", "detail.png", "conformed.png", "hero_alpha.png"):
        _png(grids / "adtech_fg20c_sp10x" / "studio-light" / name, rgba="alpha" in name)
    _render_json(
        grids,
        "adtech_fg20c_sp10x",
        data_digest("grids"),
        [{"look": "studio-light", "view": "conformed", "illustration": ILLUSTRATION}],
        family="grids",
    )
    for name in ("hero.png", "conformed.png"):
        _png(grids / "pmt_2110tx_16_076" / "studio-light" / name)
    _render_json(grids, "pmt_2110tx_16_076", data_digest("grids"), family="grids")
    _png(grids / "pmt_2110_12_003" / "studio-light" / "hero.png")
    _render_json(grids, "pmt_2110_12_003", data_digest(), family="grids")  # the leads' digest

    # Coils, under coils/ (tools/render's layout).
    coils = renders / "coils"
    for coil_id in ("magventure_c_b60", "magventure_cool_d_b80", "magventure_mc_b70"):
        for name in ("hero.png", "detail.png", "hero_alpha.png"):
            _png(coils / coil_id / "studio-light" / name, rgba="alpha" in name)
        _webp(coils / coil_id / "studio-light" / "thumb.webp", 1)
    _png(coils / "magventure_c_b60" / "studio-dark" / "hero_alpha.png", rgba=True)
    for coil_id in ("magventure_c_b60", "magventure_mc_b70"):
        _render_json(coils, coil_id, data_digest("coils"), family="coils", schematic=SCHEMATIC)
    _render_json(coils, "magventure_cool_d_b80", data_digest("coils"), family="coils")
    return build, renders


ILLUSTRATION = "Illustration: the grid laid on a sphere of 60 mm radius, not a measured placement."


@pytest.fixture(scope="module")
def site(fixture_build: tuple[Path, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    build, renders = fixture_build
    out = tmp_path_factory.mktemp("out") / "site"
    build_site.build_site(build, renders, out, workers=1)
    return out


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.refs: list[tuple[str, str, str]] = []  # (tag, attribute, value)
        self.ids: set[str] = set()
        self.in_sources = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if "id" in a:
            if a["id"] in self.ids:
                self.errors.append(f"duplicate id {a['id']}")
            self.ids.add(a["id"])
        for key in ("href", "src", "poster", "data-glb", "data-script", "data-src", "data-poster"):
            if key in a:
                self.refs.append((tag, key, a[key]))
        if "srcset" in a:
            for part in a["srcset"].split(","):
                self.refs.append((tag, "srcset", part.split()[0]))
        if tag not in VOID and not tag.startswith("svg:"):
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack and self.stack[-1] == tag:
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes <{self.stack[-1] if self.stack else None}>")
            if tag in self.stack:
                while self.stack.pop() != tag:
                    pass
            return
        self.stack.pop()


def _parse(path: Path) -> _Page:
    page = _Page()
    page.feed(path.read_text(encoding="utf-8"))
    page.close()
    return page


def _coil_urls() -> set[str]:
    """The addresses a coil page may link to, worked out here from the coil files: each
    document where it was read (a URL, a DOI), each field-model pointer's repository, its file
    at the commit read (GitHub) and its reference's DOI, and the coil frame's SimNIBS sources."""
    urls = set()
    for doc in documents().values():
        if doc.url.startswith("http"):
            urls.add(doc.url)
        elif doc.url.startswith("doi:"):
            urls.add("https://doi.org/" + doc.url[4:])
    for coil in all_coils():
        for f in coil.field_models:
            urls.add(f.repository)
            if f.commit and f.repository.startswith("https://github.com/"):
                urls.add(f"{f.repository}/blob/{f.commit}/{f.path}")
            if f.reference and f.reference.startswith("doi:"):
                urls.add("https://doi.org/" + f.reference[4:])
    texts = [COIL_FRAME["axes_source"]] + [c["source"] for c in COIL_FRAME["conversions"]]
    for text in texts:
        urls |= {u.rstrip(".:,") for u in re.findall(r"https?://[^\s,;)]+", str(text))}
    return urls


def _source_urls() -> set[str]:
    items = [i for lead in leads() for i in lead.source]
    items += [i for a in all_arrays() for values in a.sources.values() for i in values]
    return {href for item in items if (href := source_link(item)[1])} | _coil_urls()


def test_every_lead_has_a_page(site: Path) -> None:
    pages = {p.stem for p in (site / "leads").glob("*.html")}
    assert pages == set(IDS)
    index = (site / "index.html").read_text(encoding="utf-8")
    for lead_id in IDS:
        assert f'href="leads/{lead_id}.html"' in index


def test_every_array_has_a_page(site: Path) -> None:
    assert {p.stem for p in (site / "arrays").glob("*.html")} == set(ARRAY_IDS)
    index = (site / "index.html").read_text(encoding="utf-8")
    for array_id in ARRAY_IDS:
        assert f'href="arrays/{array_id}.html"' in index
    catalogue = json.loads((site / "catalogue.json").read_text(encoding="utf-8"))
    pages = {(x["family"], x["page"]) for x in catalogue}
    assert ("grids", "arrays/pmt_2110_04_032.html") in pages
    assert ("leads", "leads/medtronic_3389.html") in pages and len(pages) == 12


def test_index_has_a_family_switch(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")
    switch = index.split('class="family-switch"')[1].split("</nav>")[0]
    assert 'href="#leads"' in switch and 'href="#arrays"' in switch
    assert '<span class="n">4</span>' in switch  # the counts
    leads_part, arrays_part = index.split('<section class="family" id="arrays"')
    arrays_part = arrays_part.split('<section class="family" id="coils"')[0]
    # Each family its own facets: arrays by kind and pitch, leads by directionality.
    assert 'data-filter="dir"' in leads_part and 'data-filter="kind"' not in leads_part
    for facet in ("vendor", "kind", "contacts", "pitch", "ev", "oq"):
        assert f'data-filter="{facet}"' in arrays_part, facet
    assert 'data-filter="dir"' not in arrays_part
    kind = arrays_part.split('data-filter="kind"')[1].split("</select>")[0]
    assert "Strip (2)" in kind and "Grid (2)" in kind
    pitch = arrays_part.split('data-filter="pitch"')[1].split("</select>")[0]
    assert 'value="10.0" data-label="10 mm"' in pitch
    # One id per element, though both families have counts and lists.
    for name in ("count", "cards", "empty"):
        assert f'id="{name}-leads"' in index and f'id="{name}-arrays"' in index
    # Without scripts the controls are hidden and every card is a plain link.
    css = (site / "assets" / "style.css").read_text(encoding="utf-8")
    assert "html:not(.js) .controls { display: none; }" in css
    assert 'document.documentElement.className="js"' in index


def test_pages_parse_and_links_resolve(site: Path) -> None:
    _check_links(site, _source_urls())


def _check_links(
    site: Path,
    allowed_remote: set[str],
    base: str | None = None,
    prefixes: Sequence[str] = (REPOSITORY + "/",),
) -> None:
    pages = sorted(site.rglob("*.html"))
    assert len(pages) == len(IDS) + len(ARRAY_IDS) + len(COIL_IDS) + 5
    for page_path in pages:
        page = _parse(page_path)
        assert not page.errors, (page_path, page.errors)
        assert page.stack == [], (page_path, page.stack)
        assert page.ids, page_path
        for tag, attr, value in page.refs:
            parts = urlsplit(value)
            if parts.scheme or value.startswith("//"):
                ok = (
                    value in allowed_remote
                    or (base is not None and value.startswith(base + "/"))
                    or value.startswith(tuple(prefixes))
                )
                assert tag == "a" and ok, (page_path, value)
                continue
            assert not value.startswith("/"), (page_path, value)
            if parts.path:
                target = (page_path.parent / unquote(parts.path)).resolve()
                assert target.is_file(), (page_path, attr, value)
                assert site.resolve() in target.parents, (page_path, value)
                if parts.fragment and target.suffix == ".html" and "=" not in parts.fragment:
                    assert parts.fragment in _parse(target).ids, (page_path, value)
            elif parts.fragment:
                assert parts.fragment in page.ids, (page_path, value)


def _assert_no_remote_reference(site: Path, prefixes: Sequence[str] = (REPOSITORY + "/",)) -> None:
    """The assets name no remote address; the pages only the devices' sources (``_source_urls``:
    the leads' and arrays' source items, the coils' documents, field-model pointers and frame
    sources) and addresses starting with one of ``prefixes`` (the repository, the DOI), which
    ``_check_links`` checks are links (``<a href>``), not something the page loads."""
    for path in [*site.glob("assets/*"), *site.glob("*.html"), *site.glob("*/*.html")]:
        text = path.read_text(encoding="utf-8")
        text = re.sub(r'xmlns(:\w+)?="[^"]*"', "", text)
        for url in re.findall(r"(?:https?:)?//[^\s\"'<>)]+", text):
            if path.suffix == ".html" and url in _source_urls():
                continue
            if path.suffix == ".html" and url.startswith(tuple(prefixes)):
                continue
            if url.startswith("//") and path.suffix == ".js":
                continue  # a comment
            raise AssertionError(f"{path}: remote reference {url}")


def test_no_remote_reference_in_assets(site: Path) -> None:
    _assert_no_remote_reference(site)


REPO_URL = "https://example.invalid/owner/neurodevices"


def test_report_and_cite_by_default(site: Path) -> None:
    """Without options the pages link to the repository's forms; no DOI is claimed."""
    about = " ".join((site / "about.html").read_text(encoding="utf-8").split())
    assert f'href="{REPOSITORY}/issues/new?template=new-device.yml"' in about
    assert f'href="{REPOSITORY}/blob/HEAD/CITATION.cff"' in about
    assert "DOI: <strong>not yet assigned</strong>" in about and "placeholder</strong>" not in about
    page = (site / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert "wrong-or-missing-value.yml&amp;device=medtronic_3389" in page


def test_every_page_carries_the_notice(site: Path) -> None:
    """The footer and About word the notice as the README, the package and CITATION.cff do."""
    notice = "Research and education only, not for clinical use."
    for page in ("index.html", "about.html", "leads/medtronic_3389.html"):
        assert notice in " ".join((site / page).read_text(encoding="utf-8").split()), page


def test_report_and_cite_with_repo_and_doi(
    fixture_build: tuple[Path, Path], tmp_path: Path
) -> None:
    build, renders = fixture_build
    out = tmp_path / "site"
    doi = "10.5281/zenodo.1234567"
    build_site.build_site(build, renders, out, workers=1, repo_url=REPO_URL + "/", doi=doi)
    prefixes = (REPO_URL + "/", f"https://doi.org/{doi}")
    _check_links(out, _source_urls(), prefixes=prefixes)
    _assert_no_remote_reference(out, prefixes)
    about = " ".join((out / "about.html").read_text(encoding="utf-8").split())
    form = f"{REPO_URL}/issues/new?template="
    assert f'href="{form}wrong-or-missing-value.yml"' in about
    assert f'href="{form}new-device.yml"' in about
    assert f'href="{REPO_URL}/blob/HEAD/CONTRIBUTING.md"' in about
    assert f'href="{REPO_URL}/blob/HEAD/CITATION.cff"' in about
    assert f'href="https://doi.org/{doi}"' in about and "not yet assigned" not in about
    assert "<strong>placeholder</strong>" in about
    page = (out / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert f'href="{form}wrong-or-missing-value.yml&amp;device=medtronic_3389"' in page
    # The forms' field ids that the links fill in.
    forms = ROOT / ".github" / "ISSUE_TEMPLATE"
    assert "\n    id: device\n" in (forms / "wrong-or-missing-value.yml").read_text(
        encoding="utf-8"
    )
    assert (forms / "new-device.yml").is_file()


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("repo_url", "http://github.com/a/b"),
        ("repo_url", "https://github.com/a"),
        ("repo_url", "https://github.com/a/b/issues"),
        ("repo_url", "https://github.com/a/b?x=1"),
        ("doi", "zenodo.123"),
        ("doi", "https://doi.org/10.5281/zenodo.1"),
    ],
)
def test_repo_url_and_doi_checked(option: str, value: str, tmp_path: Path) -> None:
    """Checked before the build is read: nothing is written."""
    flag = "--" + option.replace("_", "-")
    kwargs: dict[str, Any] = {option: value}
    with pytest.raises(ValueError, match=flag):
        build_site.build_site(tmp_path / "build", None, tmp_path / "x", workers=1, **kwargs)
    assert build_site.main([str(tmp_path / "x"), "--build", str(tmp_path), flag, value]) == 1
    assert not (tmp_path / "x").exists()


def test_no_local_paths_published(site: Path, fixture_build: tuple[Path, Path]) -> None:
    local = (str(ROOT), str(fixture_build[0].parent), str(Path.home()), "~/")
    for path in site.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not [x for x in local if x in text], path


def test_downloads_follow_the_build(site: Path, fixture_build: tuple[Path, Path]) -> None:
    build, _ = fixture_build
    page = (site / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert "../data/export/step/medtronic_3389.step" in page
    assert "../data/export/glb/medtronic_3389.glb" in page
    assert "export/msh" not in page  # not built: not offered
    sensight_dl = (
        (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8").split('id="h-dl"')[1]
    )
    assert ".step" not in sensight_dl and "No STEP: test: no solid" in sensight_dl
    for rel in ("export/glb/medtronic_3389.glb", "leads.json", "tables/contacts.csv"):
        assert (site / "data" / rel).read_bytes() == (build / rel).read_bytes()


def test_pictures_and_themes(site: Path) -> None:
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert "../img/medtronic_b33005/hero-light.webp" in sensight
    # The turntable: muted, looping, no control bar, nothing loaded before it nears the screen,
    # its first frame (from the animated WebP) as the still.
    video = re.search(r"<video [^>]*>", sensight)
    assert video and 'data-src="../img/medtronic_b33005/turntable-light.mp4"' in video.group(0)
    for attr in ("muted", "loop", "playsinline", 'preload="none"'):
        assert attr in video.group(0)
    assert "controls" not in video.group(0) and "autoplay" not in video.group(0)
    assert 'data-poster="../img/medtronic_b33005/turntable-light-still.webp"' in video.group(0)
    assert (site / "img" / "medtronic_b33005" / "turntable-light-still.webp").is_file()
    # Gallery: the detail view opens full size; with one look there is no second hero.
    gallery = sensight.split('class="gallery"')[1].split("</ul>")[0]
    assert 'href="../img/medtronic_b33005/detail-light.webp"' in gallery
    assert "hero" not in gallery
    # Everything but the hero is loaded lazily.
    for img in re.findall(r"<img [^>]*src=[^>]*>", sensight):  # not the dialog's empty one
        assert ('loading="lazy"' in img) != ("hero-img" in img), img
    # one look: the same pictures in both themes, no theme classes
    assert "only-dark" not in sensight
    plain = (site / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert "turntable" not in plain  # one frame: no turntable
    dixi = (site / "leads" / "dixi_d08_18am.html").read_text(encoding="utf-8")
    assert "hero-dark.webp" in dixi and "hero-light.webp" in dixi
    assert 'class="hero-img only-dark"' in dixi
    # Two looks: the gallery offers the other look's hero, shown in the other theme.
    gallery = dixi.split('class="gallery"')[1].split("</ul>")[0]
    assert re.search(
        r'class="tile only-dark"><a class="zoom" href="../img/dixi_d08_18am/hero-light', gallery
    )
    assert re.search(
        r'class="tile only-light"><a class="zoom" href="../img/dixi_d08_18am/hero-dark', gallery
    )
    index = (site / "index.html").read_text(encoding="utf-8")
    assert 'class="card-img only-dark" src="img/dixi_d08_18am/thumb-dark.webp"' in index
    choi = (site / "leads" / "adtech_sd10r_sp05x_choi.html").read_text(encoding="utf-8")
    assert "No render" in choi and "No render.json for this lead" in choi
    with Image.open(site / "img" / "medtronic_b33005" / "hero-light.webp") as im:
        assert im.mode == "RGBA"  # the transparent render won


def test_evidence_on_cards_and_pages(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")
    card = re.search(r'<li class="card" data-id="adtech_sd10r_sp05x_choi"[^>]*>', index)
    assert card and 'data-ev="leaddbs3"' in card.group(0)
    assert "Lead-DBS 3.2.1 only" in (site / "leads" / "adtech_sd10r_sp05x_choi.html").read_text(
        encoding="utf-8"
    )
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert "Open question" in sensight and "Partly secondary" in sensight


def test_open_questions_name_their_leads() -> None:
    sections = md.sections((ROOT / "docs" / "OPEN-QUESTIONS.md").read_text(encoding="utf-8"))
    mapped = section_leads(sections)
    ids = {lead.id for lead in leads()}
    assert list(mapped) == [
        h
        for h, text in sections.items()
        if "\nArrays:" not in f"\n{text}" and "\nCoils:" not in f"\n{text}"
    ]
    for heading, lead_ids in mapped.items():
        assert lead_ids and set(lead_ids) <= ids, heading
    by_lead = open_questions_by_lead(sections)
    assert set(by_lead["aleva_directstim_directed"]) >= {
        "Aleva's oval contacts are drawn as arcs",
        "Aleva's stored contact centres: 1.82 mm or 1.85 mm",
    }
    assert by_lead["fhc_wu_rat_electrode"] == ("The rodent electrodes' stored contact centres",)
    with pytest.raises(ValueError, match="without a 'Leads:"):
        section_leads({**sections, "A new question": "Text naming `medtronic_3389` in prose."})


def test_open_questions_in_readers_words() -> None:
    for heading, text in md.sections(
        (ROOT / "docs" / "OPEN-QUESTIONS.md").read_text(encoding="utf-8")
    ).items():
        shown = reader_text(text)
        assert "§" not in shown and "report" not in shown.lower(), (heading, shown)
        assert "DECISIONS.md" not in shown and "Leads:" not in shown, heading
        assert "Arrays:" not in shown, heading
        assert "~/" not in shown and "scratch" not in shown, heading
    cartesia = reader_text(
        md.sections((ROOT / "docs" / "OPEN-QUESTIONS.md").read_text(encoding="utf-8"))[
            "Cartesia X/HX `marker_position`, to be checked on a CT"
        ]
    )
    assert cartesia.rstrip().endswith("shows where the marker's artefact centre lies.")


def test_open_questions_on_lead_pages(site: Path) -> None:
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    oq = sensight.split('id="h-oq"')[1].split("</section>")[0]
    assert "Medtronic SenSight B33005/B33015" in oq
    assert "§" not in oq and "report" not in oq.lower()
    evidence_page = (site / "evidence.html").read_text(encoding="utf-8")
    assert "§" not in evidence_page and "may be conservative" not in evidence_page
    flat = " ".join(evidence_page.split())
    assert "stricter than a reading of the record" in flat
    assert "not that each value was verified" in flat and "Primary source" not in flat


def test_evidence_levels() -> None:
    assert evidence(get_lead("adtech_sd10r_sp05x_choi")).level == "leaddbs3"
    assert evidence(get_lead("medtronic_3389")).level == "none-recorded"
    assert evidence(get_lead("neuropace_dl_344_10")).level == "partial"
    assert evidence(get_lead("medtronic_b33005")).level == "partial"  # marker from 3.2.1's mesh
    # source, and the wider words, count; an open question caps the level
    lead = get_lead("medtronic_3389")
    for changed in (
        replace(lead, source=("OSS-DBS 0.5.9 defaults",)),
        replace(lead, note="pers. comm. 2024"),
        replace(lead, note="measured on the mesh"),
        replace(lead, marker_source="LeadDBS"),
    ):
        assert evidence(changed).level == "partial", changed.source
    assert evidence(lead, ("A question",)).level == "partial"


def test_search_finds_the_names_tools_use(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")

    def words(lead_id: str) -> str:
        card = re.search(rf'<li class="card" data-id="{lead_id}"[^>]*data-search="([^"]*)"', index)
        assert card, lead_id
        return card.group(1)

    def finds(lead_id: str, query: str) -> bool:
        terms = re.findall(r"[a-z0-9]+", query.lower())
        return all(t in words(lead_id) for t in terms)

    assert finds("medtronic_3389", "Medtronic3389Custom")  # OSS-DBS class
    assert finds("medtronic_3389", "3389")
    assert finds("medtronic_b33005", "B33005") and finds("medtronic_b33005", "SenSight")
    assert finds("dixi_d08_18am", "D08-18AM")
    assert finds("dixi_d08_18am", "dixi_d08_18am")
    assert search_text(["B-33005"]) == "b 33005 b33005"
    # Filters show how many leads each option leaves.
    directional = index.split('data-filter="dir"')[1].split("</select>")[0]
    assert '<option value="yes" data-label="Yes">Yes (1)</option>' in directional
    assert '<option value="no" data-label="No">No (3)</option>' in directional


def test_link_mode(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    build, renders = fixture_build
    manifest = json.loads((build / "manifest.json").read_text(encoding="utf-8"))
    glb_bytes = next(f["bytes"] for f in manifest["files"] if f["path"].endswith("3389.glb"))
    out = tmp_path / "pages"
    base = "https://example.invalid/neurodevices/{version}"
    build_site.build_site(build, renders, out, workers=1, downloads="link", download_base=base)
    version = json.loads((build / "leads.json").read_text(encoding="utf-8"))["neurodevices_version"]
    real_base = f"https://example.invalid/neurodevices/{version}"
    _check_links(out, _source_urls(), real_base)
    page = (out / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    # Heavy formats are linked, with their size from the manifest; the page's files stay.
    assert f'href="{real_base}/step/medtronic_3389.step"' in page
    assert "../data/export/glb/medtronic_3389.glb" in page
    assert not (out / "data" / "export" / "step").exists()
    for rel in ("export/glb/medtronic_3389.glb", "export/svg/medtronic_3389.svg", "leads.json",
                "tables/contacts.csv"):  # fmt: skip
        assert (out / "data" / rel).read_bytes() == (build / rel).read_bytes(), rel
    assert size(glb_bytes) in page
    sensight = (out / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert f"{real_base}/pictures/medtronic_b33005/hero_alpha.png" in sensight
    grid = (out / "arrays" / "adtech_fg20c_sp10x.html").read_text(encoding="utf-8")
    assert f'href="{real_base}/grids/step/adtech_fg20c_sp10x.step"' in grid
    assert f'href="{real_base}/grids/obj/adtech_fg20c_sp10x.obj"' in grid
    assert "../data/grids/export/glb/adtech_fg20c_sp10x.glb" in grid
    assert f"{real_base}/grids/pictures-studio-light/adtech_fg20c_sp10x/hero_alpha.png" in grid
    for rel in ("grids/export/glb/adtech_fg20c_sp10x.glb", "grids/arrays.json",
                "grids/tables/array_contacts.csv",
                "grids/export/svg/pmt_2110_04_032.svg"):  # fmt: skip
        assert (out / "data" / rel).read_bytes() == (build / rel).read_bytes(), rel
    assert not (out / "data" / "grids" / "export" / "obj").exists()
    assert not list((out / "img").rglob("*.png"))
    about = (out / "about.html").read_text(encoding="utf-8")
    assert "not yet published" in about and real_base in about
    formats = (out / "formats.html").read_text(encoding="utf-8")
    assert f"{real_base}/neurodevices-{version}-step.zip" in formats
    assert f"{real_base}/neurodevices-{version}-grids-step.zip" in formats
    assert f"{real_base}/neurodevices-{version}-grids-pictures-studio-light.zip" in formats
    assert not published(real_base) and published("https://zenodo.org/records/1")

    none = tmp_path / "none"
    build_site.build_site(build, renders, none, workers=1, downloads="none")
    page = (none / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert "step" not in page.split('id="h-dl"')[1].lower().split("formats.html")[0]
    assert "../data/export/glb/medtronic_3389.glb" in page
    with pytest.raises(ValueError, match="download-base"):
        build_site.build_site(build, renders, tmp_path / "x", workers=1, downloads="link")


def test_release_archives(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    import zipfile

    build, renders = fixture_build
    sizes = build_release.build_release(build, renders, tmp_path / "a")
    build_release.build_release(build, renders, tmp_path / "b")
    version = json.loads((build / "leads.json").read_text(encoding="utf-8"))["neurodevices_version"]
    names = set(sizes)
    assert {f"neurodevices-{version}-{g}.zip" for g in ("glb", "svg", "step", "index",
            "meshes", "tables", "pictures", "pictures-dark", "grids-glb", "grids-step",
            "grids-index", "grids-meshes", "grids-tables",
            "grids-pictures-studio-light")} <= names  # fmt: skip
    assert not any("grids" in n and "studio-dark" in n for n in names)
    for name in names:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    sums = (tmp_path / "a" / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(sums) == len(names)
    for line in sums:
        digest, name = line.split("  ")
        assert hashlib.sha256((tmp_path / "a" / name).read_bytes()).hexdigest() == digest
    with zipfile.ZipFile(tmp_path / "a" / f"neurodevices-{version}-step.zip") as zf:
        assert zf.namelist() == ["step/medtronic_3389.step"]
        assert zf.infolist()[0].date_time == (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(tmp_path / "a" / f"neurodevices-{version}-pictures.zip") as zf:
        listed = zf.namelist()
        assert listed == sorted(listed) and "pictures/medtronic_b33005/hero_alpha.png" in listed
        assert not any("grids" in n or "fg20c" in n for n in listed)
    with zipfile.ZipFile(tmp_path / "a" / f"neurodevices-{version}-grids-step.zip") as zf:
        assert zf.namelist() == ["grids/step/adtech_fg20c_sp10x.step"]
    with zipfile.ZipFile(tmp_path / "a" / f"neurodevices-{version}-grids-index.zip") as zf:
        assert zf.namelist() == ["grids/arrays.json", "grids/placement_cases.json"]
    name = f"neurodevices-{version}-grids-pictures-studio-light.zip"
    with zipfile.ZipFile(tmp_path / "a" / name) as zf:
        assert "grids/pictures-studio-light/adtech_fg20c_sp10x/conformed.png" in zf.namelist()
    with zipfile.ZipFile(tmp_path / "a" / f"neurodevices-{version}-index.zip") as zf:
        assert "manifest.json" in zf.namelist() and "grids/arrays.json" not in zf.namelist()
    with pytest.raises(SystemExit, match="not empty"):
        build_release.build_release(build, renders, tmp_path / "a")


def test_release_site_archive(fixture_build: tuple[Path, Path], site: Path, tmp_path: Path) -> None:
    """``--site``: the site under ``site/`` in ``-site.zip``, dot files too, in SHA256SUMS."""
    import zipfile

    build, renders = fixture_build
    version = json.loads((build / "leads.json").read_text(encoding="utf-8"))["neurodevices_version"]
    out = tmp_path / "a"
    assert build_release.main([str(build), str(out), "--site", str(site)]) == 0
    name = f"neurodevices-{version}-site.zip"
    with zipfile.ZipFile(out / name) as zf:
        listed = zf.namelist()
    on_disk = sorted(p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file())
    assert listed == sorted(f"site/{p}" for p in on_disk)
    assert {"site/index.html", "site/.nojekyll", "site/.neurodevices-site"} <= set(listed)
    assert name in (out / "SHA256SUMS").read_text(encoding="utf-8")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "index.html").write_text("x")
    with pytest.raises(SystemExit, match="not a site"):
        build_release.build_release(build, None, tmp_path / "b", tmp_path / "other")


def test_release_refuses_a_build_it_should_not_publish(
    fixture_build: tuple[Path, Path], tmp_path: Path
) -> None:
    """Archives only of a whole build of this checkout: one that differs from its manifest, has
    a default format missing, is of other data or another version, is refused; nothing is
    written."""
    build, _ = fixture_build

    def refused(name: str, match: str) -> None:
        with pytest.raises(BuildMismatch, match=match):
            build_release.build_release(tmp_path / name, None, tmp_path / f"out-{name}")
        assert not (tmp_path / f"out-{name}").exists()
        assert build_release.main([str(tmp_path / name), str(tmp_path / f"cli-{name}")]) == 1

    edited = shutil.copytree(build, tmp_path / "edited")
    (edited / "tables" / "contacts.csv").write_text("x")
    refused("edited", "contacts.csv: 1 bytes")
    no_ply = shutil.copytree(build, tmp_path / "no_ply")
    shutil.rmtree(no_ply / "export" / "ply")
    manifest = json.loads((no_ply / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"] = [f for f in manifest["files"] if "/ply/" not in f["path"]]
    next(f for f in manifest["formats"] if f["name"] == "ply")["status"] = "skipped"
    (no_ply / "manifest.json").write_text(json.dumps(manifest))
    refused("no_ply", "required format ply: skipped")
    for name, key, value in (("other_data", "data_digest", "0" * 64),
                             ("other_version", "neurodevices_version", "0.0.1")):  # fmt: skip
        other = shutil.copytree(build, tmp_path / name)
        manifest = json.loads((other / "manifest.json").read_text(encoding="utf-8"))
        target = manifest["families"][0] if key == "data_digest" else manifest
        target[key] = value
        (other / "manifest.json").write_text(json.dumps(manifest))
        for family in manifest["families"]:  # the indexes agree with the manifest
            index = json.loads((other / family["index"]).read_text(encoding="utf-8"))
            index[key] = family[key] if key == "data_digest" else value
            (other / family["index"]).write_text(json.dumps(index))
        _reseal(other)
        refused(name, "leads: data digest 000000000000" if key == "data_digest" else "0.0.1")


def test_only_a_build_manifest_of_this_format_is_read(
    fixture_build: tuple[Path, Path], tmp_path: Path
) -> None:
    from neurodevices.build import MANIFEST_FORMAT_VERSION

    build, _ = fixture_build
    for name, change, match in (
        ("other-format", {"format": "neurodevices.leads"}, "not a neurodevices build manifest"),
        ("older", {"format_version": MANIFEST_FORMAT_VERSION - 1}, "manifest format version"),
    ):
        other = shutil.copytree(build, tmp_path / name)
        manifest = json.loads((other / "manifest.json").read_text(encoding="utf-8"))
        (other / "manifest.json").write_text(json.dumps({**manifest, **change}))
        with pytest.raises(BuildMismatch, match=match):
            build_site.build_site(other, None, tmp_path / f"site-{name}", workers=1)
        with pytest.raises(BuildMismatch, match=match):
            build_release.build_release(other, None, tmp_path / f"release-{name}")


def test_pictures_need_pillow_unless_copied(
    fixture_build: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build, renders = fixture_build
    monkeypatch.setattr(build_site, "have_pillow", lambda: False)
    with pytest.raises(ValueError, match="--copy-pictures"):
        build_site.build_site(build, renders, tmp_path / "webp", workers=1)
    assert not (tmp_path / "webp").exists()
    build_site.build_site(build, renders, tmp_path / "copied", workers=1, convert=False)
    assert (tmp_path / "copied" / "img" / "medtronic_b33005" / "hero-light.png").is_file()
    build_site.build_site(build, None, tmp_path / "none", workers=1)  # no pictures: no Pillow


def test_render_names(tmp_path: Path) -> None:
    for rel in (
        "a_lead/hero.png",
        "a_lead/hero_alpha@2x.png",
        "dark/a_lead/detail_alpha.png",
        "a_lead_dark_thumb.webp",
        "a_lead/turntable_frames/0001.png",
        "other/hero.png",
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(b"")
    found = {
        (f.look, f.view, f.alpha, f.scale) for f in scan_renders(tmp_path, {"a_lead"})["a_lead"]
    }
    assert found == {
        ("", "hero", False, 1),
        ("", "hero", True, 2),
        ("dark", "detail", True, 1),
        ("dark", "thumb", False, 1),
    }


def test_site_without_renders_and_refuses_foreign_folder(
    fixture_build: tuple[Path, Path], tmp_path: Path
) -> None:
    build, _ = fixture_build
    out = tmp_path / "plain"
    build_site.build_site(build, None, out, workers=1)
    assert not (out / "img").exists()
    assert (out / "leads" / "medtronic_3389.html").is_file()
    build_site.build_site(build, None, out, workers=1)  # replaces its own output
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("x")
    with pytest.raises(SystemExit, match="not written by this tool"):
        build_site.build_site(build, None, foreign, workers=1)
    assert (foreign / "keep.txt").is_file()


def test_other_data_refused(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    build, _ = fixture_build
    other = tmp_path / "build"
    shutil.copytree(build, other)
    index = json.loads((other / "leads.json").read_text(encoding="utf-8"))
    index["data_digest"] = "0" * 64
    (other / "leads.json").write_text(json.dumps(index))
    with pytest.raises(ValueError, match="other lead data"):
        build_site.build_site(other, None, tmp_path / "out", workers=1)


def test_vendored_model_viewer_is_pinned() -> None:
    script = build_site.MODEL_VIEWER
    assert hashlib.sha256(script.read_bytes()).hexdigest() == build_site.MODEL_VIEWER_SHA256
    notice = (script.parent / "NOTICE.md").read_text(encoding="utf-8")
    assert "4.4.0" in notice and build_site.MODEL_VIEWER_SHA256 in notice
    assert (script.parent / "LICENSE").is_file()


def test_markdown_drops_off_site_links() -> None:
    out = md.render("See [here](https://example.org) and [there](#x), `a|b` **b**.")
    assert "example.org" not in out and 'href="#x"' in out and "<strong>b</strong>" in out


def test_build_checked_against_manifest(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    build, _ = fixture_build

    def refused(change: str, match: str) -> None:
        other = shutil.copytree(build, tmp_path / change)
        if change == "edit":
            path = other / "export" / "glb" / "medtronic_3389.glb"
            data = bytearray(path.read_bytes())
            data[100] ^= 1  # same size, other bytes
            path.write_bytes(bytes(data))
        elif change == "truncate":
            path = other / "tables" / "contacts.csv"
            path.write_bytes(path.read_bytes()[:-1])
        elif change == "unlisted":
            (other / "export" / "glb" / "extra.glb").write_bytes(b"x")
        elif change == "removed":
            (other / "export" / "svg" / "medtronic_3389.svg").unlink()
        elif change == "no-manifest":
            (other / "manifest.json").unlink()
        with pytest.raises(BuildMismatch, match=match):
            build_site.build_site(other, None, tmp_path / f"out-{change}", workers=1)

    refused("edit", "medtronic_3389.glb: sha256 differs")
    refused("truncate", "contacts.csv: .* bytes, the manifest says")
    refused("unlisted", "extra.glb: not listed")
    refused("removed", "medtronic_3389.svg: listed, missing")
    refused("no-manifest", "no manifest.json")
    with pytest.raises(BuildMismatch, match="required format step: partial, no file for adtech"):
        build_site.build_site(build, None, tmp_path / "req", workers=1, require=("step",))
    with pytest.raises(BuildMismatch, match="grids/pmt_2110_04_032"):
        build_site.build_site(build, None, tmp_path / "req", workers=1, require=("step",))
    with pytest.raises(BuildMismatch, match="required format msh: skipped"):
        build_site.build_site(build, None, tmp_path / "req", workers=1, require=("msh",))
    build_site.build_site(build, None, tmp_path / "req", workers=1, require=("svg", "tables"))
    assert build_site.main([str(tmp_path / "m"), "--build", str(build), "--require", "step"]) == 1


def test_missing_formats_shown(site: Path) -> None:
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert "No STEP: test: no solid" in sensight
    assert "No STEP" not in (site / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    formats = (site / "formats.html").read_text(encoding="utf-8")
    assert "not built: gmsh is not installed" in formats
    assert "3 leads without a file" in formats


def test_renders_from_other_data(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    from neurodevices import data_digest

    build, renders = fixture_build
    renders = shutil.copytree(renders, tmp_path / "renders")
    old = "1" * 64
    _render_json(renders, "medtronic_3389", old)  # every picture from other data
    _render_json(  # per view: the light hero is current, the detail is not
        renders,
        "medtronic_b33005",
        data_digest(),
        [{"look": "", "view": "hero", "data_digest": data_digest()},
         {"look": "", "view": "detail", "data_digest": old}],
    )  # fmt: skip
    out = tmp_path / "site"
    build_site.build_site(build, renders, out, workers=1)
    page = (out / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert "hero-light" not in page and "No render" in page
    assert "rendered from other lead data (data digest 111111111111) are not shown" in page
    sensight = (out / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert "hero-light.webp" in sensight and "detail-light" not in sensight
    assert 'class="banner"' not in sensight

    allowed = tmp_path / "allowed"
    build_site.build_site(build, renders, allowed, workers=1, allow_other_data=True)
    page = (allowed / "leads" / "medtronic_3389.html").read_text(encoding="utf-8")
    assert "hero-light" in page and 'class="banner"' in page
    assert old in page and data_digest() in page.split('class="banner"')[1]


@pytest.mark.parametrize("n", [i for i, x in enumerate(PY_EXAMPLES) if x[3]])
def test_python_examples_run(n: int, fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    """Each example of the Python page runs as written in a build folder."""
    heading, _, code, _ = PY_EXAMPLES[n]
    for module in re.findall(r"^(?:import|from) (\w+)", code, re.MULTILINE):
        importorskip(module, "readers")
    build, _ = fixture_build
    script = tmp_path / "example.py"
    script.write_text(code)
    env = this_tree_env()
    run = subprocess.run(
        [sys.executable, str(script)], cwd=build, capture_output=True, text=True, env=env
    )
    assert run.returncode == 0, (heading, run.stderr)
    if "trimesh" in code:  # millimetres after the scale: tip at 0, shaft top at 70
        assert "70." in run.stdout and "0.07" not in run.stdout, run.stdout


def test_about_states_the_lead_conventions(site: Path) -> None:
    about = " ".join((site / "about.html").read_text(encoding="utf-8").split())
    assert "cut 70 mm from the tip" in about and "drawn domed" in about


class _Tables(HTMLParser):
    """The cells of each ``<table>`` of a page, as text, row by row, by the table's class."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: dict[str, list[list[str]]] = {}
        self.current: str | None = None
        self.cell: list[str] | None = None
        self.exact: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.current = dict(attrs).get("class") or ""
            self.tables[self.current] = []
        elif tag == "tr" and self.current is not None:
            self.tables[self.current].append([])
        elif tag in ("td", "th") and self.current is not None:
            self.cell = []
            # A long value is shown rounded; its exact text is the cell's data-exact.
            self.exact = dict(attrs).get("data-exact")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self.cell is not None and self.current is not None:
            shown = "".join(self.cell).strip()
            if self.exact is not None:
                rounded = re.sub(r"\*?\s*(mm²|mm|°)?$", "", shown).replace("−", "-")
                assert abs(float(rounded) - float(self.exact.replace("−", "-"))) <= 5e-5
            self.tables[self.current][-1].append(shown if self.exact is None else self.exact)
            self.cell = None
        elif tag == "table":
            self.current = None

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell.append(data)


def _cell_value(text: str) -> str | float:
    """A page cell as a value: units dropped, U+2212 read as a minus."""
    text = re.sub(r"\s*(mm²|mm|°)$", "", text).replace("−", "-")
    if text == "–":
        return ""
    if text == "up the shaft":
        return float("inf")
    if text in ("yes", "no"):
        return "true" if text == "yes" else "false"
    try:
        return float(text)
    except ValueError:
        return text


def _csv_value(text: str) -> str | float:
    try:
        return float(text)
    except ValueError:
        return text


#: Page header (its first word) or row label -> CSV column; fixed here, not taken from pages.py.
CONTACT_HEADERS = {"Contact": "contact", "Level": "level", "Kind": "kind", "From": "z0", "To": "z1",
                   "Diameter": "diameter", "Azimuth": "azimuth", "Arc": "arc", "Area": "area",
                   "x": "x", "y": "y", "z": "z"}  # fmt: skip
DIMENSION_LABELS = {
    "Contacts": "num_contacts", "Levels": "num_levels", "Tip is a contact": "tip_is_contact",
    "Tip length": "tip_length", "Contact length": "contact_length",
    "Spacing, edge to edge": "contact_spacing", "Lead diameter": "lead_diameter",
    "Contact diameter": "contact_diameter", "Tip diameter": "tip_diameter",
    "Diameter between contacts": "gap_diameter", "Array start (from tip)": "array_start",
    "Array end (from tip)": "array_end", "Array span": "array_span", "Segment arc": "segment_arc",
    "Marker position (from tip)": "marker_position", "Marker start (from tip)": "marker_start",
    "Marker end (from tip)": "marker_end",
}  # fmt: skip


def test_tables_read_back_exactly(site: Path, fixture_build: tuple[Path, Path]) -> None:
    """The contact and dimension tables of each lead page equal the build's CSV cell by cell."""
    import csv

    build, _ = fixture_build
    with open(build / "tables" / "contacts.csv", newline="", encoding="utf-8") as f:
        contacts = list(csv.DictReader(f))
    with open(build / "tables" / "leads.csv", newline="", encoding="utf-8") as f:
        lead_rows = {r["id"]: r for r in csv.DictReader(f)}
    compared = 0
    for lead_id in IDS:
        parser = _Tables()
        parser.feed((site / "leads" / f"{lead_id}.html").read_text(encoding="utf-8"))
        head, *rows = parser.tables["contacts"]
        columns = [CONTACT_HEADERS[h.split()[0]] for h in head]
        expected = [r for r in contacts if r["lead_id"] == lead_id]
        assert len(rows) == len(expected), lead_id
        for row, want in zip(rows, expected, strict=True):
            for col, cell in zip(columns, row, strict=True):
                assert _cell_value(cell) == _csv_value(want[col]), (lead_id, want["contact"], col)
                compared += 1
        spec = parser.tables["spec"]
        assert spec, lead_id
        for label, cell in spec:
            col = DIMENSION_LABELS[label]
            assert _cell_value(cell) == _csv_value(lead_rows[lead_id][col]), (lead_id, col)
            compared += 1
    assert compared > 200


def test_recorded_changes_readable(site: Path) -> None:
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    changes = sensight.split('class="changes"')[1].split("</ul>\n")[0]
    assert "{'z'" not in changes and "&#x27;z&#x27;" not in changes
    assert "z 12.1–14.4 mm, faces contact 3, arc 90° to 0°, edge 45°, taper plane" in changes


def test_changes_rows_must_parse() -> None:
    head = (
        "## T\n\n| Date | Lead | Field | Old | New | Reason |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
    )
    good = head + "| 2026-11-30 | medtronic_3389 | tip_length | `1.5` | unset | Why. |\n"
    (row,) = _change_rows(good, {"medtronic_3389"})
    assert row["old"] == 1.5 and row["new"] is None and row["field"] == "tip_length"
    for bad, match in (
        ("| 2026-11-30 | medtronic_3389 | tip_length | 1.5 | unset | Why. |", "not `literal`"),
        ("| 30.11.2026 | medtronic_3389 | tip_length | `1.5` | unset | Why. |", "date"),
        ("| 2026-11-30 | nonexistent | tip_length | `1.5` | unset | Why. |", "unknown lead"),
        ("| 2026-11-30 | medtronic_3389 | tip_length | `1.5` | Why. |", "5 cells"),
        ("| 2026-11-30 | medtronic_3389 | tip_length | `[1,` | unset | Why. |", "line 5"),
    ):
        with pytest.raises(ValueError, match=match):
            _change_rows(head + bad + "\n", {"medtronic_3389"})


def test_conventions_stated(site: Path) -> None:
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert "from +x towards +y, −180° to 180°" in sensight
    assert "from +x towards +y" not in (site / "leads" / "medtronic_3389.html").read_text(
        encoding="utf-8"
    )


def test_cannula_contacts_explained() -> None:
    from types import SimpleNamespace

    from ndsite.pages import _cannula_text

    smartflow = SimpleNamespace(lead=get_lead("smartflow_ngs_nc_06"))
    assert "metal sections as the lead file models them" in _cannula_text(smartflow)  # type: ignore[arg-type]
    assert _cannula_text(SimpleNamespace(lead=get_lead("medtronic_3389"))) == ""  # type: ignore[arg-type]


# -- cortical arrays ----------------------------------------------------------------------------

#: The array dimension table's row label -> ``arrays.csv`` column; fixed here, not taken from
#: ``ndsite.arrays``.
ARRAY_DIMENSION_LABELS = {
    "Contacts": "num_contacts", "Of them on the sheet's back": "num_back", "Rows": "rows",
    "Places per row": "cols", "Pitch along a row": "pitch", "Pitch between rows": "row_pitch",
    "Numbering order": "order", "Next row towards": "next_row",
    "Exposed diameter": "exposed_diameter", "Disc diameter": "disc_diameter",
    "Exposed area": "exposed_area", "Disc thickness": "contact_thickness",
    "Cover over the disc's rim": "cover", "Contact material": "contact_material",
    "Sheet thickness": "sheet_thickness", "Sheet material": "sheet_material",
    "Outline width (x)": "width", "Outline length (y)": "length",
    "Corner radii": "corner_radius", "Outline area": "outline_area",
}  # fmt: skip
ARRAY_CONTACT_HEADERS = {"Contact": "contact", "Row": "row", "Column": "col", "x": "x",
                         "y": "y", "z": "z", "Face": "face", "Tail": "tail"}  # fmt: skip


def _array_cell(text: str, column: str) -> object:
    """A page cell of an array table as the CSV's value: drawn mark and unit dropped; corner
    radii as a list."""
    text = re.sub(r"\*?\s*(mm²|mm)?$", "", text).replace("−", "-")
    if column == "corner_radius":
        return [float(v) for v in text.split(",")]
    return _cell_value(text)


def test_array_tables_read_back_exactly(site: Path, fixture_build: tuple[Path, Path]) -> None:
    """The dimension and contact tables of each array page equal ``arrays.csv`` and
    ``array_contacts.csv`` cell by cell, and every row of the CSV is on the page."""
    import csv

    build, _ = fixture_build
    with open(build / "grids" / "tables" / "array_contacts.csv", newline="", encoding="utf-8") as f:
        contacts = list(csv.DictReader(f))
    with open(build / "grids" / "tables" / "arrays.csv", newline="", encoding="utf-8") as f:
        rows = {r["id"]: r for r in csv.DictReader(f)}
    compared = 0
    for array_id in ARRAY_IDS:
        parser = _Tables()
        parser.feed((site / "arrays" / f"{array_id}.html").read_text(encoding="utf-8"))
        head, *body = parser.tables["contacts array-contacts"]
        columns = [ARRAY_CONTACT_HEADERS[h.split()[0]] for h in head]
        expected = [r for r in contacts if r["array_id"] == array_id]
        assert len(body) == len(expected) == get_array(array_id).num_contacts, array_id
        for row, want in zip(body, expected, strict=True):
            for col, cell in zip(columns, row, strict=True):
                assert _cell_value(cell) == _csv_value(want[col]), (array_id, want["contact"], col)
                compared += 1
        # Columns the CSV leaves empty for this array are left out, the others are all there.
        filled = {c for c in ARRAY_CONTACT_HEADERS.values() if any(r[c] for r in expected)}
        assert set(columns) == filled - {"array_id"}, array_id
        _, *spec = parser.tables["spec array-spec"]
        shown = set()
        for label, value, _basis in spec:
            col = ARRAY_DIMENSION_LABELS[label]
            text = rows[array_id][col]
            if col == "corner_radius":
                assert _array_cell(value, col) == [float(v) for v in text.split("; ")], array_id
            else:
                assert _array_cell(value, col) == _csv_value(text), (array_id, col)
            shown.add(col)
            compared += 1
        listed = {c for c in ARRAY_DIMENSION_LABELS.values() if rows[array_id][c] not in ("", "0")}
        assert shown == listed, (array_id, listed ^ shown)
    assert compared > 250


def test_array_drawn_values_shown_as_drawn(site: Path) -> None:
    """Each dimension says where it comes from: stated with its sources, or drawn by a named
    convention that links to the Evidence page; the drawing says which side it shows."""
    page = (site / "arrays" / "adtech_fg20c_sp10x.html").read_text(encoding="utf-8")
    table = page.split('class="spec array-spec"')[1].split("</table>")[0]
    rows = {
        m.group(1): m.group(0)
        for m in re.finditer(r'<tr class="basis-\w+"><th scope="row">([^<]+)</th>.*?</tr>', table)
    }
    assert (
        "basis-stated" in rows["Pitch along a row"] and 'href="#src-' in rows["Pitch along a row"]
    )
    assert "basis-stated" in rows["Outline width (x)"]  # Ad-Tech states the grid's size
    for label, ref in (("Corner radii", "d7"), ("Disc thickness", "d8"),
                       ("Cover over the disc&#x27;s rim", "d8")):  # fmt: skip
        assert "Drawn, not stated" in rows[label], label
        assert f'href="../evidence.html#{ref}"' in rows[label], label
        assert "DECISIONS.md" not in rows[label]
    assert "Computed" in rows["Exposed area"]
    assert "Drawn, not stated" in rows["Outline area"]  # its corners are drawn
    assert "View A shows the contact side" in page
    evidence_page = (site / "evidence.html").read_text(encoding="utf-8")
    for n in range(6, 16):
        assert f'id="d{n}"' in evidence_page
    # A stated bound is shown with the drawn value (DIXI "< 0.8 mm" is not in the fixture).
    pmt = (site / "arrays" / "pmt_2110_04_032.html").read_text(encoding="utf-8")
    exposed = pmt.split(">Exposed diameter</th>")[1].split("</tr>")[0]
    assert "3*" in exposed and "Drawn, not stated" in exposed and "#d9" in exposed
    disc = pmt.split(">Disc diameter</th>")[1].split("</tr>")[0]
    assert "basis-stated" not in disc and "Stated" in disc  # the disc is stated, 3.0 mm
    # Every source the file cites is listed, numbered, once.
    items = list(dict.fromkeys(i for v in get_array("pmt_2110_04_032").sources.values() for i in v))
    for n, _item in enumerate(items, start=1):
        assert f'id="src-{n}"' in pmt
    assert f'id="src-{len(items) + 1}"' not in pmt


def test_array_evidence_levels() -> None:
    expected = {
        "adtech_fg20c_sp10x": "shape-drawn",
        "dixi_302654_000": "shape-drawn",
        "pmt_2110_04_032": "contact-drawn",
        "neuropace_cortical_strip_lead": "contact-drawn",
        "pmt_2110tx_16_076": "layout-drawn",  # next_row drawn
        "pmt_2110_12_003": "layout-drawn",  # positions drawn
    }
    for array_id, level in expected.items():
        assert array_evidence(get_array(array_id)).level == level, array_id
    # Nothing drawn: every dimension stated; an open question does not change the level.
    stated = replace(get_array("adtech_fg20c_sp10x"), drawn={})
    assert array_evidence(stated).level == "stated"
    assert array_evidence(stated, ("A question",)).level == "stated"
    ev = array_evidence(get_array("dixi_302654_000"))
    assert any("Sheet thickness drawn" in r and "at most 0.8 mm" in r for r in ev.reasons)
    assert set(ARRAY_LEVELS) == {"stated", "shape-drawn", "contact-drawn", "layout-drawn"}


def test_array_evidence_on_cards_and_pages(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")
    for array_id, level in (("pmt_2110tx_16_076", "layout-drawn"),
                            ("pmt_2110_04_032", "contact-drawn"),
                            ("adtech_fg20c_sp10x", "shape-drawn")):  # fmt: skip
        card = re.search(rf'<li class="card" data-id="{array_id}"[^>]*>', index)
        assert card and f'data-ev="{level}"' in card.group(0), array_id
        page = (site / "arrays" / f"{array_id}.html").read_text(encoding="utf-8")
        assert ARRAY_LEVELS[level][0].replace("'", "&#x27;") in page, array_id
    evidence_page = " ".join((site / "evidence.html").read_text(encoding="utf-8").split())
    assert 'id="arrays-levels"' in evidence_page and 'id="leads-levels"' in evidence_page
    # Counts per level of the arrays in the site.
    assert "0 arrays" in evidence_page and "2 arrays" in evidence_page
    assert "1 array<" in evidence_page
    stats = index.split('<section class="family" id="arrays"')[1].split('class="stats levels"')[1]
    assert "0 Every dimension stated · 1 Layout stated; outline or thickness drawn" in stats


def test_array_open_questions() -> None:
    sections = md.sections((ROOT / "docs" / "OPEN-QUESTIONS.md").read_text(encoding="utf-8"))
    mapped = section_arrays(sections)
    ids = {a.id for a in all_arrays()}
    for heading, array_ids in mapped.items():
        assert set(array_ids) <= ids, heading
    by_array = open_questions_by_array(sections)
    assert "PMT grids: which side the catalogue draws" in by_array["pmt_2110tx_16_076"]
    assert "pmt_2110_04_032" not in by_array
    # A section about arrays outside the collection names none.
    assert mapped["Arrays not in the collection yet"] == ()


def test_array_open_questions_on_the_right_pages(site: Path) -> None:
    grid = (site / "arrays" / "pmt_2110tx_16_076.html").read_text(encoding="utf-8")
    oq = grid.split('id="h-oq"')[1].split("</section>")[0]
    assert "PMT grids: which side the catalogue draws" in oq
    assert "Arrays:" not in oq and "DECISIONS.md" not in oq
    assert 'id="h-oq"' not in (site / "arrays" / "pmt_2110_04_032.html").read_text(encoding="utf-8")
    for lead_id in IDS:
        assert "PMT grids" not in (site / "leads" / f"{lead_id}.html").read_text(encoding="utf-8")
    sensight = (site / "leads" / "medtronic_b33005.html").read_text(encoding="utf-8")
    assert "Ad-Tech contact metal" not in sensight
    evidence_page = (site / "evidence.html").read_text(encoding="utf-8")
    assert "Arrays not in the collection yet" in evidence_page
    concerns = evidence_page.split('id="pmt-grids-which-side-the-catalogue-draws"')[1]
    assert 'href="arrays/pmt_2110tx_16_076.html"' in concerns.split("</p>")[0]


def test_array_pictures(site: Path) -> None:
    """Pictures where render.json names the arrays' digest; the conformed one only with its
    caption; a page without pictures says so."""
    grid = (site / "arrays" / "adtech_fg20c_sp10x.html").read_text(encoding="utf-8")
    assert "../img/arrays/adtech_fg20c_sp10x/hero-light.webp" in grid
    conformed = grid.split('class="view conformed"')[1].split("</figure>")[0]
    assert "conformed-light.webp" in conformed and f"<figcaption>{ILLUSTRATION}" in conformed
    assert (site / "img" / "arrays" / "adtech_fg20c_sp10x" / "conformed-light.webp").is_file()
    assert "adtech_fg20c_sp10x-conformed.png" in grid  # offered as rendered
    no_caption = (site / "arrays" / "pmt_2110tx_16_076.html").read_text(encoding="utf-8")
    assert "hero-light.webp" in no_caption and "conformed-light" not in no_caption
    assert "The conformed picture is not shown: render.json gives it no caption." in no_caption
    other = (site / "arrays" / "pmt_2110_12_003.html").read_text(encoding="utf-8")
    assert "hero-light" not in other and "No render of this array yet" in other
    assert "rendered from other array data" in other
    plain = (site / "arrays" / "pmt_2110_04_032.html").read_text(encoding="utf-8")
    assert "No render of this array yet" in plain and "<img" not in plain.split("</header>")[1]
    index = (site / "index.html").read_text(encoding="utf-8")
    card = index.split('data-id="pmt_2110_04_032"')[1].split("</li>")[0]
    assert "card-noimg" in card
    card = index.split('data-id="adtech_fg20c_sp10x"')[1].split("</li>")[0]
    assert 'src="img/arrays/adtech_fg20c_sp10x/thumb-light.webp"' in card


def test_array_page_shows_layout_viewer_and_digest(site: Path) -> None:
    from neurodevices import data_digest

    page = (site / "arrays" / "pmt_2110_12_003.html").read_text(encoding="utf-8")
    flat = " ".join(page.split())
    assert "Contacts 7, 8, 9, 10, 11, 12 lie on the sheet's back" in flat
    assert "Contact positions: drawn, not stated; each back contact" in flat
    assert data_digest("grids") in page
    viewer = re.search(r'<div class="viewer"[^>]*>', page, re.S)
    assert viewer and 'data-glb="../data/grids/export/glb/pmt_2110_12_003.glb"' in viewer.group(0)
    # The GLB is in metres: the camera's target and distance are too (a strip some cm long).
    target = re.search(r'data-target="([^"]+)"', viewer.group(0))
    orbit = re.search(r'data-orbit="([^"]+)"', viewer.group(0))
    assert target and orbit
    assert all(v.endswith("m") and abs(float(v[:-1])) < 0.2 for v in target.group(1).split())
    assert 0.01 < float(orbit.group(1).split()[-1][:-1]) < 0.5
    grid = " ".join(
        (site / "arrays" / "pmt_2110tx_16_076.html").read_text(encoding="utf-8").split()
    )
    assert "Side the next row lies on: drawn, not stated" in grid and "#d10" in grid


def test_array_downloads(site: Path, fixture_build: tuple[Path, Path]) -> None:
    build, _ = fixture_build
    page = (site / "arrays" / "adtech_fg20c_sp10x.html").read_text(encoding="utf-8")
    downloads = page.split('id="h-dl"')[1].split("</section>")[0]
    for rel in ("grids/meshes/adtech_fg20c_sp10x.ndam",
                "grids/export/glb/adtech_fg20c_sp10x.glb",
                "grids/export/svg/adtech_fg20c_sp10x.svg",
                "grids/export/obj/adtech_fg20c_sp10x.obj",
                "grids/export/step/adtech_fg20c_sp10x.step"):  # fmt: skip
        assert f'href="../data/{rel}"' in downloads, rel
        assert (site / "data" / rel).read_bytes() == (build / rel).read_bytes()
    assert "NDAM" in downloads
    strip = (site / "arrays" / "pmt_2110_04_032.html").read_text(encoding="utf-8")
    assert "No STEP: test: no array solid" in strip
    formats = " ".join((site / "formats.html").read_text(encoding="utf-8").split())
    assert 'id="formats-arrays"' in formats and "3 arrays without a file" in formats
    assert "one named body per contact and the sheet" in formats
    assert "grids/arrays.json" in formats


def test_family_digest_checked(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    """A build whose arrays come from other data, or whose arrays' index and manifest disagree,
    is refused."""
    build, _ = fixture_build
    other = shutil.copytree(build, tmp_path / "other")
    index = json.loads((other / "grids" / "arrays.json").read_text(encoding="utf-8"))
    index["data_digest"] = "0" * 64
    (other / "grids" / "arrays.json").write_text(json.dumps(index))
    _reseal(other)
    manifest = json.loads((other / "manifest.json").read_text(encoding="utf-8"))
    next(f for f in manifest["families"] if f["name"] == "grids")["data_digest"] = "0" * 64
    (other / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="other array data"):
        build_site.build_site(other, None, tmp_path / "out", workers=1)
    # The index as built, the manifest's digest of the family changed.
    mismatch = shutil.copytree(build, tmp_path / "mismatch")
    manifest = json.loads((mismatch / "manifest.json").read_text(encoding="utf-8"))
    grids = next(f for f in manifest["families"] if f["name"] == "grids")
    grids["data_digest"] = "1" * 64
    (mismatch / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(BuildMismatch, match="grids/arrays.json data_digest .* differs"):
        build_site.build_site(mismatch, None, tmp_path / "out2", workers=1)
    # An unlisted file under the arrays' folders.
    extra = shutil.copytree(build, tmp_path / "extra")
    (extra / "grids" / "export" / "glb" / "x.glb").write_bytes(b"x")
    with pytest.raises(BuildMismatch, match="grids/export/glb/x.glb: not listed"):
        build_site.build_site(extra, None, tmp_path / "out3", workers=1)
    allowed = tmp_path / "allowed"
    build_site.build_site(other, None, allowed, workers=1, allow_other_data=True)
    page = (allowed / "arrays" / "pmt_2110_04_032.html").read_text(encoding="utf-8")
    assert 'class="banner"' in page and "0" * 64 in page


def test_leads_only_build(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    """A build of the leads alone: no array pages, no switch."""
    build, renders = fixture_build
    only = shutil.copytree(build, tmp_path / "only")
    shutil.rmtree(only / "grids")
    shutil.rmtree(only / "coils")
    manifest = json.loads((only / "manifest.json").read_text(encoding="utf-8"))
    manifest["families"] = [f for f in manifest["families"] if f["name"] == "leads"]
    manifest["files"] = [
        f for f in manifest["files"] if not f["path"].startswith(("grids/", "coils/"))
    ]
    (only / "manifest.json").write_text(json.dumps(manifest))
    out = tmp_path / "site"
    build_site.build_site(only, renders, out, workers=1)
    assert not (out / "arrays").exists()
    index = (out / "index.html").read_text(encoding="utf-8")
    assert "family-switch" not in index and 'id="arrays"' not in index
    assert not (out / "coils").exists() and 'id="coils"' not in index
    # A site without coils leaves their open questions out.
    assert "C-B60: winding height" not in (out / "evidence.html").read_text(encoding="utf-8")


def test_array_decisions_parsed() -> None:
    decisions = array_decisions((ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8"))
    assert list(decisions) == [f"D{n}" for n in range(6, 16)]
    assert decisions["D7"][0] == "Corners"
    cited = {
        ref for a in all_arrays() for c in a.drawn.values()
        for ref in re.findall(r"DECISIONS\.md, (D\d+)", c)
    }  # fmt: skip
    assert cited and cited <= set(decisions)


@pytest.mark.parametrize("n", [i for i, x in enumerate(ARRAY_PY_EXAMPLES) if x[3]])
def test_array_python_examples_run(
    n: int, fixture_build: tuple[Path, Path], tmp_path: Path
) -> None:
    """Each array example of the Python page runs as written in a build folder."""
    heading, _, code, _ = ARRAY_PY_EXAMPLES[n]
    for module in re.findall(r"^(?:import|from) (\w+)", code, re.MULTILINE):
        importorskip(module, "readers")
    build, _ = fixture_build
    script = tmp_path / "example.py"
    script.write_text(code)
    env = this_tree_env()
    run = subprocess.run(
        [sys.executable, str(script)], cwd=build, capture_output=True, text=True, env=env
    )
    assert run.returncode == 0, (heading, run.stderr)
    if "conform_array" in code:
        assert "rigid fit: RMS" in run.stdout and "True" in run.stdout, run.stdout
        assert "side measured" in run.stdout
    if "trimesh" in code:  # millimetres: the 50 mm wide outline, not 0.05
        assert "45." in run.stdout and "0.045" not in run.stdout, run.stdout


def test_about_and_python_cover_arrays(site: Path) -> None:
    about = " ".join((site / "about.html").read_text(encoding="utf-8").split())
    assert "Cortical arrays" in about and "drawn flat" in about.lower().replace(
        "is drawn flat", "drawn flat"
    )
    assert "marked as an illustration" in about
    from neurodevices import data_digest

    assert data_digest("grids") in about and data_digest() in about
    python = (site / "python.html").read_text(encoding="utf-8")
    assert "fit_array" in python and "conform_array" in python


# -- TMS coils ----------------------------------------------------------------------------------


def test_every_coil_has_a_page(site: Path) -> None:
    assert {p.stem for p in (site / "coils").glob("*.html")} == set(COIL_IDS)
    index = (site / "index.html").read_text(encoding="utf-8")
    for coil_id in COIL_IDS:
        assert f'href="coils/{coil_id}.html"' in index
    switch = index.split('class="family-switch"')[1].split("</nav>")[0]
    assert 'href="#coils"' in switch and "TMS coils" in switch
    lede = " ".join(index.split('class="lede">')[1].split("</p>")[0].split())
    assert "4 cortical strips and grids (ECoG) and 4 TMS coils" in lede


def test_index_coil_facets(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")
    coils = index.split('<section class="family" id="coils"')[1]
    for facet in ("vendor", "shape", "cooling", "drawn", "classes", "ev", "oq"):
        assert f'data-filter="{facet}"' in coils, facet
    assert 'data-filter="dir"' not in coils and 'data-filter="pitch"' not in coils
    drawn = coils.split('data-filter="drawn"')[1].split("</select>")[0]
    assert "Yes (2)" in drawn and "No (2)" in drawn
    # A coil lists every class of its statements; an option counts each coil that lists it.
    classes = coils.split('data-filter="classes"')[1].split("</select>")[0]
    assert classes.startswith(" data-multi>")
    assert "Manufacturer (3)" in classes and "Measured (4)" in classes
    card = re.search(r'<li class="card" data-id="magventure_c_b60"[^>]*>', coils)
    assert card and 'data-classes="manufacturer regulatory measured compiled"' in card.group(0)
    js = (site / "assets" / "index.js").read_text(encoding="utf-8")
    assert "data-multi" in js and '"sources-differ": 1' in js


class _CoilRows(HTMLParser):
    """The statements of a coil page's values tables: per row, the text of each element with a
    ``data-col`` (the ``coil_values.csv`` column it shows), the row's classes, its table."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[dict[str, Any]] = []
        self.table = ""
        self.open: list[tuple[str, str | None]] = []  # (tag, column) for every open element

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "table":
            self.table = a.get("class") or ""
        if tag == "tr" and "coil-values" in self.table and "stmt" in (a.get("class") or ""):
            self.rows.append({"_class": a.get("class"), "_table": self.table, "_cols": {}})
        col = a.get("data-col")
        if col is not None and self.rows:
            self.rows[-1]["_cols"][col] = ""
        if tag not in VOID:
            self.open.append((tag, col))

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID:
            return
        while self.open and self.open.pop()[0] != tag:
            pass
        if tag == "table":
            self.table = ""

    def handle_data(self, data: str) -> None:
        for _, col in self.open:
            if col is not None and self.rows:
                self.rows[-1]["_cols"][col] += data


def _coil_rows(page: Path) -> list[dict[str, Any]]:
    parser = _CoilRows()
    parser.feed(page.read_text(encoding="utf-8"))
    return parser.rows


#: The page's printed unit -> ``coil_values.csv``'s; fixed here, not taken from ``ndsite``.
COIL_UNITS = {"°": "deg", "mm²": "mm^2", "µH": "uH", "µs": "us", "A/µs": "A/us"}


def test_coil_tables_read_back_exactly(site: Path, fixture_build: tuple[Path, Path]) -> None:
    """Each coil page has one row per statement, cell by cell as ``coil_values.csv`` holds it,
    every statement of the CSV and no other."""
    import csv

    build, _ = fixture_build
    with open(build / "coils" / "tables" / "coil_values.csv", newline="", encoding="utf-8") as f:
        expected_all = list(csv.DictReader(f))
    compared = 0
    for coil_id in COIL_IDS:
        rows = _coil_rows(site / "coils" / f"{coil_id}.html")
        expected = [r for r in expected_all if r["coil_id"] == coil_id]
        assert len(rows) == len(expected) == len(get_coil(coil_id).statements), coil_id
        shown = []
        for row in rows:
            cols = row["_cols"]
            unit = cols.get("unit", "").strip()
            cell = {
                "key": cols["key"],
                "value": cols["value"].replace("−", "-"),
                "unit": COIL_UNITS.get(unit, unit),
                "source_class": cols["source_class"],
                "source": cols["source"],
                "where": cols["where"],
                "quote": cols["quote"],
                "variant": cols.get("variant", ""),
                "drawing": "true" if "drawing" in cols else "false",
                "note": cols.get("note", ""),
            }
            shown.append(cell)
            compared += len(cell)

        def normal(r: dict[str, str]) -> tuple[object, ...]:
            return tuple(
                _csv_value(r[k]) if k == "value" else r[k]
                for k in ("key", "value", "unit", "source_class", "source", "where", "quote",
                          "variant", "drawing", "note")
            )  # fmt: skip

        assert sorted(map(normal, shown), key=repr) == sorted(map(normal, expected), key=repr)
    assert compared > 800


def test_coil_statements_of_a_key_stand_together(site: Path) -> None:
    """Statements of one key (and variant) are adjacent; where numbers differ, each row is
    marked; the rows the drawing uses are marked."""
    from ndsite.evidence import differing

    for coil_id in COIL_IDS:
        coil = get_coil(coil_id)
        rows = _coil_rows(site / "coils" / f"{coil_id}.html")
        order = [(r["_cols"]["key"], r["_cols"].get("variant", "")) for r in rows]
        seen: list[tuple[str, str]] = []
        for k in order:
            if seen and seen[-1] == k:
                continue
            assert k not in seen, (coil_id, k)  # a key's statements in one run
            seen.append(k)
        differ = {(k, v or "") for k, v in differing(coil)}
        for r in rows:
            k = (r["_cols"]["key"], r["_cols"].get("variant", ""))
            assert ("differs" in r["_class"]) == (k in differ), (coil_id, k)
        used = [r for r in rows if "drawing" in r["_cols"]]
        assert len(used) == sum(coil.used(s) for s in coil.statements), coil_id
    page = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    height = [r for r in _coil_rows(site / "coils" / "magventure_c_b60.html")
              if r["_cols"]["key"] == "winding.height"]  # fmt: skip
    assert [r["_cols"]["value"] for r in height] == ["11", "12"]
    assert all("differs" in r["_class"] for r in height) and "drawing" in height[0]["_cols"]
    assert "Not comparable across vendors." in page
    perf = page.split('id="performance"')[1]
    assert "coil-performance" in perf and "differs" not in perf.split("</table>")[0].split(
        "<tbody>"
    )[1].replace('class="mark differs"', "")


def test_coil_pictures_always_captioned(site: Path) -> None:
    """Wherever a coil picture is, its caption says it is a schematic, not a field model."""
    page = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    body = page.split("</header>", 2)[2]
    imgs = re.findall(r"<img [^>]*>", body)
    assert len(imgs) >= 3
    hero_fig = body.split('<figure class="hero-figure">')[1].split("</figure>")[0]
    assert "hero-light.webp" in hero_fig and f'class="schematic-caption">{SCHEMATIC}' in hero_fig
    tiles = re.findall(r'<li class="tile[^"]*">.*?</li>', body, re.S)
    assert tiles and all(SCHEMATIC in t and "<img" in t for t in tiles)
    for img in imgs:
        before = body[: body.index(img)]
        container = max(
            before.rfind('<figure class="hero-figure">'), before.rfind('<li class="tile')
        )
        after = body[body.index(img) :]
        end = min(i for i in (after.find("</figure>"), after.find("</li>")) if i >= 0)
        assert container >= 0 and SCHEMATIC in body[container : body.index(img) + end], img
    viewer = body.split('class="viewer"')[1].split("</section>")[0]
    assert f'class="schematic-caption">{SCHEMATIC}' in viewer
    assert "Schematic, not a field model" in body.split('id="h-drawing"')[1].split("</section>")[0]
    index = (site / "index.html").read_text(encoding="utf-8")
    for coil_id in COIL_IDS:
        card = index.split(f'data-id="{coil_id}"')[1].split("</li>")[0]
        assert ("<img" in card) == (coil_id == "magventure_c_b60"), coil_id
        if "<img" in card:
            assert '<span class="card-schematic">Schematic, not a field model</span>' in card
    # The full-size view keeps the caption.
    assert f'data-caption="{SCHEMATIC}"' in body
    assert "lightbox-caption" in (site / "assets" / "device.js").read_text(encoding="utf-8")


def test_coil_pictures_left_out_without_caption_or_drawing(site: Path) -> None:
    bent = (site / "coils" / "magventure_cool_d_b80.html").read_text(encoding="utf-8")
    assert "<img" not in bent.split("</header>", 2)[2]
    assert "render.json gives them no schematic caption" in bent
    assert 'class="viewer"' in bent  # its schematic is drawn; the 3D view stays
    plain = (site / "coils" / "magventure_mc_b70.html").read_text(encoding="utf-8")
    assert "Pictures of a coil without a schematic drawing are not shown." in plain
    assert not (site / "img" / "coils" / "magventure_mc_b70").exists()


def test_coil_without_geometry(site: Path) -> None:
    """No 3D view, no picture, the file's reason in plain words, and its data sheet."""
    for coil_id in ("magventure_mc_b70", "brainsway_h1"):
        coil = get_coil(coil_id)
        assert coil.no_geometry
        page = (site / "coils" / f"{coil_id}.html").read_text(encoding="utf-8")
        flat = " ".join(page.split())
        assert 'class="viewer"' not in page and "model-viewer" not in page.split("</header>", 2)[2]
        assert "No schematic drawing." in flat
        assert html_escape(coil.no_geometry) in flat
        sheet = page.split('<details class="sheet">')[1].split("</details>")[0]
        assert "<svg " in sheet and "data-no-geometry" in sheet
        downloads = page.split('id="h-dl"')[1].split("</section>")[0]
        assert f"coils/export/svg/{coil_id}.svg" in downloads and ".glb" not in downloads
    drawn = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    viewer = re.search(r'<div class="viewer"[^>]*>', drawn, re.S)
    assert viewer and 'data-glb="../data/coils/export/glb/magventure_c_b60.glb"' in viewer.group(0)
    target = re.search(r'data-target="([^"]+)"', viewer.group(0))
    assert target and target.group(1).split()[2] == "-0.009500m"  # the 19 mm casing's middle
    assert "No schematic drawing" not in drawn
    # The drawn values link their conventions.
    drawing = drawn.split('id="h-drawing"')[1].split("</section>")[0]
    assert 'href="../evidence.html#d17"' in drawing and 'href="../evidence.html#d18"' in drawing
    assert "DECISIONS.md" not in drawing.split("<svg")[0]


def html_escape(text: str) -> str:
    import html

    return html.escape(text)


def test_coil_links_are_links(site: Path) -> None:
    """Every document, field-model pointer and frame source of a coil is a link in the text,
    the field models marked as not part of the collection; no page loads any of them."""
    page = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    coil = get_coil("magventure_c_b60")
    hrefs = set(re.findall(r'<a href="([^"]+)"', page))
    for f in coil.field_models:
        assert f.repository in hrefs
        assert f"https://doi.org/{(f.reference or 'doi:')[4:]}" in hrefs
        assert f.path in page and (f.sha256 or "") in page and f.licence.split(" (")[0] in page
    assert (
        f"{coil.field_models[0].repository}/blob/{coil.field_models[0].commit}/"
        + (coil.field_models[0].path)
        in hrefs
    )
    fields = page.split('id="h-fields"')[1].split("</section>")[0]
    assert "Not part of this collection." in fields
    docs = {s.source for s in coil.statements}
    for doc_id in docs:
        assert f'id="doc-{doc_id}"' in page and f'href="#doc-{doc_id}"' in page
    assert "https://doi.org/10.1016/j.brs.2022.04.017" in hrefs  # drakaki2022, read as a DOI
    frame = page.split('id="h-frame"')[1].split("</section>")[0]
    assert re.search(r'<a href="https://github.com/simnibs/simnibs/blob/[0-9a-f]+/simnibs/utils/'
                     r'nnav.py"', frame)  # fmt: skip
    assert 'href="../evidence.html#d16"' in frame
    for tag, attr in (("img", "src"), ("script", "src"), ("link", "href"), ("source", "srcset")):
        for value in re.findall(rf"<{tag} [^>]*{attr}=\"([^\"]+)\"", page):
            assert not value.startswith(("http:", "https:", "//")), (tag, value)


def test_coil_open_questions_on_the_right_pages(site: Path) -> None:
    b60 = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    oq = b60.split('id="h-oq"')[1].split("</section>")[0]
    assert "C-B60: winding height 11 or 12 mm" in oq and "MC-B70: which winding" not in oq
    assert (
        "Coils:" not in oq and "DECISIONS.md" not in oq and "The drawing&#x27;s conventions" in oq
    )
    # Questions that name no coil are linked from every coil page, shown on the Evidence page.
    assert 'href="../evidence.html#simnibss-brainsight-conversion-which-side-to-multiply"' in oq
    h1 = (site / "coils" / "brainsway_h1.html").read_text(encoding="utf-8")
    oq = h1.split('id="h-oq"')[1].split("</section>")[0]
    assert "None concerns this coil alone." in oq and "Brainsight" in oq
    assert "MC-B70: which winding" in (site / "coils" / "magventure_mc_b70.html").read_text(
        encoding="utf-8"
    )
    for lead_id in IDS:
        assert "C-B60" not in (site / "leads" / f"{lead_id}.html").read_text(encoding="utf-8")
    evidence_page = (site / "evidence.html").read_text(encoding="utf-8")
    for heading in ("C-B60: winding height 11 or 12 mm", "Coils not in the collection yet",
                    "SimNIBS&#x27;s Brainsight conversion: which side to multiply"):  # fmt: skip
        assert heading in evidence_page, heading
    assert "Coils:" not in evidence_page
    concerns = evidence_page.split('id="c-b60-winding-height-11-or-12-mm"')[1].split("</p>")[0]
    assert 'href="coils/magventure_c_b60.html"' in concerns


def test_coil_evidence_levels() -> None:
    from ndsite.evidence import COIL_LEVELS, coil_evidence

    expected = {
        "magventure_c_b60": "sources-differ",  # 2011 catalogue 11 mm, K160309 12 mm
        "magventure_mc_125": "manufacturer",  # only a measured unit differs
        "magventure_cool_125": "manufacturer",
        "brainsway_h1": "regulatory",
        "magventure_mst_twin": "third-party",
    }
    for coil_id, level in expected.items():
        assert coil_evidence(get_coil(coil_id)).level == level, coil_id
    reasons = coil_evidence(get_coil("magventure_mc_125")).reasons
    assert any("measured or compiled winding.height differs" in r for r in reasons)
    assert set(COIL_LEVELS) == {"manufacturer", "sources-differ", "regulatory", "third-party"}
    # Performance values are not compared: C-100's catalogue and a measured unit give two pulse
    # widths, its level stays.
    assert coil_evidence(get_coil("magventure_c_100")).level == "manufacturer"


def test_coil_evidence_page(site: Path) -> None:
    evidence_page = " ".join((site / "evidence.html").read_text(encoding="utf-8").split())
    assert 'id="coils-levels"' in evidence_page and 'id="coil-conventions"' in evidence_page
    for n in range(16, 22):
        assert f'id="d{n}"' in evidence_page, n
    levels = evidence_page.split('id="coils-levels"')[1].split("How the level is derived")[0]
    # Of the four coils: C-B60 and MC-B70 documents differ, Cool D-B80 agrees, H1 from FDA.
    assert "1 coil</span>" in levels and "2 coils</span>" in levels and "0 coils</span>" in levels
    index = (site / "index.html").read_text(encoding="utf-8")
    stats = index.split('<section class="family" id="coils"')[1].split('class="stats levels"')[1]
    assert "1 Manufacturer-stated · 2 Manufacturer-stated; documents differ" in stats
    page = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    assert 'href="../evidence.html#coils-levels"' in page
    assert "Documents differ on winding.height" in page


def test_coil_downloads_formats_and_release(
    site: Path, fixture_build: tuple[Path, Path], tmp_path: Path
) -> None:
    build, renders = fixture_build
    page = (site / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    downloads = page.split('id="h-dl"')[1].split("</section>")[0]
    for rel in ("coils/export/glb/magventure_c_b60.glb", "coils/export/svg/magventure_c_b60.svg",
                "coils/export/obj/magventure_c_b60.obj"):  # fmt: skip
        assert f'href="../data/{rel}"' in downloads, rel
        assert (site / "data" / rel).read_bytes() == (build / rel).read_bytes()
    assert "No STEP" not in downloads  # coils have no STEP: not a missing file
    formats = " ".join((site / "formats.html").read_text(encoding="utf-8").split())
    coil_formats = formats.split('id="formats-coils"')[1].split("</section>")[0]
    rows = re.findall(r"<th scope=row>([^<]+)</th>", coil_formats)
    assert "STEP" not in rows and "Gmsh MSH" not in rows and "GLB" in " ".join(rows)
    assert "2 without a schematic drawing have none" in coil_formats
    assert "coils/tables/coil_values.csv" in formats
    import zipfile

    sizes = build_release.build_release(build, renders, tmp_path / "r")
    version = json.loads((build / "leads.json").read_text(encoding="utf-8"))["neurodevices_version"]
    names = set(sizes)
    for group in ("coils-glb", "coils-svg", "coils-index", "coils-tables",
                  "coils-pictures-studio-light"):  # fmt: skip
        assert f"neurodevices-{version}-{group}.zip" in names, group
    with zipfile.ZipFile(tmp_path / "r" / f"neurodevices-{version}-coils-index.zip") as zf:
        assert zf.namelist() == ["coils/coils.json"]
    with zipfile.ZipFile(tmp_path / "r" / f"neurodevices-{version}-coils-glb.zip") as zf:
        assert zf.namelist() == [
            "coils/glb/magventure_c_b60.glb",
            "coils/glb/magventure_cool_d_b80.glb",
        ]


def test_require_per_family(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    """``--require`` asks a format of each family that has it; ``family:format`` of one."""
    build, _ = fixture_build
    out = tmp_path / "s"
    # glb: written for every lead, array and drawn coil; a coil without a drawing has none by
    # design. The coils have no STEP: "step" is asked of the leads and arrays only.
    build_site.build_site(
        build, None, out, workers=1, require=("glb", "svg", "tables", "coils:svg")
    )
    with pytest.raises(BuildMismatch, match="required format coils:step: coils have no step"):
        build_site.build_site(build, None, out, workers=1, require=("coils:step",))
    with pytest.raises(BuildMismatch, match="required format step: partial, no file for adtech"):
        build_site.build_site(build, None, out, workers=1, require=("step",))
    with pytest.raises(BuildMismatch, match="the build has no family probes"):
        build_site.build_site(build, None, out, workers=1, require=("probes:svg",))
    with pytest.raises(BuildMismatch, match="required format x3d: no family of the build has it"):
        build_site.build_site(build, None, out, workers=1, require=("x3d",))


def test_coil_family_digest_checked(fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    """A build whose coils come from other data is refused; so are coil pictures of other data."""
    from neurodevices import data_digest

    build, renders = fixture_build
    other = shutil.copytree(build, tmp_path / "other")
    index = json.loads((other / "coils" / "coils.json").read_text(encoding="utf-8"))
    index["data_digest"] = "0" * 64
    (other / "coils" / "coils.json").write_text(json.dumps(index))
    manifest = json.loads((other / "manifest.json").read_text(encoding="utf-8"))
    next(f for f in manifest["families"] if f["name"] == "coils")["data_digest"] = "0" * 64
    (other / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="other coil data"):
        build_site.build_site(other, None, tmp_path / "out", workers=1)
    mismatch = shutil.copytree(build, tmp_path / "mismatch")
    manifest = json.loads((mismatch / "manifest.json").read_text(encoding="utf-8"))
    next(f for f in manifest["families"] if f["name"] == "coils")["data_digest"] = "1" * 64
    (mismatch / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(BuildMismatch, match="coils/coils.json data_digest .* differs"):
        build_site.build_site(mismatch, None, tmp_path / "out2", workers=1)
    renders = shutil.copytree(renders, tmp_path / "renders")
    _render_json(renders / "coils", "magventure_c_b60", data_digest("grids"), family="coils",
                 schematic=SCHEMATIC)  # fmt: skip
    out = tmp_path / "site"
    build_site.build_site(build, renders, out, workers=1)
    page = (out / "coils" / "magventure_c_b60.html").read_text(encoding="utf-8")
    assert "hero-light" not in page and "rendered from other coil data" in page


@pytest.mark.parametrize("n", [i for i, x in enumerate(COIL_PY_EXAMPLES) if x[3]])
def test_coil_python_examples_run(n: int, fixture_build: tuple[Path, Path], tmp_path: Path) -> None:
    """Each coil example of the Python page runs as written in a build folder."""
    heading, _, code, _ = COIL_PY_EXAMPLES[n]
    for module in re.findall(r"^(?:import|from) (\w+)", code, re.MULTILINE):
        importorskip(module, "readers")
    build, _ = fixture_build
    script = tmp_path / "example.py"
    script.write_text(code)
    env = this_tree_env()
    run = subprocess.run(
        [sys.executable, str(script)], cwd=build, capture_output=True, text=True, env=env
    )
    assert run.returncode == 0, (heading, run.stderr)
    if "values(" in code:
        assert "11.0 mm manufacturer mv2011" in run.stdout and "12.0 mm regulatory" in run.stdout
        assert "No BrainsWay document" in run.stdout
    if "csv" in code:
        assert "11.0 mm manufacturer mv2011 p. 12 true" in run.stdout
    if "coil_mesh" in code:
        assert run.stdout.count("winding") == 2 and "casing" in run.stdout
    if "trimesh" in code:  # millimetres: the casing 165 mm long, 19 mm thick
        assert "82.5" in run.stdout and "-19." in run.stdout, run.stdout


def test_about_python_formats_cover_coils(site: Path) -> None:
    about = " ".join((site / "about.html").read_text(encoding="utf-8").split())
    assert "TMS coils" in about and "schematic, not a field model" in about
    assert "not part of this collection" in about and "not under its licence" in about
    from neurodevices import data_digest

    assert data_digest("coils") in about
    python = (site / "python.html").read_text(encoding="utf-8")
    assert 'id="coils"' in python and "coil_mesh" in python and "values(" in python
