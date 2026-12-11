"""Tetrahedral meshes of the STEP solids (``neurodevices.leads.fem``); skipped without Gmsh.

Each mesh is read back with meshio and checked against the exact solids
(:func:`neurodevices.leads.cad.lead_solids`): the groups, each body's volume, each contact's
surface area, the lead's outer surface, element quality and shared nodes at the interfaces.
The sample covers a ring lead, a directional lead, a tip contact, plane-tapered marker wedges,
an sEEG lead, a printed stripe, a hemispherical tip contact and a lead of three diameters;
``-m slow`` checks all 102.
"""

from __future__ import annotations

import functools
import importlib.util
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from _resources import reason
from _tree import this_tree_env
from neurodevices.leads import Lead, get_lead, leads, levels_of
from neurodevices.leads.fem import MeshFailed

#: Default options (16 edges around a circle, 0.2 mm at most): a 16-gon's area is 2.6 % below
#: its circle's and its perimeter 0.6 %; a domed tip, curved both ways, loses about twice that.
#: The facets of these convex surfaces lie inside them: a mesh's volume or area never exceeds
#: the solid's (but rounding, :data:`CEILING`). How far below: at most :data:`VOLUME_REL` (a
#: body's volume) and :data:`AREA_REL` (a contact's surface), :data:`DOMED_VOLUME_REL` and
#: :data:`DOMED_AREA_REL` for a domed tip contact; largest seen over all 102 leads: 5.2 % and
#: 2.9 % on ELAINE's hemispherical tip contact, 2.0 % and 0.9 % on the others (SmartFlow and
#: SNEX-100), 0.5 % on the outer surface.
VOLUME_REL = 0.03
AREA_REL = 0.015
DOMED_VOLUME_REL = 0.06
DOMED_AREA_REL = 0.04
OUTER_REL = 0.01
CEILING = 1.0 + 1e-6
#: Floor of each tetrahedron's mean ratio (``6 sqrt(2) V / l_rms^3``, 1 for a regular one, 0
#: for a flat one). Lowest seen over all 102 leads: 0.121 (abbott_directed_15).
QUALITY_MIN = 0.1
#: A contact group's centroid against the file: along the axis (mm), around it (degrees), off
#: the axis for a ring (mm). Largest seen on the sample: 0.0046 mm, 0.024 deg, 0.0003 mm.
CENTRE_Z_ABS = 0.01
CENTRE_AZIMUTH_DEG = 0.2
CENTRE_AXIS_ABS = 0.002

SAMPLE = [
    "medtronic_3389",  # rings
    "boston_vercise_cartesia_x",  # segments, marker pieces
    "abbott_activetip_2mm",  # the tip is contact 1
    "medtronic_b33005",  # plane-tapered marker wedges
    "dixi_d08_18am",  # sEEG, 18 contacts
    "aleva_directstim_directed",  # a printed stripe: no marker body
    "elaine_rat_electrode",  # a hemispherical tip contact
    "microprobes_snex_100",  # tip, contacts and shaft of three diameters
]

needs_fem = pytest.mark.skipif(
    importlib.util.find_spec("gmsh") is None or importlib.util.find_spec("build123d") is None,
    reason=reason("fem"),
)


@functools.cache
def _msh(lead_id: str) -> bytes:
    from neurodevices.leads.fem import msh_bytes

    return msh_bytes(get_lead(lead_id))


def _read(data: bytes, tmp: Path, name: str = "lead.msh") -> Any:
    import meshio

    path = tmp / name
    path.write_bytes(data)
    return meshio.read(path)


def _cells(mesh: Any, name: str, kind: str) -> np.ndarray:
    """The cells of ``kind`` (``tetra``, ``triangle``) in physical group ``name``."""
    blocks = [
        block.data[selected]
        for block, selected in zip(mesh.cells, mesh.cell_sets[name], strict=True)
        if block.type == kind and selected is not None and len(selected)
    ]
    return np.concatenate(blocks) if blocks else np.zeros((0, 4 if kind == "tetra" else 3), int)


