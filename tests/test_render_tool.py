"""``tools/render``: the render job computed from the lead and array files (framing, roll, mesh,
command line), and tiny Cycles renders when Blender is found."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
from pathlib import Path
from typing import cast

import array_scene
import coil_scene
import devicehash
import numpy as np
import pytest
import scene

import render
from _resources import importorskip, reason
from format_readers import glb_parts, read_glb
from neurodevices import data_digest
from neurodevices.coils import all_coils, get_coil
from neurodevices.grids import all_arrays, get_array
from neurodevices.grids.mesh import Part, array_mesh
from neurodevices.leads import Lead, contact_spans, get_lead, leads
from neurodevices.leads.mesh import lead_mesh

ALL = [lead.id for lead in leads()]


def _job_view(lead_id: str, view: str) -> tuple[scene.Camera, dict[str, object]]:
    spec = scene.VIEWS[view]
    job = scene.view_job(get_lead(lead_id), spec)
    shift = tuple(job["shift"])
    camera = scene.Camera(np.array(job["camera_matrix"]), job["lens"], spec.size, shift)
    return camera, job


def _world(job: dict[str, object], local: np.ndarray) -> np.ndarray:
    matrix = np.array(job["lead_matrix"])
    world: np.ndarray = local @ matrix[:3, :3].T + matrix[:3, 3]
    return world


def _inside(camera: scene.Camera, world: np.ndarray, slack: float = 0.0) -> bool:
    uv = scene.project(camera, world)
    aspect = camera.size[1] / camera.size[0]
    return bool(
        np.all(np.abs(uv[:, 0]) <= 1.0 - slack) and np.all(np.abs(uv[:, 1]) <= aspect * (1 - slack))
    )


# --- framing ----------------------------------------------------------------------------------


@pytest.mark.parametrize("lead_id", ALL)
def test_hero_shows_every_contact_and_marker_piece(lead_id: str) -> None:
    """Every contact and marker piece, except on a receding hero: there the tip and
    :data:`scene.RECEDING_DIAMETERS` diameters, and the array runs on out of the picture."""
    lead = get_lead(lead_id)
    camera, job = _job_view(lead_id, "hero")
    top = scene.array_top(lead)
    if scene.receding(lead):
        top = scene.RECEDING_DIAMETERS * 2 * scene.max_radius(lead)
        assert job["framed"] == [0.0, top]
    assert job["framed"][1] >= top  # type: ignore[index]
    points = scene.sample_points(lead, 0.0, top)
    assert _inside(camera, _world(job, points), slack=0.05)


@pytest.mark.parametrize("lead_id", ALL)
@pytest.mark.parametrize("view", ["detail", "turntable"])
def test_close_views_frame_their_stretch_with_margin(lead_id: str, view: str) -> None:
    lead = get_lead(lead_id)
    camera, job = _job_view(lead_id, view)
    framed = job["framed"]
    assert isinstance(framed, list)
    z0, z1 = framed
    assert z0 == 0.0 and z1 >= scene.detail_top(lead)
    assert z1 == max(
        scene.detail_top(lead), scene.DETAIL_MIN_DIAMETERS * 2 * scene.max_radius(lead)
    )
    assert _inside(camera, _world(job, scene.sample_points(lead, z0, z1)), slack=0.05)
    # Tight: a stretch twice as long no longer fits.
    assert not _inside(camera, _world(job, scene.sample_points(lead, z0, 2 * z1 + 2)))


def test_detail_frames_the_whole_directional_array_and_four_ring_levels() -> None:
    cartesia = get_lead("boston_vercise_cartesia_x")
    assert scene.detail_top(cartesia) == pytest.approx(20.5)  # the marker's top
    seeg = get_lead("dixi_d08_18cm")
    assert scene.detail_top(seeg) == pytest.approx(contact_spans(seeg)[3][1])
    # Widely spaced contacts: as many levels as fit in DETAIL_MAX_MM, at least two.
    for lead in leads():
        if lead.directional:
            continue
        tops = [z1 for _, z1 in contact_spans(lead)]
        top = scene.detail_top(lead)
        assert top in tops[: scene.DETAIL_LEVELS]
        assert top <= scene.DETAIL_MAX_MM or top == tops[min(1, len(tops) - 1)]
    assert scene.detail_top(get_lead("medtronic_3389")) == pytest.approx(9.0)


def test_open_ended_marker_counts_a_short_stretch() -> None:
    aleva = get_lead("aleva_directstim_directed")
    (piece,) = aleva.marker
    assert math.isinf(piece.z1)
    assert scene.array_top(aleva) == pytest.approx(
        max(contact_spans(aleva)[-1][1], piece.z0 + scene.OPEN_MARKER_SHOWN_MM)
    )


def test_hero_shows_at_least_the_minimum_span_of_a_short_lead() -> None:
    _, job = _job_view("medtronic_3389", "hero")
    assert job["framed"] == [0.0, scene.HERO_MIN_SPAN_MM]
    # A thin wire: a span in its diameters, so it is not a hair across the picture.
    rat = get_lead("fhc_wu_rat_electrode")
    assert scene.framed_span(rat, "hero")[1] == pytest.approx(scene.HERO_MIN_DIAMETERS * 0.125)
    assert scene.framed_span(rat, "detail")[1] == pytest.approx(scene.DETAIL_MIN_DIAMETERS * 0.125)


def test_fit_camera_centres_the_points() -> None:
    lead = get_lead("medtronic_3389")
    world = _world(
        {"lead_matrix": scene.lead_matrix(lead, 0.0).tolist()}, scene.sample_points(lead, 0, 10)
    )
    camera = scene.fit_camera(
        world, elevation=30, azimuth=-20, tilt=5, lens=85, size=(800, 500), margin=0.1
    )
    uv = scene.project(camera, world)
    lo, hi = uv.min(axis=0), uv.max(axis=0)
    assert np.allclose((lo + hi) / 2, 0.0, atol=1e-3)
    # The tighter side fills the picture up to the margin.
    fill = max((hi[0] - lo[0]) / 2, (hi[1] - lo[1]) / 2 / (500 / 800))
    assert fill == pytest.approx(0.9, abs=2e-3)


def test_project_puts_points_behind_the_camera_at_nan() -> None:
    camera = scene.Camera(scene.camera_matrix(np.zeros(3), 20, 0, 0, 10.0), 50.0, (100, 100))
    uv = scene.project(camera, np.array([[0.0, 0.0, 0.0], [0.0, -100.0, 0.0]]))
    assert np.allclose(uv[0], 0.0)
    assert np.isnan(uv[1]).all()


# --- the lead's place ------------------------------------------------------------------------


def test_lead_matrix_lays_the_lead_along_x_lifted_off_the_ground() -> None:
    lead = get_lead("medtronic_b33005")
    r = scene.max_radius(lead)
    for roll in (0.0, 37.0):
        m = scene.lead_matrix(lead, roll)
        assert np.allclose(m[:3, :3] @ m[:3, :3].T, np.eye(3))
        assert np.linalg.det(m[:3, :3]) == pytest.approx(1.0)
        assert np.allclose(m[:3, 2], [1.0, 0.0, 0.0])
        assert m[2, 3] - r == pytest.approx(scene.LIFT * r)  # the axis' height
    # Roll 0: the marker side (+y) up; a positive roll turns it towards the camera (-y).
    assert np.allclose(scene.lead_matrix(lead, 0.0)[:3, 1], [0, 0, 1])
    assert scene.lead_matrix(lead, 30.0)[1, 1] < 0


def test_roll_shows_both_sensight_marker_wedges() -> None:
    lead = get_lead("medtronic_b33005")
    for view in ("hero", "detail"):
        spec = scene.VIEWS[view]
        roll = scene.choose_roll(lead, spec)
        seen = scene.marker_visibility(lead, roll, scene._back(spec))
        assert len(seen) == 2 and min(seen) > 0.3 * max(seen)


def test_roll_of_a_lead_without_marker_is_the_views() -> None:
    lead = get_lead("medtronic_3389")
    assert scene.choose_roll(lead, scene.VIEWS["hero"]) == scene.VIEWS["hero"].roll


def test_roll_turns_a_marker_window_towards_the_camera() -> None:
    lead = get_lead("medtronic_3389")
    spec = scene.VIEWS["detail"]
    assert scene.choose_roll(lead, spec) == spec.roll
    lead = get_lead("boston_vercise_cartesia_x")
    roll = scene.choose_roll(lead, spec)
    chosen = sum(scene.marker_visibility(lead, roll, scene._back(spec)))
    best = max(sum(scene.marker_visibility(lead, r, scene._back(spec))) for r in range(0, 360, 5))
    assert chosen >= scene.MARKER_KEEP * best


@pytest.mark.parametrize("lead_id", [lead.id for lead in leads() if lead.directional])
@pytest.mark.parametrize("view", ["hero", "detail"])
def test_roll_shows_two_segment_columns_and_the_marker(lead_id: str, view: str) -> None:
    lead = get_lead(lead_id)
    spec = scene.VIEWS[view]
    back = scene._back(spec)
    roll = scene.choose_roll(lead, spec)
    columns = sorted(scene.column_visibility(lead, roll, back), reverse=True)
    # Three columns 120 deg apart: looking between two, both face the camera alike.
    assert len(columns) == 3
    assert columns[1] > 0.4 and columns[0] - columns[1] < 0.2
    marker = [sum(np.sqrt(scene.marker_visibility(lead, r, back))) for r in range(0, 360, 5)]
    chosen = sum(np.sqrt(scene.marker_visibility(lead, roll, back)))
    assert chosen >= scene.MARKER_KEEP * max(marker) - 1e-9


def test_long_arrays_get_the_receding_hero() -> None:
    long = [lead for lead in leads() if scene.receding(lead)]
    assert all(not lead.directional for lead in long)
    ratio = scene.LONG_ARRAY_DIAMETERS
    assert all(scene.array_top(lead) > ratio * 2 * scene.max_radius(lead) for lead in long)
    ids = {lead.id for lead in long}
    assert {"dixi_d08_18cm", "dixi_d08_08am", "adtech_sd10r_sp05x"} <= ids
    # Long but thick: the normal hero.
    for lead_id in (
        "medtronic_3389", "boston_vercise_cartesia_x", "medtronic_3391", "pins_l303",
        "neuropace_dl_330_10", "neuropace_dl_344_10", "adtech_bf08r_sp05x",
    ):  # fmt: skip
        assert not scene.receding(get_lead(lead_id)), lead_id


@pytest.mark.parametrize(
    "lead_id", ["dixi_d08_08am", "dixi_d08_18cm", "adtech_sd10r_sp05x", "pmt_2102_16_142"]
)
def test_receding_hero_converges_moderately(lead_id: str) -> None:
    lead = get_lead(lead_id)
    camera, job = _job_view(lead_id, "hero")
    assert job["receding"] is True and job["lens"] == scene.RECEDING.lens

    def across(z: float) -> float:
        """The lead's on-screen thickness at ``z``, across its projected axis."""
        r = scene.max_radius(lead)
        a = np.linspace(0.0, 2.0 * np.pi, 64, endpoint=False)
        ring = np.stack([r * np.cos(a), r * np.sin(a), np.full_like(a, z)], axis=1)
        ends = scene.project(camera, _world(job, np.array([[0, 0, z], [0, 0, z + 0.01]])))
        d = ends[1] - ends[0]
        normal = np.array([-d[1], d[0]]) / np.hypot(*d)
        return float(np.ptp(scene.project(camera, _world(job, ring)) @ normal))

    # Perspective visible but moderate: the near end 1.8 to 2.5 times the far end's thickness.
    z1 = float(cast(list[float], job["framed"])[1])
    assert z1 < scene.array_top(lead)  # the array runs on out of the picture
    ratio = across(0.5) / across(z1)
    assert 1.8 < ratio < 2.5
    _, plain = _job_view("medtronic_3389", "hero")
    assert plain["receding"] is False


