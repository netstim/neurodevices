"""What the site shows, gathered from the package, a build folder and a render folder.

The package (the device files and consumer tables) gives every value; the build folder gives the
files to download, the render folder the pictures. A build holds one or more device families
(:data:`FAMILIES`: the leads at its top, the cortical arrays under ``grids/``, the TMS coils
under ``coils/``), as its ``manifest.json`` lists them. The build is checked against the
manifest (:func:`verify_build`): every listed file has its size and sha256, no file under a
family's ``meshes/``, ``export/`` or ``tables/`` is unlisted, and each family's index names the
manifest's digest of that family. A format the manifest says was not written, or a device it
lists as missing, is shown with the manifest's note. Each family must come from the same data
as the installed package (equal data digests), and so must its pictures (``render.json``).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import neurodevices
from neurodevices.coils import Coil, Document, all_coils, documents, get_coil
from neurodevices.coils import lookup_keys as coil_lookup_keys
from neurodevices.coils.frame import FRAME_ORIGIN as COIL_FRAME_ORIGIN
from neurodevices.coils.tables import coil_rows, value_rows
from neurodevices.grids import CorticalArray, all_arrays, get_array
from neurodevices.grids import lookup_keys as array_lookup_keys
from neurodevices.grids.tables import array_rows
from neurodevices.grids.tables import contact_rows as array_contact_rows
from neurodevices.leads import Lead, get_lead, lookup_keys
from neurodevices.leads import leads as all_leads
from neurodevices.leads.consumers import (
    LeadDBS3Correction,
    leaddbs3,
    leaddbs4,
    ossdbs_names,
    ossdbs_overrides,
)
from neurodevices.leads.tables import contact_rows, lead_rows

from .evidence import (
    Evidence,
    about_coils,
    array_evidence,
    coil_evidence,
    evidence,
    open_questions_by_array,
    open_questions_by_coil,
    open_questions_by_lead,
)
from .md import sections

__all__ = [
    "ARRAYS",
    "COILS",
    "FAMILIES",
    "FORMAT_INFO",
    "LEADS",
    "ArrayEntry",
    "BuildMismatch",
    "Catalogue",
    "CoilEntry",
    "Download",
    "Entry",
    "Family",
    "PAGE_FOLDERS",
    "REPOSITORY",
    "family_formats",
    "LeadEntry",
    "RenderFile",
    "load_catalogue",
    "read_manifest",
    "release_path",
    "scan_renders",
    "verify_build",
]

#: The repository the pages link to by default (``build_site.py --repo-url``).
REPOSITORY = "https://github.com/netstim/neurodevices"

#: What each build folder holds, by its folder name: label, what it is, what opens it. A folder
#: not listed here is still offered, under its own name.
FORMAT_INFO: dict[str, tuple[str, str, str]] = {
    "step": (
        "STEP",
        "Exact solids (ISO 10303-21, AP214), one named body per contact, marker piece and the "
        "insulation; for CAD and FEM meshing.",
        "FreeCAD, Gmsh, SolidWorks, Fusion, COMSOL, any CAD program",
    ),
    "msh": (
        "Gmsh MSH",
        "A volume mesh made from the STEP solids, for finite-element models.",
        "Gmsh, meshio, FEniCS/DOLFINx, NGSolve",
    ),
    "glb": (
        "glTF binary (GLB)",
        "Triangle mesh, one node per part with its material; the format of the 3D view.",
        "Blender, any web viewer, three.js, Windows 3D Viewer",
    ),
    "ply": (
        "PLY",
        "Binary triangle mesh, each face tagged with its part.",
        "MeshLab, Blender, CloudCompare, Open3D, trimesh",
    ),
    "stl": (
        "STL",
        "Binary triangle mesh, no part information.",
        "Any CAD or 3D-printing program, MeshLab, Blender",
    ),
    "obj": (
        "OBJ + MTL",
        "Text triangle mesh, a group per part, materials in the .mtl file.",
        "Blender, MeshLab, most 3D programs",
    ),
    "vtp": (
        "VTK PolyData (VTP)",
        "Triangle mesh with cell arrays for part, kind, index and outer surface.",
        "ParaView, 3D Slicer, PyVista, VTK",
    ),
    "gifti": (
        "GIFTI",
        "Surface (.surf.gii) and part labels (.label.gii), the neuroimaging surface format.",
        "Connectome Workbench, FreeSurfer, nilearn, nibabel",
    ),
    "svg": (
        "SVG drawing",
        "Dimension drawing to scale, with numbered contacts and a table.",
        "Any web browser, Inkscape, Illustrator",
    ),
    "meshes": (
        "NeuroDevices mesh (NDLM)",
        "The compact binary mesh BrainDeer and Lead-DBS read, parts labelled.",
        "NeuroDevices, BrainDeer, Lead-DBS 4.0",
    ),
}
FORMAT_ORDER = list(FORMAT_INFO)

#: Where a cortical array's file of a format differs from a lead's (``docs/formats.md``,
#: "Cortical arrays"): label, what it is, what opens it.
ARRAY_FORMAT_INFO: dict[str, tuple[str, str, str]] = {
    "step": (
        "STEP",
        "Exact solids (ISO 10303-21, AP214), one named body per contact and the sheet; for CAD "
        "and FEM meshing.",
        FORMAT_INFO["step"][2],
    ),
    "svg": (
        "SVG drawing",
        "Dimension drawing to scale: the contact side, a section through contact 1, a table; "
        "values drawn, not stated, marked.",
        FORMAT_INFO["svg"][2],
    ),
    "meshes": (
        "NeuroDevices mesh (NDAM)",
        "The compact binary array mesh, contacts and sheet labelled.",
        "NeuroDevices, BrainDeer",
    ),
}

#: Where a TMS coil's file of a format differs from a lead's (``docs/formats.md``, "TMS coils"):
#: the mesh formats hold the schematic drawing, and only for a coil that has one.
COIL_FORMAT_INFO: dict[str, tuple[str, str, str]] = {
    "ply": (
        "PLY",
        "The schematic as a binary triangle mesh (casing and winding rings), each face tagged "
        "with its part.",
        FORMAT_INFO["ply"][2],
    ),
    "stl": ("STL", "The schematic as a binary triangle mesh, no part information.",
            FORMAT_INFO["stl"][2]),
    "glb": (
        "glTF binary (GLB)",
        "The schematic, one node per part (winding rings, casing); the format of the 3D view.",
        FORMAT_INFO["glb"][2],
    ),
    "obj": ("OBJ + MTL", "The schematic as a text triangle mesh, a group per part.",
            FORMAT_INFO["obj"][2]),
    "vtp": (
        "VTK PolyData (VTP)",
        "The schematic with cell arrays for part, kind, index and outer surface.",
        FORMAT_INFO["vtp"][2],
    ),
    "gifti": ("GIFTI", "The schematic as a surface and part labels.", FORMAT_INFO["gifti"][2]),
    "svg": (
        "SVG data sheet",
        "Every statement with its class and source, the field-model pointers and the frame; for "
        "a drawn coil the top view and a section to scale, values drawn, not stated, marked.",
        FORMAT_INFO["svg"][2],
    ),
}  # fmt: skip

#: Format folders a page needs to show itself: the GLB of the 3D view and the SVG drawing. They
#: are part of the site in every ``--downloads`` mode; the other formats are downloads only.
PAGE_FOLDERS = frozenset({"glb", "svg"})

#: Files of the whole lead collection, offered on the Formats page, if the build has them.
COLLECTION_FILES = (
    ("leads.json", "Every lead: names, lookup keys, contacts, anchors, marker, mesh file."),
    ("tables/leads.csv", "One row per lead (CSV)."),
    ("tables/contacts.csv", "One row per contact (CSV)."),
    ("tables/leads.json", "One row per lead (JSON)."),
    ("tables/contacts.json", "One row per contact (JSON)."),
    ("schema/lead.schema.json", "JSON Schema of a lead file."),
    ("schema/leads.schema.json", "JSON Schema of leads.json."),
    ("placement_cases.json", "The placement fixture every port of the placement must pass."),
    ("manifest.json", "Size and sha256 of every file of the build, both families."),
)

#: The same for the cortical arrays.
ARRAY_COLLECTION_FILES = (
    ("grids/arrays.json", "Every array: names, lookup keys, layout, contacts, outline, mesh file."),
    ("grids/placement_cases.json", "Placement test cases, for checking a port of the array fit."),
    ("grids/tables/arrays.csv", "One row per array (CSV)."),
    ("grids/tables/array_contacts.csv", "One row per contact (CSV)."),
    ("grids/tables/arrays.json", "One row per array (JSON)."),
    ("grids/tables/array_contacts.json", "One row per contact (JSON)."),
    ("grids/schema/grid.schema.json", "JSON Schema of an array file."),
    ("grids/schema/arrays.schema.json", "JSON Schema of arrays.json."),
)

#: The same for the TMS coils.
COIL_COLLECTION_FILES = (
    ("coils/coils.json", "Every coil: names, statements, documents, field-model pointers, frame, "
     "drawing."),
    ("coils/tables/coils.csv", "One row per coil (CSV)."),
    ("coils/tables/coil_values.csv", "One row per statement: value, unit, source class, document, "
     "page, quote (CSV)."),
    ("coils/tables/coil_field_models.csv", "One row per pointer to a published field model (CSV)."),
    ("coils/tables/coils.json", "One row per coil (JSON)."),
    ("coils/tables/coil_values.json", "One row per statement (JSON)."),
    ("coils/tables/coil_field_models.json", "One row per field-model pointer (JSON)."),
    ("coils/schema/coil.schema.json", "JSON Schema of a coil file."),
    ("coils/schema/coils.schema.json", "JSON Schema of coils.json."),
)  # fmt: skip


@dataclass(frozen=True, eq=False)
class Family:
    """A device family as the build, the renders and the site lay it out."""

    name: str  # the build's and the manifest's name: "leads", "grids", "coils"
    root: str  # its folder in the build: "", "grids/" or "coils/"
    index: str  # its index file in the build
    items: str  # the index's list of devices
    pages: str  # the site's folder of its device pages
    label: str  # "Leads", "Cortical arrays", "TMS coils"
    one: str  # "lead", "array", "coil"
    many: str  # "leads", "arrays", "coils"
    collection: tuple[tuple[str, str], ...]
    format_info: dict[str, tuple[str, str, str]]

    def page(self, device_id: str) -> str:
        """A device page's path in the site."""
        return f"{self.pages}/{device_id}.html"

    @property
    def img(self) -> str:
        """The site folder of its pictures, ``img/`` for leads (as before arrays existed)."""
        return "img" if self.name == "leads" else f"img/{self.pages}"

    def info(self, folder: str) -> tuple[str, str, str]:
        return self.format_info.get(folder) or FORMAT_INFO.get(folder, (folder.upper(), "", ""))