def _tet_volumes_and_quality(points: np.ndarray, tets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    v = points[tets]
    volume = np.einsum(
        "ij,ij->i", v[:, 1] - v[:, 0], np.cross(v[:, 2] - v[:, 0], v[:, 3] - v[:, 0])
    )
    volume /= 6.0
    edges = [v[:, a] - v[:, b] for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))]
    l_rms = np.sqrt(sum((e * e).sum(axis=1) for e in edges) / 6.0)
    return volume, 6.0 * np.sqrt(2.0) * volume / l_rms**3


def _area(points: np.ndarray, triangles: np.ndarray) -> float:
    v = points[triangles]
    return float(np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1).sum() / 2)


def _check(lead: Lead, data: bytes, tmp: Path) -> None:
    from neurodevices.leads.cad import lead_solids

    assert data.startswith(b"$MeshFormat\n4.1 0 8\n")
    mesh = _read(data, tmp)
    points = mesh.points
    bodies = lead_solids(lead)
    contacts = [f"contact_{k}_surface" for k in range(1, lead.num_contacts + 1)]
    expected = {b.name: [n, 3] for n, b in enumerate(bodies, start=1)}
    expected |= {name: [n, 2] for n, name in enumerate(contacts, start=1)}
    expected["outer_surface"] = [lead.num_contacts + 1, 2]
    assert {k: list(v) for k, v in mesh.field_data.items()} == expected

    tets_of = {b.name: _cells(mesh, b.name, "tetra") for b in bodies}
    for body in bodies:
        volume, quality = _tet_volumes_and_quality(points, tets_of[body.name])
        assert len(volume) > 0 and volume.min() > 0.0, body.name
        assert quality.min() > QUALITY_MIN, (body.name, float(quality.min()))
        domed = (
            body.kind == "contact" and lead.tip_is_contact and [body.index] == levels_of(lead)[0]
        )
        ratio = volume.sum() / body.volume
        assert 1.0 - (DOMED_VOLUME_REL if domed else VOLUME_REL) <= ratio <= CEILING, body.name
        if body.kind == "contact":
            surface = _cells(mesh, f"{body.name}_surface", "triangle")
            ratio = _area(points, surface) / body.outer_area
            assert 1.0 - (DOMED_AREA_REL if domed else AREA_REL) <= ratio <= CEILING, body.name
            # its surface lies on its own tetrahedra
            assert np.isin(surface, tets_of[body.name]).all(), body.name

    # Conforming: a face of one tetrahedron is a face of exactly one other, except on the lead's
    # outer surface. Unshared interfaces would leave faces counted once inside the lead.
    tets = np.concatenate(list(tets_of.values()))
    assert len(tets) == sum(len(b.data) for b in mesh.cells if b.type == "tetra")
    faces = np.sort(np.concatenate([tets[:, [0, 1, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 3]],
                                    tets[:, [1, 2, 3]]]), axis=1)  # fmt: skip
    unique, count = np.unique(faces, axis=0, return_counts=True)
    assert count.max() == 2
    outer = np.unique(np.sort(_cells(mesh, "outer_surface", "triangle"), axis=1), axis=0)
    np.testing.assert_array_equal(outer, unique[count == 1])
    outer_ratio = _area(points, outer) / sum(b.outer_area for b in bodies)
    assert 1.0 - OUTER_REL <= outer_ratio <= CEILING
    # Shared nodes: no two nodes at one place, and each body shares nodes with another.
    assert len(np.unique(points.round(9), axis=0)) == len(points)
    for name, mine in tets_of.items():
        others = np.concatenate([t for n, t in tets_of.items() if n != name])
        assert np.isin(mine, others).sum() >= 3, name
    _check_positions(lead, mesh, tets_of)


def _tet_centroid(points: np.ndarray, tets: np.ndarray) -> np.ndarray:
    volume, _ = _tet_volumes_and_quality(points, tets)
    centres = points[tets].mean(axis=1)
    return np.asarray((volume[:, None] * centres).sum(axis=0) / volume.sum())


