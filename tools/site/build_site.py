"""Write the device catalogue: a static site of plain HTML, CSS and a little JavaScript.

    python tools/site/build_site.py --build BUILD OUT [--renders RENDERS]
        [--downloads copy|link|none] [--download-base URL] [--require FORMATS]
        [--repo-url URL] [--doi DOI] [--copy-pictures] [--allow-other-data] [--workers N]

BUILD is ``python -m neurodevices.build`` output, checked against its ``manifest.json``; RENDERS
is ``tools/render/render.py`` output. Links are relative, so OUT works under any path; the 3D
view needs HTTP. OUT is replaced, but only if this tool wrote it. The pages load nothing remote.
See ``--help`` and ``docs/releasing.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from ndsite import pages
from ndsite.data import (
    PAGE_FOLDERS,
    REPOSITORY,
    ArrayEntry,
    CoilEntry,
    LeadEntry,
    load_catalogue,
)
from ndsite.pictures import have_pillow, plan, run_jobs

HERE = Path(__file__).resolve().parent
MARKER = ".neurodevices-site"
#: The 3D view's script, vendored (``vendor/model-viewer/NOTICE.md``) and pinned by its hash.
MODEL_VIEWER = HERE / "vendor" / "model-viewer" / "model-viewer-umd.min.js"
MODEL_VIEWER_SHA256 = "d785423b1d046ea84a9f59ef6cf15f3077603e1bf938b01ced9b0240691884a2"


_DOI = re.compile(r"10\.\d{4,9}/\S+")


def check_repo_url(url: str) -> str:
    """``url`` without a trailing slash; ValueError unless an https address of a repository."""
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    if parts.scheme != "https" or not parts.hostname or path.count("/") != 2:
        raise ValueError(f"--repo-url must be https://<host>/<owner>/<repo>, not {url!r}")
    if parts.query or parts.fragment:
        raise ValueError(f"--repo-url must have no query or fragment: {url!r}")
    return f"https://{parts.netloc}{path}"


def check_doi(doi: str) -> str:
    """``doi`` as given; ValueError unless it looks like a DOI (``10.<digits>/<suffix>``)."""
    if not _DOI.fullmatch(doi):
        raise ValueError(f"--doi must look like 10.5281/zenodo.123, not {doi!r}")
    return doi


def _prepare(out: Path) -> None:
    if out.exists():
        if any(out.iterdir()) and not (out / MARKER).is_file():
            raise SystemExit(
                f"{out} exists and was not written by this tool; refusing to replace it"
            )
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text(
        "written by tools/site/build_site.py\n", encoding="utf-8", newline="\n"
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def build_site(
    build: Path,
    renders: Path | None,
    out: Path,
    *,
    workers: int = 8,
    convert: bool = True,
    allow_other_data: bool = False,
    downloads: str = "copy",
    download_base: str | None = None,
    require: tuple[str, ...] = (),
    repo_url: str = REPOSITORY,
    doi: str | None = None,
) -> dict[str, int]:
    """Write the site; return the bytes written per top-level folder of ``out``.

    ``convert``: the pictures as WebP copies at the widths the pages need (Pillow), else the
    renders as they are. ValueError for a bad option, before anything is written."""
    repo_url = check_repo_url(repo_url)
    doi = check_doi(doi) if doi is not None else None
    if downloads not in ("copy", "link", "none"):
        raise ValueError(f"--downloads must be copy, link or none, not {downloads!r}")
    if downloads == "link" and not download_base:
        raise ValueError("--downloads link needs --download-base")
    if renders is not None and not renders.is_dir():
        raise ValueError(f"--renders {renders}: not a folder")
    if renders is not None and convert and not have_pillow():
        raise ValueError(
            "the WebP pictures need Pillow (the render extra); or pass --copy-pictures to copy "
            "the renders as they are"
        )
    cat = load_catalogue(build, renders, allow_other_data=allow_other_data, require=require)
    cat.downloads = downloads
    cat.repo_url, cat.doi = repo_url, doi
    if downloads == "link" and download_base:
        version = str(cat.build_info.get("neurodevices_version"))
        cat.download_base = download_base.replace("{version}", version).rstrip("/")
    _prepare(out)

    pictures = {}
    jobs = []
    for entry in cat.devices():
        if entry.renders:
            pics, device_jobs = plan(
                entry.id,
                entry.renders,
                out,
                convert,
                copy_originals=downloads == "copy",
                family=entry.family,
            )
            pictures[entry.id] = pics
            jobs += device_jobs
    run_jobs(jobs, workers)

    # Downloads: the build's files at the same relative path under data/; all of them, or only
    # what the pages need.
    if downloads == "copy":
        shutil.copytree(build, out / "data")
    else:
        keep = [rel for f in cat.families for rel, _ in f.collection] + [
            p
            for x in cat.devices()
            for d in x.downloads
            if d.folder in PAGE_FOLDERS
            for p, _ in d.files
        ]
        keep += [
            p.relative_to(build).as_posix()
            for f in cat.families
            for folder in ("tables", "schema")
            for p in sorted((build / f.root / folder).glob("*"))
            if p.is_file()
        ]
        for rel in sorted(set(keep)):
            if (build / rel).is_file():
                (out / "data" / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(build / rel, out / "data" / rel)

    assets = HERE / "ndsite" / "assets"
    shutil.copytree(assets, out / "assets")
    if hashlib.sha256(MODEL_VIEWER.read_bytes()).hexdigest() != MODEL_VIEWER_SHA256:
        raise SystemExit(f"{MODEL_VIEWER}: not the pinned model-viewer 4.4.0 (sha256 differs)")
    shutil.copytree(MODEL_VIEWER.parent, out / "vendor" / "model-viewer")

    _write(out / "index.html", pages.index_page(cat, pictures))
    for entry in cat.devices():
        svg = next((d for d in entry.downloads if d.folder == "svg"), None)
        svg_text = (build / svg.files[0][0]).read_text(encoding="utf-8") if svg else None
        shown = pictures.get(entry.id)
        if isinstance(entry, LeadEntry):
            html = pages.lead_page(entry, shown, cat, svg_text)
        elif isinstance(entry, CoilEntry):
            html = pages.coil_page(entry, shown, cat, svg_text)
        else:
            assert isinstance(entry, ArrayEntry)
            html = pages.array_page(entry, shown, cat, svg_text)
        _write(out / entry.page, html)
    _write(out / "formats.html", pages.formats_page(cat))
    _write(out / "evidence.html", pages.evidence_page(cat))
    _write(out / "python.html", pages.python_page(cat))
    _write(out / "about.html", pages.about_page(cat))
    _write(out / "catalogue.json", pages.catalogue_json(cat))
    _write(out / ".nojekyll", "")

    sizes: dict[str, int] = {}
    for path in out.rglob("*"):
        if path.is_file():
            top = path.relative_to(out).parts[0] if len(path.relative_to(out).parts) > 1 else "."
            sizes[top] = sizes.get(top, 0) + path.stat().st_size
    return sizes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", type=Path, help="site folder to write (replaced)")
    parser.add_argument(
        "--build", type=Path, required=True, help="python -m neurodevices.build output"
    )
    parser.add_argument("--renders", type=Path, help="tools/render/render.py output")
    parser.add_argument("--workers", type=int, default=min(16, os.cpu_count() or 1))
    parser.add_argument(
        "--copy-pictures",
        action="store_true",
        help="copy the renders as they are instead of writing WebP copies (no Pillow needed)",
    )
    parser.add_argument(
        "--downloads",
        choices=("copy", "link", "none"),
        default="copy",
        help="copy every file of the build into OUT/data; or copy only what the pages show (the "
        "GLB of the 3D view, the drawings, the indexes, tables and schemas) and link every other "
        "file to --download-base (link) or offer it nowhere (none); default: copy",
    )
    parser.add_argument(
        "--download-base",
        metavar="URL",
        help="where the release's archives lie unpacked (URL/<format folder>/<file>) in link "
        "mode; {version} becomes the build's version",
    )
    parser.add_argument(
        "--allow-other-data",
        action="store_true",
        help="accept a build whose data digest differs from the installed package's",
    )
    parser.add_argument(
        "--require",
        default="",
        metavar="FORMATS",
        help="comma-separated formats the build must have written for every device of each "
        "family that has them (e.g. step,svg,tables), or <family>:<format> for one family "
        "(coils:svg); coils have no STEP, a coil without a drawing no mesh file",
    )
    parser.add_argument(
        "--repo-url",
        metavar="URL",
        default=REPOSITORY,
        help="the repository whose issue forms and CITATION.cff the pages link to "
        "(https://<host>/<owner>/<repo>; default: %(default)s)",
    )
    parser.add_argument("--doi", help="the collection's DOI, shown under How to cite")
    args = parser.parse_args(argv)
    require = tuple(f.strip() for f in args.require.split(",") if f.strip())
    start = time.monotonic()
    try:
        sizes = build_site(
            args.build,
            args.renders,
            args.out,
            workers=args.workers,
            convert=not args.copy_pictures,
            allow_other_data=args.allow_other_data,
            downloads=args.downloads,
            download_base=args.download_base,
            require=require,
            repo_url=args.repo_url,
            doi=args.doi,
        )
    except ValueError as exc:  # a bad option, or a build or renders the site cannot use
        print(exc, file=sys.stderr)
        return 1
    total = sum(sizes.values())
    for top, n in sorted(sizes.items(), key=lambda kv: -kv[1]):
        print(f"{top:12s} {n / 1e6:9.2f} MB")
    print(f"{'total':12s} {total / 1e6:9.2f} MB in {time.monotonic() - start:.0f} s -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
