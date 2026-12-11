"""Photo pictures of leads, cortical arrays and TMS coils with Blender (Cycles), headless.

    python tools/render/render.py OUT [ids ...] [--family leads|grids|coils]
        [--views hero,detail,turntable,conformed] [--looks studio-dark,studio-light]
        [--samples N] [--size WxH] [--jobs N] [--blender PATH] [--device auto|gpu|cpu]

For each lead (all when no id is given) and look writes ``OUT/<id>/<look>/``:

- ``hero.png`` (3200x2000, shown at half size), ``detail.png`` (1600x1000);
- ``thumb.webp``: the hero, 640 wide;
- on ``studio-light`` also ``hero_alpha.png``, ``detail_alpha.png``: transparent background (the
  lead and its soft ground shadow); ``hero.png`` is that on a light backdrop;
- on ``studio-dark``, for a directional lead only, ``turntable.webp`` (animated, loops) and, when
  ffmpeg is found, ``turntable.mp4``.

and ``OUT/<id>/render.json``: Blender, device, the looks and settings, per view its seconds,
files (relative to ``OUT/<id>``) and the ``data_digest`` of the lead files drawn. A lead renders
into a temporary folder that replaces ``OUT/<id>`` on success; views not rendered again keep
their files and entries. ``--contact-sheet FILE`` also writes one sheet of every
hero per look (``FILE`` with ``-dark`` / ``-light`` before the suffix). Blender is
``--blender``, else ``$NEURODEVICES_BLENDER``, else ``blender`` on ``PATH``. The scene and the
framing come from ``scene.py``; ``blender_scene.py`` builds and renders it. Needs Pillow (the
``render`` extra).

Cortical arrays (``--family grids``, or ids that are all array ids) go to ``OUT/grids/<id>/``
the same way, with the views of ``array_scene.py``: ``hero``, ``detail``, ``conformed`` (the
array bent over a sphere, an illustration; no ``_alpha`` file) and, on a two-sided array only,
``turntable``. Their ``render.json`` has ``"family": "grids"`` and the arrays' data digest
(``data_digest("grids")``); each view entry names the ``array``. Coils with a drawing
(``--family coils``) go to ``OUT/coils/<id>/`` with the views of ``coil_scene.py``.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, TypeVar

import array_scene
import coil_scene
from devicehash import HASH_NAME, geometry_hash
from scene import VIEWS, ViewSpec, lead_job, outer_glb, outer_parts

from neurodevices import data_digest
from neurodevices.coils import Coil, all_coils, get_coil
from neurodevices.grids import CorticalArray, all_arrays, get_array
from neurodevices.grids.mesh import array_mesh
from neurodevices.leads import Lead, get_lead, leads
from neurodevices.leads.mesh import lead_mesh

T = TypeVar("T")

BLENDER_SCRIPT = Path(__file__).resolve().parent / "blender_scene.py"
#: Facets around the lead: fine enough that no facet shows in a close-up.
RESOLUTION = 360
#: The light backdrop, centre and corners (sRGB): a soft vignette.
BACKDROP = ((246, 246, 245), (226, 227, 229))
#: The dark backdrop, top and bottom (sRGB): charcoal falling to near-black, a slight vignette.
DARK_BACKDROP = ((44, 45, 48), (10, 10, 12))
TURNTABLE_FPS = 24
#: The looks, dark first: the turntable is rendered in the first chosen look only.
LOOKS = ("studio-dark", "studio-light")
#: The look whose stills also keep their transparent ``_alpha`` version.
ALPHA_LOOK = "studio-light"
THUMB_WIDTH = 640
FAMILIES = ("leads", "grids", "coils")
#: The stills whose ``_alpha`` file :data:`ALPHA_LOOK` keeps.
KEEP_ALPHA = ("hero", "detail")
#: Where an array's and a coil's pictures go, below ``OUT``.
GRIDS_DIR = "grids"
COILS_DIR = "coils"
#: Below ``OUT``, by family.
FAMILY_DIRS = {"leads": "", "grids": GRIDS_DIR, "coils": COILS_DIR}
#: The views of each family.
FAMILY_VIEWS = {"leads": VIEWS, "grids": array_scene.ARRAY_VIEWS, "coils": coil_scene.COIL_VIEWS}
#: Every view name of any family.
ALL_VIEWS = {**VIEWS, **array_scene.ARRAY_VIEWS, **coil_scene.COIL_VIEWS}


def parse_size(text: str) -> tuple[int, int]:
    """``"1600x1000"`` -> ``(1600, 1000)``."""
    try:
        w, h = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"size must be WxH, not {text!r}") from None
    if w < 16 or h < 16:
        raise argparse.ArgumentTypeError(f"size {text!r} is too small")
    return w, h


def parse_views(text: str) -> list[str]:
    names = [v.strip() for v in text.split(",") if v.strip()]
    unknown = [v for v in names if v not in ALL_VIEWS]
    if unknown or not names:
        raise argparse.ArgumentTypeError(
            f"unknown view(s) {', '.join(unknown) or text!r}; choose from {', '.join(ALL_VIEWS)}"
        )
    return names


def parse_looks(text: str) -> list[str]:
    names = [v.strip() for v in text.split(",") if v.strip()]
    unknown = [v for v in names if v not in LOOKS]
    if unknown or not names:
        raise argparse.ArgumentTypeError(
            f"unknown look(s) {', '.join(unknown) or text!r}; choose from {', '.join(LOOKS)}"
        )
    return [look for look in LOOKS if look in names]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("out", type=Path, help="output directory")
    p.add_argument("ids", nargs="*", help="device ids (default: all of the family)")
    p.add_argument(
        "--family",
        choices=FAMILIES,
        help="leads, grids (cortical arrays) or coils (TMS coils with a drawing); default: "
        "grids (coils) when every id is an array's (a coil's)",
    )
    p.add_argument("--views", type=parse_views, help="default: every view of the family")
    p.add_argument("--looks", type=parse_looks, default=list(LOOKS))
    p.add_argument("--samples", type=int, help="samples per pixel of a still (default 64)")
    p.add_argument("--turntable-samples", type=int, help="samples per turntable frame (48)")
    p.add_argument("--size", type=parse_size, help="hero size WxH (3200x2000); detail half")
    p.add_argument("--turntable-size", type=parse_size, help="turntable size (960x360)")
    p.add_argument("--frames", type=int, help="turntable frames per turn (72, 3 s)")
    p.add_argument(
        "--resolution",
        type=int,
        help=f"facets around the lead ({RESOLUTION}), an array's contact "
        f"({array_scene.RESOLUTION}) or a coil's winding ({coil_scene.RESOLUTION})",
    )
    p.add_argument("--blender", help="the Blender executable")
    p.add_argument("--device", choices=("auto", "gpu", "cpu"), default="auto")
    p.add_argument("--jobs", type=int, default=1, help="leads rendered at once (Blender runs)")
    p.add_argument(
        "--materials",
        type=Path,
        help="JSON overriding material inputs: {part kind: {Principled BSDF input: value}}",
    )
    p.add_argument("--contact-sheet", type=Path, help="also write a sheet of all heroes in OUT")
    p.add_argument("--keep-frames", action="store_true", help="keep the turntable's PNG frames")
    p.add_argument(
        "--restamp",
        action="store_true",
        help="render nothing: give the pictures in OUT whose data digest is out of date the "
        "current one where their geometry hash proves the geometry unchanged",
    )
    return p


def _given(value: T | None, default: T) -> T:
    return default if value is None else value


def family_of(args: argparse.Namespace) -> str:
    """``--family``, else ``"grids"`` (``"coils"``) when ids are given and every one is an
    array's (a coil's) and none a lead's, else ``"leads"``."""
    if args.family:
        return str(args.family)
    if args.ids and all(_is_array(i) and not _is_lead(i) for i in args.ids):
        return "grids"
    if args.ids and all(_is_coil(i) and not _is_lead(i) for i in args.ids):
        return "coils"
    return "leads"