# --- the mesh handed to Blender ---------------------------------------------------------------


@pytest.mark.parametrize("lead_id", ["medtronic_3389", "medtronic_b33005", "dixi_d08_05am"])
def test_outer_glb_holds_each_parts_outer_faces(lead_id: str) -> None:
    lead = get_lead(lead_id)
    parts = lead_mesh(lead, resolution=48)
    read = glb_parts(*read_glb(scene.outer_glb(lead, 48)))
    assert [p.name for p in read] == [f"{p.kind} {p.index}" for p in parts]
    for got, part in zip(read, parts, strict=True):
        want = part.vertices[part.faces[: part.outer_count]]
        assert np.allclose(got.vertices[got.faces], want, atol=1e-5)


def test_lead_job_lists_printed_marker_pieces_and_is_json() -> None:
    aleva = scene.lead_job(get_lead("aleva_directstim_directed"), [scene.VIEWS["hero"]], "x.glb")
    assert aleva["stripes"] == [1]
    assert scene.lead_job(get_lead("boston_vercise_cartesia_x"), [], "x.glb")["stripes"] == []
    json.dumps(aleva)


# --- command line -----------------------------------------------------------------------------


def test_parse_size_and_views() -> None:
    assert render.parse_size("1600x1000") == (1600, 1000)
    assert render.parse_size("64X40") == (64, 40)
    for bad in ("1600", "axb", "8x8"):
        with pytest.raises(argparse.ArgumentTypeError):
            render.parse_size(bad)
    assert render.parse_views("hero, turntable") == ["hero", "turntable"]
    for bad in ("", "hero,side"):
        with pytest.raises(argparse.ArgumentTypeError):
            render.parse_views(bad)


