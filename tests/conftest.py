"""``NEURODEVICES_REQUIRE_ALL=1``: every skipped test or test module is a failure.

Tests skip when an optional extra (meshio, vtk, nibabel, build123d, Gmsh, ...), Blender or
Lead-DBS 3.2.1's meshes (``NEURODEVICES_LEADDBS3_MESHES``) are missing. A release is checked
with all of them present and this variable set, so nothing it relies on is left out silently.

``NEURODEVICES_ALLOW_MISSING=blender,leaddbs3-meshes`` (names of ``_resources.RESOURCES``)
allows, under ``NEURODEVICES_REQUIRE_ALL=1``, exactly the skips that name one of these resources
(``_resources.reason``); every other skip still fails. CI uses it: it has no Blender and no
3.2.1 meshes, and its light jobs leave out the heavy extras. The allowed skips are counted by
resource at the end of the run. An unknown name is an error, so a typo allows nothing.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from _resources import RESOURCES, resource_of

# The tools the tests import: tools/ itself and the folders whose scripts import their
# neighbours by plain name (Blender runs tools/render's as scripts).
TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path[:0] = [str(TOOLS), *(str(TOOLS / sub) for sub in ("npm", "render", "site"))]

pytest_plugins = ["pytester"]

REQUIRE_ALL = os.environ.get("NEURODEVICES_REQUIRE_ALL", "") == "1"
ALLOW_MISSING = frozenset(
    name.strip() for name in os.environ.get("NEURODEVICES_ALLOW_MISSING", "").split(",")
    if name.strip()
)  # fmt: skip


def _reason(report: Any) -> str:
    return str(report.longrepr[-1] if isinstance(report.longrepr, tuple) else report.longrepr)


def _check(report: Any) -> None:
    if not REQUIRE_ALL or not report.skipped or hasattr(report, "wasxfail"):
        return
    reason = _reason(report)
    if resource_of(reason) in ALLOW_MISSING:
        return
    report.outcome = "failed"
    report.longrepr = f"skipped, but NEURODEVICES_REQUIRE_ALL=1: {reason}"


def pytest_configure(config: pytest.Config) -> None:
    unknown = sorted(ALLOW_MISSING - set(RESOURCES))
    if unknown:
        raise pytest.UsageError(
            f"NEURODEVICES_ALLOW_MISSING: unknown {', '.join(unknown)}; "
            f"known: {', '.join(RESOURCES)}"
        )


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, Any, None]:
    outcome = yield
    _check(outcome.get_result())


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector: pytest.Collector) -> Generator[None, Any, None]:
    outcome = yield
    _check(outcome.get_result())


def pytest_terminal_summary(terminalreporter: Any) -> None:
    if not (REQUIRE_ALL and ALLOW_MISSING):
        return
    counts: dict[str, int] = {}
    for report in terminalreporter.stats.get("skipped", []):
        resource = resource_of(_reason(report))
        if resource is not None:
            counts[resource] = counts.get(resource, 0) + 1
    allowed = ", ".join(f"{name}: {counts.get(name, 0)}" for name in sorted(ALLOW_MISSING))
    terminalreporter.write_line(f"NEURODEVICES_ALLOW_MISSING, skips allowed by name: {allowed}")
