"""``src/neurodevices/leads/placement_cases.json``: the placement cases every port must
reproduce."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from _tree import REPO, this_tree_env
from neurodevices.leads import get_lead, leads
from neurodevices.leads.mesh import lead_mesh
from neurodevices.leads.place import (
    apply,
    fit_lead_transform,
    mirrors,
    place_faces,
    reconstruction_anchors,
    resolve_contacts,
)

FIXTURE = REPO / "src" / "neurodevices" / "leads" / "placement_cases.json"
DATA: dict[str, Any] = json.loads(FIXTURE.read_text("utf-8"))
CASES: list[dict[str, Any]] = DATA["cases"]


def _close(got: Any, want: Any, rtol: float, where: str) -> None:
    """Same structure; every number within ``rtol * max(1, |want|)``."""
    if isinstance(want, dict):
        assert isinstance(got, dict) and got.keys() == want.keys(), where
        for key in want:
            _close(got[key], want[key], rtol, f"{where}.{key}")
    elif isinstance(want, list):
        assert isinstance(got, list) and len(got) == len(want), where
        for i, (g, w) in enumerate(zip(got, want, strict=True)):
            _close(g, w, rtol, f"{where}[{i}]")
    elif isinstance(want, float) and not isinstance(want, bool):
        assert isinstance(got, float), where
        assert abs(got - want) <= rtol * max(1.0, abs(want)), f"{where}: {got!r} != {want!r}"
    else:
        assert got == want, f"{where}: {got!r} != {want!r}"


def test_the_fixture_is_current(tmp_path: Path) -> None:
    """A fresh run of the generator, on this tree's ``src``, gives the committed file (floats to
    1e-12, in case another numpy or BLAS rounds the last digit differently)."""
    out = tmp_path / "cases.json"
    subprocess.run(
        [sys.executable, str(REPO / "tools" / "gen_placement_cases.py"), "--out", str(out)],
        check=True,
        capture_output=True,
        env=this_tree_env(),
    )
    _close(json.loads(out.read_text("utf-8")), DATA, 1e-12, "placement_cases")


def test_the_fixture_is_the_packaged_one() -> None:
    from neurodevices.build import PLACEMENT_CASES

    assert PLACEMENT_CASES.read_bytes() == FIXTURE.read_bytes()


#: The cases whose saved ``y`` lies on the other side of the axis.
MIRRORED = {"mirrored", "mirrored and sheared"}


def test_the_fixture_covers_every_case_and_directional_lead() -> None:
    assert DATA["relative_tolerance"] == 1e-9
    cases = {c["case"] for c in CASES}
    assert {"straight", "tilted", "rolled", "stretched", "mirrored", "sheared"} <= cases
    assert {"x/y at the wrong distance", "mirrored and sheared"} <= cases
    directional = {c["lead"] for c in CASES if get_lead(c["lead"]).directional}
    assert directional == {lead.id for lead in leads() if lead.directional}
    assert any("error" in c for c in CASES)
    assert any(p["name"].startswith("marker piece") for c in CASES for p in c.get("probes", []))
    assert all(c["mirrors"] == (c["case"] in MIRRORED) for c in CASES if "error" not in c)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_python_reproduces_the_case(case: dict[str, Any]) -> None:
    rtol = DATA["relative_tolerance"]
    template = reconstruction_anchors(case["stored_anchors"], case["lead_diameter"])
    _close([[float(v) for v in row] for row in template], case["template"], rtol, "template")
    m = case["marker"]
    assert case["contacts"] == [list(c) for c in get_lead(case["lead"]).template.coords_mm]
    resolved = resolve_contacts(
        case["stored_anchors"], case["contacts"], [m["head"], m["tail"], m["x"], m["y"]]
    )
    _close(
        [[float(v) for v in row] for row in resolved], case["resolved_contacts"], rtol, "resolved"
    )
    if "error" in case:
        with pytest.raises(ValueError, match="no direction"):
            fit_lead_transform(template, m["head"], m["tail"], m["x"], m["y"])
        return
    transform = fit_lead_transform(template, m["head"], m["tail"], m["x"], m["y"])
    _close([[float(v) for v in row] for row in transform], case["transform"], rtol, "transform")
    assert mirrors(transform) is case["mirrors"]
    lead_points = np.array([p["lead"] for p in case["probes"]])
    world = apply(np.array(case["transform"]), lead_points)
    for probe, got in zip(case["probes"], world, strict=True):
        _close([float(v) for v in got], probe["world"], rtol, probe["name"])


@pytest.mark.parametrize("case", [c for c in CASES if "error" not in c], ids=lambda c: c["name"])
def test_head_and_tail_land_on_the_saved_points(case: dict[str, Any]) -> None:
    """The cases mean what they say: head and tail on the markers, the lead's width kept."""
    transform = np.array(case["transform"])
    template = np.array(case["template"])
    placed = apply(transform, template)
    np.testing.assert_allclose(placed[0], case["marker"]["head"], atol=1e-9)
    np.testing.assert_allclose(placed[1], case["marker"]["tail"], atol=1e-9)
    radius = case["lead_diameter"] / 2.0
    for row in (2, 3):
        assert np.linalg.norm(placed[row] - placed[0]) == pytest.approx(radius, rel=1e-9)
    mirrored = np.linalg.det(transform[:3, :3]) < 0
    assert mirrored == (case["case"] in MIRRORED) == case["mirrors"]
    assert math.isfinite(float(np.abs(transform).max()))


def _volume(vertices: np.ndarray, faces: np.ndarray) -> float:
    tri = vertices[faces]
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0)


@pytest.mark.parametrize(
    "case",
    [c for c in CASES if "error" not in c and c["case"] in {"rolled", *MIRRORED}],
    ids=lambda c: c["name"],
)
def test_placed_parts_stay_outward(case: dict[str, Any]) -> None:
    """Every part placed with the case's matrix and :func:`place_faces` has a positive volume
    (its triangles counterclockwise seen from outside); placed with the faces as they are, a
    mirroring matrix turns each part inside out."""
    transform = np.array(case["transform"])
    for part in lead_mesh(get_lead(case["lead"]), resolution=12):
        placed = apply(transform, part.vertices)
        where = f"{case['name']} {part.kind} {part.index}"
        assert _volume(placed, place_faces(transform, part.faces)) > 0.0, where
        assert (_volume(placed, part.faces) < 0.0) == case["mirrors"], where


def test_place_faces_refuses_a_wrong_shape() -> None:
    with pytest.raises(ValueError, match=r"faces must be \(M, 3\)"):
        place_faces(np.eye(4), np.zeros((2, 2), dtype=int))
    with pytest.raises(ValueError, match="4x4"):
        mirrors(np.eye(3))
