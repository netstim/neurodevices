"""The Markdown documents: their Python examples print what they show, their relative links and
anchors resolve, and the install lines use PyPI and the npm registry."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from _tree import REPO, this_tree_env

DOCS = [REPO / "README.md", REPO / "CONTRIBUTING.md", *sorted((REPO / "docs").glob("*.md"))]
BLOCK = re.compile(r"^```(\w*)\n(.*?)^```", re.DOTALL | re.MULTILINE)
LINK = re.compile(r"\]\(([^)\s]+)\)|\b(?:src|href)=\"([^\"]+)\"")


def _rel(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def _examples() -> list[tuple[str, str, str | None]]:
    """Each ``python`` block of :data:`DOCS` as (document, code, output): the output is the
    ``text`` block right after it, if any."""
    found = []
    for doc in DOCS:
        blocks = [(m.group(1), m.group(2)) for m in BLOCK.finditer(doc.read_text("utf-8"))]
        for i, (lang, code) in enumerate(blocks):
            if lang == "python":
                after = blocks[i + 1] if i + 1 < len(blocks) else ("", "")
                found.append((_rel(doc), code, after[1] if after[0] == "text" else None))
    return found


EXAMPLES = _examples()


def _anchors(text: str) -> set[str]:
    """The anchors GitHub gives the headings of ``text``."""
    anchors: set[str] = set()
    for line in BLOCK.sub("", text).splitlines():
        if m := re.match(r"#{1,6} (.+)", line):
            slug = re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-")
            anchor, n = slug, 0
            while anchor in anchors:
                n += 1
                anchor = f"{slug}-{n}"
            anchors.add(anchor)
    return anchors


def test_the_documents_have_examples() -> None:
    docs = {doc for doc, _, _ in EXAMPLES}
    assert {"README.md", "docs/python.md"} <= docs
    assert all(any(out is not None for d, _, out in EXAMPLES if d == doc) for doc in docs)


@pytest.mark.parametrize(
    ("doc", "code", "output"), EXAMPLES, ids=[f"{d}-{i}" for i, (d, _, _) in enumerate(EXAMPLES)]
)
def test_example_runs(doc: str, code: str, output: str | None, tmp_path: Path) -> None:
    """Each ``python`` block runs in an empty folder and prints the ``text`` block after it."""
    script = tmp_path / "example.py"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=this_tree_env(),
    )
    assert run.returncode == 0, run.stderr
    if output is not None:
        assert run.stdout == output, run.stdout


@pytest.mark.parametrize("doc", DOCS, ids=_rel)
def test_relative_links_resolve(doc: Path) -> None:
    """Every relative link and picture names a file of the checkout, and an anchor one of its
    headings."""
    text = doc.read_text("utf-8")
    broken = []
    for m in LINK.finditer(BLOCK.sub("", text)):
        target = m.group(1) or m.group(2)
        if re.match(r"[a-z]+:", target):
            continue
        path, _, anchor = target.partition("#")
        file = (doc.parent / path).resolve() if path else doc
        if file.is_dir() and not anchor:
            continue
        if not file.is_file() or (
            anchor and file.suffix == ".md" and anchor not in _anchors(file.read_text("utf-8"))
        ):
            broken.append(target)
    assert not broken, broken


def test_anchors_as_github_makes_them() -> None:
    text = "# A `b`: c's d\n## Same\n## Same\n```\n# not a heading\n```\n"
    assert _anchors(text) == {"a-b-cs-d", "same", "same-1"}


def test_installs_come_from_the_registries() -> None:
    """The docs install from PyPI and the npm registry, never from a tag of the repository."""
    for doc in DOCS:
        text = doc.read_text("utf-8")
        assert not re.search(r"netstim/neurodevices(@v|#npm-v)", text), doc
    readme = (REPO / "README.md").read_text("utf-8")
    assert "pip install neurodevices\n" in readme
    assert "npm install @netstim/neurodevices\n" in readme


def test_the_pypi_substitutions_match_the_readme() -> None:
    """Each substitution PyPI's copy of the README gets finds its text; one that matches nothing
    would leave a GitHub alert or a relative link on PyPI."""
    hooks = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))["tool"]["hatch"]
    readme = (REPO / "README.md").read_text("utf-8")
    for sub in hooks["metadata"]["hooks"]["fancy-pypi-readme"]["substitutions"]:
        assert re.search(sub["pattern"], readme), sub["pattern"]
