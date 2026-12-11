"""The optional output formats: :class:`Exporter`, the writers of each family and
:data:`EXPORTERS`."""

from __future__ import annotations

import functools
import importlib
import importlib.util
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any

from neurodevices import FAMILIES
from neurodevices._solids import SolidNotBuildable
from neurodevices._tables import table_csv, table_json
from neurodevices._tetmesh import MeshFailed
from neurodevices.coils import export as coil_export
from neurodevices.coils.drawing import drawing_svg as coil_drawing
from neurodevices.coils.tables import (
    COIL_COLUMNS,
    FIELD_MODEL_COLUMNS,
    VALUE_COLUMNS,
    coil_rows,
    field_model_rows,
    value_rows,
)
from neurodevices.grids import export as grid_export
from neurodevices.grids.drawing import drawing_svg as array_drawing
from neurodevices.grids.tables import ARRAY_COLUMNS, ARRAY_CONTACT_COLUMNS, array_rows
from neurodevices.grids.tables import contact_rows as array_contact_rows
from neurodevices.leads import export as lead_export
from neurodevices.leads.drawing import drawing_svg as lead_drawing
from neurodevices.leads.tables import CONTACT_COLUMNS, LEAD_COLUMNS, contact_rows, lead_rows

SCHEMAS: Traversable = resources.files("neurodevices").joinpath("schema")


class NotExported(Exception):
    """Raised by a per-device writer for a device it cannot write: the build goes on and lists
    the device, with this message as the reason, under the format in the manifest."""


class MissingExtra(RuntimeError):
    """A format asked for by name whose optional dependencies are not installed."""


def meshed(mesh: Callable[[Any], Sequence[Any]], device: Any) -> Sequence[Any]:
    """``mesh(device)``; an error notes the device."""
    try:
        return mesh(device)
    except Exception as exc:
        exc.add_note(f"while meshing {device.id}")
        raise


class BuildItem:
    """What a per-device writer gets: the device (a lead, array or coil) and, made once and
    shared by every writer that asks for them, its ``mesh`` (at the export resolution) and its
    ``step`` file."""

    def __init__(
        self,
        device: Any,
        mesh: Callable[[Any], Sequence[Any]],
        step: Callable[[Any], bytes] | None = None,
    ) -> None:
        self.device = device
        self.id: str = device.id
        self._mesh = mesh
        self._step = step

    @functools.cached_property
    def parts(self) -> Sequence[Any]:
        return meshed(self._mesh, self.device)

    @functools.cached_property
    def step(self) -> bytes:
        if self._step is None:
            raise NotExported("no STEP file for this family")
        try:
            return self._step(self.device)
        except SolidNotBuildable as exc:
            raise NotExported(f"{type(exc).__name__}: {exc}") from exc


#: A per-device writer (:attr:`Exporter.whole` false) or a writer of a family's whole set: file
#: names within the format's folder and their bytes.
Writer = Callable[[Any], Mapping[str, bytes]]


@dataclass(frozen=True, eq=False)
class Exporter:
    """One output format of the build. ``writers`` holds a writer per family it writes (by
    :data:`neurodevices.FAMILIES` name): each device's files from its :class:`BuildItem`, or
    with ``whole`` set the files of the family's whole set. ``needs`` are the modules it imports,
    from the optional dependency group ``extra``; without them it is skipped. A format with
    ``default = False`` (a slow one) is built only when ``--formats`` names it.

    ``sources`` are the modules that make its bytes; :func:`exporter_digest` hashes them, the
    ``neurodevices`` modules they import and the build's own modules. ``libraries`` are the
    distributions whose versions the bytes depend on; the manifest records both."""

    name: str
    folder: str
    description: str
    writers: Mapping[str, Writer]
    whole: bool = False
    needs: tuple[str, ...] = ()
    extra: str | None = None
    default: bool = True
    sources: tuple[str, ...] = ()
    libraries: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.writers or not set(self.writers) <= set(FAMILIES):
            raise ValueError(
                f"exporter {self.name!r}: writers for some of {list(FAMILIES)}, "
                f"not {list(self.writers)}"
            )

    def missing(self) -> list[str]:
        """The modules of ``needs`` that cannot be imported."""
        return [m for m in self.needs if importlib.util.find_spec(m) is None]


_EXPORT = {"leads": lead_export, "grids": grid_export, "coils": coil_export}


def _mesh(*outputs: tuple[str, str]) -> dict[str, Writer]:
    """Each family's writer of the files ``<id><suffix>``, one per ``(suffix, function)`` of its
    export module; no file for a device without parts (a coil without a drawing)."""

    def writer(family: str) -> Writer:
        writes = [(suffix, getattr(_EXPORT[family], name)) for suffix, name in outputs]

        def files(d: BuildItem) -> dict[str, bytes]:
            if not d.parts:
                return {}
            return {f"{d.id}{suffix}": write(d.id, d.parts) for suffix, write in writes}

        return files

    return {family: writer(family) for family in _EXPORT}


def _drawing(draw: Callable[[Any], str]) -> Writer:
    return lambda d: {f"{d.id}.svg": draw(d.device).encode("utf-8")}


def _step(d: BuildItem) -> dict[str, bytes]:
    return {f"{d.id}.step": d.step}


def _msh(module: str) -> Writer:
    """The writer of ``module``'s ``msh_bytes`` (imported on the first call: it needs ``fem``)."""

    def files(d: BuildItem) -> dict[str, bytes]:
        msh_bytes = importlib.import_module(module).msh_bytes
        try:
            return {f"{d.id}.msh": msh_bytes(d.device, step=d.step)}
        except MeshFailed as exc:
            raise NotExported(f"{type(exc).__name__}: {exc}") from exc

    return files


