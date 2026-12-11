"""``tests/conftest.py``: ``NEURODEVICES_REQUIRE_ALL`` and ``NEURODEVICES_ALLOW_MISSING``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from _resources import RESOURCES, reason, resource_of

HERE = Path(__file__).resolve().parent

TESTS = """
import pytest
from _resources import importorskip, reason

def test_plain_skip():
    pytest.skip("no reason given by name")

@pytest.mark.skipif(True, reason=reason("blender"))
def test_needs_blender():
    pass

def test_needs_meshes():
    pytest.skip(reason("leaddbs3-meshes"))

def test_needs_readers():
    importorskip("neurodevices_no_such_module", "readers")

def test_runs():
    pass
"""

MODULE_SKIP = """
from _resources import importorskip
importorskip("neurodevices_no_such_module", "cad")

def test_never_runs():
    pass
"""


def _run(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, require: str, allow: str
) -> pytest.RunResult:
    for name in ("conftest.py", "_resources.py"):
        shutil.copyfile(HERE / name, pytester.path / name)
    pytester.makepyfile(test_some=TESTS, test_module=MODULE_SKIP)
    monkeypatch.setenv("NEURODEVICES_REQUIRE_ALL", require)
    monkeypatch.setenv("NEURODEVICES_ALLOW_MISSING", allow)
    return pytester.runpytest_subprocess(
        "-p", "no:cacheprovider", "-rA", "--continue-on-collection-errors"
    )


def test_reasons_name_their_resource() -> None:
    for name in RESOURCES:
        assert resource_of(f"Skipped: {reason(name)}") == name
    assert resource_of("missing resource nonsense: needs it") is None
    assert resource_of("Blender not found") is None


def test_skips_stay_skips_without_require_all(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(pytester, monkeypatch, "", "")
    result.assert_outcomes(passed=1, skipped=5)


def test_require_all_fails_every_skip(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(pytester, monkeypatch, "1", "")
    # A skipif mark skips at setup, so it fails as an error; so does the skipped module.
    result.assert_outcomes(passed=1, failed=3, errors=2)
    result.stdout.fnmatch_lines(["*skipped, but NEURODEVICES_REQUIRE_ALL=1*"])


def test_allowance_covers_only_the_named_resources(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(pytester, monkeypatch, "1", "blender, cad")
    # Blender's test and the module that needs the cad extra skip; the plain skip, the
    # meshes and the readers still fail.
    result.assert_outcomes(passed=1, skipped=2, failed=3)
    result.stdout.fnmatch_lines(
        ["NEURODEVICES_ALLOW_MISSING, skips allowed by name: blender: 1, cad: 1"]
    )
    failed = result.stdout.str()
    for name in ("test_plain_skip", "test_needs_meshes", "test_needs_readers"):
        assert f"FAILED test_some.py::{name}" in failed


def test_unknown_allowance_is_an_error(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(pytester, monkeypatch, "1", "blender,blendr")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*NEURODEVICES_ALLOW_MISSING: unknown blendr*"])
