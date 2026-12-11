"""This checkout's paths, and an environment that makes a subprocess import this tree's code."""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"


def this_tree_env() -> dict[str, str]:
    """The environment with this checkout's ``src`` first on ``PYTHONPATH``, so a subprocess
    imports this tree's neurodevices, never an installed copy."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(SRC), env.get("PYTHONPATH", "")) if p)
    return env