def _is_coil(device_id: str) -> bool:
    try:
        get_coil(device_id)
    except KeyError:
        return False
    return True


def _is_array(device_id: str) -> bool:
    try:
        get_array(device_id)
    except KeyError:
        return False
    return True


def _is_lead(device_id: str) -> bool:
    try:
        get_lead(device_id)
    except KeyError:
        return False
    return True


def view_specs(args: argparse.Namespace) -> list[ViewSpec]:
    """The chosen views of the family with the command line's sizes, samples and frames; the
    stills other than the detail take ``--size``, the detail half of it."""
    table = FAMILY_VIEWS[family_of(args)]
    names = args.views or list(table)
    unknown = [n for n in names if n not in table]
    if unknown:
        raise SystemExit(f"view(s) {', '.join(unknown)} not drawn for {family_of(args)}")
    specs = []
    for name in names:
        spec = table[name]
        if spec.kind == "turntable":
            spec = dataclasses.replace(
                spec,
                size=_given(args.turntable_size, spec.size),
                samples=_given(args.turntable_samples, spec.samples),
                frames=_given(args.frames, spec.frames),
            )
        else:
            size = spec.size
            if args.size is not None:
                half = (args.size[0] // 2, args.size[1] // 2)
                size = half if name == "detail" else args.size
            spec = dataclasses.replace(spec, size=size, samples=_given(args.samples, spec.samples))
        if spec.samples < 1 or spec.frames < 1:
            raise SystemExit("samples and frames must be at least 1")
        specs.append(spec)
    return specs


def find_blender(given: str | None) -> str:
    """The Blender executable, or ``SystemExit`` naming where it was looked for."""
    for candidate in (given, os.environ.get("NEURODEVICES_BLENDER"), shutil.which("blender")):
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit(
        "Blender not found: pass --blender, set NEURODEVICES_BLENDER, or put it on PATH"
    )


def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
    except ImportError:
        return None
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def job_for(
    lead: Lead, specs: Sequence[ViewSpec], work: Path, args: argparse.Namespace
) -> dict[str, Any]:
    mesh = work / f"{lead.id}.glb"
    mesh.write_bytes(outer_glb(lead, args.resolution))
    entry = lead_job(lead, lead_specs(lead, specs), str(mesh))
    return _job(entry, "leads", work, args)


def _job(entry: dict[str, Any], key: str, work: Path, args: argparse.Namespace) -> dict[str, Any]:
    """The Blender job of one device's ``entry`` under ``key`` (``"leads"``, ``"arrays"``):
    the turntable in the first look only."""
    for view in entry["views"]:
        view["looks"] = args.looks[:1] if view["kind"] == "turntable" else args.looks
    return {
        "out": str(args.out),
        "device": args.device,
        "report": str(work / f"{entry['id']}.report.json"),
        key: [entry],
        "materials": json.loads(args.materials.read_text(encoding="utf-8"))
        if args.materials
        else {},
    }


def array_job_for(
    array: CorticalArray, specs: Sequence[ViewSpec], work: Path, args: argparse.Namespace
) -> dict[str, Any]:
    """The Blender job of one array: its flat mesh and, for the conformed view, the bent one."""
    mesh = work / f"{array.id}.glb"
    mesh.write_bytes(array_scene.parts_glb(array, array_mesh(array, resolution=args.resolution)))
    bent_mesh, bent = None, None
    if any(s.name == "conformed" for s in specs):
        bent = array_scene.conformed_parts(array, args.resolution)
        bent_mesh = work / f"{array.id}.conformed.glb"
        bent_mesh.write_bytes(array_scene.parts_glb(array, bent))
    entry = array_scene.array_job(
        array, specs, str(mesh), str(bent_mesh) if bent_mesh else None, bent
    )
    return _job(entry, "arrays", work, args)


def coil_job_for(
    coil: Coil, specs: Sequence[ViewSpec], work: Path, args: argparse.Namespace
) -> dict[str, Any]:
    """The Blender job of one coil: its schematic's mesh."""
    parts = coil_scene.coil_parts(coil, args.resolution)
    mesh = work / f"{coil.id}.glb"
    mesh.write_bytes(coil_scene.parts_glb(coil, parts))
    return _job(coil_scene.coil_job(coil, specs, str(mesh), parts), "coils", work, args)


# --- the geometry hash ------------------------------------------------------------------------


def lead_hash(lead: Lead, resolution: int) -> str:
    """:func:`devicehash.geometry_hash` of what Blender draws of ``lead``: its outer skin at
    ``resolution`` and which marker pieces are printed."""
    stripes = [i for i, p in enumerate(lead.marker, start=1) if p.stripe]
    meta = {"family": "leads", "id": lead.id, "stripes": stripes}
    return geometry_hash(meta, [outer_parts(lead_mesh(lead, resolution=resolution))])


def array_hash(array: CorticalArray, resolution: int) -> str:
    """... of an array: the flat and the conformed mesh, and the contacts' metal."""
    meta = {"family": "grids", "id": array.id, "metal": array_scene.metal(array)}
    flat = array_scene.render_parts(array_mesh(array, resolution=resolution))
    bent = array_scene.render_parts(array_scene.conformed_parts(array, resolution))
    return geometry_hash(meta, [flat, bent])


def coil_hash(coil: Coil, resolution: int) -> str:
    """... of a coil: its schematic."""
    return geometry_hash(
        {"family": "coils", "id": coil.id}, [coil_scene.coil_parts(coil, resolution)]
    )


def device_hash(family: str, device_id: str, resolution: int) -> str:
    if family == "grids":
        return array_hash(get_array(device_id), resolution)
    if family == "coils":
        return coil_hash(get_coil(device_id), resolution)
    return lead_hash(get_lead(device_id), resolution)


def lead_specs(lead: Lead, specs: Sequence[ViewSpec]) -> list[ViewSpec]:
    """The views a lead gets: the turntable only on a directional lead (on a ring lead every turn
    looks the same)."""
    return [s for s in specs if s.kind != "turntable" or lead.directional]


def run_blender(blender: str, job_path: Path) -> None:
    command = [
        blender, "-b", "--factory-startup", "--python-exit-code", "1",
        "-P", str(BLENDER_SCRIPT), "--", str(job_path),
    ]  # fmt: skip
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        sys.stderr.write(result.stdout[-4000:] + result.stderr[-4000:])
        raise RuntimeError(f"Blender failed ({result.returncode}) on {job_path.name}")


# --- after Blender: backdrop, turntable, sheet ----------------------------------------------


def backdrop(size: tuple[int, int], look: str = ALPHA_LOOK, dither: bool = False) -> Any:
    """The look's backdrop, seamless: on the light look a soft radial falloff from
    :data:`BACKDROP`'s centre to its corners; on the dark look :data:`DARK_BACKDROP` from the
    top down, a little darker towards the sides. ``dither`` adds noise of under one level
    (fixed seed) before rounding, so the slow gradient shows no bands."""
    import numpy as np
    from PIL import Image

    w, h = size
    y, x = np.mgrid[0:h, 0:w]
    r = np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2)) / np.sqrt(2.0)
    if look == ALPHA_LOOK:
        t = np.clip(r, 0.0, 1.0)[..., None] ** 1.5
        start, end = (np.array(c, dtype=np.float64) for c in BACKDROP)
    else:
        t = np.clip(0.75 * (y / max(h - 1, 1)) ** 0.8 + 0.25 * r**2, 0.0, 1.0)[..., None]
        start, end = (np.array(c, dtype=np.float64) for c in DARK_BACKDROP)
    pixels = start * (1 - t) + end * t
    if dither:
        pixels = pixels + np.random.default_rng(0).uniform(-0.5, 0.5, pixels.shape)
    return Image.fromarray(np.clip(pixels.round(), 0, 255).astype(np.uint8), "RGB")