def _surface_centroid(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    v = points[triangles]
    area = np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1)
    return np.asarray((area[:, None] * v.mean(axis=1)).sum(axis=0) / area.sum())


def _outer_centroid(part: Any) -> np.ndarray:
    return _surface_centroid(part.vertices, part.faces[: part.outer_count])


def _check_positions(lead: Lead, mesh: Any, tets_of: dict[str, np.ndarray]) -> None:
    """Each ``contact_k`` group's tetrahedra and ``contact_k_surface`` triangles are centred at
    the stored z (the drawn part's centroid for a domed tip and ``test_mesh.OFF_COORDS``; the
    surface's at the drawn part's outer faces' centroid), on the stored azimuth for a segment
    and on the axis for a ring."""
    from neurodevices.leads.mesh import lead_mesh
    from test_cad import centre_by_mesh, mesh_centroid, segmented, stored_azimuth, wrap

    parts = {p.index: p for p in lead_mesh(lead, resolution=720) if p.kind == "contact"}
    for k in range(1, lead.num_contacts + 1):
        stored_z = lead.template.coords_mm[k - 1][2]
        volume_z = float(mesh_centroid(parts[k])[2]) if centre_by_mesh(lead, k) else stored_z
        surface = _cells(mesh, f"contact_{k}_surface", "triangle")
        for centre, expected_z in (
            (_tet_centroid(mesh.points, tets_of[f"contact_{k}"]), volume_z),
            (_surface_centroid(mesh.points, surface), float(_outer_centroid(parts[k])[2])),
        ):
            x, y, z = centre
            assert z == pytest.approx(expected_z, abs=CENTRE_Z_ABS), k
            if k in segmented(lead):
                azimuth = np.degrees(np.arctan2(y, x))
                assert abs(wrap(azimuth - stored_azimuth(lead, k))) < CENTRE_AZIMUTH_DEG, k
            else:
                assert np.hypot(x, y) < CENTRE_AXIS_ABS, k


@needs_fem
@pytest.mark.parametrize("lead_id", SAMPLE)
def test_mesh_matches_the_solids(lead_id: str, tmp_path: Path) -> None:
    _check(get_lead(lead_id), _msh(lead_id), tmp_path)


@needs_fem
@pytest.mark.slow
@pytest.mark.parametrize("lead", leads(), ids=lambda lead: lead.id)
def test_every_lead_meshes(lead: Lead, tmp_path: Path) -> None:
    from neurodevices.leads.fem import msh_bytes

    _check(lead, msh_bytes(lead), tmp_path)


@needs_fem
def test_a_printed_stripe_has_no_group(tmp_path: Path) -> None:
    mesh = _read(_msh("aleva_directstim_directed"), tmp_path)
    assert not [name for name in mesh.field_data if "marker" in name or "stripe" in name]


@needs_fem
def test_mesh_is_deterministic(tmp_path: Path) -> None:
    from neurodevices.leads.fem import msh_bytes

    lead_id = "boston_vercise_cartesia_x"
    assert msh_bytes(get_lead(lead_id)) == _msh(lead_id)
    out = tmp_path / "lead.msh"
    code = (
        "import sys; from neurodevices.leads import get_lead; "
        "from neurodevices.leads.fem import write_msh; "
        f"write_msh(get_lead({lead_id!r}), sys.argv[1])"
    )
    subprocess.run([sys.executable, "-c", code, str(out)], check=True, env=this_tree_env())
    assert out.read_bytes() == _msh(lead_id)