LEADS = Family("leads", "", "leads.json", "leads", "leads", "Leads", "lead", "leads",
               COLLECTION_FILES, {})  # fmt: skip
ARRAYS = Family("grids", "grids/", "grids/arrays.json", "arrays", "arrays", "Cortical arrays",
                "array", "arrays", ARRAY_COLLECTION_FILES, ARRAY_FORMAT_INFO)  # fmt: skip
COILS = Family("coils", "coils/", "coils/coils.json", "coils", "coils", "TMS coils", "coil",
               "coils", COIL_COLLECTION_FILES, COIL_FORMAT_INFO)  # fmt: skip

#: Every family the site knows, in ``neurodevices.FAMILIES`` order.
FAMILIES = {f.name: f for f in (LEADS, ARRAYS, COILS)}


def family_formats(family: Family) -> frozenset[str]:
    """The formats the build writes for ``family`` (names and folder names, as ``--require``
    takes them), from the installed package's exporter table: no STEP or Gmsh mesh for coils.
    A coil without a schematic drawing has no mesh file by design; the manifest does not count
    it as missing."""
    from neurodevices.build import EXPORTERS  # numpy: only where a build is read

    return frozenset(
        name
        for e in EXPORTERS
        if family.name in e.writers
        for name in (e.name, e.folder.rsplit("/", 1)[-1])
    )


