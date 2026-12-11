"""Write ``tests/fixtures/leaddbs3_mesh_shapes.json``: Lead-DBS 3.2.1's 40 lead meshes, measured.

    python tools/measure_leaddbs3_meshes.py MESH_DIR [--out PATH] [--check]

``MESH_DIR`` holds 3.2.1's ``<matfname>.mat`` files (``templates/electrode_models`` of a 3.2.1
checkout). Each mesh is read and taken into the device file's frame with the lead's correction
(``tools/v3meshes/mesh.py``), then measured as the comparison measures the generated lead
(``tools/v3meshes/shapes.py``): every contact and marker piece, and each tapered marker piece at
its measuring heights. The comparison reads this file, so it runs without the meshes; with
``NEURODEVICES_LEADDBS3_MESHES`` set, a test checks the file against a fresh measurement.
``--check`` compares instead of writing: the parsed values, numbers within 1e-12 (a numpy or
platform change in the last digit is no change). Needs the ``v3meshes`` extra (h5py, scipy).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

from neurodevices.leads import Lead, get_lead
from neurodevices.leads.consumers import leaddbs3
from v3meshes.mesh import corrected, read
from v3meshes.shapes import BUNDLED, measure, slice_span, taper_heights, v3_marker_shapes

REPO = Path(__file__).resolve().parents[1]

FIXTURE = REPO / "tests" / "fixtures" / "leaddbs3_mesh_shapes.json"

README = [
    "Lead-DBS 3.2.1's bundled lead meshes (templates/electrode_models/<matfname>.mat), measured",
    "by tools/measure_leaddbs3_meshes.py for the comparison",
    "(tests/test_parity_leaddbs3_meshes.py). Each mesh is first taken into the device file's",
    "frame with the lead's 3.2.1 correction (consumers/leads/leaddbs3.toml; 'frame' records the",
    "values used). Lengths in mm, angles in degrees about the axis from +x towards +y.",
    "",
    "Per lead:",
    "  frame     the correction (null for none) and tip_length the measurement used",
    "  anchors   3.2.1's head, tail, x, y in the device frame",
    "  contacts  one shape per contact, in the device's numbering",
    "  markers   one shape per piece of marker metal, distal first",
    "  tapers    each tapered marker piece cut at its measuring heights: piece (0-based, in the",
    "            lead file's marker), z, and the cut's start and width",
    "A shape: z0, z1 (axial extent), radius (outer, at mid-height), centre (azimuth of a piece",
    "narrower than a ring, null for a ring) and arc (its angular width, 360 for a ring).",
]


def frame(lead: Lead) -> dict[str, Any]:
    """What :func:`v3meshes.mesh.corrected` takes ``lead``'s mesh into the device frame with."""
    c = leaddbs3().models[lead.id].correction
    correction = None
    if c is not None:
        correction = {
            "v3_lead_diameter": c.v3_lead_diameter,
            "lead_diameter": c.lead_diameter,
            "v3_mesh_diameter": c.v3_mesh_diameter,
            "roll_deg": c.roll_deg,
            "shift_mm": c.shift_mm,
            "contact_from": list(c.contact_from),
        }
    return {"correction": correction, "tip_length": lead.tip_length}


def measure_lead(lead: Lead, folder: Path) -> dict[str, Any]:
    mesh = corrected(lead, read(folder / f"{leaddbs3().models[lead.id].matfname}.mat"))
    tapers = []
    for i, z in taper_heights(lead):
        piece = mesh.markers[i]
        start, width = slice_span(piece.vertices, piece.faces, z)
        tapers.append({"piece": i, "z": z, "start": start, "width": width})
    return {
        "frame": frame(lead),
        "anchors": [[float(v) for v in row] for row in mesh.anchors],
        "contacts": [measure(p.vertices).record() for p in mesh.contacts],
        "markers": [shape.record() for shape in v3_marker_shapes(lead, mesh)],
        "tapers": tapers,
    }


def build(folder: Path) -> dict[str, Any]:
    return {
        "README": README,
        "leads": {lead_id: measure_lead(get_lead(lead_id), folder) for lead_id in BUNDLED},
    }


def dumps(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=1) + "\n"


#: How far a number in ``--check`` may lie from the fresh measurement, absolute and relative.
CHECK_TOLERANCE = 1e-12


def first_difference(old: Any, new: Any, path: str = "") -> str | None:
    """Where ``old`` and ``new`` (parsed JSON) first differ, numbers within
    ``CHECK_TOLERANCE``; ``None`` if nowhere."""
    if isinstance(old, dict) and isinstance(new, dict):
        if list(old) != list(new):
            return f"{path or '/'}: keys {sorted(set(old) ^ set(new)) or 'in another order'}"
        for key in old:
            found = first_difference(old[key], new[key], f"{path}/{key}")
            if found:
                return found
        return None
    if isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            return f"{path}: {len(old)} items, now {len(new)}"
        for i, (a, b) in enumerate(zip(old, new, strict=True)):
            found = first_difference(a, b, f"{path}/{i}")
            if found:
                return found
        return None
    numbers = (int, float)
    if (
        isinstance(old, numbers)
        and isinstance(new, numbers)
        and not isinstance(old, bool)
        and not isinstance(new, bool)
    ):
        if math.isclose(old, new, rel_tol=CHECK_TOLERANCE, abs_tol=CHECK_TOLERANCE):
            return None
    elif type(old) is type(new) and old == new:
        return None
    return f"{path}: {old!r}, now {new!r}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("meshes", type=Path, help="folder of 3.2.1's <matfname>.mat files")
    parser.add_argument("--out", type=Path, default=FIXTURE)
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    args = parser.parse_args(argv)
    data = build(args.meshes)
    if args.check:
        if not args.out.is_file():
            print(f"{args.out} is missing; run tools/measure_leaddbs3_meshes.py", file=sys.stderr)
            return 1
        fresh = json.loads(dumps(data))
        found = first_difference(json.loads(args.out.read_text("utf-8")), fresh)
        if found:
            print(
                f"{args.out} differs at {found}; run tools/measure_leaddbs3_meshes.py",
                file=sys.stderr,
            )
            return 1
        return 0
    args.out.write_text(dumps(data), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
