"""Each device family's part of the build: its index (``leads.json``, ``grids/arrays.json``,
``coils/coils.json``), its meshes and its files of every format."""

from __future__ import annotations

import functools
import json
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any

from neurodevices import GEOMETRY_VERSIONS, __version__, data_digest
from neurodevices.build.formats import BuildItem, Exporter, NotExported, Writer, meshed
from neurodevices.build.manifest import ROOTS, UNSET_HASH, finish, sha256
from neurodevices.coils.frame import FRAME as COIL_FRAME
from neurodevices.coils.mesh import DEFAULT_RESOLUTION as COIL_RESOLUTION
from neurodevices.coils.mesh import coil_mesh
from neurodevices.coils.spec import SCHEMA_VERSION as COIL_SCHEMA_VERSION
from neurodevices.coils.spec import SOURCE_CLASSES, Coil, all_coils, documents
from neurodevices.coils.spec import lookup_keys as coil_lookup_keys
from neurodevices.coils.tables import FIELD_MODEL_COLUMNS, document_entries
from neurodevices.grids.export import ARRAYMESH_VERSION, arraymesh_bytes
from neurodevices.grids.mesh import array_mesh
from neurodevices.grids.spec import SCHEMA_VERSION as GRID_SCHEMA_VERSION
from neurodevices.grids.spec import CorticalArray, all_arrays
from neurodevices.grids.spec import lookup_keys as array_lookup_keys
from neurodevices.leads import SCHEMA_VERSION, Lead, leads, levels_of, lookup_keys, vendor_renames
from neurodevices.leads.consumers import leaddbs3
from neurodevices.leads.export import LEADMESH_VERSION, leadmesh_bytes
from neurodevices.leads.geometry import section_diameters
from neurodevices.leads.mesh import SHAFT_TOP_MM, lead_mesh, marker_arcs, shaft_top

#: Facets around a full circle in ``meshes/``: round in the viewer, about 4.8 MB for all leads.
BRAINDEER_RESOLUTION = 48
LEADS_FORMAT_VERSION = 2
ARRAYS_FORMAT_VERSION = 1
COILS_FORMAT_VERSION = 1
#: The placement fixture, written by ``tools/gen_placement_cases.py``.
PLACEMENT_CASES: Traversable = resources.files("neurodevices.leads").joinpath(
    "placement_cases.json"
)
#: The arrays' placement fixture, written by ``tools/gen_array_placement_cases.py``.
ARRAY_PLACEMENT_CASES: Traversable = resources.files("neurodevices.grids").joinpath(
    "placement_cases.json"
)
_LOOKUP = {
    "normalize": "lowercase; every run of characters other than a-z and 0-9 becomes one '_'; "
    "leading and trailing '_' removed",
}


@dataclass
class Run:
    """One build's state: the formats it runs and what they wrote, missed and took."""

    active: Sequence[Exporter]
    families: Sequence[str]
    resolution: int
    export_resolution: int
    files: dict[str, bytes] = field(default_factory=dict)
    #: By format and family, the devices it has no file for.
    missing: dict[str, dict[str, list[dict[str, str]]]] = field(init=False)
    #: Each format's run time in seconds.
    spent: dict[str, float] = field(init=False)

    def __post_init__(self) -> None:
        self.missing = {e.name: {f: [] for f in self.families} for e in self.active}
        self.spent = dict.fromkeys((e.name for e in self.active), 0.0)

    def _timed(self, exporter: Exporter, write: Writer, arg: Any, what: str) -> Mapping[str, bytes]:
        start = time.perf_counter()
        try:
            return write(arg)
        except NotExported:
            raise
        except Exception as exc:
            exc.add_note(f"while writing {exporter.name} for {what}")
            raise
        finally:
            self.spent[exporter.name] += time.perf_counter() - start

    def each(self, family: str, device: BuildItem) -> dict[str, list[str]]:
        """Every per-device format's files of ``device``; returns, by format, the paths written
        (within the family's folder). A device a writer cannot write (:class:`NotExported`) goes
        into :attr:`missing`."""
        root, written = ROOTS[family], {}
        for e in self.active:
            write = e.writers.get(family)
            if e.whole or write is None:
                continue
            try:
                files = self._timed(e, write, device, root + device.id)
            except NotExported as exc:
                self.missing[e.name][family].append({"id": root + device.id, "reason": str(exc)})
                continue
            if files:
                written[e.name] = sorted(f"{e.folder}/{name}" for name in files)
                self.files.update({f"{root}{e.folder}/{n}": data for n, data in files.items()})
        return written

    def whole(self, family: str, devices: Sequence[Any]) -> None:
        """Every whole-set format's files of ``family``."""
        for e in self.active:
            write = e.writers.get(family)
            if e.whole and write is not None:
                files = self._timed(e, write, devices, family)
                folder = ROOTS[family] + e.folder
                self.files.update({f"{folder}/{name}": data for name, data in files.items()})