_VIEWS = ("hero", "detail", "turntable", "thumb", "conformed")
_PICTURE_SUFFIXES = {".png", ".webp", ".jpg", ".jpeg", ".mp4"}
_SCALE_RE = re.compile(r"\d+x")


@dataclass(frozen=True)
class RenderFile:
    path: Path
    look: str  # "" for the render folder's plain look
    view: str  # hero, detail, turntable, thumb or (arrays) conformed
    alpha: bool
    scale: int  # 1, or 2 for a "2x"/"@2x" file

    @property
    def kind(self) -> str:
        return self.path.suffix.lower().lstrip(".")


@dataclass(frozen=True)
class Download:
    folder: str  # format folder name: "glb", "meshes", ...
    label: str
    files: tuple[tuple[str, int], ...]  # (path relative to the build folder, bytes)

    @property
    def on_page(self) -> bool:
        """Whether a page needs the files to show itself (:data:`PAGE_FOLDERS`)."""
        return self.folder in PAGE_FOLDERS


def release_path(rel: str) -> str:
    """Where a build file lies under ``--download-base`` and in the release archives: its build
    path without the ``export/`` folder (``step/x.step``, ``meshes/x.ndlm``, ``leads.json``,
    ``grids/step/x.step``, ``coils/svg/x.svg``)."""
    for family in FAMILIES.values():
        if family.root and rel.startswith(family.root):
            return family.root + rel[len(family.root) :].removeprefix("export/")
    return rel.removeprefix("export/")


@dataclass(kw_only=True)
class Entry:
    """What every device page shows, whatever its family."""

    family: Family
    evidence: Evidence
    downloads: list[Download]
    #: Format folder -> why the build has no file of it for this device (the manifest's reason).
    missing: dict[str, str] = field(default_factory=dict)
    #: Why pictures of the device are not shown, or are shown though made from other data.
    render_note: str | None = None
    renders: list[RenderFile] = field(default_factory=list)

    @property
    def id(self) -> str:
        raise NotImplementedError

    @property
    def name(self) -> str:
        raise NotImplementedError

    @property
    def vendor(self) -> str:
        raise NotImplementedError

    @property
    def page(self) -> str:
        return self.family.page(self.id)


@dataclass(kw_only=True)
class LeadEntry(Entry):
    lead: Lead
    row: dict[str, Any]
    contacts: list[dict[str, Any]]
    keys: list[str]
    ossdbs_name: str | None
    ossdbs_overrides: dict[str, tuple[str, str]]  # parameter -> (reason, source)
    leaddbs3: dict[str, Any]  # in_3_2_1, matfname, name_3_2_1, correction (dict or None)
    diode_solver: str | None
    changes: list[dict[str, Any]]  # data-changes.md rows about the lead, values parsed
    family: Family = LEADS

    @property
    def id(self) -> str:
        return self.lead.id

    @property
    def name(self) -> str:
        return self.lead.name

    @property
    def vendor(self) -> str:
        return self.lead.vendor


@dataclass(kw_only=True)
class ArrayEntry(Entry):
    array: CorticalArray
    row: dict[str, Any]  # its row of arrays.csv, as neurodevices.grids.tables gives it
    contacts: list[dict[str, Any]]  # its rows of array_contacts.csv
    keys: list[str]
    #: The text ``render.json`` gives the conformed picture, shown as its caption.
    illustration: str | None = None
    family: Family = ARRAYS

    @property
    def id(self) -> str:
        return self.array.id

    @property
    def name(self) -> str:
        return self.array.name

    @property
    def vendor(self) -> str:
        return self.array.vendor


@dataclass(kw_only=True)
class CoilEntry(Entry):
    coil: Coil
    row: dict[str, Any]  # its row of coils.csv, as neurodevices.coils.tables gives it
    values: list[dict[str, Any]]  # its rows of coil_values.csv, in file order
    keys: list[str]
    #: The documents its statements and descriptive fields cite, by id, in the order cited.
    documents: dict[str, Document]
    #: The text ``render.json`` gives the coil's pictures ("schematic"), shown under each; a
    #: coil's pictures are shown only with it.
    schematic: str | None = None
    family: Family = COILS

    @property
    def id(self) -> str:
        return self.coil.id

    @property
    def name(self) -> str:
        return self.coil.name

    @property
    def vendor(self) -> str:
        return self.coil.vendor


