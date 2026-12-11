"""``src/neurodevices/grids/placement_cases.json``: the array placement cases every port of
:mod:`neurodevices.grids.place` must reproduce."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from _tree import REPO, this_tree_env
from neurodevices.build import ARRAY_PLACEMENT_CASES, build
from neurodevices.grids import all_arrays, get_array

FIXTURE = REPO / "src" / "neurodevices" / "grids" / "placement_cases.json"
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
    """A fresh run of the generator gives the committed file (floats to 1e-12)."""
    out = tmp_path / "cases.json"
    subprocess.run(
        [sys.executable, str(REPO / "tools" / "gen_array_placement_cases.py"), "--out", str(out)],
        check=True,
        capture_output=True,
        env=this_tree_env(),
    )
    _close(json.loads(out.read_text("utf-8")), DATA, 1e-12, "placement_cases")


def test_the_fixture_is_the_packaged_one() -> None:
    assert ARRAY_PLACEMENT_CASES.read_bytes() == FIXTURE.read_bytes()


def test_the_fixture_covers_fits_refusals_and_every_mesh() -> None:
    assert DATA["relative_tolerance"] == 1e-9 and DATA["conform_tolerance"] == 1e-7
    kinds = {get_array(c["array"]).kind for c in CASES}
    assert kinds == {"grid", "strip"}
    assert any(get_array(c["array"]).layout.back for c in CASES)  # a two-sided strip
    sides = {c["fit"]["side"] for c in CASES if "fit" in c}
    assert sides == {"measured", "toward", "unknown"}
    errors = [c["fit_error"] for c in CASES if "fit_error" in c]
    assert errors and all("numbered mirror-wise" in e for e in errors)
    refused = [c["conform_error"] for c in CASES if "conform_error" in c]
    assert any("lie on one line" in e for e in refused)
    assert any("are measured" in e for e in refused)
    assert any(c["contacts"] is not None and "conform" in c for c in CASES)  # a bent subset
    assert any(c["smoothing"] > 0.0 and "conform" in c for c in CASES)
    for case in CASES:
        if "conform" in case:
            tags = {p["tag"] for p in case["conform"]["probes"] if p["part"] == "sheet"}
            assert 0 in tags and len(tags) > 1, case["name"]
    assert sorted(DATA["meshes"]) == sorted(a.id for a in all_arrays())


def test_the_build_ships_it(tmp_path: Path) -> None:
    build(tmp_path, families=["grids"], resolution=8, formats=["none"])
    assert (tmp_path / "grids" / "placement_cases.json").read_bytes() == FIXTURE.read_bytes()