def _family(
    name: str, index: str, digest: str, schema: int, count: int, **extra: Any
) -> dict[str, Any]:
    """A family's entry in the manifest."""
    return {
        "name": name,
        "root": ROOTS[name],
        "index": index,
        "data_digest": digest,
        "geometry_version": GEOMETRY_VERSIONS[name],
        "schema_version": schema,
        "count": count,
        **extra,
    }


def _vec(values: Sequence[float]) -> list[float]:
    return [float(v) for v in values]


# --- leads -------------------------------------------------------------------------------------


def _marker(lead: Lead) -> dict[str, Any] | None:
    if not lead.marker:
        return None
    pieces = [
        {
            "z": [arc.z0, arc.z1],
            "open_ended": not math.isfinite(arc.piece.z1),
            "facing": arc.piece.facing,
            "arc": list(arc.piece.arc) if isinstance(arc.piece.arc, tuple) else arc.piece.arc,
            "edge": arc.piece.edge,
            "taper": arc.piece.taper,
            "stripe": arc.piece.stripe,
        }
        for arc in marker_arcs(lead)
    ]
    return {"position": lead.marker_position, "pieces": pieces, "source": lead.marker_source}


def _lead_entry(lead: Lead, mesh_file: str, mesh: bytes, parts: Sequence[Any]) -> dict[str, Any]:
    d = section_diameters(lead)
    t = lead.template
    correction = leaddbs3().models[lead.id].correction
    return {
        "id": lead.id,
        "name": lead.name,
        "vendor": lead.vendor,
        "group": lead.group,
        "keys": lookup_keys(lead),
        "note": lead.note,
        "num_contacts": lead.num_contacts,
        "directional": lead.directional,
        "tip_is_contact": lead.tip_is_contact,
        "levels": levels_of(lead),
        "lead_diameter": lead.lead_diameter,
        "contact_diameter": d.contact,
        "tip_diameter": d.tip,
        "gap_diameter": d.gap,
        "contact_length": lead.contact_length,
        "tip_length": lead.tip_length,
        "anchors": {
            "head": _vec(t.head_position),
            "tail": _vec(t.tail_position),
            "x": _vec(t.x_position),
            "y": _vec(t.y_position),
        },
        "contacts": [_vec(c) for c in t.coords_mm],
        "segment_arc": lead.segment_arc,
        "marker": _marker(lead),
        # what a reader of Lead-DBS 3.2.1 reconstructions needs (consumers/leads/leaddbs3.toml)
        "consumers": {
            "leaddbs3": {"contacts_moved": correction is not None and correction.contacts_moved}
        },
        "mesh": {
            "file": mesh_file,
            "sha256": sha256(mesh),
            "bytes": len(mesh),
            "parts": {
                k: sum(p.kind == k for p in parts) for k in ("contact", "marker", "insulation")
            },
        },
    }


def _lead_step(lead: Lead) -> bytes:
    from neurodevices.leads import cad

    return cad.step_bytes(lead)


def build_leads(run: Run) -> dict[str, Any]:
    """``leads.json``, ``meshes/``, ``placement_cases.json`` and each format's lead files;
    returns the family's manifest entry."""
    entries = []
    all_leads = leads()  # the loader refuses a lookup key two leads share
    export_mesh = functools.partial(lead_mesh, resolution=run.export_resolution)
    for lead in all_leads:
        parts = meshed(functools.partial(lead_mesh, resolution=run.resolution), lead)
        mesh_file = f"meshes/{lead.id}.ndlm"
        mesh = leadmesh_bytes(lead.id, parts, resolution=run.resolution, shaft_top=shaft_top(lead))
        run.files[mesh_file] = mesh
        entries.append(_lead_entry(lead, mesh_file, mesh, parts))
        run.each("leads", BuildItem(lead, export_mesh, _lead_step))
    run.whole("leads", all_leads)
    digest = data_digest()
    run.files["leads.json"] = finish(
        {
            "format": "neurodevices.leads",
            "format_version": LEADS_FORMAT_VERSION,
            "schema_version": SCHEMA_VERSION,
            "neurodevices_version": __version__,
            "data_digest": digest,
            "content_hash": UNSET_HASH,
            "units": "mm",
            "frame": "each lead's own: tip at z = 0, axis along +z, +y towards the orientation "
            "marker",
            "lookup": {**_LOOKUP, "vendor_renames": [list(pair) for pair in vendor_renames()]},
            "mesh": {
                "format": "neurodevices.leadmesh",
                "version": LEADMESH_VERSION,
                "resolution": run.resolution,
                "shaft_top": SHAFT_TOP_MM,
            },
            "leads": entries,
        }
    )
    run.files["placement_cases.json"] = PLACEMENT_CASES.read_bytes()
    return _family(
        "leads",
        "leads.json",
        digest,
        SCHEMA_VERSION,
        len(all_leads),
        content_hash=json.loads(run.files["leads.json"])["content_hash"],
    )


