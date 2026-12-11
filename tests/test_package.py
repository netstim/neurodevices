"""The package's own boundaries."""

from __future__ import annotations

import ast
import re

from _tree import SRC
from neurodevices._loader import ID_RE


def test_nothing_in_the_package_imports_a_tool() -> None:
    """The package is tool-neutral: no module imports leaddbs (or any other consumer)."""
    offenders = []
    for path in sorted((SRC / "neurodevices").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            offenders += [
                f"{path.relative_to(SRC)}: {name}"
                for name in names
                if name.split(".")[0] in {"leaddbs", "braindeer", "ossdbs"}
            ]
    assert not offenders


def test_citation_names_this_version() -> None:
    """CITATION.cff's version is the package's."""
    from _tree import REPO
    from neurodevices import __version__

    lines = (REPO / "CITATION.cff").read_text(encoding="utf-8").splitlines()
    assert "cff-version: 1.2.0" in lines
    assert f"version: {__version__}" in lines
    assert any(re.fullmatch(r"date-released: \d{4}-\d{2}-\d{2}", line) for line in lines)


def test_the_data_folders_hold_only_data_files() -> None:
    """The loaders pass over anything but ``<id>.toml``; a stray file in a packaged folder would
    ship unnoticed. Directly in ``devices/`` and ``consumers/`` are only family folders and the
    shared ``vendors.toml``."""
    package = SRC / "neurodevices"
    allowed = {
        "devices/leads": {"SCHEMA.md"},
        "devices/grids": {"SCHEMA.md"},
        "devices/coils": {"SCHEMA.md", "_documents.toml"},
        "consumers/leads": set(),
    }
    for rel, extra in allowed.items():
        stray = [
            p.name
            for p in (package / rel).iterdir()
            if p.name not in extra
            and not (p.is_file() and ID_RE.fullmatch(p.stem) and p.suffix == ".toml")
        ]
        assert not stray, rel
    for top, shared in (("devices", {"vendors.toml"}), ("consumers", set())):
        found = {p.name for p in (package / top).iterdir() if p.is_file()}
        assert found == shared, top
        assert {f"{top}/{p.name}" for p in (package / top).iterdir() if p.is_dir()} <= set(allowed)