@dataclass
class Catalogue:
    #: The leads (empty when the build has none).
    entries: list[LeadEntry]
    build: Path
    renders: Path | None
    build_info: dict[str, Any]  # neurodevices_version, data_digest, content_hash (the leads')
    collection: list[tuple[str, str, int]]  # (path, what, bytes), every family's
    open_question_sections: dict[str, str]
    formats_md: str
    #: The cortical arrays (empty when the build has none).
    arrays: list[ArrayEntry] = field(default_factory=list)
    #: The TMS coils (empty when the build has none).
    coils: list[CoilEntry] = field(default_factory=list)
    #: The families the build holds, in :data:`FAMILIES` order.
    families: list[Family] = field(default_factory=lambda: [LEADS])
    #: Family name -> its data digest and its index's content hash.
    family_info: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: The array drawing conventions of ``DECISIONS.md``: number ("D6") -> (title, text).
    decisions: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: The coil conventions of ``DECISIONS.md`` (D16 ...), the same way.
    coil_decisions: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: The ``coils/coils.json`` sentences the coil pages quote: ``drawing`` (what the schematic
    #: is) and ``performance`` (why performance values do not compare).
    coil_texts: dict[str, str] = field(default_factory=dict)
    #: The build's manifest.json (empty when the build has none).
    manifest: dict[str, Any] = field(default_factory=dict)
    #: How the site offers the downloads: "copy", "link" or "none" (``build_site.py``).
    downloads: str = "copy"
    #: The address the downloads lie under in ``link`` mode (no trailing slash).
    download_base: str | None = None
    #: The repository's address (``--repo-url``, no trailing slash): the pages link to its issue
    #: forms and its citation file.
    repo_url: str = REPOSITORY
    #: The collection's DOI (``--doi``, e.g. ``10.5281/zenodo.123``); None: not assigned.
    doi: str | None = None
    #: ``--allow-other-data``: the digests that differ from the installed package's, as
    #: (what, digest) pairs, shown in a banner on every page.
    other_data: list[tuple[str, str]] = field(default_factory=list)

    def devices(self) -> list[Entry]:
        """Every device page's entry, leads first."""
        return [*self.entries, *self.arrays, *self.coils]

    def of(self, family: Family) -> list[Entry]:
        found: dict[str, list[Any]] = {"leads": self.entries, "grids": self.arrays,
                                       "coils": self.coils}  # fmt: skip
        return list(found[family.name])


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


#: The repository's Markdown files the catalogue reads, relative to its root.
OPEN_QUESTIONS_MD = Path("docs", "OPEN-QUESTIONS.md")
DECISIONS_MD = Path("docs", "DECISIONS.md")
DATA_CHANGES_MD = Path("docs", "data-changes.md")
FORMATS_MD = Path("docs", "formats.md")


_CHANGE_HEADER = ["date", "lead", "field", "old", "new", "reason"]
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _change_value(cell: str) -> Any:
    """An Old or New cell of data-changes.md: ``unset`` (None) or one code span holding a Python
    literal; anything else is an error."""
    if cell == "unset":
        return None
    m = re.fullmatch(r"`(.*)`", cell)
    if m is None:
        raise ValueError(f"not `literal` or unset: {cell[:60]!r}")
    return ast.literal_eval(m.group(1))


def _change_rows(text: str, ids: set[str] | None = None) -> list[dict[str, Any]]:
    """The rows of data-changes.md's tables, each with its section's title and its old and new
    values parsed. A row that does not parse (wrong columns, a bad date, an unknown lead id,
    a value that is not a literal) is an error naming its line."""
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    title = ""
    header: list[str] | None = None
    for n, line in enumerate(text.splitlines(), start=1):
        if line.startswith("## "):
            title, header = line[3:].strip(), None
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
            if header is None:
                header = [c.lower() for c in cells]
                if header != _CHANGE_HEADER:
                    errors.append(f"line {n}: header {header}, expected {_CHANGE_HEADER}")
            elif not set(line.replace("|", "").strip()) <= {"-", " ", ":"}:
                if len(cells) != len(header):
                    errors.append(f"line {n}: {len(cells)} cells, the header has {len(header)}")
                    continue
                row: dict[str, Any] = {"table": title, **dict(zip(header, cells, strict=True))}
                try:
                    if not _DATE_RE.fullmatch(row["date"]):
                        raise ValueError(f"date {row['date']!r}")
                    if ids is not None and row["lead"] not in ids:
                        raise ValueError(f"unknown lead {row['lead']!r}")
                    row["field"] = row["field"].strip("`")
                    row["old"] = _change_value(row["old"])
                    row["new"] = _change_value(row["new"])
                except (ValueError, SyntaxError, KeyError) as exc:
                    errors.append(f"line {n}: {exc}")
                    continue
                rows.append(row)
        else:
            header = None if not line.strip() else header
    if errors:
        raise ValueError("data-changes.md rows that do not parse:\n  " + "\n  ".join(errors))
    return rows


def scan_renders(
    root: Path, ids: set[str], skip: Sequence[str] = ()
) -> dict[str, list[RenderFile]]:
    """Every picture under ``root``, by device id. A file belongs to a device when a folder on
    its path is the device's id, or its name starts with ``<id>_``, ``<id>-`` or ``<id>.``. The
    other words of its folders and name say the view (hero, detail, turntable, thumb,
    conformed), ``alpha``, a scale (``2x``) and, whatever is left, the look (``dark``). Folders
    of ``root`` named in ``skip`` (another family's pictures) are left out."""
    found: dict[str, list[RenderFile]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _PICTURE_SUFFIXES:
            continue
        rel = path.relative_to(root)
        if len(rel.parts) > 1 and rel.parts[0] in skip:
            continue
        folders = list(rel.parts[:-1])
        if any(part.endswith("_frames") or part == "frames" for part in folders):
            continue
        lead_id = next((p for p in folders if p in ids), None)
        stem = path.stem
        if lead_id is None:
            lead_id = max(
                (i for i in ids if stem == i or re.match(re.escape(i) + r"[_.\-@]", stem)),
                key=len,
                default=None,
            )
            if lead_id is None:
                continue
            stem = stem[len(lead_id) :]
        else:
            folders.remove(lead_id)
        words = [w for w in re.split(r"[_.\-@]+", stem) if w]
        words += [w for f in folders for w in re.split(r"[_.\-@]+", f) if w]
        view = next((w for w in words if w in _VIEWS), None)
        if view is None:
            continue
        alpha = "alpha" in words
        scale = next((int(w[:-1]) for w in words if _SCALE_RE.fullmatch(w)), 1)
        look = "-".join(
            w for w in words if w not in _VIEWS and w != "alpha" and not _SCALE_RE.fullmatch(w)
        )
        found.setdefault(lead_id, []).append(RenderFile(path, look, view, alpha, scale))
    return found


class BuildMismatch(ValueError):
    """The build folder does not match its ``manifest.json``."""


#: Folders of each family's root whose every file must be listed in the manifest.
CHECKED_FOLDERS = ("meshes", "export", "tables")


def _format_folder(fmt: dict[str, Any]) -> str:
    return str(fmt.get("folder") or fmt.get("name", "")).rsplit("/", 1)[-1]


def read_manifest(build: Path) -> dict[str, Any]:
    """``build``'s ``manifest.json``; :class:`BuildMismatch` unless it is a build manifest of
    the format this checkout writes."""
    from neurodevices.build import MANIFEST_FORMAT_VERSION  # numpy: only where a build is read

    path = build / "manifest.json"
    if not path.is_file():
        raise BuildMismatch(f"{build}: no manifest.json; not a complete neurodevices build")
    manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("format") != "neurodevices.build":
        raise BuildMismatch(f"{path}: not a neurodevices build manifest")
    if manifest.get("format_version") != MANIFEST_FORMAT_VERSION:
        raise BuildMismatch(
            f"{path}: manifest format version {manifest.get('format_version')}, not "
            f"{MANIFEST_FORMAT_VERSION}: rebuild it with this checkout"
        )
    return manifest


def build_families(manifest: dict[str, Any]) -> list[Family]:
    """The families a manifest lists, in :data:`FAMILIES` order."""
    names = {str(f.get("name")) for f in manifest["families"]}
    if unknown := sorted(names - set(FAMILIES)):
        raise BuildMismatch(
            f"manifest.json lists device families the site does not know: {unknown}"
        )
    return [f for name, f in FAMILIES.items() if name in names]


def _family_entry(manifest: dict[str, Any], family: Family) -> dict[str, Any]:
    """The manifest's ``families`` entry of ``family`` (empty when it has none)."""
    return dict(next((f for f in manifest["families"] if f.get("name") == family.name), {}))


def missing_devices(fmt: dict[str, Any], family: Family) -> dict[str, str]:
    """Device id -> reason, the devices of ``family`` a manifest format has no file for (entries
    ``{id, reason}``; an array's id may be written ``grids/<id>``)."""
    items = fmt["families"].get(family.name, {}).get("missing", [])
    return {str(i["id"]).removeprefix(family.root): str(i["reason"]) for i in items}


def written_for(fmt: dict[str, Any], family: Family) -> bool:
    """Whether a manifest format entry was written for ``family`` (some files, maybe not every
    device's)."""
    return fmt.get("status") in ("written", "partial") and family.name in fmt["families"]


def format_written(fmt: dict[str, Any], families: Sequence[Family] = (LEADS,)) -> bool:
    """Whether a manifest format entry has a file for every device of ``families``."""
    return all(written_for(fmt, f) and not missing_devices(fmt, f) for f in families)


def verify_build(build: Path, manifest: dict[str, Any], require: Sequence[str] = ()) -> None:
    """Check ``build`` against its manifest; raise :class:`BuildMismatch` naming every
    difference. Per family: every file under its ``meshes/``, ``export/`` and ``tables/`` is
    listed, and its index names the manifest's data digest, content hash and version.

    ``require`` names formats (manifest name or folder) that must be written for every device
    of each family of the build that has the format (:func:`family_formats`: the coils have no
    STEP; a coil without a schematic drawing has no mesh file and is not missing one). A name
    no family of the build has is an error. ``<family>:<format>`` (``coils:svg``, the family by
    its manifest name) requires the format of that family alone, and is an error when the
    family has no such format."""
    errors: list[str] = []
    listed: dict[str, dict[str, Any]] = {}
    for f in manifest.get("files", []):
        rel = str(f["path"])
        listed[rel] = f
        path = build / rel
        if not path.is_file():
            errors.append(f"{rel}: listed, missing")
            continue
        data = path.read_bytes()
        if len(data) != int(f["bytes"]):
            errors.append(f"{rel}: {len(data)} bytes, the manifest says {f['bytes']}")
        elif hashlib.sha256(data).hexdigest() != f["sha256"]:
            errors.append(f"{rel}: sha256 differs from the manifest")
    families = build_families(manifest)
    for family in families:
        for folder in CHECKED_FOLDERS:
            if (build / family.root / folder).is_dir():
                for path in sorted((build / family.root / folder).rglob("*")):
                    rel = path.relative_to(build).as_posix()
                    if path.is_file() and rel not in listed:
                        errors.append(f"{rel}: not listed in the manifest")
        index_path = build / family.index
        if not index_path.is_file():
            errors.append(f"{family.index}: the {family.many}' index is missing")
            continue
        index = json.loads(index_path.read_text(encoding="utf-8"))
        entry = _family_entry(manifest, family)
        entry["neurodevices_version"] = manifest.get("neurodevices_version")
        for key in ("data_digest", "content_hash", "neurodevices_version"):
            if entry.get(key) is not None and index.get(key) != entry[key]:
                errors.append(
                    f"{family.index} {key} {index.get(key)} differs from the manifest's "
                    f"{entry[key]}"
                )
    formats = manifest.get("formats", [])
    for required in require:
        family_name, _, name = required.rpartition(":")
        if family_name:
            chosen = [f for f in families if f.name == family_name]
            if not chosen:
                errors.append(f"required format {required}: the build has no family {family_name}")
                continue
            if name not in family_formats(chosen[0]):
                errors.append(f"required format {required}: {chosen[0].many} have no {name} files")
                continue
        else:
            chosen = [f for f in families if name in family_formats(f)]
            if not chosen:
                errors.append(f"required format {name}: no family of the build has it")
                continue
        fmt = next((f for f in formats if name in (f.get("name"), _format_folder(f))), None)
        if fmt is None:
            errors.append(f"required format {required}: not in the manifest")
        elif not format_written(fmt, chosen):
            missing = [
                family.root + device
                for family in chosen
                if written_for(fmt, family)
                for device in sorted(missing_devices(fmt, family))
            ]
            missing += [
                f"every {family.one}"
                for family in chosen
                if fmt.get("status") in ("written", "partial") and not written_for(fmt, family)
            ]
            errors.append(
                f"required format {required}: {fmt.get('status')}"
                + (f" ({fmt['note']})" if fmt.get("note") else "")
                + (f", no file for {', '.join(missing)}" if missing else "")
            )
    if errors:
        shown = errors[:20] + ([f"... and {len(errors) - 20} more"] if len(errors) > 20 else [])
        raise BuildMismatch(f"{build} does not match its manifest.json:\n  " + "\n  ".join(shown))


def render_report(renders: Path, device_id: str) -> dict[str, Any] | None:
    """A device's ``render.json`` (``RENDERS/<id>/render.json``), or None."""
    path = renders / device_id / "render.json"
    if not path.is_file():
        return None
    report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return report


def illustration(report: dict[str, Any] | None) -> str | None:
    """The caption ``render.json`` gives the conformed picture: its view entry's
    ``illustration``, else the report's own; None when neither is a non-empty text."""
    if report is None:
        return None
    texts = [v.get("illustration") for v in report.get("views", []) if v.get("view") == "conformed"]
    texts.append(report.get("illustration"))
    return next((t.strip() for t in texts if isinstance(t, str) and t.strip()), None)


def check_renders(
    renders: Path,
    lead_id: str,
    files: list[RenderFile],
    digest: str,
    allow_other_data: bool,
    family: Family = LEADS,
) -> tuple[list[RenderFile], str | None, set[str]]:
    """The pictures of a device that were rendered from the data of ``digest`` (its family's
    data digest), a note when some are left out (or kept by ``allow_other_data``), and the other
    digests met.

    The device's ``render.json`` (``RENDERS/<id>/render.json``, ``renders`` being the family's
    render folder) must exist, name ``digest`` and, when it names a family, ``family``; where
    its view entries carry their own ``data_digest``, that decides for the pictures of the
    entry's look and view (a thumbnail follows its look's hero)."""
    if not files:
        return [], None, set()
    report = render_report(renders, lead_id)
    one = family.one
    if report is None:
        return [], f"No render.json for this {one}: its pictures are not shown.", set()
    if report.get("family", family.name) != family.name:
        return [], f"render.json is of the family {report.get('family')!r}: not shown.", set()
    top = str(report.get("data_digest"))
    per_view: dict[tuple[str, str], str] = {}
    for v in report.get("views", []):
        if v.get("data_digest"):
            per_view[(str(v.get("look", "")), str(v.get("view")))] = str(v["data_digest"])

    def of(f: RenderFile) -> str:
        view = "hero" if f.view == "thumb" else f.view
        return per_view.get((f.look, view), top)

    other = {d for d in (of(f) for f in files) if d != digest}
    if not other:
        return files, None, set()
    names = ", ".join(sorted(str(d)[:12] for d in other))
    data = f"other {one} data"
    if allow_other_data:
        return files, f"Pictures rendered from {data} (data digest {names}).", other
    kept = [f for f in files if of(f) == digest]
    return kept, f"Pictures rendered from {data} (data digest {names}) are not shown.", other


def _manifest_sizes(manifest: dict[str, Any]) -> dict[str, int]:
    return {f["path"]: int(f["bytes"]) for f in manifest.get("files", [])}


def _downloads(
    build: Path, device_id: str, sizes: dict[str, int], family: Family = LEADS
) -> list[Download]:
    base = build / family.root
    folders: list[Path] = []
    if (base / "meshes").is_dir():
        folders.append(base / "meshes")
    export = base / "export"
    if export.is_dir():
        folders += sorted(p for p in export.iterdir() if p.is_dir())
    out: list[Download] = []
    for folder in folders:
        files = sorted(
            p for p in folder.iterdir() if p.is_file() and p.name.startswith(device_id + ".")
        )
        if not files:
            continue
        out.append(
            Download(
                folder.name,
                family.info(folder.name)[0],
                tuple(
                    (rel, sizes.get(rel, p.stat().st_size))
                    for p in files
                    for rel in [p.relative_to(build).as_posix()]
                ),
            )
        )
    rank = {name: i for i, name in enumerate(FORMAT_ORDER)}
    out.sort(key=lambda d: (rank.get(d.folder, len(rank)), d.folder))
    return out


_DECISION_RE = re.compile(r"\*\*(D\d+)\. (.+?)\*\* (.*)", re.DOTALL)
_DECISION_REF_RE = re.compile(r"DECISIONS\.md, (D\d+)")


def array_decisions(text: str, about: str = "cortical arrays") -> dict[str, tuple[str, str]]:
    """The numbered decisions of ``DECISIONS.md``'s section about cortical arrays (``**D6.
    Outline.** text``, one paragraph each), or of the section whose heading names ``about``:
    number -> (title, text)."""
    section = next((t for h, t in sections(text).items() if about in h.lower()), "")
    out: dict[str, tuple[str, str]] = {}
    for paragraph in section.split("\n\n"):
        m = _DECISION_RE.match(paragraph.strip())
        if m:
            out[m.group(1)] = (m.group(2).rstrip("."), " ".join(m.group(3).split()))
    return out


def schematic_caption(report: dict[str, Any] | None) -> str | None:
    """The caption ``render.json`` gives a coil's pictures (its ``schematic`` text); None when
    it gives none."""
    text = (report or {}).get("schematic")
    return text.strip() if isinstance(text, str) and text.strip() else None


def _render_pictures(
    renders: Path | None,
    family: Family,
    ids: list[str],
    digest: str,
    allow_other_data: bool,
    undrawn: Sequence[str] = (),
) -> tuple[dict[str, list[RenderFile]], dict[str, str], set[str], dict[str, str]]:
    """A family's pictures by device id, the notes of its devices, the other data digests met
    and the captions by id: (arrays) the conformed picture's, (coils) every picture's. A
    conformed picture without a caption is left out: it is an illustration, and the page must
    say so. So is every picture of a coil whose ``render.json`` gives no ``schematic`` caption,
    and every picture of a coil in ``undrawn`` (no schematic drawing: nothing to picture)."""
    if renders is None:
        return {}, {}, set(), {}
    root = renders / family.root if family.root else renders
    if not root.is_dir():
        return {}, {}, set(), {}
    skip = [f.root.rstrip("/") for f in FAMILIES.values() if f.root and f is not family]
    pictures = scan_renders(root, set(ids), skip if not family.root else ())
    notes: dict[str, str] = {}
    other: set[str] = set()
    captions: dict[str, str] = {}
    for device_id in list(pictures):
        kept, note, others = check_renders(
            root, device_id, pictures[device_id], digest, allow_other_data, family
        )
        if allow_other_data:
            other |= others  # shown in the banner; else those pictures are left out
        if any(f.view == "conformed" for f in kept):
            caption = illustration(render_report(root, device_id))
            if caption is None:
                kept = [f for f in kept if f.view != "conformed"]
                left = "The conformed picture is not shown: render.json gives it no caption."
                note = f"{note} {left}" if note else left
            else:
                captions[device_id] = caption
        if family is COILS and kept:
            caption = schematic_caption(render_report(root, device_id))
            if device_id in undrawn:
                kept, left = [], "Pictures of a coil without a schematic drawing are not shown."
                note = f"{note} {left}" if note else left
            elif caption is None:
                kept = []
                left = "The pictures are not shown: render.json gives them no schematic caption."
                note = f"{note} {left}" if note else left
            else:
                captions[device_id] = caption
        pictures[device_id] = kept
        if note:
            notes[device_id] = note
    return pictures, notes, other, captions


def load_catalogue(
    build: Path,
    renders: Path | None,
    repo: Path | None = None,
    allow_other_data: bool = False,
    require: Sequence[str] = (),
) -> Catalogue:
    """Read ``build`` (a ``python -m neurodevices.build`` folder, checked against its manifest
    by :func:`verify_build`) and ``renders``."""
    repo = repo or _repo_root()
    manifest = read_manifest(build)
    families = build_families(manifest)
    indexes: dict[str, dict[str, Any]] = {}
    for family in families:
        index_path = build / family.index
        if not index_path.is_file():
            raise FileNotFoundError(
                f"{index_path}: not a neurodevices build folder (no {family.index})"
            )
        index = json.loads(index_path.read_text(encoding="utf-8"))
        digest = neurodevices.data_digest(family.name)
        if index.get("data_digest") != digest and not allow_other_data:
            raise ValueError(
                f"{index_path} was built from other {family.one} data (data_digest "
                f"{index.get('data_digest')}) than the installed neurodevices ({digest}); "
                "rebuild it with this checkout, or pass --allow-other-data"
            )
        indexes[family.name] = index
    oq_md = (repo / OPEN_QUESTIONS_MD).read_text(encoding="utf-8")
    oq_sections = sections(oq_md)
    oq_by_lead = open_questions_by_lead(oq_sections)
    unknown = sorted(set(oq_by_lead) - {lead.id for lead in all_leads()})
    if unknown:
        raise ValueError(f"OPEN-QUESTIONS.md names leads that do not exist: {unknown}")
    oq_by_array = open_questions_by_array(oq_sections)
    unknown = sorted(set(oq_by_array) - {a.id for a in all_arrays()})
    if unknown:
        raise ValueError(f"OPEN-QUESTIONS.md names arrays that do not exist: {unknown}")
    oq_by_coil = open_questions_by_coil(oq_sections)
    unknown = sorted(set(oq_by_coil) - {c.id for c in all_coils()})
    if unknown:
        raise ValueError(f"OPEN-QUESTIONS.md names coils that do not exist: {unknown}")
    decisions_md = (repo / DECISIONS_MD).read_text(encoding="utf-8")
    decisions = array_decisions(decisions_md)
    coil_decisions = array_decisions(decisions_md, "tms coils")
    for what, texts, known in (
        ("array", [c for a in all_arrays() for c in a.drawn.values()], decisions),
        ("coil", [c for x in all_coils() for c in x.drawn.values()] + [COIL_FRAME_ORIGIN],
         coil_decisions),
    ):  # fmt: skip
        unknown = sorted({ref for c in texts for ref in _DECISION_REF_RE.findall(c)} - set(known))
        if unknown:
            raise ValueError(f"{what} conventions name decisions DECISIONS.md lacks: {unknown}")
    changes_md = (repo / DATA_CHANGES_MD).read_text(encoding="utf-8")
    changes = _change_rows(changes_md, {lead.id for lead in all_leads()})
    verify_build(build, manifest, require)
    sizes = _manifest_sizes(manifest)

    def ids_of(family: Family) -> list[str]:
        return [str(item["id"]) for item in indexes[family.name][family.items]]

    def missing_of(family: Family) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for fmt in manifest.get("formats", []):
            for device_id, reason in missing_devices(fmt, family).items():
                out.setdefault(device_id, {})[_format_folder(fmt)] = reason
        return out

    other_data: list[tuple[str, str]] = []
    family_info: dict[str, dict[str, Any]] = {}
    pictures: dict[str, dict[str, list[RenderFile]]] = {}
    notes: dict[str, dict[str, str]] = {}
    captions: dict[str, str] = {}
    for family in families:
        index = indexes[family.name]
        build_digest = str(index.get("data_digest"))
        family_info[family.name] = {
            "data_digest": index.get("data_digest"),
            "content_hash": index.get("content_hash"),
            "count": len(index[family.items]),
        }
        undrawn = [
            str(i["id"])
            for i in _family_entry(manifest, family).get("no_geometry") or []
            if str(i["id"]) in ids_of(family)
        ]
        family_info[family.name]["no_geometry"] = undrawn
        pics, family_notes, other, family_captions = _render_pictures(
            renders, family, ids_of(family), build_digest, allow_other_data, undrawn
        )
        pictures[family.name], notes[family.name] = pics, family_notes
        captions.update(family_captions)
        if build_digest != neurodevices.data_digest(family.name):
            other_data.append((f"{family.many}, build", build_digest))
        other_data += [(f"{family.many}, pictures", d) for d in sorted(other)]

    entries: list[LeadEntry] = []
    if LEADS in families:
        missing_by_lead = missing_of(LEADS)
        v3 = leaddbs3().models
        v4 = leaddbs4()
        names = ossdbs_names()
        overrides = ossdbs_overrides()
        leads = [get_lead(i) for i in ids_of(LEADS)]
        rows = {r["id"]: r for r in lead_rows(leads)}
        contacts: dict[str, list[dict[str, Any]]] = {}
        for c in contact_rows(leads):
            contacts.setdefault(c["lead_id"], []).append(c)
        for lead in leads:
            model = v3.get(lead.id)
            corr = model.correction if model else None
            entries.append(
                LeadEntry(
                    lead=lead,
                    row=rows[lead.id],
                    contacts=contacts.get(lead.id, []),
                    keys=lookup_keys(lead),
                    ossdbs_name=names.get(lead.id),
                    ossdbs_overrides={
                        p: (o.reason, o.source) for p, o in overrides.get(lead.id, {}).items()
                    },
                    leaddbs3={
                        "in_3_2_1": bool(model and model.in_3_2_1),
                        "matfname": model.matfname if model else lead.id,
                        "name_3_2_1": model.name_3_2_1 if model else None,
                        "correction": _correction(corr) if corr else None,
                    },
                    diode_solver=v4.diode_solver.get(lead.id),
                    evidence=evidence(lead, oq_by_lead.get(lead.id, ())),
                    changes=[r for r in changes if r.get("lead") == lead.id],
                    downloads=_downloads(build, lead.id, sizes),
                    missing=missing_by_lead.get(lead.id, {}),
                    render_note=notes["leads"].get(lead.id),
                    renders=pictures["leads"].get(lead.id, []),
                )
            )

    arrays: list[ArrayEntry] = []
    if ARRAYS in families:
        missing_by_array = missing_of(ARRAYS)
        items = {str(item["id"]): item for item in indexes["grids"]["arrays"]}
        models = [get_array(i) for i in ids_of(ARRAYS)]
        array_table = {r["id"]: r for r in array_rows(models)}
        array_contacts: dict[str, list[dict[str, Any]]] = {}
        for c in array_contact_rows(models):
            array_contacts.setdefault(c["array_id"], []).append(c)
        for array in models:
            arrays.append(
                ArrayEntry(
                    array=array,
                    row=array_table[array.id],
                    contacts=array_contacts.get(array.id, []),
                    keys=list(items[array.id].get("keys") or array_lookup_keys(array)),
                    evidence=array_evidence(array, oq_by_array.get(array.id, ())),
                    downloads=_downloads(build, array.id, sizes, ARRAYS),
                    missing=missing_by_array.get(array.id, {}),
                    render_note=notes["grids"].get(array.id),
                    renders=pictures["grids"].get(array.id, []),
                    illustration=captions.get(array.id),
                )
            )

    coils: list[CoilEntry] = []
    coil_texts: dict[str, str] = {}
    if COILS in families:
        missing_by_coil = missing_of(COILS)
        index = indexes["coils"]
        coil_texts = {k: str(index[k]) for k in ("drawing", "performance") if index.get(k)}
        coil_items = {str(item["id"]): item for item in index["coils"]}
        coil_models = [get_coil(i) for i in ids_of(COILS)]
        coil_table = {r["id"]: r for r in coil_rows(coil_models)}
        coil_values: dict[str, list[dict[str, Any]]] = {}
        for r in value_rows(coil_models):
            coil_values.setdefault(r["coil_id"], []).append(r)
        docs = documents()
        for coil in coil_models:
            cited = [s.source for s in coil.statements]
            cited += [
                ref.split(":", 1)[0].strip() for refs in coil.sources.values() for ref in refs
            ]
            coils.append(
                CoilEntry(
                    coil=coil,
                    row=coil_table[coil.id],
                    values=coil_values.get(coil.id, []),
                    keys=list(coil_items[coil.id].get("keys") or coil_lookup_keys(coil)),
                    documents={d: docs[d] for d in dict.fromkeys(cited)},
                    evidence=coil_evidence(coil, oq_by_coil.get(coil.id, ())),
                    downloads=_downloads(build, coil.id, sizes, COILS),
                    missing=missing_by_coil.get(coil.id, {}),
                    render_note=notes["coils"].get(coil.id),
                    renders=pictures["coils"].get(coil.id, []),
                    schematic=captions.get(coil.id),
                )
            )

    collection = [
        (rel, what, sizes.get(rel, (build / rel).stat().st_size))
        for family in families
        for rel, what in family.collection
        if (build / rel).is_file()
    ]
    formats_md = (repo / FORMATS_MD).read_text(encoding="utf-8")
    leads_index = indexes.get("leads", {})
    return Catalogue(
        entries=entries,
        arrays=arrays,
        coils=coils,
        families=families,
        family_info=family_info,
        decisions=decisions,
        coil_decisions=coil_decisions,
        coil_texts=coil_texts,
        build=build,
        renders=renders,
        build_info={
            "neurodevices_version": manifest.get("neurodevices_version"),
            "data_digest": leads_index.get("data_digest"),
            "content_hash": leads_index.get("content_hash"),
        },
        collection=collection,
        open_question_sections={
            h: t for h, t in oq_sections.items() if COILS in families or not about_coils(t)
        },
        formats_md=formats_md,
        manifest=manifest,
        other_data=other_data,
    )


def _correction(corr: LeadDBS3Correction) -> dict[str, Any]:
    out: dict[str, Any] = {
        "reason": corr.reason,
        "v3_lead_diameter": corr.v3_lead_diameter,
        "lead_diameter": corr.lead_diameter,
    }
    if corr.v3_mesh_diameter is not None:
        out["v3_mesh_diameter"] = corr.v3_mesh_diameter
    if corr.roll_deg:
        out["roll_deg"] = corr.roll_deg
    if corr.shift_mm:
        out["shift_mm"] = corr.shift_mm
    if corr.contact_from:
        out["contact_from"] = list(corr.contact_from)
    if corr.v3_tip_diameter is not None:
        out["v3_tip_diameter"] = corr.v3_tip_diameter
    return out