def on_backdrop(alpha_png: Path, look: str = ALPHA_LOOK, dither: bool = False) -> Any:
    from PIL import Image

    with Image.open(alpha_png) as picture:
        rgba = picture.convert("RGBA")
    ground = backdrop(rgba.size, look, dither).convert("RGBA")
    return Image.alpha_composite(ground, rgba).convert("RGB")


def finish_still(alpha_png: Path, look: str = ALPHA_LOOK, dither: bool = False) -> Path:
    """``hero.png`` from ``hero_alpha.png`` on the look's backdrop; the ``_alpha`` file is kept
    on :data:`ALPHA_LOOK` only."""
    path = alpha_png.with_name(alpha_png.name.replace("_alpha", ""))
    on_backdrop(alpha_png, look, dither).save(path, optimize=True)
    if look != ALPHA_LOOK:
        alpha_png.unlink()
    return path


def thumbnail(hero: Path, width: int = THUMB_WIDTH) -> Path:
    """``thumb.webp`` next to ``hero``: the hero ``width`` pixels wide."""
    from PIL import Image

    path = hero.with_name("thumb.webp")
    with Image.open(hero) as picture:
        height = round(width * picture.height / picture.width)
        small = picture.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    small.save(path, quality=86, method=6)
    return path


def finish_turntable(
    frames_dir: Path, keep: bool, look: str = LOOKS[0], dither: bool = False
) -> list[Path]:
    """``turntable.webp`` (and ``.mp4`` with ffmpeg) from the frames on the look's backdrop."""
    frames = [on_backdrop(p, look, dither) for p in sorted(frames_dir.glob("*.png"))]
    out = frames_dir.parent / frames_dir.name.replace("_frames", "")
    webp = out.with_suffix(".webp")
    frames[0].save(
        webp, save_all=True, append_images=frames[1:], duration=round(1000 / TURNTABLE_FPS),
        loop=0, quality=80, method=4,
    )  # fmt: skip
    written = [webp]
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        with tempfile.TemporaryDirectory() as tmp:
            for i, frame in enumerate(frames):
                frame.save(Path(tmp) / f"{i:04d}.png")
            mp4 = out.with_suffix(".mp4")
            subprocess.run(
                [
                    ffmpeg, "-y", "-loglevel", "error", "-framerate", str(TURNTABLE_FPS),
                    "-i", str(Path(tmp) / "%04d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "23", "-preset", "slow", "-movflags", "+faststart", str(mp4),
                ],
                check=True,
            )  # fmt: skip
            written.append(mp4)
    if not keep:
        shutil.rmtree(frames_dir)
    return written


def sheet_path(path: Path, look: str) -> Path:
    """``sheet.png`` -> ``sheet-dark.png`` for ``studio-dark``."""
    return path.with_name(f"{path.stem}-{look.split('-')[-1]}{path.suffix}")


def contact_sheet(
    out: Path, path: Path, look: str = LOOKS[0], columns: int = 8, width: int = 320
) -> Path:
    """One image with the ``look``'s hero of every lead in ``out``, labelled with its id, in id
    order."""
    from PIL import Image, ImageDraw

    heroes = sorted(out.glob(f"*/{look}/hero.png"))
    if not heroes:
        raise SystemExit(f"no {look}/hero.png under {out}")
    with Image.open(heroes[0]) as first:
        height = round(width * first.height / first.width)
    label = 18
    rows = -(-len(heroes) // columns)
    dark = look == LOOKS[0]
    paper, ink = ((18, 18, 20), (200, 200, 200)) if dark else ((255, 255, 255), (40, 40, 40))
    sheet = Image.new("RGB", (columns * width, rows * (height + label)), paper)
    draw = ImageDraw.Draw(sheet)
    for n, hero in enumerate(heroes):
        x, y = (n % columns) * width, (n // columns) * (height + label)
        with Image.open(hero) as picture:
            sheet.paste(
                picture.convert("RGB").resize((width, height), Image.Resampling.LANCZOS), (x, y)
            )
        draw.text((x + 4, y + height + 3), hero.parent.parent.name, fill=ink)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, optimize=True)
    return path


def _finish(
    lead_dir: Path, entry: dict[str, Any], keep_frames: bool, dither: bool = False
) -> list[str]:
    """Backdrop, thumbnail and turntable for one rendered view in ``lead_dir``; the view's files,
    relative to ``lead_dir``. ``dither``: the backdrop dithered (the arrays)."""
    look, view = entry["look"], entry["view"]
    folder = lead_dir / look
    if view == "turntable":
        written = finish_turntable(folder / f"{view}_frames", keep_frames, look, dither)
        if keep_frames:
            written += sorted((folder / f"{view}_frames").glob("*.png"))
    else:
        alpha = folder / f"{view}_alpha.png"
        written = [finish_still(alpha, look, dither)]
        if look == ALPHA_LOOK and view in KEEP_ALPHA:
            written.append(alpha)
        elif alpha.exists():
            alpha.unlink()
        if view == "hero":
            written.append(thumbnail(folder / "hero.png"))
    return [path.relative_to(lead_dir).as_posix() for path in written]


def render_lead(
    lead: Lead, specs: Sequence[ViewSpec], blender: str, args: argparse.Namespace
) -> dict[str, Any]:
    """Render ``lead`` into a temporary folder beside ``OUT/<id>`` and replace that folder with
    it on success (:func:`render_device`)."""
    return render_device(
        lead.id,
        args.out,
        lambda work: job_for(lead, specs, work, args),
        data_digest(),
        lead_specs(lead, specs),
        blender,
        args,
        geometry=lead_hash(lead, args.resolution),
    )


def render_array(
    array: CorticalArray, specs: Sequence[ViewSpec], blender: str, args: argparse.Namespace
) -> dict[str, Any]:
    """Render ``array`` into ``OUT/grids/<id>`` as :func:`render_lead` renders a lead."""
    return render_device(
        array.id,
        args.out / GRIDS_DIR,
        lambda work: array_job_for(array, specs, work, args),
        data_digest("grids"),
        array_scene.array_specs(array, specs),
        blender,
        args,
        family="grids",
        geometry=array_hash(array, args.resolution),
    )


def render_coil(
    coil: Coil, specs: Sequence[ViewSpec], blender: str, args: argparse.Namespace
) -> dict[str, Any]:
    """Render ``coil``'s schematic into ``OUT/coils/<id>`` as :func:`render_lead` renders a
    lead; ``render.json`` says it is a schematic (:data:`coil_scene.SCHEMATIC_NOTE`)."""
    return render_device(
        coil.id,
        args.out / COILS_DIR,
        lambda work: coil_job_for(coil, specs, work, args),
        data_digest("coils"),
        specs,
        blender,
        args,
        family="coils",
        geometry=coil_hash(coil, args.resolution),
        extra={"schematic": coil_scene.SCHEMATIC_NOTE},
    )


def render_device(
    device_id: str,
    parent: Path,
    make_job: Callable[[Path], dict[str, Any]],
    digest: str,
    specs: Sequence[ViewSpec],
    blender: str,
    args: argparse.Namespace,
    family: str | None = None,
    geometry: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render one device into a temporary folder beside ``parent/<id>`` and replace that folder
    with it on success. Views and looks not rendered this time keep their files and
    ``render.json`` entries (each with the data digest and geometry hash it was made from);
    nothing else of the old folder is kept, so a look folder never holds a file of an earlier
    render of the same view. ``family``, ``geometry`` (the geometry hash) and ``extra`` (when
    given) are written into ``render.json``."""
    start = time.monotonic()
    final = parent / device_id
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".nd-render-{device_id}-", dir=parent) as tmp:
        work = Path(tmp)
        stage = work / "out"
        job = make_job(work)
        job["out"] = str(stage)
        job_path = work / "job.json"
        job_path.write_text(json.dumps(job))
        run_blender(blender, job_path)
        report: dict[str, Any] = json.loads(Path(job["report"]).read_text(encoding="utf-8"))
        device_dir = stage / device_id
        entries = [e for key in ("leads", "arrays", "coils") for e in job.get(key, [])]
        shows = {v["name"]: v["shows"] for e in entries for v in e["views"] if "shows" in v}
        for entry in report["views"]:
            entry["files"] = _finish(device_dir, entry, args.keep_frames, family is not None)
            entry["data_digest"] = digest
            if geometry is not None:
                entry[HASH_NAME] = geometry
            if entry["view"] == "conformed":
                entry["illustration"] = array_scene.CONFORMED_NOTE
            if entry["view"] in shows:
                entry["shows"] = shows[entry["view"]]
        report["seconds"] = round(time.monotonic() - start, 2)
        if family is not None:
            report["family"] = family
        report["data_digest"] = digest
        if geometry is not None:
            report[HASH_NAME] = geometry
        report.update(extra or {})
        report["looks"] = args.looks
        report["settings"] = {
            "resolution": args.resolution,
            "materials": job["materials"],
            "views": {
                s.name: {"size": list(s.size), "samples": s.samples, "frames": s.frames}
                for s in specs
            },
        }
        # A rerun of some views or looks keeps the others' entries, with their files.
        done = {(v["view"], v["look"]) for v in report["views"]}
        kept = []
        if (final / "render.json").exists():
            for old in json.loads((final / "render.json").read_text(encoding="utf-8")).get(
                "views", []
            ):
                files = old.get("files", [])
                if (old["view"], old.get("look")) in done or not files:
                    continue
                if not all((final / f).is_file() for f in files):
                    continue  # an entry whose files are gone is dropped
                for f in files:
                    (device_dir / f).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(final / f, device_dir / f)
                kept.append(old)
        saved = {**report, "views": kept + report["views"]}
        saved["looks"] = [x for x in LOOKS if any(v.get("look") == x for v in saved["views"])]
        missing = [f for v in saved["views"] for f in v["files"] if not (device_dir / f).is_file()]
        if missing:
            raise RuntimeError(f"{device_id}: reported files not written: {', '.join(missing)}")
        (device_dir / "render.json").write_text(json.dumps(saved, indent=1) + "\n")
        if final.exists():
            final.rename(work / "old")
        device_dir.rename(final)
    return report


# --- restamp: a newer data digest for pictures whose geometry is unchanged -------------------


class RestampError(Exception):
    """A device whose pictures cannot be restamped: re-render it."""


def restamp_device(folder: Path, family: str, digest: str) -> list[str]:
    """Give every view of ``folder``'s ``render.json`` made from another data digest the
    current ``digest``, where its geometry hash equals the geometry the current files draw at
    the render's resolution. All or nothing per device: raises :class:`RestampError` (nothing
    written) when a hash is missing or differs, or a listed file is gone. The views
    restamped, as ``"view look"``; each keeps the old digest under ``restamped_from``."""
    path = folder / "render.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    resolution = int(report["settings"]["resolution"])
    try:
        current = device_hash(family, folder.name, resolution)
    except KeyError:
        raise RestampError(f"{folder.name}: not a device of {family} any more") from None
    done = []
    for view in report["views"]:
        name = f"{view['view']} {view.get('look')}"
        missing = [f for f in view.get("files", []) if not (folder / f).is_file()]
        if missing:
            raise RestampError(f"{folder.name}: {name}: files gone: {', '.join(missing)}")
        old = view.get("data_digest")
        if old == digest:
            continue
        made_from = view.get(HASH_NAME)
        if made_from is None:
            raise RestampError(
                f"{folder.name}: {name} was made from data {str(old)[:12]} and no geometry "
                "hash says what it drew: re-render it"
            )
        if made_from != current:
            raise RestampError(f"{folder.name}: {name}: the geometry changed: re-render it")
        view["restamped_from"] = old
        view["data_digest"] = digest
        view[HASH_NAME] = current
        done.append(name)
    if all(v.get("data_digest") == digest for v in report["views"]):
        report["data_digest"] = digest
    report[HASH_NAME] = current
    staged = path.with_name(".render.json.restamp")
    staged.write_text(json.dumps(report, indent=1) + "\n")
    os.replace(staged, path)
    return done


def restamp_main(args: argparse.Namespace, family: str) -> int:
    """``--restamp``: :func:`restamp_device` on the chosen (default: every) device folder of
    ``family`` in ``OUT``; 1 when one could not be restamped."""
    parent = args.out / FAMILY_DIRS[family]
    digest = data_digest() if family == "leads" else data_digest(family)
    folders = [parent / i for i in args.ids] if args.ids else sorted(
        p.parent for p in parent.glob("*/render.json") if not p.parent.name.startswith(".")
    )  # fmt: skip
    failed = []
    for folder in folders:
        try:
            done = restamp_device(folder, family, digest)
        except (RestampError, OSError) as error:
            print(f"FAILED: {error}", file=sys.stderr, flush=True)
            failed.append(folder.name)
            continue
        print(f"{folder.name}: {len(done)} view(s) restamped", flush=True)
    if failed:
        print(f"not restamped: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_intermixed_args(argv)
    args.out = args.out.resolve()
    family = family_of(args)
    if args.resolution is None:
        args.resolution = {"grids": array_scene.RESOLUTION, "coils": coil_scene.RESOLUTION}.get(
            family, RESOLUTION
        )
    if args.restamp:
        return restamp_main(args, family)
    specs = view_specs(args)
    chosen: list[Any]
    if family == "grids":
        chosen = [get_array(i) for i in args.ids] if args.ids else list(all_arrays())
        render_one: Callable[..., dict[str, Any]] = render_array
    elif family == "coils":
        chosen = [get_coil(i) for i in args.ids] if args.ids else list(all_coils())
        undrawn = [c.id for c in chosen if not coil_scene.drawn(c)]
        if args.ids and undrawn:
            raise SystemExit(f"no drawing, so no pictures: {', '.join(undrawn)}")
        chosen = [c for c in chosen if coil_scene.drawn(c)]
        render_one = render_coil
    else:
        chosen = [get_lead(i) for i in args.ids] if args.ids else list(leads())
        render_one = render_lead
    blender = find_blender(args.blender)
    args.out.mkdir(parents=True, exist_ok=True)
    total = time.monotonic()
    failed = []
    noun = {"grids": "array", "coils": "coil"}.get(family, "lead")

    def one(device: Any) -> None:
        try:
            report = render_one(device, specs, blender, args)
        except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as error:
            # One device's failure is reported and the others still render.
            print(f"{device.id}: FAILED: {error}", file=sys.stderr, flush=True)
            failed.append(device.id)
            return
        views = ", ".join(
            f"{v['view']} {v['look'].split('-')[-1]} {v['seconds']:.1f} s" for v in report["views"]
        )
        print(f"{device.id}: {report['seconds']:.1f} s ({views})", flush=True)

    if args.jobs < 1:
        raise SystemExit("--jobs must be at least 1")
    if args.jobs > 1:
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(one, chosen))
    else:
        for device in chosen:
            one(device)
    failed.sort(key=[device.id for device in chosen].index)
    done = len(chosen) - len(failed)
    print(f"{done} {noun}(s) in {time.monotonic() - total:.0f} s", flush=True)
    if args.contact_sheet:
        sheets_of = args.out / FAMILY_DIRS[family]
        for look in args.looks:
            sheet = contact_sheet(sheets_of, sheet_path(args.contact_sheet, look), look)
            print(f"contact sheet: {sheet}")
    if failed:
        print(f"failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