def _tables(*tables: tuple[str, Callable[[Sequence[Any]], list[Any]], Any]) -> Writer:
    """A whole-set writer of ``<name>.csv`` and ``<name>.json`` per ``(name, rows, columns)``."""

    def files(devices: Sequence[Any]) -> dict[str, bytes]:
        out = {}
        for name, rows_of, columns in tables:
            rows = rows_of(devices)
            out[f"{name}.csv"] = table_csv(rows, columns)
            out[f"{name}.json"] = table_json(name, rows, columns)
        return out

    return files


def _schemas(*names: str) -> Writer:
    return lambda _: {name: SCHEMAS.joinpath(name).read_bytes() for name in names}


_MESHES = (
    "neurodevices.leads.export",
    "neurodevices.leads.mesh",
    "neurodevices.grids.export",
    "neurodevices.grids.mesh",
    "neurodevices.coils.export",
    "neurodevices.coils.mesh",
)

#: Every optional output format, in build order (``docs/formats.md`` describes each).
EXPORTERS: tuple[Exporter, ...] = (
    Exporter(
        "ply",
        "export/ply",
        "binary PLY, faces tagged by part",
        _mesh((".ply", "ply_bytes")),
        sources=_MESHES,
    ),
    Exporter("stl", "export/stl", "binary STL", _mesh((".stl", "stl_bytes")), sources=_MESHES),
    Exporter(
        "glb",
        "export/glb",
        "binary glTF 2.0, a node per part",
        _mesh((".glb", "glb_bytes")),
        sources=_MESHES,
    ),
    Exporter(
        "obj",
        "export/obj",
        "Wavefront OBJ and MTL, a group per part",
        _mesh((".obj", "obj_bytes"), (".mtl", "mtl_bytes")),
        sources=_MESHES,
    ),
    Exporter(
        "vtp",
        "export/vtp",
        "VTK XML PolyData, cells tagged by part",
        _mesh((".vtp", "vtp_bytes")),
        sources=_MESHES,
    ),
    Exporter(
        "gifti",
        "export/gifti",
        "GIFTI surface and part labels",
        _mesh((".surf.gii", "gifti_surface_bytes"), (".label.gii", "gifti_label_bytes")),
        sources=_MESHES,
    ),
    Exporter(
        "svg",
        "export/svg",
        "dimension drawing",
        {
            "leads": _drawing(lead_drawing),
            "grids": _drawing(array_drawing),
            "coils": _drawing(coil_drawing),
        },
        sources=(
            "neurodevices.leads.drawing",
            "neurodevices.grids.drawing",
            "neurodevices.coils.drawing",
        ),
    ),
    Exporter(
        "step",
        "export/step",
        "STEP AP214, exact solids, a named body per contact",
        {"leads": _step, "grids": _step},
        needs=("build123d",),
        extra="cad",
        sources=("neurodevices.leads.cad", "neurodevices.grids.cad"),
        libraries=("build123d", "cadquery-ocp-novtk", "cadquery-ocp"),
    ),
    Exporter(
        "msh",
        "export/msh",
        "Gmsh 4.1 tetrahedral mesh of the STEP solids",
        {"leads": _msh("neurodevices.leads.fem"), "grids": _msh("neurodevices.grids.fem")},
        needs=("gmsh", "build123d"),
        extra="fem",
        default=False,
        sources=("neurodevices.leads.fem", "neurodevices.grids.fem"),
        libraries=("gmsh", "build123d", "cadquery-ocp-novtk", "cadquery-ocp"),
    ),
    Exporter(
        "tables",
        "tables",
        "device and contact tables, CSV and JSON",
        {
            "leads": _tables(
                ("leads", lead_rows, LEAD_COLUMNS), ("contacts", contact_rows, CONTACT_COLUMNS)
            ),
            "grids": _tables(
                ("arrays", array_rows, ARRAY_COLUMNS),
                ("array_contacts", array_contact_rows, ARRAY_CONTACT_COLUMNS),
            ),
            "coils": _tables(
                ("coils", coil_rows, COIL_COLUMNS),
                ("coil_values", value_rows, VALUE_COLUMNS),
                ("coil_field_models", field_model_rows, FIELD_MODEL_COLUMNS),
            ),
        },
        whole=True,
        sources=(
            "neurodevices.leads.tables",
            "neurodevices.grids.tables",
            "neurodevices.coils.tables",
        ),
    ),
    Exporter(
        "schema",
        "schema",
        "JSON Schemas of a device file and of the library files",
        {
            "leads": _schemas("lead.schema.json", "leads.schema.json"),
            "grids": _schemas("grid.schema.json", "arrays.schema.json"),
            "coils": _schemas("coil.schema.json", "coils.schema.json"),
        },
        whole=True,
    ),
)


def select_exporters(
    names: Iterable[str] | None = None, exporters: Sequence[Exporter] = EXPORTERS
) -> list[Exporter]:
    """The exporters to run: ``names`` in table order (``"all"`` for every one, ``"none"`` for
    none), or those with ``default`` set when ``names`` is ``None``. Raises ``ValueError`` for an
    unknown name or when ``names`` names none."""
    if names is None:
        return [e for e in exporters if e.default]
    wanted = {n.strip() for n in names if n.strip()}
    if not wanted:
        raise ValueError("no format named; leave out --formats for the default ones")
    if "none" in wanted:
        if wanted != {"none"}:
            raise ValueError("'none' stands alone; name the formats to build instead")
        return []
    if "all" in wanted:
        return list(exporters)
    known = {e.name for e in exporters}
    if unknown := sorted(wanted - known):
        raise ValueError(f"unknown format(s) {unknown}; known: {sorted(known)}, 'all' or 'none'")
    return [e for e in exporters if e.name in wanted]
