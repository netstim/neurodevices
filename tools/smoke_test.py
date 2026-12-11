"""Check an installed neurodevices (a wheel or an sdist install) from outside the checkout.

    python tools/smoke_test.py [--repo REPO]

Loads every family, finds a lead by a name a reconstruction stores, meshes a lead and an array,
and runs the build command for one format into a temporary folder: every lead and array, and
every coil with a drawing, gets its file, and each family's index carries the package's data
digest. With ``--repo`` it also checks that the package was not imported from that checkout.
Prints each failed check and exits 1; 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, help="a checkout the package must not come from")
    args = parser.parse_args(argv)

    import neurodevices
    from neurodevices.coils import all_coils
    from neurodevices.grids import all_arrays
    from neurodevices.grids.mesh import array_mesh
    from neurodevices.leads import find_lead, leads
    from neurodevices.leads.mesh import lead_mesh

    failed: list[str] = []

    def check(ok: bool, what: str) -> None:
        if not ok:
            failed.append(what)

    where = Path(neurodevices.__file__).resolve()
    if args.repo is not None and args.repo.resolve() in where.parents:
        print(f"neurodevices imported from the checkout: {where}", file=sys.stderr)
        return 1
    lead = find_lead("St. Jude Directed 6172 (short)")
    check(lead is not None and lead.id == "abbott_directed_05", f"find_lead gave {lead}")
    check(find_lead("Medtronic 3389") is not None, "find_lead('Medtronic 3389') found nothing")
    counts = {"leads": len(leads()), "grids": len(all_arrays()), "coils": len(all_coils())}
    drawn = sum(c.geometry is not None for c in all_coils())
    check(all(counts.values()) and drawn > 0, f"devices loaded: {counts}, {drawn} coils drawn")
    for name, faces in (
        ("lead", [len(p.faces) for p in lead_mesh(leads()[0])]),
        ("array", [len(p.faces) for p in array_mesh(all_arrays()[0])]),
    ):
        check(bool(faces) and all(faces), f"the first {name}'s mesh has an empty part")

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "build"
        cmd = [sys.executable, "-m", "neurodevices.build", str(out), "--formats", "stl"]
        subprocess.run(cmd, check=True, cwd=tmp, stdout=subprocess.DEVNULL)
        for family, index, items, files in (
            ("leads", "leads.json", "leads", counts["leads"]),
            ("grids", "grids/arrays.json", "arrays", counts["grids"]),
            ("coils", "coils/coils.json", "coils", drawn),
        ):
            document = json.loads((out / index).read_text(encoding="utf-8"))
            stl = len(list((out / index).parent.joinpath("export", "stl").glob("*.stl")))
            digest = neurodevices.data_digest(family)
            check(document["data_digest"] == digest, f"{index}: data digest is not {digest}")
            check(len(document[items]) == counts[family], f"{index}: {len(document[items])} items")
            check(stl == files, f"{family}: {stl} STL files, not {files}")
    for what in failed:
        print(f"FAILED: {what}", file=sys.stderr)
    if failed:
        return 1
    print(
        f"neurodevices {neurodevices.__version__} from {where.parent}: "
        + ", ".join(f"{n} {family}" for family, n in counts.items())
        + f", every one built; data digest {neurodevices.data_digest()[:8]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