def test_view_specs_take_the_command_line() -> None:
    args = render.parser().parse_args(
        ["out", "medtronic_3389", "--samples", "8", "--size", "320x200", "--frames", "4"]
    )
    specs = {s.name: s for s in render.view_specs(args)}
    assert specs["hero"].samples == specs["detail"].samples == 8
    assert specs["hero"].size == (320, 200)
    assert specs["detail"].size == (160, 100)  # the detail is shown at the hero's half size
    assert specs["turntable"].size == scene.VIEWS["turntable"].size  # --size is for stills
    assert specs["turntable"].frames == 4
    assert specs["turntable"].samples == scene.VIEWS["turntable"].samples
    with pytest.raises(SystemExit):
        render.view_specs(render.parser().parse_args(["out", "--samples", "0"]))


def test_looks_and_turntable_leads() -> None:
    assert render.parse_looks("studio-light") == ["studio-light"]
    assert render.parse_looks("studio-light,studio-dark") == ["studio-dark", "studio-light"]
    for bad in ("", "dark"):
        with pytest.raises(argparse.ArgumentTypeError):
            render.parse_looks(bad)
    specs = list(scene.VIEWS.values())
    assert [s.name for s in render.lead_specs(get_lead("medtronic_3389"), specs)] == [
        "hero",
        "detail",
    ]
    assert len(render.lead_specs(get_lead("medtronic_b33005"), specs)) == 3
    assert render.sheet_path(Path("a/sheet.png"), "studio-dark") == Path("a/sheet-dark.png")