@needs_fem
def test_options(tmp_path: Path) -> None:
    from neurodevices.leads.fem import MeshOptions, msh_bytes

    lead = get_lead("medtronic_3389")
    coarse = MeshOptions(size_max=0.5, elements_per_circle=8, netgen=False)
    v41 = msh_bytes(lead, coarse)
    v22 = msh_bytes(lead, replace(coarse, msh_version=2.2))
    assert v22.startswith(b"$MeshFormat\n2.2 0 8\n")
    a, b = _read(v41, tmp_path, "a.msh"), _read(v22, tmp_path, "b.msh")
    assert {k: list(v) for k, v in a.field_data.items()} == {
        k: list(v) for k, v in b.field_data.items()
    }
    # meshio names version 2.2's groups only by number (cell data gmsh:physical)
    insulation = int(b.field_data["insulation"][0])
    tets = sum(
        int((tags == insulation).sum())
        for block, tags in zip(b.cells, b.cell_data["gmsh:physical"], strict=True)
        if block.type == "tetra"
    )
    assert tets == len(_cells(a, "insulation", "tetra")) > 0
    assert len(v41) < len(_msh("medtronic_3389")) / 2
    with pytest.raises(ValueError, match="2.2 or 4.1"):
        msh_bytes(lead, MeshOptions(msh_version=3.0))


@needs_fem
def test_a_mesh_off_its_solids_volume_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurodevices import _tetmesh
    from neurodevices.leads import fem

    coarse = fem.MeshOptions(size_max=0.5, elements_per_circle=8, netgen=False)
    assert fem.volume_floor(16) == pytest.approx(0.9255, abs=1e-4)
    monkeypatch.setattr(_tetmesh, "volume_floor", lambda _: 0.9999)  # facets lose more than that
    with pytest.raises(fem.MeshFailed, match="of its solid's volume"):
        fem.msh_bytes(get_lead("medtronic_3389"), coarse)


@needs_fem
@pytest.mark.parametrize(
    ("step", "error", "message"),
    [
        ("medtronic_3387", ValueError, "not for lead 'medtronic_3389'"),  # the same body names
        ("boston_vercise_cartesia_x", ValueError, "not for lead 'medtronic_3389'"),
        ("renamed", MeshFailed, "is not one of the STEP bodies"),  # a body renamed
        ("garbage", ValueError, "names no name"),
        ("garbage named", MeshFailed, "Could not read file"),
    ],
)
def test_a_wrong_step_file_fails_and_the_next_call_works(
    step: str, error: type[Exception], message: str
) -> None:
    import gmsh

    from neurodevices.leads.cad import step_bytes
    from neurodevices.leads.fem import MeshOptions, msh_bytes

    coarse = MeshOptions(size_max=0.5, elements_per_circle=8, netgen=False)
    lead = get_lead("medtronic_3389")
    if step == "garbage":
        data = b"not a STEP file"
    elif step == "garbage named":
        data = b"FILE_NAME('medtronic_3389',x"
    elif step == "renamed":
        data = step_bytes(get_lead("medtronic_3387")).replace(b"medtronic_3387", lead.id.encode())
        data = data.replace(b"contact_1", b"contact_9")
    else:
        data = step_bytes(get_lead(step))
    with pytest.raises(error, match=message):
        msh_bytes(lead, coarse, step=data)
    assert not gmsh.isInitialized()
    assert msh_bytes(lead, coarse) == msh_bytes(lead, coarse, step=step_bytes(lead))


@needs_fem
def test_an_open_gmsh_session_is_refused() -> None:
    import gmsh

    from neurodevices.leads.fem import msh_bytes

    gmsh.initialize(argv=[], readConfigFiles=False, interruptible=False)
    try:
        with pytest.raises(RuntimeError, match="session is open"):
            msh_bytes(get_lead("medtronic_3389"), step=b"")
    finally:
        gmsh.finalize()


# --- without the extra ------------------------------------------------------------------------


def test_import_does_not_load_gmsh() -> None:
    code = (
        "import sys, neurodevices.leads.fem; "
        "print('gmsh' in sys.modules, 'build123d' in sys.modules)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        env=this_tree_env(),
    )
    assert out.stdout.strip() == "False False"


def test_missing_extra_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurodevices.leads import fem

    monkeypatch.setitem(sys.modules, "gmsh", None)
    with pytest.raises(ImportError, match=r"neurodevices\[fem\]"):
        fem.msh_bytes(get_lead("medtronic_3389"))