# --- cortical arrays ---------------------------------------------------------------------------


def _array_entry(
    array: CorticalArray, mesh_file: str, mesh: bytes, parts: Sequence[Any]
) -> dict[str, Any]:
    layout, contact, sheet, outline = array.layout, array.contact, array.sheet, array.outline
    return {
        "id": array.id,
        "name": array.name,
        "vendor": array.vendor,
        "kind": array.kind,
        "models": list(array.models),
        "keys": array_lookup_keys(array),
        "note": array.note,
        "num_contacts": array.num_contacts,
        "layout": {
            "rows": layout.rows,
            "cols": layout.cols,
            "pitch": layout.pitch,
            "row_pitch": layout.row_pitch,
            "order": layout.order,
            "next_row": layout.next_row,
        },
        "contacts": [_vec(c) for c in array.coords_mm],
        "back": list(layout.back),
        "contact": {
            "exposed_diameter": contact.exposed_diameter,
            "diameter": contact.disc_diameter,
            "exposed_area": contact.exposed_area_mm2,
            "exposed_area_stated": contact.exposed_area is not None,
            "thickness": contact.thickness,
            "cover": contact.cover,
            "material": contact.material,
        },
        "sheet": {
            "thickness": sheet.thickness,
            "material": sheet.material,
            "outline": {
                "bounds": list(outline.bounds),
                "corner_radii": list(outline.corner_radii),
                "polygon": None if outline.polygon is None else [list(p) for p in outline.polygon],
            },
        },
        "tails": [
            {
                "edge": t.edge,
                "at": None if t.at is None else list(t.at),
                "contacts": None if t.contacts is None else list(t.contacts),
                "diameter": t.diameter,
                "length": t.length,
            }
            for t in array.tails
        ],
        "drawn": dict(array.drawn),
        "bounds": {k: list(v) for k, v in array.bounds.items()},
        "mesh": {
            "file": mesh_file,
            "sha256": sha256(mesh),
            "bytes": len(mesh),
            "parts": {k: sum(p.kind == k for p in parts) for k in ("contact", "sheet")},
        },
    }


def _array_step(array: CorticalArray) -> bytes:
    from neurodevices.grids import cad

    return cad.step_bytes(array)


def build_arrays(run: Run) -> dict[str, Any]:
    """``grids/arrays.json``, ``grids/meshes/``, ``grids/placement_cases.json`` and each
    format's array files; returns the family's manifest entry."""
    root = ROOTS["grids"]
    entries = []
    arrays = all_arrays()
    export_mesh = functools.partial(array_mesh, resolution=run.export_resolution)
    for array in arrays:
        parts = meshed(functools.partial(array_mesh, resolution=run.resolution), array)
        mesh_file = f"meshes/{array.id}.ndam"
        mesh = arraymesh_bytes(array.id, parts, resolution=run.resolution)
        run.files[root + mesh_file] = mesh
        entries.append(_array_entry(array, mesh_file, mesh, parts))
        run.each("grids", BuildItem(array, export_mesh, _array_step))
    run.whole("grids", arrays)
    digest = data_digest("grids")
    index = f"{root}arrays.json"
    run.files[index] = finish(
        {
            "format": "neurodevices.arrays",
            "format_version": ARRAYS_FORMAT_VERSION,
            "schema_version": GRID_SCHEMA_VERSION,
            "neurodevices_version": __version__,
            "data_digest": digest,
            "geometry_version": GEOMETRY_VERSIONS["grids"],
            "content_hash": UNSET_HASH,
            "units": "mm",
            "frame": "each array's own: contact faces in z = 0 facing -z (the brain), the sheet "
            "towards +z, contact 1 at the origin, +x along contact 1's row",
            "lookup": {**_LOOKUP, "vendor_renames": [list(pair) for pair in vendor_renames()]},
            "mesh": {
                "format": "neurodevices.arraymesh",
                "version": ARRAYMESH_VERSION,
                "resolution": run.resolution,
            },
            "arrays": entries,
        }
    )
    run.files[f"{root}placement_cases.json"] = ARRAY_PLACEMENT_CASES.read_bytes()
    return _family(
        "grids",
        index,
        digest,
        GRID_SCHEMA_VERSION,
        len(arrays),
        content_hash=json.loads(run.files[index])["content_hash"],
    )