def test_missing_blender_is_named(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("NEURODEVICES_BLENDER", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SystemExit, match="Blender not found"):
        render.find_blender(None)


def test_contact_sheet_tiles_every_hero(tmp_path: Path) -> None:
    Image = importorskip("PIL.Image", "render")

    for name, shade in (("a", 0), ("b", 255)):
        (tmp_path / name / "studio-light").mkdir(parents=True)
        hero = tmp_path / name / "studio-light" / "hero.png"
        Image.new("RGB", (160, 100), (shade, shade, shade)).save(hero)
    sheet = render.contact_sheet(
        tmp_path, tmp_path / "sheet.png", "studio-light", columns=2, width=80
    )
    with Image.open(sheet) as image:
        assert image.size == (160, 50 + 18)
        assert image.getpixel((10, 10)) == (0, 0, 0)
        assert image.getpixel((90, 10)) == (255, 255, 255)
    with pytest.raises(SystemExit, match="studio-dark"):
        render.contact_sheet(tmp_path, tmp_path / "sheet.png", "studio-dark")


def test_dark_backdrop_is_a_seamless_dark_gradient() -> None:
    importorskip("PIL.Image", "render")
    picture = np.asarray(render.backdrop((400, 250), "studio-dark"), dtype=np.float64)
    luma = picture.mean(axis=2)
    top, bottom = render.DARK_BACKDROP
    assert luma.max() <= max(top) + 1 and luma.min() >= min(bottom) - 1
    # Charcoal at the top, near-black at the bottom, and no edge anywhere: neighbouring pixels
    # differ by no more than a smooth step.
    column = luma[:, 200]
    assert column[0] > column[-1] + 20
    assert np.abs(np.diff(luma, axis=0)).max() <= 3 and np.abs(np.diff(luma, axis=1)).max() <= 3


def test_dark_still_drops_its_alpha_file(tmp_path: Path) -> None:
    Image = importorskip("PIL.Image", "render")

    alpha = tmp_path / "hero_alpha.png"
    Image.new("RGBA", (40, 20), (200, 200, 200, 0)).save(alpha)
    still = render.finish_still(alpha, "studio-dark")
    assert still.name == "hero.png" and not alpha.exists()
    with Image.open(still) as picture:
        pixel = cast(tuple[int, int, int], picture.getpixel((20, 0)))
        assert picture.mode == "RGB" and max(pixel) < 60


def test_thumbnail_is_640_wide(tmp_path: Path) -> None:
    Image = importorskip("PIL.Image", "render")

    Image.new("RGB", (3200, 2000), (10, 20, 30)).save(tmp_path / "hero.png")
    with Image.open(render.thumbnail(tmp_path / "hero.png")) as thumb:
        assert thumb.format == "WEBP" and thumb.size == (640, 400)


def test_a_failing_lead_is_reported_and_the_others_render(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rendered = []

    def fake(lead: Lead, specs: object, blender: object, args: object) -> dict[str, object]:
        if lead.id == "medtronic_3389":
            raise RuntimeError("Blender failed (1) on job.json")
        rendered.append(lead.id)
        return {"seconds": 1.0, "views": []}

    monkeypatch.setattr(render, "render_lead", fake)
    monkeypatch.setattr(render, "find_blender", lambda given: "blender")
    code = render.main([str(tmp_path), "medtronic_3389", "medtronic_3387"])
    assert code == 1
    assert rendered == ["medtronic_3387"]
    err = capsys.readouterr().err
    assert "medtronic_3389: FAILED" in err and "failed: medtronic_3389" in err


def _fake_blender(monkeypatch: pytest.MonkeyPatch, digest: str) -> list[dict[str, object]]:
    """Blender replaced by a writer of tiny transparent pictures where Blender writes them;
    ``render``'s data digest replaced by ``digest`` (``digest-grids`` for the arrays). Returns
    the jobs it ran."""
    Image = importorskip("PIL.Image", "render")

    jobs: list[dict[str, object]] = []

    def run(blender: str, job_path: Path) -> None:
        job = json.loads(job_path.read_text(encoding="utf-8"))
        jobs.append(job)
        views = []
        entries = [("lead", e) for e in job.get("leads", [])]
        entries += [("array", e) for e in job.get("arrays", [])]
        entries += [("coil", e) for e in job.get("coils", [])]
        for key, lead in entries:
            for view in lead["views"]:
                for look in view["looks"]:
                    out = Path(job["out"]) / lead["id"] / look
                    if view["kind"] == "turntable":
                        files = [out / f"{view['name']}_frames" / f"{f:04d}.png" for f in (1, 2)]
                    else:
                        files = [out / f"{view['name']}_alpha.png"]
                    for path in files:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        Image.new("RGBA", (32, 20), (90, 90, 90, 128)).save(path)
                    views.append(
                        {key: lead["id"], "view": view["name"], "look": look, "seconds": 0.1,
                         "files": [str(p) for p in files], "device": "CPU"}
                    )  # fmt: skip
        Path(job["report"]).write_text(json.dumps({"blender": "fake", "views": views}))

    monkeypatch.setattr(render, "run_blender", run)
    monkeypatch.setattr(render, "find_blender", lambda given: "blender")
    monkeypatch.setattr(
        render,
        "data_digest",
        lambda family="leads": digest if family == "leads" else f"{digest}-{family}",
    )
    return jobs


FAKE = ["--samples", "1", "--size", "32x20", "--turntable-size", "32x20", "--frames", "2",
        "--resolution", "24"]  # fmt: skip


def _files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_a_render_replaces_the_lead_folder_and_lists_what_it_wrote(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Blender writes into a temporary folder; on success it replaces ``OUT/<id>``, so no file
    of an earlier render stays (a stale mp4 without ffmpeg, an old frame); every file the
    report lists exists, and each view entry carries the data digest it was made from."""
    _fake_blender(monkeypatch, "old")
    monkeypatch.setattr(render, "find_ffmpeg", lambda: None)
    lead = tmp_path / "medtronic_b33005"
    assert render.main([str(tmp_path), "medtronic_b33005", "--views", "hero,turntable", *FAKE]) == 0
    report = json.loads((lead / "render.json").read_text(encoding="utf-8"))
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(lead)
    assert {v["data_digest"] for v in report["views"]} == {"old"}
    assert "studio-dark/turntable.webp" in listed and "studio-light/hero_alpha.png" in listed
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]  # no staging left
    # stale files of the views rendered again are gone; the hero (not rendered again) stays
    (lead / "studio-dark" / "turntable.mp4").write_bytes(b"stale")
    (lead / "studio-dark" / "turntable_frames").mkdir()
    (lead / "studio-dark" / "turntable_frames" / "0099.png").write_bytes(b"stale")
    (lead / "studio-dark" / "stray.txt").write_text("stale")
    _fake_blender(monkeypatch, "new")
    assert render.main([str(tmp_path), "medtronic_b33005", "--views", "turntable", *FAKE]) == 0
    report = json.loads((lead / "render.json").read_text(encoding="utf-8"))
    by_view = {(v["view"], v["look"]): v for v in report["views"]}
    assert by_view[("hero", "studio-dark")]["data_digest"] == "old"
    assert by_view[("turntable", "studio-dark")]["data_digest"] == "new"
    assert report["data_digest"] == "new"
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(lead)
    assert "studio-dark/turntable.mp4" not in listed and "studio-dark/stray.txt" not in listed


def test_a_failed_render_leaves_the_old_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fake_blender(monkeypatch, "old")
    monkeypatch.setattr(render, "find_ffmpeg", lambda: None)
    lead = tmp_path / "medtronic_3389"
    assert render.main([str(tmp_path), "medtronic_3389", "--views", "hero", *FAKE]) == 0
    before = {f: (lead / f).read_bytes() for f in _files(lead)}

    def broken(blender: str, job_path: Path) -> None:
        job = json.loads(job_path.read_text(encoding="utf-8"))
        (Path(job["out"]) / "medtronic_3389" / "studio-dark").mkdir(parents=True)
        raise RuntimeError("Blender failed (1) on job.json")

    monkeypatch.setattr(render, "run_blender", broken)
    assert render.main([str(tmp_path), "medtronic_3389", "--views", "hero", *FAKE]) == 1
    assert {f: (lead / f).read_bytes() for f in _files(lead)} == before
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_a_reported_file_that_is_missing_fails_the_lead(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fake_blender(monkeypatch, "old")
    monkeypatch.setattr(render, "thumbnail", lambda hero: hero.with_name("thumb.webp"))
    assert render.main([str(tmp_path), "medtronic_3389", "--views", "hero", *FAKE]) == 1
    assert not (tmp_path / "medtronic_3389").exists()


# --- a real render ----------------------------------------------------------------------------


def _blender() -> str | None:
    found = os.environ.get("NEURODEVICES_BLENDER") or shutil.which("blender")
    return found if found and Path(found).is_file() else None


@pytest.mark.skipif(_blender() is None, reason=reason("blender"))
def test_tiny_render(tmp_path: Path) -> None:
    Image = importorskip("PIL.Image", "render")

    code = render.main(
        [
            str(tmp_path),
            "medtronic_b33005",
            "--views",
            "hero,turntable",
            "--samples",
            "2",
            "--size",
            "64x40",
            "--turntable-samples",
            "1",
            "--turntable-size",
            "96x36",
            "--frames",
            "4",
            "--keep-frames",
            "--resolution",
            "48",
            "--device",
            "cpu",
        ]
    )
    assert code == 0
    lead = tmp_path / "medtronic_b33005"
    out = lead / "studio-light"
    with Image.open(out / "hero_alpha.png") as alpha:
        assert alpha.mode == "RGBA" and alpha.size == (64, 40)
        channel = np.asarray(alpha)[..., 3]
        assert channel.max() == 255 and channel.min() < 255  # the lead, and background
    with Image.open(out / "hero.png") as opaque:
        assert opaque.mode == "RGB"
    dark = lead / "studio-dark"
    assert not (dark / "hero_alpha.png").exists()
    with Image.open(dark / "hero.png") as opaque:
        assert opaque.mode == "RGB" and opaque.size == (64, 40)
    for folder in (out, dark):
        with Image.open(folder / "thumb.webp") as thumb:
            assert thumb.width == render.THUMB_WIDTH
    # The turntable: dark look only.
    assert not (out / "turntable.webp").exists()
    with Image.open(dark / "turntable.webp") as webp:
        assert getattr(webp, "n_frames", 1) == 4 and webp.size == (96, 36)
    report = json.loads((lead / "render.json").read_text(encoding="utf-8"))
    assert [(v["view"], v["look"]) for v in report["views"]] == [
        ("hero", "studio-dark"),
        ("hero", "studio-light"),
        ("turntable", "studio-dark"),
    ]
    assert {v["device"] for v in report["views"]} == {"CPU"}
    assert report["data_digest"] == data_digest()
    assert {v["data_digest"] for v in report["views"]} == {data_digest()}
    assert all((lead / f).is_file() for v in report["views"] for f in v["files"])
    assert report["looks"] == list(render.LOOKS)
    assert report["settings"]["views"]["hero"]["samples"] == 2
    # A rerun of the turntable in the light look (with alpha) keeps the other entries; the lead
    # turns about its own axis: its silhouette stays where it is.
    code = render.main(
        [str(tmp_path), "medtronic_b33005", "--views", "turntable", "--looks", "studio-light",
         "--turntable-samples", "1", "--turntable-size", "96x36", "--frames", "4",
         "--keep-frames", "--resolution", "48", "--device", "cpu"]
    )  # fmt: skip
    assert code == 0
    report = json.loads((lead / "render.json").read_text(encoding="utf-8"))
    assert len(report["views"]) == 4
    assert report["looks"] == list(render.LOOKS)
    rows = []
    for frame in sorted((out / "turntable_frames").glob("*.png")):
        with Image.open(frame) as picture:
            solid = (np.asarray(picture)[..., 3] == 255).any(axis=1)
        rows.append(np.flatnonzero(solid)[[0, -1]].tolist())
    assert len(rows) == 4 and all(r == rows[0] for r in rows)


# --- cortical arrays --------------------------------------------------------------------------

ARRAYS = [a.id for a in all_arrays()]
#: The pilot: a 1x4 strip, the two-sided strip, a 4x5 and the 8x8 grid.
PILOT = ["adtech_ts04r_sp10x", "pmt_2110_12_003", "adtech_fg20c_sp10x", "adtech_fg64c_sp10x"]


def _array_view(array_id: str, view: str) -> tuple[scene.Camera, dict[str, object]]:
    array = get_array(array_id)
    spec = array_scene.ARRAY_VIEWS[view]
    bent = array_scene.conformed_parts(array, 24) if view == "conformed" else None
    job = array_scene.view_job(array, spec, bent)
    camera = scene.Camera(
        np.array(job["camera_matrix"]), job["lens"], spec.size, tuple(job["shift"])
    )
    return camera, job


def _outline_world(array_id: str, job: dict[str, object]) -> np.ndarray:
    return _world(job, array_scene.outline_points(get_array(array_id)))


def test_array_matrix_lays_the_contact_side_up_above_the_ground() -> None:
    for array in all_arrays():
        m = array_scene.array_matrix(array)
        assert np.allclose(m[:3, :3] @ m[:3, :3].T, np.eye(3))
        assert np.linalg.det(m[:3, :3]) == pytest.approx(1.0)
        # The contact faces (array -z) face world +z; the contact face is the sheet's top.
        assert np.allclose(m[:3, :3] @ [0.0, 0.0, -1.0], [0.0, 0.0, 1.0])
        world = _world({"lead_matrix": m.tolist()}, array_scene.outline_points(array))
        assert world[:, 2].min() == pytest.approx(array_scene.LIFT_MM)
        assert world[:, 2].max() == pytest.approx(array_scene.LIFT_MM + array.sheet.thickness)
        assert np.allclose((world.min(axis=0) + world.max(axis=0))[:2] / 2.0, 0.0, atol=1e-9)


@pytest.mark.parametrize("array_id", ARRAYS)
def test_array_hero_shows_the_whole_array_and_fills_the_picture(array_id: str) -> None:
    camera, job = _array_view(array_id, "hero")
    world = _outline_world(array_id, job)
    assert _inside(camera, world, slack=0.05)
    uv = scene.project(camera, world)
    aspect = camera.size[1] / camera.size[0]
    fill = max(np.ptp(uv[:, 0]) / 2.0, np.ptp(uv[:, 1]) / 2.0 / aspect)
    assert fill == pytest.approx(1.0 - array_scene.ARRAY_VIEWS["hero"].margin, abs=2e-3)


@pytest.mark.parametrize("array_id", ARRAYS)
def test_array_detail_frames_two_neighbours_of_the_front_row(array_id: str) -> None:
    array = get_array(array_id)
    camera, job = _array_view(array_id, "detail")
    contacts = job["contacts"]
    assert isinstance(contacts, list) and len(contacts) == min(2, array.layout.cols)
    assert not any(array.faces_back(k) for k in contacts)
    centres = _world(job, np.array([array.coords_mm[k - 1] for k in contacts]))
    # The row nearest the camera (world -y), neighbours along it.
    front = _world(job, np.array([p for k, p in enumerate(array.coords_mm, 1)
                                  if not array.faces_back(k)]))  # fmt: skip
    assert np.allclose(centres[:, 1], front[:, 1].min())
    assert abs(centres[1, 0] - centres[0, 0]) == pytest.approx(array.layout.pitch)
    r = array.contact.disc_diameter / 2.0
    for c in centres:
        disc = c + r * np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0]])
        assert _inside(camera, disc)
    # Close: the whole array does not fit.
    assert not _inside(camera, _outline_world(array_id, job))


def test_only_a_two_sided_array_gets_the_turntable() -> None:
    specs = list(array_scene.ARRAY_VIEWS.values())
    two = [a.id for a in all_arrays() if array_scene.two_sided(a)]
    assert two == ["pmt_2110_12_003"]
    for array in all_arrays():
        names = [s.name for s in array_scene.array_specs(array, specs)]
        assert ("turntable" in names) == (array.id in two)
    array = get_array("pmt_2110_12_003")
    camera, job = _array_view(array.id, "turntable")
    height = job["axis_height"]
    assert isinstance(height, float)
    world = _outline_world(array.id, job)
    # Turning about world x at the axis height, the array stays in the picture and off the
    # ground.
    for angle in np.radians(np.arange(0, 360, 15)):
        c, s = np.cos(angle), np.sin(angle)
        turned = world.copy()
        y, z = world[:, 1], world[:, 2] - height
        turned[:, 1], turned[:, 2] = c * y - s * z, height + s * y + c * z
        assert turned[:, 2].min() > 0.0
        assert _inside(camera, turned)


def test_sphere_positions_keep_distances_along_the_sphere() -> None:
    array = get_array("adtech_fg64c_sp10x")
    points, centre = array_scene.sphere_positions(array)
    r = array_scene.SPHERE_RADIUS_MM
    assert np.allclose(np.linalg.norm(points - centre, axis=1), r)
    x0, x1, y0, y1 = array.outline.bounds
    middle = np.array([(x0 + x1) / 2, (y0 + y1) / 2, 0.0])
    flat = np.linalg.norm(np.asarray(array.coords_mm)[:, :2] - middle[:2], axis=1)
    top = centre + [0.0, 0.0, r]
    assert np.allclose(top, middle)
    arc = r * np.arccos(np.clip((points - centre) @ (top - centre) / r**2, -1, 1))
    assert np.allclose(arc, flat)


@pytest.mark.parametrize("array_id", PILOT)
def test_conformed_array_lies_on_the_sphere_contact_side_up(array_id: str) -> None:
    array = get_array(array_id)
    bent = array_scene.conformed_parts(array, 24)
    points, centre = array_scene.sphere_positions(array)
    front = [k for k in range(1, array.num_contacts + 1) if not array.faces_back(k)]
    # Each front contact's face centre is at its position on the sphere.
    for k in front:
        (part,) = [p for p in bent if p.kind == "contact" and p.index == k]
        face = part.vertices[part.faces[: part.outer_count]].reshape(-1, 3)
        assert np.linalg.norm(face.mean(axis=0) - points[k - 1]) < 0.05
    camera, job = _array_view(array_id, "conformed")
    assert job["illustration"] == array_scene.CONFORMED_NOTE == "bent over a sphere of 70 mm radius"
    sheet = np.vstack([p.vertices for p in bent if p.kind == "sheet"])
    world = _world(job, sheet)
    assert world[:, 2].min() == pytest.approx(array_scene.LIFT_MM)
    assert _inside(camera, world, slack=0.05)
    # Contact side up: the sphere's centre (the side the contacts face) ends up above.
    assert _world(job, centre[None])[0, 2] > world[:, 2].max()


def test_array_glb_holds_whole_contacts_and_the_sheets_outer_skin() -> None:
    array = get_array("adtech_fg20c_sp10x")
    parts = array_mesh(array, resolution=24)
    read = glb_parts(*read_glb(array_scene.parts_glb(array, parts)))
    assert [p.name for p in read] == [f"contact {p.index}" if p.kind == "contact" else "sheet"
                                      for p in parts]  # fmt: skip
    for got, part in zip(read, parts, strict=True):
        count = part.outer_count if part.kind == "sheet" else len(part.faces)
        assert np.allclose(got.vertices[got.faces], part.vertices[part.faces[:count]], atol=1e-5)


def test_array_job_names_the_metal_and_is_json() -> None:
    specs = list(array_scene.ARRAY_VIEWS.values())
    dixi = get_array("dixi_302654_000")
    assert array_scene.metal(dixi) == "stainless"
    assert array_scene.metal(get_array("neuropace_cortical_strip_lead")) == "platinum"
    job = array_scene.array_job(
        dixi, specs, "a.glb", "b.glb", array_scene.conformed_parts(dixi, 24)
    )
    assert job["family"] == "grids" and job["metal"] == "stainless"
    assert [(v["name"], v["mesh"]) for v in job["views"]] == [
        ("hero", "a.glb"),
        ("detail", "a.glb"),
        ("conformed", "b.glb"),
    ]
    json.dumps(job)


def test_family_from_the_ids_or_the_option() -> None:
    def family(*argv: str) -> str:
        return render.family_of(render.parser().parse_args(["out", *argv]))

    assert family() == "leads"
    assert family("medtronic_3389") == "leads"
    assert family("adtech_fg20c_sp10x", "pmt_2110_12_003") == "grids"
    assert family("adtech_fg20c_sp10x", "medtronic_3389") == "leads"
    assert family("--family", "grids") == "grids"
    args = render.parser().parse_args(["out", "adtech_fg20c_sp10x", "--size", "320x200"])
    specs = {s.name: s for s in render.view_specs(args)}
    assert list(specs) == ["hero", "detail", "conformed", "turntable"]
    assert specs["hero"].size == specs["conformed"].size == (320, 200)
    assert specs["detail"].size == (160, 100)
    # A lead has no conformed view.
    with pytest.raises(SystemExit, match="conformed"):
        render.view_specs(render.parser().parse_args(["out", "--views", "conformed"]))


def test_dithered_backdrop_has_no_bands() -> None:
    importorskip("PIL.Image", "render")
    plain = np.asarray(render.backdrop((64, 2000), "studio-dark"), dtype=np.float64)
    dithered = np.asarray(render.backdrop((64, 2000), "studio-dark", dither=True), dtype=float)
    assert np.abs(dithered - plain).max() <= 1.0
    # Rows of the plain gradient fall in runs of one value; dithered rows average smoothly.
    column = dithered.mean(axis=(1, 2))
    assert len(np.unique(plain[:, 32, 0])) < 40
    assert np.abs(np.diff(column[::50])).max() < 2.5
    assert np.array_equal(dithered, np.asarray(render.backdrop((64, 2000), "studio-dark", True)))


def test_an_array_render_goes_under_grids_with_its_family_and_digest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``OUT/grids/<id>/``: the contract the site reads. The conformed view keeps no alpha file
    and says it is an illustration; a rerun replaces the folder without stale files."""
    _fake_blender(monkeypatch, "old")
    monkeypatch.setattr(render, "find_ffmpeg", lambda: None)
    code = render.main([str(tmp_path), "pmt_2110_12_003", *FAKE])
    assert code == 0
    folder = tmp_path / "grids" / "pmt_2110_12_003"
    assert not (tmp_path / "pmt_2110_12_003").exists()
    report = json.loads((folder / "render.json").read_text(encoding="utf-8"))
    assert report["family"] == "grids" and report["data_digest"] == "old-grids"
    assert {v["data_digest"] for v in report["views"]} == {"old-grids"}
    assert {v["array"] for v in report["views"]} == {"pmt_2110_12_003"}
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(folder)
    for look in render.LOOKS:
        for name in ("hero.png", "detail.png", "thumb.webp", "conformed.png"):
            assert f"{look}/{name}" in listed
    assert {"studio-light/hero_alpha.png", "studio-light/detail_alpha.png"} <= listed
    assert "studio-light/conformed_alpha.png" not in listed
    assert "studio-dark/turntable.webp" in listed and "studio-light/turntable.webp" not in listed
    conformed = [v for v in report["views"] if v["view"] == "conformed"]
    assert len(conformed) == 2
    assert {v["illustration"] for v in conformed} == {"bent over a sphere of 70 mm radius"}
    assert all("illustration" not in v for v in report["views"] if v["view"] != "conformed")
    assert set(report["settings"]["views"]) == {"hero", "detail", "conformed", "turntable"}
    assert report["settings"]["resolution"] == 24
    assert not [p for p in (tmp_path / "grids").iterdir() if p.name.startswith(".")]
    # A one-sided array: no turntable, its default resolution.
    assert render.main([str(tmp_path), "adtech_fg08a_sp10x", "--views", "hero"]) == 0
    one = json.loads(
        (tmp_path / "grids" / "adtech_fg08a_sp10x" / "render.json").read_text(encoding="utf-8")
    )
    assert one["settings"]["resolution"] == array_scene.RESOLUTION
    # A rerun of the hero: stale files go, the other views stay with their digest.
    (folder / "studio-dark" / "stray.png").write_bytes(b"stale")
    _fake_blender(monkeypatch, "new")
    assert render.main([str(tmp_path), "pmt_2110_12_003", "--views", "hero", *FAKE]) == 0
    report = json.loads((folder / "render.json").read_text(encoding="utf-8"))
    by_view = {(v["view"], v["look"]): v for v in report["views"]}
    assert by_view[("hero", "studio-dark")]["data_digest"] == "new-grids"
    assert by_view[("conformed", "studio-dark")]["data_digest"] == "old-grids"
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(folder)
    assert "studio-dark/stray.png" not in listed


@pytest.mark.skipif(_blender() is None, reason=reason("blender"))
def test_tiny_array_render(tmp_path: Path) -> None:
    Image = importorskip("PIL.Image", "render")

    code = render.main(
        [str(tmp_path), "pmt_2110_12_003", "--views", "hero,conformed,turntable",
         "--samples", "2", "--size", "64x40", "--turntable-samples", "1",
         "--turntable-size", "64x24", "--frames", "4", "--resolution", "16", "--device", "cpu"]
    )  # fmt: skip
    assert code == 0
    folder = tmp_path / "grids" / "pmt_2110_12_003"
    with Image.open(folder / "studio-light" / "hero_alpha.png") as alpha:
        assert alpha.mode == "RGBA" and alpha.size == (64, 40)
        channel = np.asarray(alpha)[..., 3]
        assert channel.max() > 128 and channel.min() == 0  # the array, and background
    for look in render.LOOKS:
        for name in ("hero.png", "conformed.png"):
            with Image.open(folder / look / name) as still:
                assert still.mode == "RGB" and still.size == (64, 40)
    with Image.open(folder / "studio-dark" / "turntable.webp") as webp:
        assert getattr(webp, "n_frames", 1) == 4 and webp.size == (64, 24)
    report = json.loads((folder / "render.json").read_text(encoding="utf-8"))
    assert report["family"] == "grids"
    assert report["data_digest"] == data_digest("grids") != data_digest()
    assert {v["device"] for v in report["views"]} == {"CPU"}
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(folder)


# --- TMS coils ----------------------------------------------------------------------------------

DRAWN = [c.id for c in all_coils() if c.geometry is not None]


def _coil_view(coil_id: str, view: str) -> tuple[scene.Camera, dict[str, object], np.ndarray]:
    """The camera, the view's job entry and the drawing's vertices in the world."""
    coil = get_coil(coil_id)
    parts = coil_scene.coil_parts(coil, 24)
    job = coil_scene.view_job(coil, coil_scene.COIL_VIEWS[view], parts)
    size = tuple(job["size"])
    camera = scene.Camera(np.array(job["camera_matrix"]), job["lens"], size, tuple(job["shift"]))
    return camera, job, _world(job, np.vstack([p.vertices for p in parts]))


def test_only_coils_with_a_drawing_get_pictures() -> None:
    assert len(DRAWN) == 13
    assert all(coil_scene.drawn(get_coil(i)) for i in DRAWN)
    assert not any(coil_scene.drawn(c) for c in all_coils() if c.id not in DRAWN)
    assert [c.id for c in all_coils() if coil_scene.bent(c)] == ["magventure_cool_d_b80"]


@pytest.mark.parametrize("coil_id", DRAWN)
@pytest.mark.parametrize("view", ["hero", "detail"])
def test_coil_view_shows_the_whole_coil_off_the_ground(coil_id: str, view: str) -> None:
    camera, job, world = _coil_view(coil_id, view)
    assert _inside(camera, world, slack=0.05)
    uv = scene.project(camera, world)
    aspect = camera.size[1] / camera.size[0]
    fill = max(np.ptp(uv[:, 0]) / 2.0, np.ptp(uv[:, 1]) / 2.0 / aspect)
    assert fill == pytest.approx(1.0 - coil_scene.COIL_VIEWS[view].margin, abs=2e-3)
    assert world[:, 2].min() == pytest.approx(coil_scene.LIFT_MM)
    assert np.allclose((world.min(axis=0) + world.max(axis=0))[:2] / 2.0, 0.0, atol=1e-9)
    # hero: the head side (coil +z) up; detail: turned over, the back up.
    matrix = np.array(job["lead_matrix"])
    up = matrix[:3, :3] @ [0.0, 0.0, 1.0]
    assert np.allclose(up, [0.0, 0.0, 1.0] if view == "hero" else [0.0, 0.0, -1.0])
    assert np.linalg.det(matrix[:3, :3]) == pytest.approx(1.0)
    assert job["shows"] in coil_scene.SHOWS.values()


def test_bent_coil_hero_looks_along_the_bend() -> None:
    _, job, _ = _coil_view("magventure_cool_d_b80", "hero")
    assert job["shows"] == coil_scene.SHOWS["hero-bent"]
    spec = coil_scene.view_spec(get_coil("magventure_cool_d_b80"), coil_scene.COIL_VIEWS["hero"])
    assert (spec.elevation, spec.azimuth) == (
        coil_scene.BENT_HERO.elevation,
        coil_scene.BENT_HERO.azimuth,
    )
    assert spec.size == coil_scene.COIL_VIEWS["hero"].size
    # The camera looks nearly along y (the bend's axis), so the angle shows.
    back = np.array(job["camera_matrix"])[:3, 2]
    assert abs(back[0]) < 0.25 and back[1] < -0.9
    _, flat, _ = _coil_view("magventure_c_b60", "hero")
    assert flat["shows"] == coil_scene.SHOWS["hero"]


def test_coil_glb_holds_the_rings_and_a_casing_clear_of_them() -> None:
    """Blender gets the drawing as it is, the casing CASING_GAP_MM larger on every side: no
    face of it coincides with a ring's face in the head-side surface."""
    coil = get_coil("magventure_c_b60")
    parts = coil_scene.coil_parts(coil, 24)
    read = glb_parts(*read_glb(coil_scene.parts_glb(coil, parts)))
    assert [p.name for p in read] == ["winding 1", "winding 2", "casing"]
    gap = coil_scene.CASING_GAP_MM
    for got, part in zip(read, parts, strict=True):
        if part.kind == "winding":
            assert np.allclose(got.vertices[got.faces], part.vertices[part.faces], atol=1e-5)
        else:
            grown = np.ptp(got.vertices, axis=0) - np.ptp(part.vertices, axis=0)
            assert np.allclose(grown, 2 * gap, atol=1e-5)
    rings_top = max(p.vertices[:, 2].max() for p in parts if p.kind == "winding")
    assert rings_top == pytest.approx(0.0)  # D18: in the head-side surface
    assert max(g.vertices[:, 2].max() for g in read if g.name == "casing") == pytest.approx(gap)
    assert all(p.vertices.shape == q.vertices.shape for p, q in zip(
        parts, coil_scene.render_parts(parts), strict=True))  # fmt: skip


def test_coil_job_is_json_and_names_the_family() -> None:
    coil = get_coil("magventure_mri_b91")  # casing only: no rings stated
    parts = coil_scene.coil_parts(coil, 24)
    assert [p.kind for p in parts] == ["casing"]
    job = coil_scene.coil_job(coil, list(coil_scene.COIL_VIEWS.values()), "c.glb", parts)
    assert job["family"] == "coils" and [v["name"] for v in job["views"]] == ["hero", "detail"]
    assert {v["mesh"] for v in job["views"]} == {"c.glb"}
    json.dumps(job)


def test_a_coil_render_goes_under_coils_with_the_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``OUT/coils/<id>/``: the contract the site reads: hero, thumb, detail per look, the
    ``_alpha`` files on the light look, ``render.json`` with the family, the coils' digest, the
    schematic caption and the geometry hash; only drawn coils; a rerun leaves no stale file."""
    _fake_blender(monkeypatch, "old")
    assert render.main([str(tmp_path), "--family", "coils", *FAKE]) == 0
    assert sorted(p.name for p in (tmp_path / "coils").iterdir()) == sorted(DRAWN)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["coils"]
    folder = tmp_path / "coils" / "magventure_cool_d_b80"
    report = json.loads((folder / "render.json").read_text(encoding="utf-8"))
    assert report["family"] == "coils" and report["data_digest"] == "old-coils"
    assert report["schematic"] == (
        "casing outline and winding rings from manufacturer values; not the real casing "
        "shape, not a field model"
    )
    assert report[devicehash.HASH_NAME] == render.coil_hash(get_coil(folder.name), 24)
    assert {v["coil"] for v in report["views"]} == {folder.name}
    assert {v["data_digest"] for v in report["views"]} == {"old-coils"}
    assert {v[devicehash.HASH_NAME] for v in report["views"]} == {report[devicehash.HASH_NAME]}
    assert {v["view"]: v["shows"] for v in report["views"]} == {
        "hero": coil_scene.SHOWS["hero-bent"],
        "detail": coil_scene.SHOWS["detail"],
    }
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(folder)
    assert listed == {
        "studio-dark/hero.png", "studio-dark/thumb.webp", "studio-dark/detail.png",
        "studio-light/hero.png", "studio-light/thumb.webp", "studio-light/detail.png",
        "studio-light/hero_alpha.png", "studio-light/detail_alpha.png",
    }  # fmt: skip
    # The coil ids select the family; a rerun of the hero drops stale files and keeps the
    # detail with its digest.
    (folder / "studio-dark" / "stray.png").write_bytes(b"stale")
    _fake_blender(monkeypatch, "new")
    assert render.main([str(tmp_path), "magventure_cool_d_b80", "--views", "hero", *FAKE]) == 0
    report = json.loads((folder / "render.json").read_text(encoding="utf-8"))
    by_view = {(v["view"], v["look"]): v["data_digest"] for v in report["views"]}
    assert by_view[("hero", "studio-dark")] == "new-coils"
    assert by_view[("detail", "studio-dark")] == "old-coils"
    assert not (folder / "studio-dark" / "stray.png").exists()
    # A coil without a drawing gets no folder; naming one is an error.
    undrawn = next(c.id for c in all_coils() if c.id not in DRAWN)
    with pytest.raises(SystemExit, match="no drawing"):
        render.main([str(tmp_path), undrawn, *FAKE])
    assert not (tmp_path / "coils" / undrawn).exists()


@pytest.mark.skipif(_blender() is None, reason=reason("blender"))
def test_tiny_coil_render(tmp_path: Path) -> None:
    Image = importorskip("PIL.Image", "render")

    code = render.main(
        [str(tmp_path), "magventure_c_b60", "--samples", "2", "--size", "64x40",
         "--resolution", "16", "--device", "cpu"]
    )  # fmt: skip
    assert code == 0
    folder = tmp_path / "coils" / "magventure_c_b60"
    with Image.open(folder / "studio-light" / "hero_alpha.png") as alpha:
        assert alpha.mode == "RGBA" and alpha.size == (64, 40)
        pixels = np.asarray(alpha).astype(int)
    assert pixels[..., 3].max() > 128 and pixels[..., 3].min() == 0
    # Copper shows through the casing: warm pixels in the middle of the picture.
    middle = pixels[10:30, 16:48]
    assert ((middle[..., 0] - middle[..., 2] > 12) & (middle[..., 3] > 128)).any()
    with Image.open(folder / "studio-light" / "detail_alpha.png") as alpha:
        assert alpha.size == (32, 20)
    for look in render.LOOKS:
        with Image.open(folder / look / "hero.png") as still:
            assert still.mode == "RGB" and still.size == (64, 40)
        with Image.open(folder / look / "thumb.webp") as thumb:
            assert thumb.width == render.THUMB_WIDTH
    report = json.loads((folder / "render.json").read_text(encoding="utf-8"))
    assert report["family"] == "coils"
    assert report["data_digest"] == data_digest("coils") != data_digest("grids")
    assert report["schematic"] == coil_scene.SCHEMATIC_NOTE
    listed = {f for v in report["views"] for f in v["files"]}
    assert listed | {"render.json"} == _files(folder)


# --- geometry hash and restamp ------------------------------------------------------------------


def test_geometry_hash_follows_what_blender_draws() -> None:
    lead, array, coil = get_lead("medtronic_3389"), get_array("adtech_ts04r_sp10x"), DRAWN[0]
    assert render.lead_hash(lead, 24) == render.lead_hash(get_lead("medtronic_3389"), 24)
    assert render.lead_hash(lead, 24) != render.lead_hash(lead, 32)
    assert render.lead_hash(lead, 24) != render.lead_hash(get_lead("medtronic_3387"), 24)
    assert render.array_hash(array, 24) == render.device_hash("grids", array.id, 24)
    assert render.coil_hash(get_coil(coil), 24) == render.device_hash("coils", coil, 24)
    assert render.lead_hash(lead, 24) == render.device_hash("leads", lead.id, 24)
    # The id and the metal are part of it; a vertex moved by a micrometre is.
    parts = array_mesh(array, resolution=24)
    base = devicehash.geometry_hash({"id": "a"}, [parts])
    assert base != devicehash.geometry_hash({"id": "b"}, [parts])
    moved = [Part(p.kind, p.index, p.vertices + 1e-3, p.faces, p.outer_count)
             for p in parts]  # fmt: skip
    assert base != devicehash.geometry_hash({"id": "a"}, [moved])
    tiny = [Part(p.kind, p.index, p.vertices + 1e-9, p.faces, p.outer_count)
            for p in parts]  # fmt: skip
    assert base == devicehash.geometry_hash({"id": "a"}, [tiny])


def test_restamp_needs_proof_that_the_geometry_is_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Pictures made from an older data digest get the current one only where the geometry
    hash their ``render.json`` carries equals the current geometry's; otherwise nothing is
    written and the device is named for a re-render."""
    ids = ["adtech_ts04r_sp10x", "adtech_fg20c_sp10x"]
    _fake_blender(monkeypatch, "old")
    assert render.main([str(tmp_path), *ids, "--views", "hero", *FAKE]) == 0
    grids = tmp_path / "grids"
    # As if the second array's geometry had changed since.
    path = grids / ids[1] / "render.json"
    changed = json.loads(path.read_text(encoding="utf-8"))
    for view in changed["views"]:
        view[devicehash.HASH_NAME] = "0" * 64
    path.write_text(json.dumps(changed))
    before = path.read_text(encoding="utf-8")
    _fake_blender(monkeypatch, "new")

    def restamp(*argv: str) -> int:
        return render.main([str(tmp_path), *argv, "--family", "grids", "--restamp"])

    assert restamp() == 1
    assert path.read_text(encoding="utf-8") == before
    report = json.loads((grids / ids[0] / "render.json").read_text(encoding="utf-8"))
    assert report["data_digest"] == "new-grids"
    assert report[devicehash.HASH_NAME] == render.array_hash(get_array(ids[0]), 24)
    for view in report["views"]:
        assert view["data_digest"] == "new-grids" and view["restamped_from"] == "old-grids"
        assert view[devicehash.HASH_NAME] == report[devicehash.HASH_NAME]
    assert not [p for p in (grids / ids[0]).iterdir() if p.name.startswith(".")]
    # A view without a hash proves nothing; a gone picture stops the device.
    report["views"][0].pop(devicehash.HASH_NAME)
    (grids / ids[0] / "render.json").write_text(json.dumps(report))
    _fake_blender(monkeypatch, "newer")
    assert restamp(ids[0]) == 1
    report["views"][0][devicehash.HASH_NAME] = report[devicehash.HASH_NAME]
    (grids / ids[0] / "render.json").write_text(json.dumps(report))
    assert restamp(ids[0]) == 0
    assert json.loads((grids / ids[0] / "render.json").read_text(encoding="utf-8"))[
        "data_digest"
    ] == ("newer-grids")
    (grids / ids[0] / "studio-dark" / "hero.png").unlink()
    _fake_blender(monkeypatch, "newest")
    assert restamp(ids[0]) == 1
