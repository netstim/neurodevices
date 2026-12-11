"""Which render becomes which picture on the site, and writing the web copies.

Each device gets up to two themes (light, dark). A look whose name contains ``dark`` serves the
dark theme; the plain look (or one named ``light``, or else any other) the light theme; with one
look, both themes show it. Within a look the transparent (``alpha``) version and the largest
scale win, so a picture sits on the page's own background. Stills become WebP at the widths the
page needs (Pillow), and an animated turntable gives a still of its first frame; with
``build_site.py --copy-pictures`` the originals are copied instead.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .data import LEADS, Family, RenderFile

__all__ = [
    "Job",
    "LeadPictures",
    "Original",
    "have_pillow",
    "picture_folder",
    "plan",
    "release_picture_path",
    "run_jobs",
    "themes",
]

#: Output widths in pixels of each still, largest first; the page picks one by ``srcset``.
WIDTHS = {
    "hero": (1600, 800, 400),
    "detail": (1200, 600, 300),
    "conformed": (1200, 600, 300),
    "thumb": (560,),
    "still": (960,),
}
#: The views a page shows, in the order they are planned.
VIEWS = ("hero", "detail", "thumb", "turntable", "conformed")


def have_pillow() -> bool:
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


@dataclass(frozen=True)
class Job:
    src: Path
    dst: Path
    width: (
        int | None
    )  # None: copy as it is; else a WebP at most this wide (an animation's first frame)


@dataclass(frozen=True)
class Original:
    """A rendered still offered for download as it was rendered."""

    site_path: str  # where ``copy`` mode puts it, relative to the site root
    release_path: str  # where it lies under ``--download-base`` and in the pictures archive
    label: str
    nbytes: int


@dataclass
class LeadPictures:
    #: theme -> view -> [(site path, width in pixels or 0 when not known)], largest first. Views:
    #: ``hero``, ``detail``, ``thumb``, ``turntable``, ``conformed`` (arrays) and ``still`` (the
    #: turntable's first frame, for readers who reduce motion).
    themes: dict[str, dict[str, list[tuple[str, int]]]]
    #: The light look's PNG stills as rendered.
    originals: list[Original]


def picture_folder(look: str, family: Family = LEADS) -> str:
    """The folder of a look's pictures in a release: ``pictures-<look>``, under the family's
    root (``grids/pictures-<look>``)."""
    return family.root + (f"pictures-{look}" if look else "pictures")


def release_picture_path(f: RenderFile, device_id: str, family: Family = LEADS) -> str:
    """Where a render lies in its look's pictures archive:
    ``[grids/]pictures-<look>/<id>/<file name>``."""
    return f"{picture_folder(f.look, family)}/{device_id}/{f.path.name}"


def _animated(path: Path) -> bool:
    """An animated WebP has more than one ANMF frame; an MP4 is taken as animated. A turntable
    of a lead that looks the same from every side is written as one frame and is left out."""
    if path.suffix.lower() == ".mp4":
        return True
    return path.read_bytes().count(b"ANMF") > 1


def themes(files: list[RenderFile]) -> dict[str, str]:
    """Theme (``light``, ``dark``) -> the look that serves it."""
    looks = sorted({f.look for f in files})
    if not looks:
        return {}
    dark = next((lk for lk in looks if "dark" in lk), None)
    light = next(
        (lk for lk in looks if lk == ""),
        next((lk for lk in looks if "light" in lk), next((lk for lk in looks if lk != dark), None)),
    )
    out: dict[str, str] = {}
    if light is not None:
        out["light"] = light
    if dark is not None:
        out["dark"] = dark
    return out


def _best(files: list[RenderFile], look: str, view: str) -> RenderFile | None:
    candidates = [f for f in files if f.look == look and f.view == view]
    if view == "turntable":
        candidates = [f for f in candidates if f.kind in ("mp4", "webp")]
        webps = [f for f in candidates if f.kind == "webp"]
        if webps and not any(_animated(f.path) for f in webps):
            return None
        candidates.sort(key=lambda f: (f.kind != "mp4", -f.scale))
    else:
        candidates = [f for f in candidates if f.kind != "mp4"]
        candidates.sort(key=lambda f: (not f.alpha, -f.scale))
    return candidates[0] if candidates else None


def plan(
    lead_id: str,
    files: list[RenderFile],
    out: Path,
    convert: bool,
    copy_originals: bool = True,
    family: Family = LEADS,
) -> tuple[LeadPictures, list[Job]]:
    """The pictures of one device and the jobs that write them under ``out``
    (``<family img>/<id>/``); the originals are copied only with ``copy_originals``."""
    jobs: list[Job] = []
    by_theme: dict[str, dict[str, list[tuple[str, int]]]] = {}
    originals: list[Original] = []
    base = f"{family.img}/{lead_id}"
    looks = themes(files)
    for theme, look in looks.items():
        views: dict[str, list[tuple[str, int]]] = {}
        for view in VIEWS:
            src = _best(files, look, view)
            if src is None and view == "thumb":
                src = _best(files, look, "hero")
            if src is None:
                continue
            if view == "turntable" or not convert:
                rel = f"{base}/{view}-{theme}{src.path.suffix.lower()}"
                jobs.append(Job(src.path, out / rel, None))
                views[view] = [(rel, 0)]
                if view == "turntable" and convert:
                    # A still for reduced motion: the animation's first frame, else the hero.
                    first = next(
                        (
                            f
                            for f in files
                            if f.look == look and f.view == "turntable" and f.kind == "webp"
                        ),
                        None,
                    )
                    if first is not None:
                        (width,) = WIDTHS["still"]
                        still = f"{base}/turntable-{theme}-still.webp"
                        jobs.append(Job(first.path, out / still, width))
                        views["still"] = [(still, width)]
                continue
            sized = []
            for i, width in enumerate(WIDTHS[view]):
                rel = (
                    f"{base}/{view}-{theme}.webp"
                    if i == 0
                    else f"{base}/{view}-{theme}-{width}.webp"
                )
                jobs.append(Job(src.path, out / rel, width))
                sized.append((rel, width))
            views[view] = sized
        if views:
            by_theme[theme] = views
    light = looks.get("light")
    if light is not None:
        for view in ("hero", "detail", "conformed"):
            src = _best(files, light, view)
            if src is not None and src.kind == "png":
                name = f"{lead_id}-{view}{'-transparent' if src.alpha else ''}.png"
                rel = f"{base}/{name}"
                if copy_originals:
                    jobs.append(Job(src.path, out / rel, None))
                originals.append(
                    Original(
                        rel,
                        release_picture_path(src, lead_id, family),
                        f"{view} picture, PNG",
                        src.path.stat().st_size,
                    )
                )
    return LeadPictures(by_theme, originals), jobs


def _run(job: Job) -> None:
    job.dst.parent.mkdir(parents=True, exist_ok=True)
    if job.width is None:
        shutil.copyfile(job.src, job.dst)
        return
    from PIL import Image

    with Image.open(job.src) as source:  # an animation opens at its first frame
        im: Image.Image = source.convert("RGBA" if "A" in source.getbands() else "RGB")
    if im.width > job.width:
        height = round(im.height * job.width / im.width)
        im = im.resize((job.width, height), Image.Resampling.LANCZOS)
    im.save(job.dst, "WEBP", quality=86, method=5)


def run_jobs(jobs: Iterable[Job], workers: int) -> None:
    jobs = list(jobs)
    if workers <= 1 or len(jobs) < 8:
        for job in jobs:
            _run(job)
        return
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(_run, jobs, chunksize=4):
            pass