# --- TMS coils ---------------------------------------------------------------------------------


def _coil_entry(coil: Coil, files: Mapping[str, list[str]]) -> dict[str, Any]:
    g = coil.geometry
    geometry = None
    if g is not None:
        c = g.casing
        geometry = {
            "wings": [{"index": w.index, "offset": w.offset, "tilt": w.tilt} for w in g.wings],
            "inner_diameter": g.inner_diameter,
            "outer_diameter": g.outer_diameter,
            "height": g.height,
            "depth": g.depth,
            "casing": None
            if c is None
            else {
                "form": c.form,
                "thickness": c.thickness,
                "length": c.length,
                "width": c.width,
                "diameter": c.diameter,
            },
        }
    return {
        "id": coil.id,
        "name": coil.name,
        "vendor": coil.vendor,
        "models": list(coil.models),
        "catalogue_numbers": list(coil.catalogue_numbers),
        "keys": coil_lookup_keys(coil),
        "status": coil.status,
        "shape": coil.shape,
        "cooling": coil.cooling,
        "sham": coil.sham,
        "face": coil.face,
        "handle": coil.handle,
        "core": coil.core,
        "stimulators": list(coil.stimulators),
        "note": coil.note,
        "sources": {k: list(v) for k, v in coil.sources.items()},
        "source_classes": list(coil.source_classes),
        "values": [
            {
                "key": s.key,
                "value": s.value,
                "unit": s.unit,
                "class": s.source_class,
                "source": s.source,
                "where": s.where,
                "quote": s.quote,
                "variant": s.variant,
                "note": s.note,
                "drawing": coil.used(s),
            }
            for s in coil.statements
        ],
        "field_models": [
            {name: getattr(f, name) for name, _ in FIELD_MODEL_COLUMNS[1:]}
            for f in coil.field_models
        ],
        "drawing": {
            "source": coil.drawing_source,
            "reason": coil.drawing_reason,
            "drawn": {
                key: {"value": coil.drawn_values[key], "convention": coil.drawn[key]}
                for key in sorted(coil.drawn)
            },
            "geometry": geometry,
            "files": dict(files),
        },
    }


def _coil_mesh(coil: Coil) -> Sequence[Any]:
    """The meshes of the coil's drawing (at its own resolution); none without a drawing."""
    return [] if coil.geometry is None else coil_mesh(coil)


def build_coils(run: Run) -> dict[str, Any]:
    """``coils/coils.json`` and each format's coil files (the mesh formats only for a coil with
    a drawing); returns the family's manifest entry."""
    coils = all_coils()
    entries = [_coil_entry(c, run.each("coils", BuildItem(c, _coil_mesh))) for c in coils]
    run.whole("coils", coils)
    digest = data_digest("coils")
    index = f"{ROOTS['coils']}coils.json"
    run.files[index] = finish(
        {
            "format": "neurodevices.coils",
            "format_version": COILS_FORMAT_VERSION,
            "schema_version": COIL_SCHEMA_VERSION,
            "neurodevices_version": __version__,
            "data_digest": digest,
            "geometry_version": GEOMETRY_VERSIONS["coils"],
            "content_hash": UNSET_HASH,
            "units": "mm",
            "frame": COIL_FRAME,
            "drawing": "a schematic, not a field model: the casing's stated outline and each "
            "wing's winding as a ring, where a manufacturer document states them "
            "(devices/coils/SCHEMA.md, 'Drawing')",
            "mesh_resolution": COIL_RESOLUTION,
            "source_classes": list(SOURCE_CLASSES),
            "performance": "every performance value is as its source states it, with its own "
            "reference point and stimulator; values are not comparable across vendors",
            "lookup": {**_LOOKUP, "vendor_renames": [list(pair) for pair in vendor_renames()]},
            "documents": document_entries(documents()),
            "coils": entries,
        }
    )
    return _family(
        "coils",
        index,
        digest,
        COIL_SCHEMA_VERSION,
        len(coils),
        content_hash=json.loads(run.files[index])["content_hash"],
        no_geometry=[{"id": c.id, "reason": c.drawing_reason} for c in coils if c.geometry is None],
    )


#: Each family's part of the build, by :data:`neurodevices.FAMILIES` name.
BUILDERS = {"leads": build_leads, "grids": build_arrays, "coils": build_coils}
